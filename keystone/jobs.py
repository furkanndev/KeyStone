"""Background jobs (install, tweaks, backup, restore) with an event stream.

One job runs at a time — package managers lock their databases and parallel
installs only produce confusing failures. Every state change is published as
an event dict to the subscribers (the GUI bridge or the HTTP/SSE server).
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
import traceback
import urllib.parse
import urllib.request
import uuid
import webbrowser
from collections import deque
from pathlib import Path
from typing import Callable

from . import backup as backup_mod
from . import catalog, tweaks
from .core import proc
from .records import KEEP_LOGS, JobRecords  # noqa: F401
from .startup.signatures import file_signature
from .tweaks import undo
from .tweaks.engine import ps, ps_quote
from .core.paths import home
from .core.system import WINDOWS, SystemInfo
from .pkg import github
from .pkg.base import PackageManager, Source

Emit = Callable[[dict], None]


class Job:
    def __init__(self, kind: str, title: str, items: list[dict]) -> None:
        self.id = uuid.uuid4().hex[:10]
        self.kind = kind
        self.title = title
        self.items = {i["id"]: {**i, "state": "queued", "note": ""} for i in items}
        self.order = [i["id"] for i in items]
        self.state = "queued"           # queued | running | done | failed | cancelled
        self.progress = 0.0
        self.result: dict = {}
        self.error = ""
        self.started = 0.0
        self.ended = 0.0
        self.token = proc.CancelToken()
        self.log: deque[str] = deque(maxlen=4000)
        self.file = None                # the log on disk, while the job runs
        self.resume: list[dict] | None = None       # installs only: the non-catalogue entries needed to go on later

    def snapshot(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "state": self.state,
                "progress": round(self.progress, 4), "items": [self.items[i] for i in self.order],
                "result": self.result, "error": self.error, "started": self.started, "ended": self.ended}


class JobManager:
    def __init__(self, info: SystemInfo, managers_fn: Callable[[], dict[str, PackageManager]],
                 settings_fn: Callable[[], dict],
                 custom_apps_fn: Callable[[], list[dict]] | None = None, data_dir: Path | None = None) -> None:
        self.data_dir = data_dir                # where tweak originals are kept; without it, in memory only
        self.records = JobRecords(data_dir)
        self.undo = undo.UndoStore(data_dir / undo.FILE if data_dir else None)
        self.info = info
        self.managers_fn = managers_fn
        self.settings_fn = settings_fn
        self.custom_apps_fn = custom_apps_fn or (lambda: [])
        self.jobs: dict[str, Job] = {}
        self._subs: list[Emit] = []
        self._queue: deque[tuple[Job, Callable[[Job], None]]] = deque()
        self._lock = threading.Lock()
        self._busy = False
        self.on_finished: list[Callable[[Job], None]] = []

    # -- events ---------------------------------------------------------------
    def subscribe(self, fn: Emit) -> None:
        self._subs.append(fn)

    def unsubscribe(self, fn: Emit) -> None:
        if fn in self._subs:
            self._subs.remove(fn)

    def emit(self, ev: dict) -> None:
        for fn in list(self._subs):
            try:
                fn(ev)
            except Exception:
                pass

    def _job_changed(self, job: Job) -> None:
        self.emit({"type": "job", "job": job.snapshot()})

    def _line(self, job: Job, line: str) -> None:
        job.log.append(line)
        self.records.line(job, line)
        self.emit({"type": "log", "job": job.id, "line": line})

    def _item(self, job: Job, iid: str, state: str, note: str = "") -> None:
        it = job.items.get(iid)
        if it is None:
            return
        it["state"], it["note"] = state, note
        self.records.remember(job)
        done = sum(1 for x in job.items.values() if x["state"] in ("done", "failed", "skipped"))
        job.progress = done / max(1, len(job.items))
        self._job_changed(job)

    # -- queue ----------------------------------------------------------------
    def submit(self, job: Job, fn: Callable[[Job], None]) -> dict:
        self.jobs[job.id] = job
        self.records.remember(job)
        with self._lock:
            self._queue.append((job, fn))
            start = not self._busy
            self._busy = True
        self._job_changed(job)
        if start:
            threading.Thread(target=self._worker, daemon=True, name="keystone-jobs").start()
        return job.snapshot()

    def _worker(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    self._busy = False
                    return
                job, fn = self._queue.popleft()
            if job.token.cancelled:
                job.state = "cancelled"
                self.records.forget(job)
                self._job_changed(job)
                continue
            job.state, job.started = "running", time.time()
            self.records.open_log(job)
            self._job_changed(job)
            try:
                fn(job)
                if job.state == "running":
                    failed = any(i["state"] == "failed" for i in job.items.values())
                    job.state = "failed" if failed and not any(i["state"] == "done" for i in job.items.values()) else "done"
            except proc.Cancelled:
                job.state = "cancelled"
                for it in job.items.values():
                    if it["state"] in ("queued", "running"):
                        it["state"] = "skipped"
                self._line(job, "■ cancelled")
            except Exception as exc:
                job.state, job.error = "failed", str(exc)
                self._line(job, "✗ " + "".join(traceback.format_exception_only(type(exc), exc)).strip())
            self.records.forget(job)
            self.records.close_log(job)
            job.ended = time.time()
            job.progress = 1.0 if job.state == "done" else job.progress
            self._job_changed(job)
            for cb in self.on_finished:
                try:
                    cb(job)
                except Exception:
                    pass

    def cancel(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if job:
            job.token.cancel()

    # =========================================================================
    # Install
    # =========================================================================
    def install(self, pkg_ids: list[str], mode: str = "install", dest: str = "",
                custom: list[dict] | None = None) -> dict:
        """``custom``: the GitHub apps to know about; the active profile's when not given."""
        custom = self.custom_apps_fn() if custom is None else custom
        cat = catalog.by_id(custom)
        items = [{"id": p, "name": cat[p]["name"]} for p in pkg_ids if p in cat]
        title = {"install": "install", "download": "download"}[mode]
        job = Job("install", title, items)
        if mode == "install":
            job.resume = [c for c in custom if c.get("id") in job.items]
        return self.submit(job, lambda j: self._run_install(j, mode, dest, custom))

    def interrupted(self) -> list[dict]:
        """Apps an earlier run was still installing when the program or the computer stopped."""
        return self.records.interrupted()

    def resume_interrupted(self) -> int:
        """Queue them again. Returns how many."""
        n = 0
        for d in self.records.take():
            n += len(self.install([a["id"] for a in d["apps"]], custom=d.get("custom") or [])["items"])
        return n

    def forget_interrupted(self) -> None:
        self.records.take()

    def _run_install(self, job: Job, mode: str, dest: str, custom: list[dict]) -> None:
        mgrs = self.managers_fn()
        prefer = self.settings_fn().get("prefer", "native")
        plan: dict[str, list[Source]] = {}
        for pid in job.order:
            srcs = catalog.first_source(pid, self.info, mgrs, prefer, custom_apps=custom)
            if not srcs:
                self._item(job, pid, "skipped", "unsupported")
            plan[pid] = srcs
        prepared: set[str] = set()

        def installed_now(pm: str) -> set[str]:
            return mgrs[pm].installed() if pm in mgrs else set()

        # Batchable groups (apt/dnf/pacman/zypper/flatpak/brew): one command per
        # (manager, kind) using each package's preferred source; per-package
        # fallback afterwards for whatever did not land.
        pending = [p for p in job.order if plan[p]]
        denied: set[str] = set()        # managers whose password prompt was declined: not asked again in this job
        if mode == "install":
            groups: dict[tuple[str, str], list[str]] = {}
            for pid in pending:
                s = plan[pid][0]
                m = mgrs.get(s.pm)
                if m and m.batch:
                    groups.setdefault((s.pm, s.kind), []).append(pid)
            for (pm, kind), pids in groups.items():
                job.token.check()
                m = mgrs[pm]
                if pm not in prepared:
                    m.prepare(lambda ln: self._line(job, ln), job.token)
                    prepared.add(pm)
                for pid in pids:
                    self._item(job, pid, "running")
                srcs = [plan[p][0] for p in pids]
                self._line(job, f"▶ {m.label}: {', '.join(s.id for s in srcs)}")
                worked, why = m.install(srcs, lambda ln: self._line(job, ln), job.token)
                now = installed_now(pm)
                # One bad package fails the whole command, so the others get another chance: here in one go when that
                # needs a password, otherwise one by one below.
                alone = not worked and why != "auth" and len(pids) > 1
                if alone and m.needs_root:
                    self._line(job, f"↻ {m.label}: one by one")
                    _, why = m.install_each([s for s in srcs if m.key(s) not in now], lambda ln: self._line(job, ln), job.token)
                    now, alone = installed_now(pm), False
                for pid, s in zip(pids, srcs):
                    if m.key(s) in now:
                        self._item(job, pid, "done", s.label())
                        pending.remove(pid)
                    elif why == "auth":
                        denied.add(pm)
                        self._item(job, pid, "failed", "auth")
                        pending.remove(pid)
                    elif alone:
                        continue
                    else:
                        plan[pid] = plan[pid][1:]      # try the next source below
                        if not plan[pid]:
                            self._item(job, pid, "failed", why or "error")
                            pending.remove(pid)

        # Per-package path: winget, url, web, snap, and fallbacks.
        for pid in list(pending):
            job.token.check()
            self._item(job, pid, "running")
            ok, note = False, ""
            for s in plan[pid]:
                job.token.check()
                if s.pm in denied:
                    note = "auth"
                    continue
                ok, note = self._one(job, pid, s, mode, dest, mgrs)
                if ok:
                    break
                if note == "auth":
                    denied.add(s.pm)
                self._line(job, f"↻ {pid}: {s.label()} → next")
            self._item(job, pid, "done" if ok else "failed", note)

    def _one(self, job: Job, pid: str, s: Source, mode: str, dest: str,
             mgrs: dict[str, PackageManager]) -> tuple[bool, str]:
        log = lambda ln: self._line(job, ln)  # noqa: E731
        if s.pm == "web":
            webbrowser.open(s.id)
            log(f"↗ {s.id}")
            return True, "web"
        if s.pm in ("url", "github"):
            return self._download_source(job, s, dest, mode)
        m = mgrs.get(s.pm)
        if not m:
            return False, "no-manager"
        if mode == "download":
            if hasattr(m, "download_cmd"):
                target = dest or str(home() / "Downloads" / "KeyStone")
                os.makedirs(target, exist_ok=True)
                cmd = m.download_cmd(s, target)  # type: ignore[attr-defined]
                log(f"$ {proc.join(cmd)}")
                before = set(Path(target).glob("*.yaml"))
                code = proc.stream(cmd, log, job.token)
                for y in set(Path(target).glob("*.yaml")) - before:     # the manifest winget adds, never the user's files
                    y.unlink(missing_ok=True)
                return m.ok(code, ""), s.label()
            return False, "download-unsupported"
        ok, why = m.install([s], log, job.token)
        return ok, s.label() if ok else why

    # =========================================================================
    # Upgrade / uninstall
    # =========================================================================
    def change(self, mode: str, entries: list[dict]) -> dict:
        """``upgrade`` or ``uninstall`` the exact ``sources`` of each entry (see ``updates.collect``)."""
        if mode not in ("upgrade", "uninstall"):
            raise KeyError(mode)
        job = Job("install", mode, [{"id": e["id"], "name": e["name"]} for e in entries])
        return self.submit(job, lambda j: self._run_change(j, mode, {e["id"]: list(e["sources"]) for e in entries}))

    def _run_change(self, job: Job, mode: str, sources: dict[str, list[Source]]) -> None:
        mgrs = self.managers_fn()
        results: dict[str, list[tuple[bool, str]]] = {pid: [] for pid in sources}

        def settle(pid: str, ok: bool, why: str) -> None:
            """Record one source; the app is finished once all of its sources are."""
            results[pid].append((ok, why))
            if len(results[pid]) == len(sources[pid]):
                bad = [w for good, w in results[pid] if not good]
                notes = [w for _, w in results[pid] if w]
                self._item(job, pid, "failed" if bad else "done", (bad or notes or [sources[pid][0].label()])[0])

        # One command per manager where it takes several packages, so there is one password prompt.
        steps: list[tuple[str, list[tuple[str, Source]]]] = []
        groups: dict[tuple[str, str], list[tuple[str, Source]]] = {}
        for pid, srcs in sources.items():
            for s in srcs:
                if s.pm not in mgrs:
                    settle(pid, False, "no-manager")
                elif not mgrs[s.pm].batch:
                    steps.append((s.pm, [(pid, s)]))
                elif (s.pm, s.kind) in groups:
                    groups[(s.pm, s.kind)].append((pid, s))
                else:
                    groups[(s.pm, s.kind)] = [(pid, s)]
                    steps.append((s.pm, groups[(s.pm, s.kind)]))

        finished: list[tuple[str, list[tuple[str, Source]], bool, str]] = []
        for pm, todo in steps:
            job.token.check()
            m = mgrs[pm]
            for pid, _ in todo:
                self._item(job, pid, "running")
            cmd = (m.upgrade_cmd if mode == "upgrade" else m.uninstall_cmd)([s for _, s in todo])
            if not cmd:
                ok, why = False, "unsupported"
            else:
                if m.needs_root:
                    cmd = proc.elevate(cmd)
                self._line(job, f"$ {proc.join(cmd)}")
                ok, why = m.change_result(proc.stream(cmd, lambda ln: self._line(job, ln), job.token,
                                                      env=proc.elevated_env() or None))
            if mode == "uninstall":
                finished.append((pm, todo, ok, why))      # judged below, by what is really gone
                continue
            behind = set() if ok else self._still_outdated(m, todo)
            for pid, s in todo:
                good = ok or m.key(s) not in behind
                settle(pid, good, why if ok or not good else "")

        left = {pm: mgrs[pm].installed() for pm in {f[0] for f in finished}}
        for pm, todo, ok, why in finished:
            for pid, s in todo:
                gone = mgrs[pm].key(s) not in left[pm] if left[pm] else ok      # no list: trust the exit code
                settle(pid, gone, why if ok == gone else "" if gone else "still_installed")

    @staticmethod
    def _still_outdated(m: PackageManager, todo: list[tuple[str, Source]]) -> set[str]:
        """After a failed command: which of its packages were not upgraded. All of them when that cannot be told."""
        keys = {m.key(s) for _, s in todo}
        if len(todo) == 1:
            return keys
        try:
            return keys & {m.key(o.source) for o in m.outdated()}
        except Exception:
            return keys

    def _download_source(self, job: Job, s: Source, dest: str, mode: str = "install") -> tuple[bool, str]:
        """Failures stay on this source, so the next one (or manual download) can take over."""
        target = dest or str(home() / "Downloads" / "KeyStone")
        try:
            if s.pm == "url":
                ok, path = self._download_url(job, s.id, target, f"sha256:{s.sha256.lower()}" if s.sha256 else "")
            else:
                asset = github.latest_asset(s.id, self.info.arch, s.kind)
                if not asset:
                    self._line(job, f"✗ {s.id}: no Windows download in the latest release")
                    return False, "no-asset"
                ok, path = self._download_url(job, asset["browser_download_url"], target, asset.get("digest") or "")
            if not ok:
                return False, "download"
            if mode == "install":
                if (s.args or self.info.os == WINDOWS) and not self._signature_ok(job, path):
                    return False, "signature"
                if s.args:
                    return self._run_silent(job, s, path)
                if self.info.os == "windows":
                    ext = Path(path).suffix.lower()
                    if ext == ".msi":
                        self._line(job, f"▶ Starting MSI install for {Path(path).name}...")
                        code = proc.stream(["msiexec.exe", "/i", str(path), "/passive"], lambda ln: self._line(job, ln), job.token)
                        if code in (0, 3010):
                            Path(path).unlink(missing_ok=True)
                            return True, s.label()
                        return False, f"msiexec exit {code}"
                    elif ext == ".exe":
                        self._line(job, f"▶ Starting installer for {Path(path).name}...")
                        script = f"$p = Start-Process -FilePath {ps_quote(path)} -Wait -PassThru; exit $p.ExitCode"
                        code = proc.stream(ps(script), lambda ln: self._line(job, ln), job.token)
                        if code in (0, 3010):
                            Path(path).unlink(missing_ok=True)
                            return True, s.label()
                        return False, f"setup exit {code}"
            return ok, path
        except (OSError, ValueError) as exc:
            self._line(job, f"✗ {s.label()}: {exc}")
            return False, "download"

    def _signature_ok(self, job: Job, path: str) -> bool:
        """Called before a download is run. A file altered after signing is deleted. Many small
        projects do not sign at all, so that is only pointed out."""
        if Path(path).suffix.lower() not in (".exe", ".msi"):
            return True
        tr = self.settings_fn().get("lang", "tr") == "tr"
        sig = file_signature(path)
        if sig and sig["status"] in ("HashMismatch", "NotTrusted"):      # altered after signing, or signer blocked
            Path(path).unlink(missing_ok=True)
            self._line(job, "✗ " + ("Dijital imza geçersiz; dosya silindi ve çalıştırılmadı" if tr
                                    else "The digital signature is not valid; the file was deleted and not run"))
            return False
        if sig and sig["signature"] == "valid":
            self._line(job, f"✓ {'İmzalayan' if tr else 'Signed by'}: {sig['publisher']}")
        elif sig and sig["signature"] == "unsigned":
            self._line(job, "⚠ " + ("Dosyada dijital imza yok" if tr else "The file has no digital signature"))
        elif sig:                           # e.g. a certificate the author made; no worse than no signature at all
            self._line(job, "⚠ " + ("İmzalayan doğrulanamadı" if tr else "The signer could not be verified") + f": {sig['publisher']}")
        else:
            self._line(job, "⚠ " + ("Dijital imza denetlenemedi" if tr else "The digital signature could not be checked"))
        return True

    def _run_silent(self, job: Job, s: Source, path: str) -> tuple[bool, str]:
        """Run the downloaded setup unattended (UAC prompt only). Keeps the file if that fails."""
        arg_list = ", ".join(ps_quote(a) for a in s.args.split())
        script = (f"$p = Start-Process -FilePath {ps_quote(path)} -ArgumentList {arg_list} -Verb RunAs -Wait -PassThru;"
                  " exit $p.ExitCode")
        self._line(job, f"$ {path} {s.args}")
        code = proc.stream(ps(script), lambda ln: self._line(job, ln), job.token)
        if code in (0, 3010):
            Path(path).unlink(missing_ok=True)
            return True, s.label()
        self._line(job, f"✗ {Path(path).name}: setup exited with {code}; the file was kept in {Path(path).parent}")
        return False, f"setup exit {code}"

    def _download_url(self, job: Job, url: str, dest: str, digest: str = "") -> tuple[bool, str]:
        if not url.lower().startswith("https://"):
            raise ValueError("not an https address")
        os.makedirs(dest, exist_ok=True)
        name = url.rstrip("/").split("/")[-1].split("?")[0]
        sha = hashlib.sha256()
        self._line(job, f"↓ {url}")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) KeyStone"})
        with urllib.request.urlopen(req, timeout=60) as r:
            if not r.geturl().lower().startswith("https://"):
                raise ValueError("redirected to an address without https")
            cd = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', r.headers.get("Content-Disposition") or "", re.I)
            if cd:
                name = urllib.parse.unquote(cd.group(1))
            if not Path(name).suffix:
                ctype = (r.headers.get_content_type() or "").lower()
                name += {"application/zip": ".zip", "application/x-zip-compressed": ".zip",
                         "application/x-msi": ".msi"}.get(ctype, ".exe")
            name = re.sub(r'[<>:"/\\|?*]', "_", name) or "download.exe"
            target = Path(dest) / name
            total = int(r.headers.get("Content-Length") or 0)
            got, last = 0, -1
            part = target.with_name(target.name + ".part")      # gets its real name only once it is whole
            try:
                with open(part, "wb") as fh:
                    while True:
                        job.token.check()
                        chunk = r.read(1 << 16)
                        if not chunk:
                            break
                        fh.write(chunk)
                        sha.update(chunk)
                        got += len(chunk)
                        if total:
                            pct = int(got * 100 / total)
                            if pct // 10 != last:
                                last = pct // 10
                                self._line(job, f"  {pct}%")
                if total and got != total:
                    raise ValueError(f"incomplete download ({got} of {total} bytes)")
                if digest.startswith("sha256:") and digest != "sha256:" + sha.hexdigest():
                    raise ValueError("sha256 mismatch")
                os.replace(part, target)
            except BaseException:
                part.unlink(missing_ok=True)
                raise
        self._line(job, f"→ {target}")
        return True, str(target)

    # =========================================================================
    # Tweaks
    # =========================================================================
    def tweaks(self, ids: list[str], action: str) -> dict:
        reg = tweaks.by_id(self.info)
        items = [{"id": t, "name": reg[t].name} for t in ids if t in reg]
        job = Job("tweaks", action, items)
        return self.submit(job, lambda j: self._run_tweaks(j, action))

    def _run_tweaks(self, job: Job, action: str) -> None:
        reg = tweaks.by_id(self.info)
        b = tweaks.Backends()
        restarts: set[str] = set()
        lang = self.settings_fn().get("lang", "tr")
        risky = action == "apply" and any(reg[i].risk != "low" for i in job.order)
        if risky and self.info.os == WINDOWS and self.info.is_admin and self.settings_fn().get("restore_point", True):
            self._line(job, "▶ Windows geri yükleme noktası…" if lang == "tr" else "▶ Windows restore point…")
            state, why = tweaks.restore_point(b)
            self._line(job, {"created": ("✓ Geri yükleme noktası oluşturuldu", "✓ Restore point created"),
                             "recent": ("✓ Son 24 saatte alınmış bir geri yükleme noktası zaten var", "✓ A restore point from the last 24 hours is already there"),
                             "failed": (f"⚠ Geri yükleme noktası oluşturulamadı: {why}", f"⚠ No restore point could be made: {why}")}[state][lang != "tr"])
        for tid in job.order:
            job.token.check()
            t = reg[tid]
            self._item(job, tid, "running")
            try:
                (self.undo.apply if action == "apply" else self.undo.revert)(t, b)
                if t.restart:
                    restarts.add(t.restart)
                self._item(job, tid, "done")
                self._line(job, f"✓ {t.name.get(lang)}")
            except PermissionError:
                self._item(job, tid, "failed", "admin")
                self._line(job, f"✗ {t.name.get(lang)}: admin")
            except Exception as exc:
                self._item(job, tid, "failed", str(exc)[:200])
                self._line(job, f"✗ {t.name.get(lang)}: {exc}")
        for r in restarts:
            self._line(job, f"↻ {r}")
            tweaks.restart_shell(self.info, r)

    # =========================================================================
    # Backup / restore
    # =========================================================================
    def backup(self, item_ids: list[str], folder: str, password: str | None,
               parts: dict[str, list[str]] | None = None, keep: int | None = None) -> dict:
        from .backup.items import BY_ID
        items = [{"id": i, "name": BY_ID[i].name} for i in item_ids if i in BY_ID]
        job = Job("backup", "backup", items)

        def run(j: Job) -> None:
            lang = self.settings_fn().get("lang", "tr")
            j.result = backup_mod.backup(self.info, [i["id"] for i in items], Path(folder), password,
                                         lambda ln: self._line(j, ln),
                                         lambda iid, st, _f: self._item(j, iid, st), j.token, lang, parts,
                                         max(0, int(self.settings_fn().get("backup_keep") or 0)) if keep is None else keep)
        return self.submit(job, run)

    def restore(self, path: str, password: str | None, item_ids: list[str] | None, extra: list[str] | None = None) -> dict:
        """``extra``: which apps outside the catalogue to install, as ``<manager>:<id>``; all but runtimes when not given."""
        from .backup.items import BY_ID
        ids = list(BY_ID) if item_ids is None else item_ids
        items = [{"id": i, "name": BY_ID[i].name} for i in ids if i in BY_ID]
        job = Job("restore", "restore", items)

        def run(j: Job) -> None:
            lang = self.settings_fn().get("lang", "tr")
            res = backup_mod.restore(self.info, Path(path), password, ids,
                                     lambda ln: self._line(j, ln),
                                     lambda iid, st, _f: self._item(j, iid, st), j.token, lang)
            for it in j.items.values():
                if it["state"] == "queued":
                    it["state"] = "skipped"
            j.result = res
            fu = res.get("followups", {})
            if fu.get("tweaks"):
                self.tweaks([t for t in fu["tweaks"] if t in tweaks.by_id(self.info)], "apply")
            if fu.get("install"):
                self.install(fu["install"], "install")
            if fu.get("install_extra"):         # a job of its own, so an app that is gone cannot hold up the known ones
                raw = [catalog.package_entry(e["pm"], e["id"], e.get("kind", "")) for e in fu["install_extra"]
                       if (f"{e['pm']}:{e['id']}" in extra if extra is not None else not backup_mod.RUNTIME.match(e["id"]))]
                if raw:
                    self.install([r["id"] for r in raw], "install", custom=raw)
        return self.submit(job, run)
