"""Homebrew backend (formulae and casks)."""
from __future__ import annotations

import json

from ..core import proc
from .base import CheckFailed, LineFn, Outdated, PackageManager, Source

BREW_INSTALL = ('/bin/bash -c "$(curl -fsSL '
                'https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"')


class Brew(PackageManager):
    name = "brew"
    label = "Homebrew"
    binary = "brew"
    batch = True

    def version(self) -> str:
        p = self.path()
        if not p:
            return ""
        first = proc.run([p, "--version"], timeout=30).out.strip().splitlines()
        return first[0].replace("Homebrew ", "") if first else ""

    def installed(self) -> set[str]:
        p = self.path()
        if not p:
            return set()
        formulae = proc.run([p, "list", "--formula", "-1"], timeout=90).out.split()
        casks = proc.run([p, "list", "--cask", "-1"], timeout=90).out.split()
        return {f"formula:{x.lower()}" for x in formulae} | {f"cask:{x.lower()}" for x in casks}

    def key(self, src: Source) -> str:
        # "python@3.13" installs as "python@3.13"; taps like "homebrew/cask/x" end in x.
        return f"{'cask' if src.kind == 'cask' else 'formula'}:{src.id.split('/')[-1].lower()}"

    def outdated(self) -> list[Outdated]:
        p = self.path()
        if not p:
            raise CheckFailed("brew not found")
        proc.run([p, "update", "--quiet"], timeout=180)      # best effort: without it the last known index is used
        out = proc.run([p, "outdated", "--json=v2"], timeout=120).out
        try:
            data, _ = json.JSONDecoder().raw_decode(out, out.index("{"))
        except ValueError as exc:
            raise CheckFailed(out.strip()[-200:] or "no answer") from exc
        return [Outdated(Source("brew", x["name"], kind), x["name"], (x.get("installed_versions") or [""])[-1],
                         str(x.get("current_version") or ""))
                for group, kind in (("formulae", "formula"), ("casks", "cask"))
                for x in data.get(group, []) if not x.get("pinned")]

    def lists_app(self, src: Source) -> bool:
        return src.kind == "cask"

    def user_apps(self, installed):
        return [Source("brew", k.split(":", 1)[1], "cask") for k in sorted(installed) if k.startswith("cask:")]

    def prepare(self, on_line: LineFn, token: proc.CancelToken | None = None) -> None:
        on_line("$ brew update")
        proc.stream([self.path() or "brew", "update"], on_line, token)

    def install_cmd(self, sources: list[Source]) -> list[str]:
        kinds = {s.kind == "cask" for s in sources}
        assert len(kinds) == 1, "casks and formulae are installed in separate batches"
        is_cask = kinds.pop()
        return [self.path() or "brew", "install", *(["--cask"] if is_cask else []), *[s.id for s in sources]]

    def upgrade_cmd(self, sources: list[Source]) -> list[str]:
        is_cask = sources[0].kind == "cask"
        return [self.path() or "brew", "upgrade", *(["--cask"] if is_cask else []), *[s.id for s in sources]]

    def uninstall_cmd(self, sources: list[Source]) -> list[str]:
        is_cask = sources[0].kind == "cask"
        return [self.path() or "brew", "uninstall", *(["--cask"] if is_cask else []), *[s.id for s in sources]]

    def install(self, sources, on_line, token=None):
        # Some casks run a .pkg installer that calls sudo; give it a GUI askpass.
        cmd = self.install_cmd(sources)
        on_line(f"$ {proc.join(cmd)}")
        captured: list[str] = []

        def tee(line: str) -> None:
            captured.append(line)
            on_line(line)

        code = proc.stream(cmd, tee, token, env=proc.askpass_env())
        out = "\n".join(captured)
        if code == 0 or "already installed" in out.lower():
            return True, ""
        return False, f"exit {code}"
