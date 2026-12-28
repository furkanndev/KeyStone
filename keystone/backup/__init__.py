"""Backup / restore orchestration over the individual items."""
from __future__ import annotations

import re
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Callable

from ..core.proc import Cancelled, CancelToken
from ..core.system import SystemInfo
from . import archive
from .base import Ctx
from .items import BY_ID, ITEMS
from .items.system import RUNTIME, extra_plan  # noqa: F401

Progress = Callable[[str, str, float], None]   # (item_id, state, fraction)


def detect_all(info: SystemInfo) -> list[dict]:
    def one(it) -> dict:
        m = it.meta(info)
        m["found"] = None
        if it.supported(info):
            try:
                m["found"] = it.detect(info)
            except Exception as exc:
                m["found"] = None
                m["error"] = str(exc)
        return m

    # Mostly waiting for disks and helper commands, so a few at a time keeps the page quick to open.
    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(one, ITEMS))


def _safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-") or "pc"


def _verify(dest: Path, password: str | None, log: Callable[[str], None], lang: str) -> None:
    """Open the finished archive again so a damaged backup is noticed now, not at restore time."""
    try:
        data, manifest = archive.unpack(dest, password or None)
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise RuntimeError(f"verification failed: {exc}") from exc
    shutil.rmtree(data.parent, ignore_errors=True)
    log("✓ " + ("yedek doğrulandı" if lang == "tr" else "backup verified") + f" ({len(manifest.get('items', {}))})")


def backup(info: SystemInfo, item_ids: list[str], folder: Path, password: str | None,
           log: Callable[[str], None], progress: Progress, token: CancelToken, lang: str = "tr",
           parts: dict[str, list[str]] | None = None, keep: int = 0) -> dict:
    stage = Path(tempfile.mkdtemp(prefix="keystone-backup-"))
    results: dict[str, dict] = {}
    try:
        for i, iid in enumerate(item_ids):
            item = BY_ID[iid]
            token.check()
            progress(iid, "running", i / max(1, len(item_ids)))
            log(f"── {item.name.get(lang, item.id)}")
            d = stage / iid
            d.mkdir()
            try:
                meta = item.backup(Ctx(d, info, log, token, options={"lang": lang, "parts": parts or {}}, item=iid))
                results[iid] = {"ok": True, **meta}
                progress(iid, "done", (i + 1) / len(item_ids))
            except Cancelled:
                raise
            except Exception as exc:
                shutil.rmtree(d, ignore_errors=True)
                results[iid] = {"ok": False, "error": str(exc)}
                log(f"✗ {item.id}: {exc}")
                progress(iid, "failed", (i + 1) / len(item_ids))
        host = {"os": info.os, "os_name": info.os_name, "hostname": info.hostname, "arch": info.arch,
                "distro": info.distro_id, "desktop": info.desktop}
        archive.write_manifest(stage, host, results)
        name = f"{datetime.now():%Y-%m-%d_%H%M}_{_safe_name(info.hostname)}"
        dest, n = folder / (name + archive.EXT), 1
        while dest.exists():
            n += 1
            dest = folder / f"{name}_{n}{archive.EXT}"
        archive.pack(stage, dest, password or None)
        _verify(dest, password, log, lang)
        log(f"→ {dest}")
        if keep:
            from .items.extra import prune_old_backups
            prune_old_backups(folder, keep, log, lang, _safe_name(info.hostname))
        return {"path": str(dest), "size": dest.stat().st_size, "items": results}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def restore(info: SystemInfo, path: Path, password: str | None, item_ids: list[str] | None,
            log: Callable[[str], None], progress: Progress, token: CancelToken, lang: str = "tr") -> dict:
    data, manifest = archive.unpack(path, password)
    try:
        src = manifest.get("host", {})
        options: dict = {"lang": lang}
        results: dict[str, dict] = {}
        todo = [i for i in manifest.get("items", {}) if (item_ids is None or i in item_ids)]
        for n, iid in enumerate(todo):
            token.check()
            meta = manifest["items"][iid]
            item = BY_ID.get(iid)
            if not item or not meta.get("ok"):
                continue
            if not item.can_restore(info, src.get("os", "")):
                results[iid] = {"ok": False, "skipped": "incompatible"}
                progress(iid, "skipped", (n + 1) / len(todo))
                log(f"↷ {item.name.get(lang)}: {src.get('os')} → {info.os}")
                continue
            progress(iid, "running", n / len(todo))
            log(f"── {item.name.get(lang, iid)}")
            try:
                res = item.restore(Ctx(data / iid, info, log, token, source=src, options=options), meta)
                results[iid] = {"ok": True, **res}
                progress(iid, "done", (n + 1) / len(todo))
            except Cancelled:
                raise
            except Exception as exc:
                results[iid] = {"ok": False, "error": str(exc)}
                log(f"✗ {iid}: {exc}")
                progress(iid, "failed", (n + 1) / len(todo))
        return {"items": results, "followups": options.get("followups", {}), "source": src}
    finally:
        shutil.rmtree(data.parent, ignore_errors=True)


def plan_restore(info: SystemInfo, path: Path, password: str | None) -> dict:
    """What a restore of ``path`` would do on this host (no changes made)."""
    from .. import catalog
    from ..pkg.registry import managers_for
    import json

    data, manifest = archive.unpack(path, password)
    try:
        src_os = manifest.get("host", {}).get("os", "")
        items = []
        for iid, meta in manifest.get("items", {}).items():
            item = BY_ID.get(iid)
            if not item:
                continue
            items.append({**item.meta(info), "backup": meta,
                          "compatible": bool(meta.get("ok")) and item.can_restore(info, src_os)})
        apps, extra = [], []
        pj = data / "apps" / "packages.json"
        if pj.exists():
            pkgs, mgrs = json.loads(pj.read_text(encoding="utf-8")), managers_for(info)
            apps = catalog.map_for_restore(pkgs.get("catalog", []), info, mgrs)
            extra = extra_plan(pkgs, mgrs)
        return {"manifest": {k: v for k, v in manifest.items() if k != "items"}, "items": items, "apps": apps, "extra": extra}
    finally:
        shutil.rmtree(data.parent, ignore_errors=True)
