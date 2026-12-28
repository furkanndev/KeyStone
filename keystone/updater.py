"""Self-update from KeyStone's own GitHub releases.

Only ever talks to ``github.com/<REPO>``: the asset is resolved server-side from the
release list (never from a URL handed in by the interface), its size and — when GitHub
provides one — SHA-256 digest are checked, and the running executable is swapped only
when KeyStone is a frozen build in a writable folder. Anything else (source checkouts,
macOS app bundles, read-only installs) just points the user at the download.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Callable

from . import __version__
from .core.system import LINUX, MACOS, WINDOWS

REPO = "furkanndev/KeyStone"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
# Download names carry the version. Each release also has the same files under the older, unversioned names:
# 3.2.6 and 3.2.7 look for exactly those when they update themselves.
ASSETS = {WINDOWS: "KeyStone-{v}-windows-x64.exe", MACOS: "KeyStone-{v}-macos-arm64.zip", LINUX: "keystone-{v}-linux-x64"}
OLD_SUFFIX = ".keystone-replaced"
# Until 3.2.9 the replaced build was called "<name>.keystone-old", like the originals a restore keeps for the user.
OLDER_NAME = re.compile(r"^keystone-?[\d.]*(-(windows|linux)-x64)?(\.exe)?\.keystone-old$", re.I)
UA = "KeyStone-updater"


def parse_version(v: str) -> tuple[int, ...]:
    """'v3.2.10' -> (3, 2, 10); anything unparsable -> ()."""
    m = re.match(r"^\s*v?(\d+(?:\.\d+)*)", v or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def is_newer(latest: str, current: str = __version__) -> bool:
    a, b = parse_version(latest), parse_version(current)
    return bool(a) and bool(b) and a > b


def asset_names(os_name: str, version: str) -> list[str]:
    """Names this system's download can have in a release, best first."""
    name = ASSETS.get(os_name, "")
    return [name.replace("{v}", version), name.replace("{v}-", "")] if name else []


def _http_json(url: str, timeout: float = 10) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def check(os_name: str, fetch: Callable[[str], dict] = _http_json, current: str = __version__) -> dict:
    """Ask GitHub for the newest release. Never raises: failures come back as ``{"ok": False, "error": ...}``."""
    out: dict = {"ok": True, "current": current, "latest": current, "available": False, "page": RELEASES_PAGE,
                 "asset": None, "notes": "", "can_self_update": False}
    try:
        rel = fetch(API)
    except Exception as exc:
        return {**out, "ok": False, "error": str(exc)[:200]}
    if not isinstance(rel, dict) or rel.get("draft") or rel.get("prerelease"):
        return out
    tag = str(rel.get("tag_name", ""))
    out["latest"] = tag.lstrip("v") or current
    out["notes"] = str(rel.get("body") or "")[:2000]
    out["available"] = is_newer(tag, current)
    by_name = {a.get("name"): a for a in rel.get("assets", [])}
    version = ".".join(map(str, parse_version(tag)))
    asset = next((by_name[n] for n in asset_names(os_name, version) if n in by_name), None)
    if asset:
        url = str(asset.get("browser_download_url", ""))
        if url.startswith(DOWNLOAD_PREFIX):
            out["asset"] = {"name": asset["name"], "size": int(asset.get("size") or 0), "url": url,
                            "digest": str(asset.get("digest") or "")}
    out["can_self_update"] = bool(out["asset"]) and can_self_update(os_name)
    return out


# ----------------------------------------------------------------------------- applying

def exe_path() -> Path | None:
    return Path(sys.executable).resolve() if getattr(sys, "frozen", False) else None


def can_self_update(os_name: str) -> bool:
    """Frozen Windows/Linux build whose folder we may write to. macOS app bundles are left to the user."""
    exe = exe_path()
    if exe is None or os_name not in (WINDOWS, LINUX):
        return False
    return os.access(exe.parent, os.W_OK) and os.access(exe, os.W_OK)


def download(asset: dict, dest_dir: Path, progress: Callable[[float], None] | None = None,
             cancelled: Callable[[], bool] | None = None) -> Path:
    """Fetch the asset next to ``dest_dir`` and verify it. Raises on any mismatch."""
    url = asset["url"]
    if not url.startswith(DOWNLOAD_PREFIX):
        raise ValueError("untrusted download address")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / asset["name"]
    sha = hashlib.sha256()
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    got = 0
    with urllib.request.urlopen(req, timeout=30) as r, open(dest, "wb") as fh:
        total = int(r.headers.get("Content-Length") or asset.get("size") or 0)
        while True:
            if cancelled and cancelled():
                raise RuntimeError("cancelled")
            chunk = r.read(1 << 20)
            if not chunk:
                break
            fh.write(chunk)
            sha.update(chunk)
            got += len(chunk)
            if progress and total:
                progress(min(1.0, got / total))
    try:
        if asset.get("size") and got != int(asset["size"]):
            raise RuntimeError(f"size mismatch ({got} of {asset['size']} bytes)")
        digest = str(asset.get("digest") or "")
        if digest.startswith("sha256:") and digest[7:].lower() != sha.hexdigest():
            raise RuntimeError("checksum mismatch")
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    return dest


def updated_name(exe: Path, latest: str, current: str = __version__) -> Path:
    """Where the new build goes: a file name that states the old version gets the new one, others stay."""
    new = ".".join(map(str, parse_version(latest)))
    name = re.sub(rf"(?<![\d.]){re.escape(current)}(?!\.?\d)", new, exe.name) if new else exe.name
    target = exe.with_name(name)
    return exe if target.exists() else target


def swap_executable(new_file: Path, exe: Path, target: Path | None = None) -> Path:
    """Replace the running ``exe`` with ``new_file``, as ``target`` when the name changes. The old file is renamed
    aside (allowed even while it runs on Windows) and removed by ``cleanup_old`` on the next start. Rolls back if
    the swap fails."""
    target = target or exe
    aside = exe.with_name(exe.name + OLD_SUFFIX)
    aside.unlink(missing_ok=True)
    os.replace(exe, aside)
    try:
        # A different drive than the temp folder is possible, so copy rather than rename across devices.
        staged = exe.with_name(exe.name + ".new")
        staged.write_bytes(new_file.read_bytes())
        if os.name != "nt":
            staged.chmod(0o755)
        os.replace(staged, target)
    except Exception:
        os.replace(aside, exe)
        raise
    return aside


def cleanup_old() -> None:
    """Remove the executable a previous update left behind."""
    exe = exe_path()
    if exe is None:
        return
    for f in [*exe.parent.glob("*" + OLD_SUFFIX), *(p for p in exe.parent.glob("*.keystone-old") if OLDER_NAME.match(p.name))]:
        try:
            f.unlink()
        except OSError:
            pass


def relaunch(exe: Path) -> None:
    """Start the new build. PyInstaller one-file builds must not inherit the old build's unpack folder."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("_MEI") and k != "_PYI_APPLICATION_HOME_DIR"}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    kw: dict = {"env": env, "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen([str(exe)], **kw)


def stage_dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="keystone-update-"))
