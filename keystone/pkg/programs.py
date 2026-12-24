"""Windows' own list of installed programs, for apps no package manager knows (GitHub and direct downloads).

Only a setup that registers itself is in it: portable apps and unpacked archives are not."""
from __future__ import annotations

import re

from ..core.system import WINDOWS, SystemInfo

KEY = "programs"        # where a scan keeps these names, next to the package managers' lists
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"

_BUILD = re.compile(r"\((?:x64|x86|arm64|64-bit|32-bit|user|system)\b[^)]*\)", re.I)
_VERSION = re.compile(r"[\s-]+(?:version\s+)?v?(?:\d+(?:\.\d+)+\S*|(?:19|20)\d\d)$", re.I)


def app_key(name: str) -> str:
    """What is left of a program's name without its version, build and punctuation; "" when that is no name."""
    key = re.sub(r"[\W_]+", "", _VERSION.sub("", _BUILD.sub("", name).strip())).lower()
    return key if re.search(r"[^\W\d_]", key) else ""


def _display_names() -> list[str]:
    try:
        import winreg  # type: ignore
    except ImportError:
        return []

    def value(key, name):
        try:
            return winreg.QueryValueEx(key, name)[0]
        except OSError:
            return None

    names = []
    for root, access in ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_READ | winreg.KEY_WOW64_64KEY),
                         (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_READ | winreg.KEY_WOW64_32KEY),
                         (winreg.HKEY_CURRENT_USER, winreg.KEY_READ)):
        try:
            with winreg.OpenKey(root, UNINSTALL, 0, access) as top:
                subs = [winreg.EnumKey(top, i) for i in range(winreg.QueryInfoKey(top)[0])]
                for sub in subs:
                    try:
                        with winreg.OpenKey(top, sub, 0, access) as key:
                            # SystemComponent: parts of another program, which Windows does not list either
                            if not value(key, "SystemComponent"):
                                names.append(str(value(key, "DisplayName") or ""))
                    except OSError:
                        continue
        except OSError:
            continue
    return names


def registered(info: SystemInfo) -> set[str]:
    """``app_key`` of every program Windows lists as installed."""
    return {app_key(n) for n in _display_names()} - {""} if info.os == WINDOWS else set()
