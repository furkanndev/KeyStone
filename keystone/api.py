"""The API the interface talks to. Transport-agnostic: exposed to the native
window through pywebview's js_api and to browsers through ``server.py``.

Every public method takes/returns JSON-compatible values.
"""
from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable

from . import __version__, backup, catalog, setup_plan, tweaks, updater, updates
from .backup import archive
from .core import paths, proc
from .core.system import MACOS, WINDOWS, detect
from .jobs import JobManager
from .pkg import github, programs
from .pkg.registry import managers_for, sources_for
from .store import Store
from .tweaks.engine import ps_quote


class Api:
    def __init__(self, store: Store | None = None, initial_view: str = "", target_tweak: str = "") -> None:
        self.info = detect()
        self.store = store or Store()
        self.initial_view = initial_view
        self.target_tweak = target_tweak
        self._installed: dict[str, set[str]] = {}
        self._scan_lock = threading.Lock()
        self._scanning = False
        # Updates of installed apps (KeyStone's own update is ``_update`` below). Entries keep their package sources
        # here and the interface only names ids, so nothing outside this list can be upgraded.
        self._app_updates: dict = {"state": "idle", "entries": [], "failed": [], "checked": 0}
        self._app_updates_on = False        # switched on by the first ``updates_check``
        self._app_updates_run = 0
        # Filled while the welcome window is up, so the tabs open without loading; handed over once by ``preloaded``.
        self._warm: dict = {}
        self._warm_lock = threading.Lock()
        self._warming = False               # True while the welcome window is loading things
        self.jobs = JobManager(self.info, self._managers, lambda: self.store.settings, lambda: self.store.custom_apps(),
                               data_dir=self.store.path.parent)
        self._auto_backup_on = False
        self._auto_job = ""
        self.jobs.on_finished.append(self._after_job)
        self.dialogs = None                 # set by the GUI host (pywebview window)
        self._update: dict = {"state": "idle", "progress": 0.0}
        self._update_started = False
        updater.cleanup_old()
        from .backup.items.extra import set_paths_provider
        set_paths_provider(lambda: list(self.store.settings.get("backup_extra_paths") or []))

    # -- plumbing ---------------------------------------------------------------
    def _managers(self):
        return managers_for(self.info)

    def subscribe(self, fn: Callable[[dict], None]) -> None:
        self.jobs.subscribe(fn)

    def _after_job(self, job) -> None:
        if job.title in ("upgrade", "uninstall"):
            finished = {i["id"] for i in job.items.values() if i["state"] == "done"}
            self._set_app_updates(entries=[e for e in self._app_updates["entries"] if e["id"] not in finished])
        if job.kind in ("install",) or (job.kind == "restore"):
            self.scan(force=True)
        if job.id == self._auto_job and job.state == "done":
            self.store.set_settings(backup_auto_last=int(time.time()))
        if job.kind == "tweaks":
            self.jobs.emit({"type": "tweaks"})

    # -- updates ----------------------------------------------------------------
    def _set_update(self, **kw) -> None:
        self._update = {**self._update, **kw}
        self.jobs.emit({"type": "update", "update": self._update})

    def update_status(self) -> dict:
        return self._update

    def update_check(self, force: bool = True) -> dict:
        """Look for a newer release in the background; the result arrives as an ``update`` event and in ``update_status``."""
        if self._update.get("state") in ("checking", "downloading", "installing"):
            return self._update
        self._set_update(state="checking", error="")

        def work() -> None:
            res = updater.check(self.info.os)
            self.store.set_settings(update_last_check=int(time.time()))
            if not res["ok"]:
                self._set_update(state="error" if force else "idle", error=res.get("error", ""))
                return
            self._set_update(state="available" if res["available"] else "current", error="", **{
                k: res[k] for k in ("current", "latest", "page", "notes", "can_self_update", "asset")})
            s = self.store.settings
            if res["available"] and not force and s.get("auto_update_install") and res["can_self_update"] \
                    and not any(j.state in ("running", "queued") for j in self.jobs.jobs.values()):
                self.update_install()
        threading.Thread(target=work, daemon=True).start()
        return self._update

    def update_install(self) -> dict:
        """Download and swap in the release found by the last check. Never takes a URL from the caller."""
        u = self._update
        if u.get("state") != "available" or not u.get("asset"):
            return {"ok": False, "error": "no update available"}
        if not u.get("can_self_update"):
            self.open_url(u.get("page") or updater.RELEASES_PAGE)
            return {"ok": True, "manual": True}
        if any(j.state in ("running", "queued") for j in self.jobs.jobs.values()):
            return {"ok": False, "error": "busy"}
        self._set_update(state="downloading", progress=0.0, error="")

        def work() -> None:
            stage = updater.stage_dir()
            try:
                new = updater.download(u["asset"], stage, lambda f: self._set_update(progress=round(f, 3)))
                self._set_update(state="installing")
                exe = updater.exe_path()
                if exe is None:
                    raise RuntimeError("not a packaged build")
                target = updater.updated_name(exe, str(u.get("latest") or ""))
                updater.swap_executable(new, exe, target)
                updater.relaunch(target)
                self._set_update(state="restarting")
                time.sleep(0.8)
                os._exit(0)
            except Exception as exc:
                self._set_update(state="available", error=str(exc)[:200])
            finally:
                shutil.rmtree(stage, ignore_errors=True)
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def _auto_update_check(self) -> None:
        s = self.store.settings
        if self._update_started or not s.get("auto_update", True):
            return
        self._update_started = True
        if time.time() - float(s.get("update_last_check") or 0) > 6 * 3600 or s.get("auto_update_install"):
            self.update_check(force=False)

    # -- bootstrap --------------------------------------------------------------
    def bootstrap(self) -> dict:
        self._auto_update_check()
        self._auto_backup_loop()
        mgrs = managers_for(self.info, only_available=False)
        return {
            "update": self._update,
            "version": __version__,
            "system": self.info.to_dict(),
            "managers": [{"name": n, "label": m.label, "available": m.available(),
                          "needs_root": m.needs_root} for n, m in mgrs.items()],
            "settings": self.store.public_settings(),
            "profiles": self.store.profiles(),
            "active": self.store.data["active"],
            "categories": catalog.CATEGORIES,
            "presets": catalog.PRESETS,
            "tweak_categories": tweaks.CATEGORIES,
            "backup_dir": str(self.store.backup_dir()),
            "native_dialogs": self.dialogs is not None,
            "can_elevate": self.info.os == WINDOWS and not self.info.is_admin,
            "initial_view": self.initial_view,
            "target_tweak": self.target_tweak,
            "warming": self._warming,
        }

    def manager_versions(self) -> dict:
        return {n: m.version() for n, m in self._managers().items()}

    # -- catalogue --------------------------------------------------------------
    def get_catalog(self) -> dict:
        if not self._installed and not self._scanning:
            self.scan()
        return {"packages": catalog.view(self.info, self._managers(), self._installed,
                                         self.store.settings.get("prefer", "native"),
                                         custom_apps=self.store.custom_apps()),
                "scanning": self._scanning}

    def scan(self, force: bool = False) -> dict:
        """Refresh the installed-package cache in the background; emits 'catalog'."""
        with self._scan_lock:
            if self._scanning:
                return {"scanning": True}
            self._scanning = True

        def work() -> None:
            res = {}
            for name, m in self._managers().items():
                try:
                    res[name] = m.installed()
                except Exception:
                    res[name] = set()
            try:
                res[programs.KEY] = programs.registered(self.info)
            except Exception:
                res[programs.KEY] = set()
            self._installed = res
            self._scanning = False
            self.jobs.emit({"type": "catalog"})
            if self._app_updates_on:
                self._find_updates()

        threading.Thread(target=work, daemon=True).start()
        return {"scanning": True}

    def install(self, ids: list[str], mode: str = "install", dest: str = "") -> dict:
        return self.jobs.install(ids, mode, dest)

    # -- app updates and uninstall ----------------------------------------------
    def _set_app_updates(self, **kw) -> None:
        self._app_updates = {**self._app_updates, **kw}
        self.jobs.emit({"type": "updates", "updates": self.updates_status()})

    def _find_updates(self) -> None:
        self._app_updates_run += 1
        run = self._app_updates_run
        self._set_app_updates(state="checking")
        mgrs = self._managers()
        try:
            entries, failed = updates.collect(self.info, mgrs, self.store.custom_apps())
        except Exception:
            entries, failed = [], [m.label for m in mgrs.values()]
        if run != self._app_updates_run:
            return                                      # a newer check has started; this answer is out of date
        if len(failed) == len(mgrs):                    # nobody answered: keep the last list, do not claim "up to date"
            self._set_app_updates(state="error", failed=failed)
        else:
            self._set_app_updates(state="ready", entries=entries, failed=failed, checked=int(time.time()))

    def updates_status(self) -> dict:
        u = self._app_updates
        return {"state": u["state"], "items": [updates.public(e) for e in u["entries"]], "failed": u["failed"],
                "checked": u["checked"]}

    def updates_check(self) -> dict:
        """Look for app updates in the background; also turns on the automatic re-check after every scan."""
        self._app_updates_on = True
        if not self._scanning and self._app_updates["state"] != "checking":     # a running scan checks when it ends
            self._app_updates["state"] = "checking"
            threading.Thread(target=self._find_updates, daemon=True).start()
        return {**self.updates_status(), "state": "checking"}

    def updates_install(self, ids: list[str]) -> dict:
        """Upgrade apps from the last check. Ids that are not in it, or are already queued, are ignored."""
        busy = {i for j in self.jobs.jobs.values() if j.title == "upgrade" and j.state in ("queued", "running")
                for i in j.order}
        todo = [e for e in self._app_updates["entries"] if e["id"] in set(ids) - busy]
        return self.jobs.change("upgrade", todo) if todo else {"ok": False, "error": "nothing to update"}

    def _installed_sources(self, app_id: str) -> tuple[str, list]:
        pkg = catalog.by_id(self.store.custom_apps()).get(app_id)
        mgrs = self._managers()
        return (pkg["name"] if pkg else ""), [
            s for s in (sources_for(pkg, self.info) if pkg else [])
            if s.pm in mgrs and mgrs[s.pm].key(s) in self._installed.get(s.pm, set())]

    def uninstall_plan(self, app_id: str) -> dict:
        """Which packages removing ``app_id`` would remove."""
        name, sources = self._installed_sources(app_id)
        return {"ok": bool(sources), "name": name, "packages": [s.label() for s in sources]}

    def uninstall(self, app_id: str) -> dict:
        name, sources = self._installed_sources(app_id)
        if not sources:
            return {"ok": False, "error": "not installed"}
        return self.jobs.change("uninstall", [{"id": app_id, "name": name, "sources": sources}])

    def export_script(self, ids: list[str]) -> dict:
        """Shell / PowerShell script that installs ``ids`` on this OS."""
        mgrs = self._managers()
        prefer = self.store.settings.get("prefer", "native")
        custom = self.store.custom_apps()
        lines: list[str] = []
        groups: dict[tuple[str, str], list[str]] = {}
        for pid in ids:
            srcs = catalog.first_source(pid, self.info, mgrs, prefer, custom_apps=custom)
            if not srcs:
                lines.append(f"# {pid}: not available on this OS")
                continue
            s = srcs[0]
            if s.pm == "github":
                lines.append(f"# {pid}: https://github.com/{s.id}/releases/latest")
            elif s.pm in ("url", "web"):
                lines.append(f"# {pid}: {s.id}")
            else:
                groups.setdefault((s.pm, s.kind), []).append(s.id)
        cmds = []
        for (pm, kind), pkgs in groups.items():
            if pm == "winget":
                cmds += [f"winget install --id {p} --exact --silent " + (f"--custom {ps_quote(kind)} " if kind else "")
                         + "--accept-package-agreements --accept-source-agreements" for p in pkgs]
            elif pm == "brew":
                cmds.append(f"brew install {'--cask ' if kind == 'cask' else ''}{' '.join(pkgs)}")
            elif pm == "apt":
                cmds.append(f"sudo apt-get update && sudo apt-get install -y {' '.join(pkgs)}")
            elif pm == "dnf":
                cmds.append(f"sudo dnf install -y {' '.join(pkgs)}")
            elif pm == "pacman":
                cmds.append(f"sudo pacman -Syu --needed --noconfirm {' '.join(pkgs)}")
            elif pm == "zypper":
                cmds.append(f"sudo zypper --non-interactive install {' '.join(pkgs)}")
            elif pm == "flatpak":
                cmds.append("flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo")
                cmds.append(f"flatpak install --user -y flathub {' '.join(pkgs)}")
            elif pm == "snap":
                cmds += [f"sudo snap install {p}" + (" --classic" if kind == "classic" else "") for p in pkgs]
        if self.info.os == WINDOWS:
            text = "# KeyStone install script (PowerShell)\n" + "\n".join(cmds + lines) + "\n"
            ext = ".ps1"
        else:
            text = "#!/bin/sh\n# KeyStone install script\nset -e\n" + "\n".join(cmds + lines) + "\n"
            ext = ".sh"
        return {"text": text, "ext": ext}

    def fetch_github_repo(self, repo: str, lang: str = "") -> dict:
        try:
            pref_lang = lang or self.store.settings.get("lang", "tr")
            return github.repo_info(repo, self.info.arch, preferred_lang=pref_lang)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def add_github_app(self, repo: str, name: str = "", desc: str = "", category: str = "github",
                       asset_pattern: str = "", silent_args: str = "", icon_url: str = "", lang: str = "",
                       pid: str = "") -> dict:
        clean_repo = github.clean_repo_name(repo)
        if not clean_repo or "/" not in clean_repo:
            return {"ok": False, "error": "invalid_repo"}
        owner, rname = clean_repo.split("/", 1)
        clean_id = f"gh_{owner}_{rname}".lower().replace("-", "_").replace(".", "_")

        pref_lang = lang or self.store.settings.get("lang", "tr")
        desc_dict = None

        # Auto-fetch metadata if name, desc, or icon_url were not supplied
        if not name.strip() or not desc.strip() or not icon_url.strip():
            try:
                info = github.repo_info(clean_repo, self.info.arch, preferred_lang=pref_lang)
                if info.get("ok"):
                    if not name.strip() and info.get("name"):
                        name = info["name"]
                    if not desc.strip() and info.get("desc"):
                        desc = info["desc"]
                    if not icon_url.strip() and info.get("icon_url"):
                        icon_url = info["icon_url"]
                    if info.get("desc_dict"):
                        desc_dict = info["desc_dict"]
            except Exception:
                pass

        app_name = name.strip() or rname.replace("-", " ").replace("_", " ").title()
        app_desc = desc.strip() or f"GitHub: {clean_repo}"
        icon_url = icon_url.strip()

        # Build description dictionary respecting language preference
        if desc_dict:
            final_desc_dict = dict(desc_dict)
            if pref_lang == "en":
                final_desc_dict["en"] = app_desc
                if not final_desc_dict.get("tr"):
                    final_desc_dict["tr"] = app_desc
            else:
                final_desc_dict["tr"] = app_desc
                if not final_desc_dict.get("en"):
                    final_desc_dict["en"] = app_desc
        else:
            final_desc_dict = {"tr": app_desc, "en": app_desc}

        # Keep the icon with the app itself, so it also shows offline and travels with an exported profile
        icon_data_uri = ""
        if icon_url and not icon_url.startswith("data:"):
            try:
                req = urllib.request.Request(icon_url, headers={"User-Agent": "KeyStone"})
                with urllib.request.urlopen(req, timeout=5) as r:
                    img_bytes = r.read()
                    content_type = r.headers.get("Content-Type", "image/png").split(";")[0].strip()

                # If image is an ICO or other format, convert to standard PNG
                try:
                    import io
                    from PIL import Image
                    pil_img = Image.open(io.BytesIO(img_bytes))
                    buf = io.BytesIO()
                    pil_img.save(buf, format="PNG")
                    img_bytes = buf.getvalue()
                    content_type = "image/png"
                except Exception:
                    pass

                b64 = base64.b64encode(img_bytes).decode("ascii")
                icon_data_uri = f"data:{content_type};base64,{b64}"
            except Exception:
                pass

        final_icon = icon_data_uri or icon_url

        app_data = {
            "id": clean_id,
            "name": app_name,
            "name_tr": app_name,
            "category": "github",  # Must strictly be "github" (GitHub seçkisi)
            "desc": final_desc_dict,
            "long": final_desc_dict,
            "website": f"https://github.com/{clean_repo}",
            "icon_url": final_icon,
            "custom": True,
            "win": [
                {
                    "github": clean_repo,
                    "asset": asset_pattern.strip(),
                    "silent": silent_args.strip(),
                }
            ],
        }
        target_pid = pid or self.store.data.get("active")
        self.store.add_custom_app(app_data, pid=target_pid)
        if not pid or pid == self.store.data.get("active"):
            self.jobs.emit({"type": "catalog"})
        return {"ok": True, "app": app_data, "pid": target_pid}

    def remove_custom_app(self, app_id: str, pid: str = "") -> dict:
        target_pid = pid or self.store.data.get("active")
        ok = self.store.remove_custom_app(app_id, pid=target_pid)
        if ok:
            self.jobs.emit({"type": "catalog"})
        return {"ok": ok}

    # -- tweaks -----------------------------------------------------------------
    def get_tweaks(self) -> list[dict]:
        b = tweaks.Backends()
        out = []
        for t in tweaks.for_host(self.info):
            try:
                st = t.state(b)
            except Exception:
                st = None
            d = {**t.meta(), "state": st}
            if t.id in ("lock_screen_timeout_extend", "mac_display_sleep"):
                try:
                    if self.info.os == MACOS:
                        from .tweaks.macos import get_display_sleep_seconds
                        cur = get_display_sleep_seconds(b)
                    else:
                        from .tweaks.windows import _get_lock_screen_timeout
                        cur = _get_lock_screen_timeout(b)
                    if cur is not None:
                        d["current_seconds"] = cur
                except Exception:
                    pass
            out.append(d)
        return out

    def tweaks_run(self, ids: list[str], action: str = "apply") -> dict:
        return self.jobs.tweaks(ids, action)

    def set_lock_screen_timeout(self, seconds: int, revert: bool = False) -> dict:
        """Display-off delay once the machine is locked: powercfg on Windows, pmset on macOS."""
        b = tweaks.Backends()
        try:
            seconds = max(0, min(int(seconds), 86400))
            if self.info.os == WINDOWS:
                from .tweaks.windows import LockScreenTimeout
                LockScreenTimeout(target_seconds=seconds).apply(b)
            elif self.info.os == MACOS:
                from .tweaks.macos import DisplaySleep
                op = DisplaySleep(seconds)
                op.revert(b) if revert else op.apply(b)
            else:
                return {"ok": False, "error": "Windows and macOS only"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        self.jobs.emit({"type": "tweaks"})
        return {"ok": True, "seconds": seconds}

    # -- preloading ------------------------------------------------------------
    def _warm_tweaks(self) -> int:
        tw = self.get_tweaks()
        with self._warm_lock:
            self._warm["tweaks"] = tw
        return len(tw)

    def _warm_startup(self) -> int:
        """Start-up entries with their signatures and icons, as the interface would ask for them."""
        if not self._startup().supported:
            return 0
        lst = self.startup_list()
        ids = [e["id"] for e in lst["entries"]]
        with self._warm_lock:
            self._warm["startup"] = lst
        for key, fn in (("startup_sig", self.startup_inspect), ("startup_icons", self.startup_icons)):
            try:
                got = fn(ids)
            except Exception:
                continue
            with self._warm_lock:
                if self._warm.get("startup") is lst:
                    self._warm[key] = {"ids": ids, "data": got} if key == "startup_sig" else got
        return len(ids)

    def preloaded(self) -> dict:
        """What was loaded during start-up, handed over once; later calls load afresh."""
        with self._warm_lock:
            out, self._warm = self._warm, {}
        return out

    # -- file hashes --------------------------------------------------------------
    HASHES = ("sha256", "sha1", "md5", "sha512")

    def file_hash(self, path: str, algo: str = "sha256") -> dict:
        """Checksum of a file, read in chunks; emits 'hash' events with the progress."""
        import hashlib
        algo = str(algo).lower()
        if algo not in self.HASHES:
            return {"ok": False, "error": "unknown_algo"}
        p = Path(str(path).strip().strip('"'))
        if not p.is_file():
            return {"ok": False, "error": "not_found"}
        h, size, done, last = hashlib.new(algo), p.stat().st_size, 0, time.monotonic()
        try:
            with p.open("rb") as f:
                while chunk := f.read(4 << 20):
                    h.update(chunk)
                    done += len(chunk)
                    if time.monotonic() - last > 0.25:        # a few updates a second: sending each costs time
                        last = time.monotonic()
                        self.jobs.emit({"type": "hash", "path": str(p), "pct": int(done * 100 / size)})
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "path": str(p), "name": p.name, "size": size, "algo": algo, "hash": h.hexdigest()}

    def pick_file(self) -> str | None:
        return self.open_dialog(["Disk images (*.iso;*.img;*.zip;*.exe;*.msi)", "All files (*.*)"])

    # -- start-up entries -------------------------------------------------------
    def _startup(self):
        if getattr(self, "_startup_mgr", None) is None:
            from .startup import StartupManager
            data = self.store.path.parent
            self._startup_mgr = StartupManager(self.info, data_dir=data, cache_file=data / "startup_signatures.json")
        return self._startup_mgr

    def startup_list(self) -> dict:
        mgr = self._startup()
        if not mgr.supported:
            return {"supported": False, "entries": [], "is_admin": self.info.is_admin, "snapshot": mgr.diff([])}
        return {**mgr.list_public(), "is_admin": self.info.is_admin}

    def startup_inspect(self, entry_ids: list[str]) -> dict:
        """Publisher / signature per entry id; entries that cannot be judged are absent."""
        return self._startup().inspect([str(i) for i in entry_ids])

    def startup_icons(self, entry_ids: list[str]) -> dict:
        """Icons for entries of the latest ``startup_list``; keyed by entry id."""
        return self._startup().icons([str(i) for i in entry_ids])

    def startup_set_enabled(self, entry_id: str, on: bool) -> dict:
        return self._startup().set_enabled(str(entry_id), bool(on))

    def startup_set_start(self, entry_id: str, mode: str) -> dict:
        """Service start type: auto, manual or disabled."""
        return self._startup().set_start(str(entry_id), str(mode))

    def startup_delete(self, entry_id: str) -> dict:
        return self._startup().delete(str(entry_id))

    def startup_snapshot_save(self, label: str = "") -> dict:
        return self._startup().save_snapshot(str(label))

    def startup_reveal(self, entry_id: str, what: str = "file") -> dict:
        """Open the entry's file in Explorer (``file``) or its key in Registry Editor (``registry``)."""
        return self._startup().reveal(str(entry_id), "registry" if what == "registry" else "file")

    def startup_vt_url(self, entry_id: str) -> dict:
        """VirusTotal page for the entry's file. The hash is computed locally; nothing is sent."""
        return self._startup().vt_url(str(entry_id))

    def startup_vt_lookup(self, entry_id: str) -> dict:
        """Look the entry's SHA-256 up on VirusTotal. Only works after the user switched it on and added a key."""
        s = self.store.settings
        return self._startup().vt_lookup(str(entry_id), bool(s.get("vt_enabled")), str(s.get("vt_api_key") or ""))

    # -- backup -----------------------------------------------------------------
    def backup_items(self) -> list[dict]:
        return backup.detect_all(self.info)

    def list_backups(self, folder: str = "") -> list[dict]:
        d = Path(folder) if folder else self.store.backup_dir()
        auto = [{**b, "auto": True} for b in archive.list_backups(d / self.AUTO_DIR)]
        return sorted(archive.list_backups(d) + auto, key=lambda b: b["mtime"], reverse=True)

    # Automatic backups run unattended, so nobody can type a password and storing one would defeat it. They are therefore
    # not encrypted and hold only items known to be free of secrets (a new item has to be added here on purpose). Their own folder keeps them from pushing out the
    # user's backups when old ones are cleaned up.
    AUTO_DIR = "auto"
    AUTO_KEEP = 5
    AUTO_ITEMS = {"apps", "tweaks", "browsers", "fonts", "windows_settings", "taskbar", "power_plan", "wallpaper",
                  "startup_apps", "hosts"}

    def _auto_backup(self) -> dict | None:
        """Start the automatic backup if it is switched on, due and possible right now."""
        s = self.store.settings
        every = int(s.get("backup_every") or 0)
        if not every or time.time() - int(s.get("backup_auto_last") or 0) < every * 86400:
            return None
        if any(j.state in ("running", "queued") for j in self.jobs.jobs.values()):
            return None
        folder = self.store.backup_dir()
        if not folder.is_dir() and folder != paths.default_backup_dir():        # e.g. the USB disk is not plugged in
            return None
        ids = [i["id"] for i in self.backup_items() if i["id"] in self.AUTO_ITEMS and i["supported"] and i["found"]]
        if not ids:
            return None
        snap = self.jobs.backup(ids, str(folder / self.AUTO_DIR), None, keep=int(s.get("backup_keep") or 0) or self.AUTO_KEEP)
        self._auto_job = snap["id"]
        return snap

    def _auto_backup_loop(self) -> None:
        if self._auto_backup_on:
            return
        self._auto_backup_on = True

        def work() -> None:
            time.sleep(120)                 # let the start-up scans finish first
            while True:
                try:
                    self._auto_backup()
                except Exception:
                    pass
                time.sleep(1800)
        threading.Thread(target=work, daemon=True, name="keystone-auto-backup").start()

    def backup_target(self, folder: str = "") -> dict:
        """Where a backup would go and whether formatting this computer would erase it."""
        p = folder or str(self.store.backup_dir())
        return {"path": p, "system_disk": paths.on_system_disk(p)}

    def backup_start(self, ids: list[str], folder: str = "", password: str = "",
                     parts: dict | None = None) -> dict:
        folder = folder or str(self.store.backup_dir())
        return self.jobs.backup(ids, folder, password or None, parts or None)

    def restore_plan(self, path: str, password: str = "") -> dict:
        try:
            return {"ok": True, **backup.plan_restore(self.info, Path(path), password or None)}
        except Exception as exc:
            from .backup.crypto import BadPassword
            return {"ok": False, "error": "password" if isinstance(exc, BadPassword) else str(exc)}

    def restore_start(self, path: str, password: str = "", ids: list[str] | None = None,
                      extra: list[str] | None = None) -> dict:
        return self.jobs.restore(path, password or None, ids, extra)

    # -- jobs -------------------------------------------------------------------
    def job_list(self) -> list[dict]:
        return [j.snapshot() for j in self.jobs.jobs.values()]

    def job_log(self, job_id: str) -> list[str]:
        j = self.jobs.jobs.get(job_id)
        return list(j.log) if j else []

    def interrupted(self) -> list[dict]:
        return self.jobs.interrupted()

    def interrupted_resume(self, go: bool = True) -> int:
        """Go on with the installs a restart cut short, or forget them."""
        if go:
            return self.jobs.resume_interrupted()
        self.jobs.forget_interrupted()
        return 0

    def open_logs(self) -> bool:
        folder = self.jobs.records.logs
        folder.mkdir(parents=True, exist_ok=True)
        return self.open_path(str(folder))

    def error_report(self) -> dict:
        """System details and the latest job logs as one text to attach to a bug report, without the user's folder,
        user and computer name. Nothing is sent anywhere."""
        s = self.info
        parts = [f"KeyStone {__version__}", f"{s.os_name} · {s.arch} · admin={s.is_admin} · desktop={s.desktop or '-'}",
                 "managers: " + ", ".join(self._managers())]
        parts += [f"\n===== {name}\n{text}" for name, text in self.jobs.records.recent()]
        text = "\n".join(parts)
        for secret, shown in ((str(paths.home()), "~"), (paths.home().as_posix(), "~"), (s.hostname, "<pc>"), (s.username, "<user>")):
            if len(secret) > 2:
                text = re.sub(re.escape(secret), lambda _m, shown=shown: shown, text, flags=re.I)
        return {"name": f"keystone-report-{time.strftime('%Y%m%d-%H%M')}.txt", "text": text}

    def job_cancel(self, job_id: str) -> bool:
        self.jobs.cancel(job_id)
        return True

    # -- settings & profiles ----------------------------------------------------
    def settings_set(self, values: dict) -> dict:
        self.store.set_settings(**values)
        if "prefer" in values:
            self.jobs.emit({"type": "catalog"})
        return self.store.public_settings()

    def profile_update(self, pid: str, values: dict) -> dict:
        return self.store.update(pid, **values)

    def profile_create(self, name: str, copy_from: str = "") -> dict:
        p = self.store.create(name, copy_from or None)
        self.jobs.emit({"type": "catalog"})
        return p

    def profile_activate(self, pid: str) -> dict:
        p = self.store.activate(pid)
        self.jobs.emit({"type": "catalog"})
        return p

    def profile_delete(self, pid: str) -> bool:
        self.store.delete(pid)
        self.jobs.emit({"type": "catalog"})
        return True

    def profile_save_tweaks(self, pid: str) -> dict:
        """Store the tweaks that are on right now in the profile."""
        p = self.store.get(pid)
        if not p:
            return {"ok": False, "error": "unknown profile"}
        ids = setup_plan.capture_tweaks(self.info, p["tweaks"], tweaks.Backends())
        self.store.update(pid, tweaks=ids)
        return {"ok": True, "count": len(set(ids) & set(tweaks.by_id(self.info)))}

    def _wait_for_scan(self, timeout: float = 90) -> bool:
        if not self._installed and not self._scanning:
            self.scan()
        deadline = time.monotonic() + timeout
        while self._scanning and time.monotonic() < deadline:
            time.sleep(0.1)
        return not self._scanning

    def profile_plan(self, pid: str) -> dict:
        """What applying the profile would do here. Changes nothing."""
        p = self.store.get(pid)
        if not p:
            return {"ok": False, "error": "unknown profile"}
        if not self._wait_for_scan():
            return {"ok": False, "error": "scanning"}
        return {"ok": True, "id": pid, "name": p["name"], **setup_plan.build(
            self.info, self._managers(), self._installed, p, self.store.settings.get("prefer", "native"), tweaks.Backends())}

    def profile_apply(self, pid: str, apps: list[str], tweak_ids: list[str]) -> dict:
        """Run the ticked part of the plan: tweaks first, then installs. The plan is made again, so ids that no longer
        belong to it (or never did) are ignored."""
        plan = self.profile_plan(pid)
        if not plan["ok"]:
            return plan
        installs, switches = setup_plan.runnable(plan)
        installs = [to for i, to in installs.items() if i in set(apps)]
        switches = [i for i in switches if i in set(tweak_ids)]
        jobs = []
        if switches:
            jobs.append(self.jobs.tweaks(switches, "apply"))
        if installs:
            jobs.append(self.jobs.install(installs, custom=self.store.custom_apps(pid)))
        return {"ok": True, "jobs": jobs} if jobs else {"ok": False, "error": "nothing to do"}

    def profile_export(self, pid: str) -> str | None:
        p = self.store.get(pid)
        if not p:
            return None
        name = f"{p['name']}.ksprofile"
        path = self.save_dialog(name)
        if not path:
            return None
        return str(self.store.export(pid, Path(path)))

    def profile_import(self) -> dict | None:
        path = self.open_dialog(["KeyStone profile (*.ksprofile;*.json)"])
        p = self.store.import_(Path(path)) if path else None
        if p:
            self.jobs.emit({"type": "catalog"})
        return p

    # -- host integration -------------------------------------------------------
    def pick_folder(self, start: str = "") -> str | None:
        return self.dialogs.folder(start) if self.dialogs else None

    def open_dialog(self, types: list[str] | None = None) -> str | None:
        return self.dialogs.open(types or []) if self.dialogs else None

    def save_dialog(self, name: str) -> str | None:
        return self.dialogs.save(name) if self.dialogs else None

    def pick_backup(self) -> str | None:
        return self.open_dialog(["KeyStone backup (*.ksbak)"])

    def save_text(self, name: str, text: str) -> str | None:
        path = self.save_dialog(name)
        if not path:
            return None
        Path(path).write_text(text, encoding="utf-8")
        if path.endswith(".sh") and os.name != "nt":
            os.chmod(path, 0o755)
        return path

    def generate_bios_script(self, dest_path: str = "") -> dict:
        """Create and save a standalone self-elevating script to reboot into BIOS/UEFI."""
        from .tweaks.windows import BIOS_REBOOT_SCRIPT

        content = BIOS_REBOOT_SCRIPT
        if dest_path:
            p = Path(dest_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            return {"ok": True, "path": str(p), "saved": True, "content": content}

        if self.dialogs:
            chosen = self.save_dialog("BIOS_Yeniden_Baslat.bat")
            if not chosen:
                return {"ok": False, "cancelled": True}
            p = Path(chosen)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            return {"ok": True, "path": str(p), "saved": True, "content": content}

        return {"ok": True, "saved": False, "content": content, "filename": "BIOS_Yeniden_Baslat.bat"}

    def open_path(self, path: str) -> bool:
        p = Path(path)
        target = str(p if p.is_dir() else p.parent)
        if self.info.os == WINDOWS:
            if p.is_file():
                subprocess.Popen(["explorer", "/select,", str(p)])
            else:
                os.startfile(target)  # type: ignore[attr-defined]
        elif self.info.os == MACOS:
            subprocess.Popen(["open", "-R", str(p)] if p.is_file() else ["open", target])
        else:
            subprocess.Popen(["xdg-open", target])
        return True

    def open_url(self, url: str) -> bool:
        if url.startswith(("https://", "http://")):
            webbrowser.open(url)
            return True
        return False

    def relaunch_admin(self, target_tweak: str = "", view: str = "tweaks") -> bool:
        extra = ["--view", view]
        if target_tweak:
            extra.extend(["--tweak", target_tweak])
        if proc.relaunch_as_admin(extra):
            if self.dialogs:
                self.dialogs.close()
            os._exit(0)
        return False

    def quit(self) -> None:
        if self.dialogs:
            self.dialogs.close()
        else:
            os._exit(0)


PUBLIC = [n for n, v in vars(Api).items() if callable(v) and not n.startswith("_")
          and n not in ("subscribe",)]
