"""Common interface every package manager backend implements."""
from __future__ import annotations

import shlex
from dataclasses import dataclass
from typing import Callable

from ..core import proc
from ..core.system import which


@dataclass(frozen=True)
class Source:
    """One concrete way to get a package on this host."""
    pm: str              # winget | brew | apt | dnf | pacman | zypper | flatpak | snap | url | github | web
    id: str              # manager-specific identifier, or URL
    kind: str = ""       # brew: "cask" | "formula"; snap: "classic"; url: "portable"; github: asset regex
    args: str = ""       # url/github: silent-install switches; when set, the download is run instead of kept
    sha256: str = ""     # url: expected hash of the file, when the catalogue pins one

    def label(self) -> str:
        if self.pm == "brew":
            return f"{'cask' if self.kind == 'cask' else 'brew'}:{self.id}"
        if self.pm in ("url", "web"):
            return self.pm
        return f"{self.pm}:{self.id}"

    def to_dict(self) -> dict:
        return {"pm": self.pm, "id": self.id, "kind": self.kind, "label": self.label(), "silent": self.silent()}

    def silent(self) -> bool:
        """True when KeyStone can install this source without any user interaction."""
        return self.pm not in ("url", "github", "web") or bool(self.args)


LineFn = Callable[[str], None]


@dataclass(frozen=True)
class Outdated:
    """An installed package with a newer version available."""
    source: Source
    name: str            # as the manager shows it; the package id when it has no better name
    installed: str       # "" when the manager does not say
    latest: str


class CheckFailed(Exception):
    """The manager could not tell what is outdated. Never to be shown as "everything is up to date"."""


class PackageManager:
    name = ""
    label = ""
    binary = ""
    needs_root = False      # install requires elevation (whole batch elevated once)
    batch = False           # can install several ids in one command

    def path(self) -> str | None:
        return which(self.binary) if self.binary else None

    def available(self) -> bool:
        return self.path() is not None

    def version(self) -> str:
        p = self.path()
        if not p:
            return ""
        r = proc.run([p, "--version"], timeout=15)
        first = r.out.strip().splitlines()[0] if r.out.strip() else ""
        return first

    # -- queries ---------------------------------------------------------
    def installed(self) -> set[str]:
        """Identifiers (lower-cased) of installed packages."""
        return set()

    def key(self, src: Source) -> str:
        """Normalised key that ``installed()`` returns for ``src``."""
        return src.id.lower()

    def outdated(self) -> list[Outdated]:
        """Installed packages with a newer version. Raises ``CheckFailed`` when it cannot tell."""
        return []

    def lists_app(self, src: Source) -> bool:
        """True when ``src`` is something a person installs, not a library, so it may be listed without a catalogue entry."""
        return False

    def user_apps(self, installed: set[str]) -> list[Source]:
        """Of what ``installed()`` returned, the apps a person chose, as sources that can be installed again.
        Empty for managers that cannot tell an app from a library."""
        return []

    # -- actions ---------------------------------------------------------
    def prepare(self, on_line: LineFn, token: proc.CancelToken | None = None) -> None:
        """One-time setup before installs (refresh index, add remotes...)."""

    def install_cmd(self, sources: list[Source]) -> list[str]:
        raise NotImplementedError

    def upgrade_cmd(self, sources: list[Source]) -> list[str] | None:
        return None

    def uninstall_cmd(self, sources: list[Source]) -> list[str] | None:
        return None

    def ok(self, code: int, output: str) -> bool:
        return code == 0

    def change_result(self, code: int) -> tuple[bool, str]:
        """(success, reason) of an upgrade or uninstall. Stricter than ``ok``: "nothing to do" is not a success here."""
        if code == 0:
            return True, ""
        return False, "auth" if self.needs_root and code in (126, 127) else f"exit {code}"

    def install_each(self, sources: list[Source], on_line: LineFn, token: proc.CancelToken | None = None) -> tuple[bool, str]:
        """Install one after the other, each on its own, with a single password prompt for all of them."""
        cmd = proc.elevate(["sh", "-c", "; ".join(shlex.join(self.install_cmd([s])) for s in sources)])
        on_line(f"$ {proc.join(cmd)}")
        code = proc.stream(cmd, on_line, token, env=proc.elevated_env())
        return code == 0, "" if code == 0 else "auth" if code in (126, 127) else f"exit {code}"

    def install(self, sources: list[Source], on_line: LineFn,
                token: proc.CancelToken | None = None) -> tuple[bool, str]:
        cmd = self.install_cmd(sources)
        env = None
        if self.needs_root:
            env = proc.elevated_env()
            cmd = proc.elevate(cmd)
        on_line(f"$ {proc.join(cmd)}")
        captured: list[str] = []

        def tee(line: str) -> None:
            captured.append(line)
            on_line(line)

        code = proc.stream(cmd, tee, token, env=env)
        out = "\n".join(captured[-80:])
        if self.ok(code, out):
            return True, ""
        if code in (126, 127) and self.needs_root:
            return False, "auth"
        return False, f"exit {code}"
