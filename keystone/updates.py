"""Which installed apps have a newer version, as entries the interface can list and a job can act on."""
from __future__ import annotations

from . import catalog
from .core.system import SystemInfo
from .pkg.base import PackageManager
from .pkg.registry import sources_for


def collect(info: SystemInfo, managers: dict[str, PackageManager],
            custom_apps: list[dict] | None = None) -> tuple[list[dict], list[str]]:
    """(entries, labels of the managers that could not answer).

    An entry keeps the exact ``sources`` that are outdated: an app may be declared with several, and only the
    installed one can be upgraded. Packages outside the catalogue get the id ``<manager>:<package>``.
    """
    index: dict[tuple[str, str], dict] = {}
    for pkg in [*catalog.load(), *(custom_apps or [])]:
        for s in sources_for(pkg, info):
            if s.pm in managers:
                index.setdefault((s.pm, managers[s.pm].key(s)), pkg)

    entries: dict[str, dict] = {}
    failed: list[str] = []
    for m in managers.values():
        try:
            outdated = m.outdated()
        except Exception:
            failed.append(m.label)
            continue
        for o in outdated:
            pkg = index.get((o.source.pm, m.key(o.source)))
            if not pkg and not m.lists_app(o.source):
                continue
            eid = pkg["id"] if pkg else f"{o.source.pm}:{o.source.id}"
            e = entries.setdefault(eid, {"id": eid, "name": pkg["name"] if pkg else o.name, "installed": o.installed,
                                         "latest": o.latest, "outside": not pkg, "packages": [], "sources": []})
            e["sources"].append(o.source)
            e["packages"].append(o.source.label())
    return sorted(entries.values(), key=lambda e: (e["outside"], e["name"].lower())), failed


def public(entry: dict) -> dict:
    return {k: v for k, v in entry.items() if k != "sources"}
