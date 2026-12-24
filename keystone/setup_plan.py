"""Compare a profile with this machine: what applying it would change, what is already in place, what cannot be done."""
from __future__ import annotations

from . import catalog, tweaks
from .core.system import WINDOWS, SystemInfo
from .pkg.base import PackageManager

# On/off is all a profile stores, and for these the point is the chosen duration.
TIMERS = {"lock_screen_timeout_extend", "mac_display_sleep"}


def _state(t: tweaks.Tweak, b: tweaks.Backends) -> bool | None:
    try:
        return t.state(b)
    except Exception:
        return None


def _other_os_ids(info: SystemInfo) -> set[str]:
    return {t.id for os_, ts in tweaks.all_tweaks().items() if os_ != info.os for t in ts}


def capture_tweaks(info: SystemInfo, current: list[str], b: tweaks.Backends) -> list[str]:
    """Tweak ids for a profile: the ones on here now, plus those ``current`` holds for other systems.
    One that cannot be read right now stays as it was."""
    elsewhere = _other_os_ids(info)
    out = [i for i in current if i in elsewhere]
    for t in tweaks.for_host(info):
        if t.action or t.id in TIMERS:
            continue
        state = _state(t, b)
        if state or (state is None and t.id in current):
            out.append(t.id)
    return out


def _source_text(src: dict) -> str:
    """Where the app comes from; for plain downloads the address, so an imported profile cannot hide it."""
    return src["id"] if src["pm"] in ("url", "web") else src["label"]


def _apps(info: SystemInfo, managers: dict[str, PackageManager], installed: dict[str, set[str]],
          profile: dict, prefer: str) -> list[dict]:
    view = {p["id"]: p for p in catalog.view(info, managers, installed, prefer, profile.get("custom_apps") or [])}
    ids = list(dict.fromkeys(profile.get("apps") or []))
    taken = {i for i in ids if view.get(i, {}).get("status") in ("available", "installed")}

    def install(row: dict, p: dict, action: str) -> dict:
        src = p["sources"][0]
        return {**row, "action": action, "source": _source_text(src), "asks": not src["silent"], "custom": p["custom"]}

    rows = []
    for i in ids:
        p = view.get(i)
        row = {"id": i, "name": p["name"] if p else i}
        alt = view.get(p["alt"]) if p and p["alt"] else None
        if not p:
            row["action"] = "unknown"
        elif p["status"] == "installed":
            row["action"] = "installed"
        elif p["status"] == "available":
            row = install(row, p, "install")
        elif alt and alt["status"] in ("available", "installed"):
            row.update(to=alt["id"], to_name=alt["name"])
            if alt["status"] == "installed":
                row["action"] = "installed"
            elif alt["id"] in taken:
                row["action"] = "duplicate"
            else:
                taken.add(alt["id"])
                row = install(row, alt, "alternative")
        elif p["status"] == "needs_manager":
            row.update(action="needs_manager", managers=p["missing_managers"])
        else:
            row["action"] = "unsupported"
        rows.append(row)
    return rows


def _tweaks(info: SystemInfo, profile: dict, b: tweaks.Backends) -> list[dict]:
    known, usable = tweaks.by_id(info), {t.id for t in tweaks.for_host(info)}
    elsewhere = _other_os_ids(info)
    rows = []
    for i in dict.fromkeys(profile.get("tweaks") or []):
        t = known.get(i)
        if not t:
            rows.append({"id": i, "name": {"tr": i, "en": i}, "action": "other_os" if i in elsewhere else "unknown", "risk": "low"})
            continue
        if t.action or i not in usable:
            action = "skip"
        elif _state(t, b):
            action = "active"
        elif t.admin and info.os == WINDOWS and not info.is_admin:
            action = "needs_admin"          # elsewhere the system asks for the password when the tweak runs
        else:
            action = "apply"
        rows.append({"id": i, "name": t.name, "action": action, "risk": t.risk, "warn": t.warn, "restart": t.restart})
    return rows


def build(info: SystemInfo, managers: dict[str, PackageManager], installed: dict[str, set[str]], profile: dict,
          prefer: str, b: tweaks.Backends) -> dict:
    """App actions: install, alternative, installed, duplicate, needs_manager, unsupported, unknown.
    Tweak actions: apply, active, needs_admin, skip, other_os, unknown."""
    return {"apps": _apps(info, managers, installed, profile, prefer), "tweaks": _tweaks(info, profile, b)}


def runnable(plan: dict) -> tuple[dict[str, str], list[str]]:
    """({profile app id: id to install}, tweak ids) that applying the plan may touch."""
    return ({r["id"]: r.get("to") or r["id"] for r in plan["apps"] if r["action"] in ("install", "alternative")},
            [r["id"] for r in plan["tweaks"] if r["action"] == "apply"])
