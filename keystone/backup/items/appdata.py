"""Settings of every app found on this computer, not only the ones KeyStone knows by name.

Apps keep their settings as small files in per-user folders (AppData, Application Support, ~/.config, dot
folders) and, on Windows, under ``HKCU\\Software``. Those folders are mostly caches and downloaded program
files, so the sweep keeps only files that look like settings. Anything another backup item already covers is
left to that item.

Files are stored as ``files/<root>/<relative path>`` and put back under the same root of the computer being
restored, so a different user name is not a problem.
"""
from __future__ import annotations

import os
import re
import sqlite3
import stat
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from ...core import proc
from ...core.system import MACOS, WINDOWS, SystemInfo
from ..base import SAME, Ctx, Item, copy_file, restore_file
from .extra import _local
from .more import TreeItem, _config_root, _home, reg_exists

KB, MB = 1024, 1024 * 1024
DETECT_SECONDS = 10.0             # for the whole sweep; apps not measured by then are still listed
APP_MAX_BYTES = 100 * MB
APP_MAX_FILES = 5000

# Largest file worth keeping, by extension. Bigger databases and unnamed blobs are history, not settings.
TEXT_MAX, DB_MAX, SMALL_MAX, ANY_MAX = 2 * MB, 5 * MB, 64 * KB, 20 * MB
DB_EXT = {".db", ".db3", ".sqlite", ".sqlite3"}
LIMITS = {
    **dict.fromkeys((".json", ".jsonc", ".json5", ".ini", ".inf", ".xml", ".cfg", ".cnf", ".conf", ".config", ".toml",
                     ".yaml", ".yml", ".properties", ".setting", ".settings", ".pref", ".prefs", ".plist", ".reg", ".lua",
                     ".ahk", ".opt", ".opts", ".options", ".preset", ".profile", ".theme", ".css", ".list", ".dirs",
                     ".desktop", ".keymap", ".layout"), TEXT_MAX),
    ".dat": 1 * MB,
    **dict.fromkeys(DB_EXT, DB_MAX),
}

# Folders that never hold settings, at any depth.
PRUNE = {x.casefold() for x in (
    "Cache", "Caches", ".cache", "Cache_Data", "Code Cache", "GPUCache", "GPUPersistentCache", "DawnCache", "DawnGraphiteCache",
    "DawnWebGPUCache", "ShaderCache", "GrShaderCache", "GraphiteDawnCache", "DXCache", "GLCache", "cef_cache", "htmlcache",
    "WebCache", "INetCache", "CachedData", "CachedExtensions", "CachedExtensionVSIXs", "CachedProfilesData", "component_crx_cache",
    "extensions_crx_cache", "Crashpad", "CrashDumps", "Crashes", "crash reports", "crash_reports", "minidumps", "logs", "log",
    "temp", "tmp", "Service Worker", "blob_storage", "IndexedDB", "Local Storage", "Session Storage", "WebStorage",
    "shared_proto_db", "databases", "File System", "Safe Browsing", "EBWebView", "optimization_guide_model_store", "Extensions",
    "node_modules", "site-packages", "__pycache__", ".git", "Updates", "updater", "pending", "packages", "locales",
    "telemetry", "Trash", "thumbnails", "Backups", "virtualenvs", "toolchains")}
PRUNE_RE = re.compile(r"^app-\d|cache$", re.I)     # Squirrel program folders, "...Cache"

# Session and browser-engine state: useless or harmful on a fresh system. "Local State" holds a key that only
# the old Windows account can open.
NOISE_FILES = {x.casefold() for x in (
    "LOCK", "LOCKFILE", "LOG", "CURRENT", "Local State", "Cookies", "History", "Login Data", "Login Data For Account", "Web Data",
    "QuotaManager", "Network Persistent State", "TransportSecurity", "Trust Tokens", "DIPS", "SharedStorage", "Favicons",
    "Visited Links", "Top Sites", "Shortcuts", "Network Action Predictor", "Reporting and NEL", "Affiliation Database",
    "SingletonLock", "SingletonCookie", "SingletonSocket", "desktop.ini", "thumbs.db", ".ds_store", "parent.lock",
    "IconCache.db", "recently-used.xbel")}
NOISE_END = (".keystone-old", "-journal", "-wal", "-shm", ".lock", ".tmp", ".bak")

# App folders left out completely: system parts, package stores, browsers (own item), program files, KeyStone itself.
SKIP_APPS = {x.casefold() for x in (
    "Microsoft", "Temp", "Tem", "Packages", "Package Cache", "Programs", "CrashDumps", "CrashReportClient", "D3DSCache", "Comms",
    "ConnectedDevicesPlatform", "History", "Temporary Internet Files", "Application Data", "VirtualStore", "Publishers",
    "PlaceholderTileLogoFolder", "PeerDistRepub", "SquirrelTemp", "Microsoft_Corporation", "OneDrive",
    "npm", "npm-cache", "pip", "pip-audit", "uv", "yarn", "pnpm", "pnpm-store", "deno", "go-build", "node-gyp", "NuGet", "electron",
    "electron-builder", "ms-playwright", "ms-playwright-go", "Cypress", "pypoetry", "cargo", "rustup", "gradle", "m2", "gem", "bundle",
    "conda", "pyenv", "nvm", "rbenv", "sdkman", "android", "ollama", "lmstudio", "minikube", "vagrant.d", "wsl", "wine",
    "pywebview", "KeyStone", "keystone-data",
    "Google", "google-chrome", "Chromium", "Microsoft Edge", "microsoft-edge", "BraveSoftware", "Vivaldi", "Opera Software", "opera",
    "com.operasoftware.Opera", "com.operasoftware.OperaGX", "Arc", "Thorium", "imput", "net.imput.helium", "Mozilla", "Firefox",
    "Thunderbird", "Code", "Code - Insiders", "VSCodium", "Cursor", "Windsurf", "JetBrains", "vscode", "vscode-insiders",
    "vscode-oss", "vscode-shared", "oh-my-zsh",
    # Linux and macOS system data, some of it behind a privacy prompt
    "config", "local", "var", "ssh", "pki", "dbus-1", "dconf", "pulse", "keyrings", "kwalletd", "gvfs-metadata", "baloo", "tracker",
    "tracker3", "flatpak", "containers", "fonts", "Steam", "snap", "AddressBook", "CallHistoryDB", "CallHistoryTransactions",
    "CloudDocs", "CrashReporter", "DiskImages", "FaceTime", "FileProvider", "Knowledge", "MobileSync", "SyncServices", "Dock",
    "iCloud", "icdd", "Apple", "Animoji", "iTunes")}

SKIP_VENDORS = {x.casefold() for x in (
    "Microsoft", "Classes", "Policies", "Wow6432Node", "Clients", "RegisteredApplications", "AppDataLow", "ODBC", "Netscape",
    "Google", "Chromium", "BraveSoftware", "Vivaldi", "Opera Software", "Mozilla", "SimonTatham", "KeyStone")}
REG_MAX = 10 * MB

OFFICE = "Microsoft Office"


@dataclass
class Source:
    kind: str                     # "tree" | "files" (no subfolders) | "file" | "reg"
    root: str = ""                # root token, see roots()
    path: Path = Path()           # folder, or the file itself
    key: str = ""                 # registry key (reg)
    everything: bool = False      # take every file, not only the ones that look like settings
    suffix: str = ""              # "files" only: limit to this ending


@dataclass
class App:
    name: str
    sources: list[Source] = field(default_factory=list)


def roots(info: SystemInfo) -> dict[str, Path]:
    """Where apps keep per-user settings. The tokens are stored in backups, so never rename them."""
    home = _home()
    if info.os == WINDOWS:
        local = _local(info)
        return {"roaming": _config_root(info), "local": local, "locallow": local.parent / "LocalLow",
                "config": home / ".config", "home": home}
    if info.os == MACOS:
        return {"support": _config_root(info), "prefs": home / "Library" / "Preferences", "config": home / ".config", "home": home}
    return {"config": _config_root(info), "data": _local(info), "flatpak": home / ".var" / "app", "home": home}


def is_link(e: os.DirEntry) -> bool:
    """Symlink or Windows junction; following those can loop or leave the folder."""
    if e.is_symlink():
        return True
    attrs = getattr(e.stat(follow_symlinks=False), "st_file_attributes", 0)
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)) and e.is_dir(follow_symlinks=False)


def wanted(name: str, size: int) -> bool:
    """Does this file look like settings, and is it small enough to be?"""
    low = name.casefold()
    if low in NOISE_FILES or low.endswith(NOISE_END) or "cache" in low:
        return False
    ext = os.path.splitext(low)[1]
    if ext in LIMITS:
        return size <= LIMITS[ext]
    return (ext == "" or low.endswith("rc")) and size <= SMALL_MAX


def _norm(p: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(p)))


def _walk(src: Source, owned: set[str], end: float | None = None) -> Iterator[tuple[Path, int]]:
    """(file, size) for everything worth keeping under ``src``; stops early once ``end`` has passed."""
    if src.kind == "file":
        size = src.path.stat().st_size
        if size <= TEXT_MAX:
            yield src.path, size
        return
    stack = [str(src.path)]
    while stack and (end is None or time.monotonic() < end):
        try:
            with os.scandir(stack.pop()) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            try:
                if is_link(e) or _norm(e.path) in owned:
                    continue
                if e.is_dir(follow_symlinks=False):
                    if src.kind == "tree" and e.name.casefold() not in PRUNE and not PRUNE_RE.search(e.name):
                        stack.append(e.path)
                    continue
                size = e.stat(follow_symlinks=False).st_size
            except OSError:
                continue
            if src.suffix and not e.name.casefold().endswith(src.suffix):
                continue
            if size <= ANY_MAX if (src.everything or src.suffix) else wanted(e.name, size):
                yield Path(e.path), size


def _owned(info: SystemInfo) -> set[str]:
    """Paths that another backup item already takes care of."""
    from . import ITEMS
    out: set[str] = set()
    for it in ITEMS:
        if isinstance(it, TreeItem) and it.supported(info):
            out |= {_norm(p) for p in it.locations(info).values()}
    return out


def _vendor_keys() -> list[str]:
    """Names directly under HKCU\\Software that hold something."""
    try:
        import winreg  # type: ignore
    except ImportError:
        return []
    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Software") as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                name = winreg.EnumKey(k, i)
                try:
                    with winreg.OpenKey(k, name) as sub:
                        if any(winreg.QueryInfoKey(sub)[:2]):
                            out.append(name)
                except OSError:
                    continue
    except OSError:
        pass
    return out


def _office(info: SystemInfo) -> list[Source]:
    """Office lives inside the Microsoft folders the sweep skips: templates, signatures, dictionaries, ribbon."""
    roam, local = roots(info)["roaming"] / "Microsoft", roots(info)["local"] / "Microsoft"
    out = [Source("tree", "roaming", roam / n, everything=True)
           for n in ("Templates", "Şablonlar", "Signatures", "İmzalar", "UProof") if (roam / n).is_dir()]
    if (local / "Office").is_dir():
        out.append(Source("files", "local", local / "Office", suffix=".officeui"))
    out += [Source("reg", key=rf"HKCU\Software\Microsoft\Office\16.0\{app}\Options")
            for app in ("Word", "Excel", "PowerPoint", "Outlook")
            if info.os == WINDOWS and reg_exists(rf"HKCU\Software\Microsoft\Office\16.0\{app}\Options", missing=False)]
    return out


def find_apps(info: SystemInfo, owned: set[str]) -> dict[str, App]:
    apps: dict[str, App] = {}

    def add(name: str, src: Source) -> None:
        apps.setdefault(name.casefold(), App(name)).sources.append(src)

    for token, root in roots(info).items():
        try:
            with os.scandir(root) as it:
                entries = sorted(it, key=lambda e: e.name.casefold())
        except OSError:
            continue
        has_files = False
        for e in entries:
            try:
                if is_link(e) or _norm(e.path) in owned:
                    continue
                folder = e.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if token == "home" and not e.name.startswith("."):
                continue
            name = e.name.lstrip(".")
            if not folder:
                has_files = has_files or token not in ("home", "prefs")
                # macOS: one preference file per app, named after its bundle id
                if token == "prefs" and name.endswith(".plist") and not name.startswith(("com.apple.", "loginwindow", "MobileMeAccounts")):
                    add(name[:-len(".plist")], Source("file", token, Path(e.path)))
                continue
            if name and token != "prefs" and name.casefold() not in SKIP_APPS | PRUNE and not name.casefold().startswith("com.apple."):
                add(name, Source("tree", token, Path(e.path)))
        if has_files:         # loose files such as KDE's ~/.config/kwinrc
            label = {"roaming": r"AppData\Roaming", "local": r"AppData\Local", "locallow": r"AppData\LocalLow", "config": "~/.config",
                     "data": "~/.local/share", "support": "Application Support", "flatpak": "~/.var/app"}[token]
            add(label, Source("files", token, Path(root)))
    if info.os == WINDOWS:
        for vendor in _vendor_keys():
            if vendor.casefold() not in SKIP_VENDORS:
                add(vendor, Source("reg", key=rf"HKCU\Software\{vendor}"))
        for src in _office(info):
            add(OFFICE, src)
    return apps


def _store(src: Path, dst: Path) -> None:
    """Copy one file. A database is stored with its write-ahead log merged in, working only on the copy."""
    copy_file(src, dst)
    wal = src.with_name(src.name + "-wal")
    if src.suffix.casefold() not in DB_EXT or not wal.exists() or not wal.stat().st_size:
        return
    side = [dst.with_name(dst.name + s) for s in ("-wal", "-shm")]
    try:
        copy_file(wal, side[0])
        con = sqlite3.connect(dst)
        try:
            con.execute("pragma wal_checkpoint(truncate)")
            con.execute("pragma journal_mode=delete")
        finally:
            con.close()
    except (OSError, sqlite3.Error):
        copy_file(src, dst)
    finally:
        for p in side:
            p.unlink(missing_ok=True)


class AllApps(Item):
    id = "all_apps"
    name = {"tr": "Tüm uygulama ayarları", "en": "All app settings"}
    desc = {"tr": "Bilgisayardaki bütün uygulamaları tarar; ayar dosyalarını ve (Windows'ta) kayıt defteri ayarlarını alır. "
                  "Önbellek ve program dosyaları alınmaz. Oturum bilgisi içerebilir; şifreli yedek önerilir.",
            "en": "Scans every app on this computer and takes its settings files and, on Windows, its registry settings. "
                  "Caches and program files are left out. May contain session data; an encrypted backup is advised."}
    restore_on = SAME
    sensitive = True

    def detect(self, info):
        owned = _owned(info)
        apps = find_apps(info, owned)
        end = time.monotonic() + DETECT_SECONDS

        def measure(app: App) -> tuple[int, int, bool]:
            n = size = 0
            for src in app.sources:
                if src.kind == "reg":
                    n, size = n + 1, size + 4 * KB
                    continue
                for _p, s in _walk(src, owned, end):
                    n, size = n + 1, size + s
                    if n >= APP_MAX_FILES or size >= APP_MAX_BYTES:
                        return n, size, False
                if time.monotonic() >= end:
                    return n, size, False
            return n, size, True

        with ThreadPoolExecutor(4) as pool:
            sizes = list(pool.map(measure, apps.values()))
        parts = [{"id": aid, "name": app.name, "group": "", "count": n, "size": size}
                 for (aid, app), (n, size, complete) in zip(apps.items(), sizes) if n or not complete]
        if not parts:
            return None
        parts.sort(key=lambda p: p["name"].casefold())
        return {"count": len(parts), "size": sum(p["size"] for p in parts), "parts": parts,
                "detail": ", ".join(p["name"] for p in sorted(parts, key=lambda p: -p["count"])[:4])}

    def backup(self, ctx: Ctx) -> dict:
        owned = _owned(ctx.info)
        base = roots(ctx.info)
        chosen = ctx.selected()
        saved: dict[str, dict] = {}
        registry: list[dict] = []
        for aid, app in find_apps(ctx.info, owned).items():
            if chosen is not None and aid not in chosen:
                continue
            ctx.token.check()
            n = size = skipped = keys = 0
            full = False
            for src in app.sources:
                if src.kind == "reg":
                    f = ctx.dir / "registry" / f"{len(registry)}.reg"
                    f.parent.mkdir(exist_ok=True)
                    if proc.run(["reg", "export", src.key, str(f), "/y"], timeout=60).ok and f.exists() and f.stat().st_size <= REG_MAX:
                        registry.append({"file": f.name, "key": src.key})
                        keys += 1
                    else:
                        f.unlink(missing_ok=True)
                        skipped += 1
                    continue
                for p, s in _walk(src, owned):
                    ctx.token.check()
                    if n >= APP_MAX_FILES or size + s > APP_MAX_BYTES:
                        full = True
                        break
                    dst = ctx.dir / "files" / src.root / p.relative_to(base[src.root])
                    try:
                        _store(p, dst)
                    except OSError:
                        skipped += 1
                        continue
                    n, size = n + 1, size + s
            if not n and not keys and not skipped:
                continue
            saved[app.name] = {"files": n, "registry": keys, "skipped": skipped}
            line = ctx.t(f"{app.name}: {n} dosya", f"{app.name}: {n} files") + (ctx.t(" + kayıt defteri", " + registry") if keys else "")
            if skipped:
                line += ctx.t(f", {skipped} öğe kopyalanamadı", f", {skipped} could not be copied")
            if full:
                line += ctx.t(" (çok büyük, bir kısmı alındı)", " (very large, only part was taken)")
            ctx.log(line)
        return {"count": len(saved), "apps": saved, "registry": registry}

    def restore(self, ctx: Ctx, meta: dict) -> dict:
        restored = failed = 0
        base = roots(ctx.info)
        for token, root in base.items():
            src = ctx.dir / "files" / token
            for f in src.rglob("*") if src.is_dir() else ():
                if not f.is_file():
                    continue
                ctx.token.check()
                dst = root / f.relative_to(src)
                try:
                    restored += self._put(f, dst)
                except OSError:
                    failed += 1
        keys = 0
        for r in meta.get("registry", []):
            ctx.token.check()
            f = ctx.dir / "registry" / Path(str(r.get("file", ""))).name
            if f.is_file():
                ok = proc.run(["reg", "import", str(f)], timeout=60).ok
                keys += ok
                failed += not ok
        if ctx.info.os == MACOS and (ctx.dir / "files" / "prefs").is_dir():
            proc.run(["killall", "cfprefsd"], timeout=10)      # otherwise it writes its cached values back
        ctx.log(ctx.t(f"{restored} dosya ve {keys} kayıt defteri ayarı geri yüklendi", f"{restored} files and {keys} registry settings restored"))
        if failed:
            ctx.log(ctx.t(f"{failed} öğe yazılamadı; ilgili uygulamaları kapatıp yeniden deneyin",
                          f"{failed} items could not be written; close the apps concerned and try again"))
        return {"restored": restored, "registry": keys, "failed": failed}

    @staticmethod
    def _put(src: Path, dst: Path) -> bool:
        if dst.suffix.casefold() in DB_EXT and dst.exists() and dst.read_bytes() != src.read_bytes():
            # A log left by the replaced database would be replayed into the restored one. Moved first: if the app
            # is running this fails and the database stays as it was.
            for s in ("-wal", "-shm"):
                side = dst.with_name(dst.name + s)
                if side.exists():
                    os.replace(side, side.with_name(side.name + ".keystone-old"))
        return restore_file(src, dst)
