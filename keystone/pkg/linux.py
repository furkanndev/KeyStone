"""Linux backends: apt, dnf, pacman, zypper (native, batched, elevated once)
and flatpak / snap (universal)."""
from __future__ import annotations

import re
import shlex

from ..core import proc
from ..core.system import which
from .base import CheckFailed, LineFn, Outdated, PackageManager, Source

proc_quote = shlex.quote

FLATHUB = "https://dl.flathub.org/repo/flathub.flatpakrepo"


def _ask(cmd: list[str], ok: tuple[int, ...] = (0,)) -> list[str]:
    """Output lines of a read-only update query; any other exit code means the answer cannot be trusted."""
    r = proc.run(cmd, timeout=180)
    if r.code not in ok:
        raise CheckFailed(r.out.strip()[-200:] or f"exit {r.code}")
    return r.out.splitlines()


class Apt(PackageManager):
    name, label, binary = "apt", "APT", "apt-get"
    needs_root = True
    batch = True

    def installed(self) -> set[str]:
        out = proc.run(["dpkg-query", "-W", "-f=${Package}\t${db:Status-Abbrev}\n"], timeout=60).out
        return {ln.split("\t")[0].lower() for ln in out.splitlines() if "\tii" in ln}

    def install_cmd(self, sources: list[Source]) -> list[str]:
        # Refresh + install in ONE elevated call so the user sees one password prompt.
        ids = " ".join(proc_quote(s.id) for s in sources)
        return ["sh", "-c", "export DEBIAN_FRONTEND=noninteractive; apt-get update -q && "
                f"apt-get install -y -q {ids}"]

    def outdated(self):
        rows = (re.match(r"([^/\s]+)/\S+ (\S+) \S+ \[.*?(\S+)\]$", ln.strip()) for ln in _ask(["apt", "list", "--upgradable"]))
        return [Outdated(Source("apt", m[1]), m[1], m[3], m[2]) for m in rows if m]

    def upgrade_cmd(self, sources):
        ids = " ".join(proc_quote(s.id) for s in sources)
        return ["sh", "-c", "export DEBIAN_FRONTEND=noninteractive; apt-get update -q && "
                f"apt-get install --only-upgrade -y -q {ids}"]

    def uninstall_cmd(self, sources):
        return ["apt-get", "remove", "-y", *[s.id for s in sources]]


class Dnf(PackageManager):
    name, label, binary = "dnf", "DNF", "dnf"
    needs_root = True
    batch = True

    def installed(self) -> set[str]:
        out = proc.run(["rpm", "-qa", "--qf", "%{NAME}\n"], timeout=60).out
        return {x.strip().lower() for x in out.splitlines() if x.strip()}

    def install_cmd(self, sources: list[Source]) -> list[str]:
        return ["dnf", "install", "-y", *[s.id for s in sources]]

    def outdated(self):
        found = []
        for ln in _ask(["dnf", "-q", "check-update"], ok=(0, 100)):      # 100 = there are updates
            if ln.startswith("Obsoleting"):
                break
            cols = ln.split()
            if len(cols) == 3 and "." in cols[0]:
                name = cols[0].rsplit(".", 1)[0]
                found.append(Outdated(Source("dnf", name), name, "", cols[1]))
        return found

    def upgrade_cmd(self, sources):
        return ["dnf", "upgrade", "-y", *[s.id for s in sources]]

    def uninstall_cmd(self, sources):
        return ["dnf", "remove", "-y", *[s.id for s in sources]]


class Zypper(Dnf):
    name, label, binary = "zypper", "Zypper", "zypper"

    def install_cmd(self, sources: list[Source]) -> list[str]:
        return ["zypper", "--non-interactive", "install", *[s.id for s in sources]]

    def outdated(self):
        rows = ([c.strip() for c in ln.split("|")] for ln in _ask(["zypper", "--non-interactive", "list-updates"]))
        return [Outdated(Source("zypper", c[2]), c[2], c[3], c[4]) for c in rows if len(c) == 6 and c[0].startswith("v")]

    def upgrade_cmd(self, sources):
        return ["zypper", "--non-interactive", "update", *[s.id for s in sources]]

    def uninstall_cmd(self, sources):
        return ["zypper", "--non-interactive", "remove", *[s.id for s in sources]]


class Pacman(PackageManager):
    name, label, binary = "pacman", "pacman", "pacman"
    needs_root = True
    batch = True

    def installed(self) -> set[str]:
        return {x.strip().lower() for x in proc.run(["pacman", "-Qq"], timeout=60).out.split()}

    def install_cmd(self, sources: list[Source]) -> list[str]:
        # Arch does not support partial upgrades: sync + upgrade + install together.
        return ["pacman", "-Syu", "--needed", "--noconfirm", *[s.id for s in sources]]

    def outdated(self):
        # checkupdates (pacman-contrib) asks the mirrors without touching the system database; exit 2 = nothing new.
        lines = _ask(["checkupdates"], ok=(0, 2)) if which("checkupdates") else _ask(["pacman", "-Qu"], ok=(0, 1))
        rows = (re.fullmatch(r"(\S+) (\S+) -> (\S+)", ln.strip()) for ln in lines)     # ignored packages end in "[ignored]"
        return [Outdated(Source("pacman", m[1]), m[1], m[2], m[3]) for m in rows if m]

    def upgrade_cmd(self, sources):
        return ["pacman", "-Syu", "--noconfirm", *[s.id for s in sources]]      # no partial upgrades, as above

    def uninstall_cmd(self, sources):
        return ["pacman", "-R", "--noconfirm", *[s.id for s in sources]]


class Flatpak(PackageManager):
    """Installs per-user (--user): no root prompt, works on every distro."""
    name, label, binary = "flatpak", "Flatpak", "flatpak"
    batch = True

    def installed(self) -> set[str]:
        out = proc.run(["flatpak", "list", "--app", "--columns=application"], timeout=60).out
        return {x.strip().lower() for x in out.splitlines() if x.strip() and x.strip() != "Application ID"}

    def prepare(self, on_line: LineFn, token=None) -> None:
        cmd = ["flatpak", "remote-add", "--user", "--if-not-exists", "flathub", FLATHUB]
        on_line(f"$ {proc.join(cmd)}")
        proc.stream(cmd, on_line, token)

    def install_cmd(self, sources: list[Source]) -> list[str]:
        return ["flatpak", "install", "--user", "-y", "--noninteractive", "flathub", *[s.id for s in sources]]

    def outdated(self):
        rows = (ln.split("\t") for ln in _ask(["flatpak", "remote-ls", "--updates", "--app", "--columns=application,name,version"]))
        return [Outdated(Source("flatpak", c[0].strip()), c[1].strip() or c[0].strip(), "", (c[2] if len(c) > 2 else "").strip())
                for c in rows if len(c) > 1 and "." in c[0]]

    def lists_app(self, src):
        return True

    def user_apps(self, installed):
        out = proc.run(["flatpak", "list", "--app", "--columns=application"], timeout=60).out      # ids are case-sensitive
        return [Source("flatpak", x.strip()) for x in out.splitlines() if x.strip() and x.strip() != "Application ID"]

    # No --user here: the app may have been installed for the whole system by something else.
    def upgrade_cmd(self, sources):
        return ["flatpak", "update", "-y", "--noninteractive", *[s.id for s in sources]]

    def uninstall_cmd(self, sources):
        return ["flatpak", "uninstall", "-y", "--noninteractive", *[s.id for s in sources]]


class Snap(PackageManager):
    name, label, binary = "snap", "Snap", "snap"
    needs_root = True

    def installed(self) -> set[str]:
        out = proc.run(["snap", "list"], timeout=60).out.splitlines()[1:]
        return {ln.split()[0].lower() for ln in out if ln.strip()}

    def install_cmd(self, sources: list[Source]) -> list[str]:
        (src,) = sources
        return ["snap", "install", src.id, *(["--classic"] if src.kind == "classic" else [])]

    def outdated(self):
        rows = [ln.split() for ln in _ask(["snap", "refresh", "--list"])[1:]]        # one line only = all up to date
        return [Outdated(Source("snap", c[0]), c[0], "", c[1]) for c in rows if len(c) > 2]

    def lists_app(self, src):
        return True

    def user_apps(self, installed):
        rows = [ln.split() for ln in proc.run(["snap", "list"], timeout=60).out.splitlines()[1:]]
        return [Source("snap", c[0], "classic" if "classic" in c[-1] else "") for c in rows
                if c and not {"base", "core", "snapd"} & set(c[-1].split(","))]

    def upgrade_cmd(self, sources):
        return ["snap", "refresh", sources[0].id]

    def uninstall_cmd(self, sources):
        return ["snap", "remove", sources[0].id]
