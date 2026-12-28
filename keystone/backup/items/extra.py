"""More backup items: terminal and editor tooling, cloud/dev credentials, GPG keys, mail, cross-platform app
settings and user-chosen folders. They fill the gaps the Windows-only items leave on macOS and Linux."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from ...core.system import LINUX, MACOS, WINDOWS, SystemInfo
from ..base import ANY, SAME, Ctx, Item, copy_file, log_restored, restore_file
from .more import TreeItem, _config_root, _env, _home, _scan

NOISE = (".log", ".tmp", ".lock", ".sock", ".dmp")


def _local(info: SystemInfo) -> Path:
    """Where per-user app data that is not synced lives (Local AppData / Application Support / XDG data)."""
    if info.os == WINDOWS:
        return _env("LOCALAPPDATA") if os.environ.get("LOCALAPPDATA") else _home() / "AppData" / "Local"
    if info.os == MACOS:
        return _home() / "Library" / "Application Support"
    return Path(os.environ.get("XDG_DATA_HOME") or _home() / ".local" / "share")


class Terminals(TreeItem):
    id = "terminals"
    name = {"tr": "Terminal ve düzenleyici ayarları", "en": "Terminal and CLI-editor settings"}
    desc = {"tr": "Neovim, tmux, Starship, Alacritty, WezTerm, kitty, Ghostty, iTerm2 ve vim ayarları.",
            "en": "Neovim, tmux, Starship, Alacritty, WezTerm, kitty, Ghostty, iTerm2 and vim settings."}
    restore_on = ANY
    skip_dirs = ("plugged", "lazy", "site", "undo", "swap", "backup", "view")

    def locations(self, info):
        cfg = _config_root(info) if info.os != MACOS else _home() / ".config"
        home = _home()
        loc = {
            "nvim": (_local(info) / "nvim") if info.os == WINDOWS else cfg / "nvim",
            "tmux.conf": home / ".tmux.conf",
            "starship.toml": cfg / "starship.toml",
            "alacritty": (_config_root(info) / "alacritty") if info.os == WINDOWS else cfg / "alacritty",
            "wezterm": cfg / "wezterm",
            ".wezterm.lua": home / ".wezterm.lua",
            "kitty": cfg / "kitty",
            "ghostty": cfg / "ghostty",
            ".vimrc": home / (".vimrc" if info.os != WINDOWS else "_vimrc"),
        }
        if info.os == MACOS:
            loc["iTerm2"] = home / "Library" / "Preferences" / "com.googlecode.iterm2.plist"
        return loc


class CloudCli(TreeItem):
    id = "cloud_cli"
    name = {"tr": "Bulut ve geliştirici kimlik bilgileri", "en": "Cloud and developer credentials"}
    desc = {"tr": "AWS, Azure, Google Cloud, kubectl, Docker, GitHub CLI, npm ve PyPI ayarları. Gizli anahtar içerir; şifreli yedek şart.",
            "en": "AWS, Azure, Google Cloud, kubectl, Docker, GitHub CLI, npm and PyPI settings. Holds secrets — encrypt this backup."}
    restore_on = ANY
    sensitive = True
    skip_dirs = ("logs", "cache", "cli", "sso", "bin", "telemetry", "cliextensions", "commands", "pip", "node_modules")

    def locations(self, info):
        home = _home()
        gh = (_config_root(info) / "GitHub CLI") if info.os == WINDOWS else home / ".config" / "gh"
        gcloud = (_config_root(info) / "gcloud") if info.os == WINDOWS else home / ".config" / "gcloud"
        return {"aws": home / ".aws", "azure": home / ".azure", "gcloud": gcloud, "kube": home / ".kube",
                "docker config": home / ".docker" / "config.json", "github-cli": gh,
                ".npmrc": home / ".npmrc", ".pypirc": home / ".pypirc"}

    def _skip(self, p: Path) -> bool:
        # Cached tokens and SDK components are re-created by the tools; only configuration is worth keeping.
        return super()._skip(p) or p.suffix.lower() in NOISE or "msal_token_cache" in p.name


class Gpg(TreeItem):
    id = "gpg"
    name = {"tr": "GPG anahtarları", "en": "GPG keys"}
    desc = {"tr": "GnuPG anahtar halkaları ve ayarları (commit imzalama, parola yöneticileri). Özel anahtar içerir; şifreli yedek şart.",
            "en": "GnuPG keyrings and configuration (commit signing, password stores). Holds private keys — encrypt this backup."}
    restore_on = ANY
    sensitive = True

    def locations(self, info):
        return {"gnupg": (_config_root(info) / "gnupg") if info.os == WINDOWS else _home() / ".gnupg"}

    def _skip(self, p: Path) -> bool:
        return super()._skip(p) or p.name.startswith(("S.", ".#lk")) or p.suffix in (".lock",) or p.name in ("random_seed", "public-keys.d.lock")


class Thunderbird(TreeItem):
    id = "thunderbird"
    name = {"tr": "Thunderbird e-posta profili", "en": "Thunderbird mail profile"}
    desc = {"tr": "Hesaplar, adres defteri, filtreler ve yerel e-postalar. Büyük olabilir; varsayılan olarak seçilmez.",
            "en": "Accounts, address book, filters and local mail. Can be large, so not selected by default."}
    restore_on = ANY
    heavy = True
    sensitive = True
    skip_dirs = ("cache2", "crashes", "minidumps", "datareporting", "saved-telemetry-pings", "startupCache", "Cache")

    def locations(self, info):
        if info.os == WINDOWS:
            return {"Thunderbird": _config_root(info) / "Thunderbird"}
        if info.os == MACOS:
            return {"Thunderbird": _home() / "Library" / "Thunderbird"}
        return {"Thunderbird": _home() / ".thunderbird"}

    def _skip(self, p: Path) -> bool:
        return super()._skip(p) or p.name in ("parent.lock", ".parentlock", "lock") or p.suffix in (".tmp",)


class AppConfigs(TreeItem):
    id = "app_configs"
    name = {"tr": "Diğer uygulama ayarları", "en": "Other app settings"}
    desc = {"tr": "mpv, VLC, qBittorrent, Obsidian, DBeaver, Syncthing ve Joplin ayarları (Windows, macOS ve Linux).",
            "en": "mpv, VLC, qBittorrent, Obsidian, DBeaver, Syncthing and Joplin settings (Windows, macOS and Linux)."}
    restore_on = ANY
    skip_dirs = ("Cache", "Code Cache", "GPUCache", "logs", "Crashpad", "Service Worker", "blob_storage", "IndexedDB",
                 "Local Storage", "Session Storage", "ShaderCache", "plugin-cache")

    def locations(self, info):
        roam, home = _config_root(info), _home()
        cfg = roam if info.os != MACOS else home / ".config"
        loc = {
            "mpv": (roam / "mpv") if info.os == WINDOWS else cfg / "mpv",
            "Obsidian": roam / "obsidian" if info.os != LINUX else home / ".config" / "obsidian",
            "DBeaver": (roam / "DBeaverData" / "workspace6" / "General" / ".dbeaver") if info.os == WINDOWS
            else _local(info) / "DBeaverData" / "workspace6" / "General" / ".dbeaver" if info.os == LINUX
            else roam / "DBeaverData" / "workspace6" / "General" / ".dbeaver",
            "Syncthing": (_local(info) / "Syncthing") if info.os == WINDOWS else
            (roam / "Syncthing") if info.os == MACOS else home / ".local" / "state" / "syncthing",
            "Joplin": (roam / "joplin-desktop") if info.os != LINUX else home / ".config" / "joplin-desktop",
        }
        if info.os == WINDOWS:
            loc["VLC"] = roam / "vlc" / "vlcrc"
            loc["qBittorrent"] = roam / "qBittorrent"
        elif info.os == MACOS:
            loc["VLC"] = roam / "org.videolan.vlc"
            loc["qBittorrent"] = roam / "qBittorrent"
        else:
            loc["VLC"] = home / ".config" / "vlc"
            loc["qBittorrent"] = home / ".config" / "qBittorrent"
        return loc

    def _skip(self, p: Path) -> bool:
        return super()._skip(p) or p.suffix.lower() in NOISE or p.name in ("key.pem", "cert.pem", "https-key.pem", "https-cert.pem")


# ----------------------------------------------------------------------------- user-chosen folders

_paths_provider: Callable[[], list[str]] = lambda: []


def set_paths_provider(fn: Callable[[], list[str]]) -> None:
    """The API hands over a callable returning the folders the user added in Settings."""
    global _paths_provider
    _paths_provider = fn


def _custom_paths() -> list[Path]:
    out: list[Path] = []
    for raw in _paths_provider():
        try:
            p = Path(str(raw)).expanduser()
        except (TypeError, ValueError):
            continue
        if p.is_absolute() and p not in out:
            out.append(p)
    return out


class CustomPaths(Item):
    id = "custom_paths"
    name = {"tr": "Eklediğim klasörler", "en": "My added folders"}
    desc = {"tr": "Ayarlar'dan eklediğiniz klasör ve dosyalar. Aynı işletim sisteminde özgün konumlarına geri yüklenir.",
            "en": "Folders and files you added in Settings. Restored to their original places on the same OS."}
    restore_on = SAME
    heavy = True

    def detect(self, info):
        parts = []
        for i, p in enumerate(_custom_paths()):
            if p.exists():
                n, size = _scan(p, 2.0)
                parts.append({"id": f"p{i}", "name": str(p), "group": "", "count": n, "size": size})
        if not parts:
            return None
        return {"count": sum(x["count"] for x in parts), "size": sum(x["size"] for x in parts),
                "detail": ", ".join(Path(x["name"]).name for x in parts[:3]), "parts": parts}

    def backup(self, ctx: Ctx) -> dict:
        chosen = ctx.selected()
        entries: dict[str, dict] = {}
        for i, p in enumerate(_custom_paths()):
            pid = f"p{i}"
            if (chosen is not None and pid not in chosen) or not p.exists():
                continue
            ctx.token.check()
            dst = ctx.dir / pid
            n = skipped = 0
            if p.is_file():
                copy_file(p, dst / p.name)
                n = 1
            else:
                for f in p.rglob("*"):
                    if f.is_symlink() or not f.is_file() or f.name.endswith(".keystone-old"):
                        continue
                    ctx.token.check()
                    try:
                        copy_file(f, dst / f.relative_to(p))
                        n += 1
                    except OSError:
                        skipped += 1
            if skipped:
                ctx.log(ctx.t(f"{p.name}: {skipped} dosya kullanımda, atlandı", f"{p.name}: skipped {skipped} files in use"))
            ctx.log(f"{p}: {n}")
            entries[pid] = {"path": str(p), "file": p.is_file(), "count": n}
        return {"entries": entries, "count": sum(e["count"] for e in entries.values())}

    def restore(self, ctx: Ctx, meta: dict) -> dict:
        restored = failed = 0
        for pid, e in meta.get("entries", {}).items():
            ctx.token.check()
            src = ctx.dir / pid
            dst = Path(str(e.get("path", "")))
            try:
                dst.resolve().relative_to(_home().resolve())
            except (ValueError, OSError):
                ctx.log(ctx.t(f"{dst}: ev klasörü dışında, atlandı", f"{dst}: outside the home folder, skipped"))
                continue
            if not src.exists():
                continue
            if e.get("file"):
                restored += bool(restore_file(src / dst.name, dst))
                continue
            for f in src.rglob("*"):
                if f.is_file():
                    try:
                        restored += bool(restore_file(f, dst / f.relative_to(src)))
                    except OSError:
                        failed += 1
        log_restored(ctx, restored, failed)
        return {"restored": restored, "failed": failed}

    def meta(self, info):
        return {**super().meta(info), "heavy": True}


# ----------------------------------------------------------------------------- housekeeping

def prune_old_backups(folder: Path, keep: int, log: Callable[[str], None], lang: str = "tr",
                      host: str = "") -> int:
    """Delete KeyStone's own timestamped archives beyond the newest ``keep`` (0 = keep everything). With ``host`` only
    those of that computer: several may share one disk."""
    import re
    from ..archive import EXT
    if keep <= 0 or not folder.is_dir():
        return 0
    pat = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{4}_" + (re.escape(host) + r"(_\d+)?" if host else ".+") + re.escape(EXT) + r"$")
    files = sorted((f for f in folder.iterdir() if f.is_file() and pat.match(f.name)),
                   key=lambda f: f.stat().st_mtime, reverse=True)
    gone = 0
    for f in files[keep:]:
        try:
            f.unlink()
            gone += 1
        except OSError:
            pass
    if gone:
        log(("eski yedek silindi: " if lang == "tr" else "removed old backups: ") + str(gone))
    return gone
