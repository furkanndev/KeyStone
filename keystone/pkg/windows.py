"""winget backend (Windows Package Manager)."""
from __future__ import annotations

import json
import os
import re
import tempfile
import time

from ..core import proc
from ..core.system import which
from .base import CheckFailed, Outdated, PackageManager, Source

# winget exit codes that mean "nothing to do" rather than failure.
WINGET_OK = {
    0,
    -1978335189, 0x8A15002B,   # APPINSTALLER_CLI_ERROR_UPDATE_NOT_APPLICABLE
    -1978335212, 0x8A150014,   # NO_APPLICATIONS_FOUND on upgrade of up-to-date pkg
    -1978335135, 0x8A150061,   # PACKAGE_ALREADY_INSTALLED
    -1978334963, 0x8A15010D,   # INSTALL_ALREADY_INSTALLED
    3010,                      # success, reboot required
}

# Codes that decide an upgrade or uninstall (`winget error <code>` explains each).
REBOOT = {3010, 1641, 0x8A150109, 0x8A15010B}
REASONS = {0x8A15002B: "not_applicable", 0x8A150014: "not_found", 0x8A150101: "in_use", 0x8A150103: "in_use",
           0x8A150102: "busy", 0x8A150105: "disk_full", 0x8A150107: "no_network", 0x8A15010A: "reboot_first",
           0x8A15010C: "cancelled", 0x8A15010F: "blocked", 0x8A150056: "no_admin"}
NOTHING_OUTDATED = {0, 0x8A150014, 0x8A15002B}

COMMON = ["--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"]


class Winget(PackageManager):
    name = "winget"
    label = "winget"
    binary = "winget"

    def __init__(self) -> None:
        self._listed: tuple[float, dict[str, str], set[str]] = (float("-inf"), {}, set())    # last export and when

    def path(self) -> str | None:
        found = which("winget")
        if found:
            return found
        local = os.environ.get("LOCALAPPDATA", "")
        cand = os.path.join(local, "Microsoft", "WindowsApps", "winget.exe")
        return cand if os.path.exists(cand) else None

    def version(self) -> str:
        p = self.path()
        return proc.run([p, "--version"], timeout=20).out.strip().lstrip("v") if p else ""

    def installed(self) -> set[str]:
        p = self.path()
        if not p:
            return set()
        ids, sources = self._export(p)
        self._listed = (time.monotonic(), ids, sources)
        return set(ids) or self._installed_from_list(p)

    @staticmethod
    def _export(p: str) -> tuple[dict[str, str], set[str]]:
        """({lower-cased id: id}, source names), both empty when winget cannot export."""
        # `winget export` yields exact PackageIdentifiers — far more reliable
        # than scraping the column layout of `winget list`.
        fd, tmp = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        try:
            proc.run([p, "export", "-o", tmp, "--include-versions", "--accept-source-agreements",
                      "--disable-interactivity"], timeout=180)
            with open(tmp, encoding="utf-8-sig") as fh:
                data = json.load(fh)
            sources = data.get("Sources", [])
            return ({pkg["PackageIdentifier"].lower(): pkg["PackageIdentifier"]
                     for src in sources for pkg in src.get("Packages", [])},
                    {str((src.get("SourceDetails") or {}).get("Name") or "").lower() for src in sources})
        except Exception:
            return {}, set()
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def outdated(self) -> list[Outdated]:
        p = self.path()
        if not p:
            raise CheckFailed("winget not found")
        # The export takes as long as the check itself, and a check normally follows a scan that has just made one.
        when, installed, sources = self._listed
        if not installed or time.monotonic() - when > 120:
            installed, sources = self._export(p)
        r = proc.run([p, "upgrade", "--accept-source-agreements", "--disable-interactivity"], timeout=180)
        if not installed or (r.code & 0xFFFFFFFF) not in NOTHING_OUTDATED:
            raise CheckFailed(r.out.strip()[-200:] or f"exit {r.code}")
        return parse_upgrades(r.out, installed, sources | {"winget", "msstore"})

    def lists_app(self, src: Source) -> bool:
        return True

    def user_apps(self, installed):
        # Needs the ids as winget spells them (``--exact`` is case-sensitive), which only the export gives.
        return [Source("winget", pid) for key, pid in sorted(self._listed[1].items()) if key in installed]

    @staticmethod
    def _installed_from_list(p: str) -> set[str]:
        out = proc.run([p, "list", "--accept-source-agreements", "--disable-interactivity"], timeout=180).out
        ids: set[str] = set()
        for line in out.splitlines():
            for tok in line.split():
                if (re.fullmatch(r"[A-Za-z0-9][\w\-+]*\.[\w.\-+]+", tok) or re.fullmatch(r"[A-Za-z0-9]{12,14}", tok)) and not re.fullmatch(r"[\d.]+", tok):
                    ids.add(tok.lower())
        return ids

    def install_cmd(self, sources: list[Source]) -> list[str]:
        (src,) = sources
        extra = ["--custom", src.kind] if src.kind else []
        return [self.path() or "winget", "install", "--id", src.id, "--exact", "--silent", *extra, *COMMON]

    def download_cmd(self, src: Source, dest: str) -> list[str]:
        return [self.path() or "winget", "download", "--id", src.id, "--exact", "-d", dest, *COMMON]

    def upgrade_cmd(self, sources: list[Source]) -> list[str]:
        (src,) = sources
        return [self.path() or "winget", "upgrade", "--id", src.id, "--exact", "--silent", *COMMON]

    def uninstall_cmd(self, sources: list[Source]) -> list[str]:
        (src,) = sources
        return [self.path() or "winget", "uninstall", "--id", src.id, "--exact", "--silent",
                "--accept-source-agreements", "--disable-interactivity"]

    def ok(self, code: int, output: str) -> bool:
        if code in WINGET_OK or (code & 0xFFFFFFFF) in WINGET_OK:
            return True
        low = output.lower()
        return "already installed" in low or "found an existing package already installed" in low

    def change_result(self, code: int) -> tuple[bool, str]:
        code &= 0xFFFFFFFF
        if code == 0 or code in REBOOT:
            return True, "reboot" if code else ""
        return False, REASONS.get(code, f"exit {code}")


def parse_upgrades(out: str, installed: dict[str, str], sources: set[str]) -> list[Outdated]:
    """Rows of the ``winget upgrade`` table.

    The headers are translated and the columns can be a single space apart, so a row is recognised by an id that is
    known to be installed: the name stands before it, the versions and the source after it.
    """
    found: dict[str, Outdated] = {}
    for line in re.split(r"[\r\n]+", out):
        words = list(re.finditer(r"\S+", line))
        hit = None
        for n, w in enumerate(words):
            tok = w.group().lower()
            if tok.endswith("…") and "." in tok:
                full = [k for k in installed if k.startswith(tok[:-1])]
                tok = full[0] if len(full) == 1 else ""
            if tok in installed:
                hit = (n, w.start(), tok)
        if not hit:
            continue
        n, start, key = hit
        rest = [w.group() for w in words[n + 1:]]
        if rest and rest[-1].lower() in sources:
            rest.pop()
        if len(rest) < 2 or not re.search(r"\d", rest[-1]):
            continue
        pid = installed[key]
        found.setdefault(key, Outdated(Source("winget", pid), line[:start].strip() or pid, " ".join(rest[:-1]), rest[-1]))
    return list(found.values())
