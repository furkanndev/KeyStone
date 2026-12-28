"""Check the catalogue against the live package sources (needs a connection; winget ids only on Windows).

    python tools/check_catalog.py

Prints what is gone, renamed or disabled. Run by hand before a release; the tests never go online.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from keystone import catalog  # noqa: E402
from keystone.core import proc  # noqa: E402
from keystone.core.system import which  # noqa: E402


def get(url: str, **headers) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 KeyStone-check", **headers})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read()


def brew(pkgs: list[dict]) -> list[str]:
    casks = {x["token"]: x for x in json.loads(get("https://formulae.brew.sh/api/cask.json"))}
    formulae = {}
    for x in json.loads(get("https://formulae.brew.sh/api/formula.json")):
        for n in (x["name"], *x.get("aliases", [])):
            formulae.setdefault(n, x)
    out = []
    for p in pkgs:
        for s in p.get("mac") or []:
            x = casks.get(s["cask"]) if "cask" in s else formulae.get(s.get("brew"))
            state = "missing" if not x else "disabled" if x.get("disabled") else "deprecated" if x.get("deprecated") else ""
            if state:
                out.append(f"brew {state}: {p['id']} {s}")
    return out


def linux(p: dict) -> str:
    src = p.get("linux") or {}
    try:
        if "flatpak" in src:
            get("https://flathub.org/api/v2/appstream/" + src["flatpak"])
        if "snap" in src:
            name = src["snap"].split()[0]
            info = json.loads(get(f"https://api.snapcraft.io/v2/snaps/info/{name}?fields=confinement", **{"Snap-Device-Series": "16"}))
            classic = any(c["confinement"] == "classic" for c in info["channel-map"] if c["channel"]["name"] == "stable")
            if classic != ("--classic" in src["snap"]):
                return f"snap confinement changed: {p['id']} {src['snap']}"
    except (urllib.error.URLError, TimeoutError) as exc:
        return f"linux: {p['id']} {src}: {exc}"
    return ""


def winget(pair: tuple[str, str]) -> str:
    app, pid = pair
    for _ in range(3):                  # winget now and then fails when several run at once
        r = proc.run(["winget", "show", "--id", pid, "--exact", "--accept-source-agreements", "--disable-interactivity"], timeout=60)
        if r.ok:
            return ""
    return f"winget: {app} {pid}"


def link(pair: tuple[str, str]) -> str:
    app, url = pair
    try:
        get(url)
    except urllib.error.HTTPError as exc:
        return f"link {exc.code}: {app} {url}" if exc.code in (404, 410) else ""
    except (OSError, ValueError):
        return ""                       # blocked or slow here says nothing about the page
    return ""


def main() -> int:
    pkgs = catalog.load()
    found: list[str] = []
    with ThreadPoolExecutor(8) as pool:
        found += pool.map(linux, pkgs)
        found += pool.map(link, [(p["id"], p["website"]) for p in pkgs if p.get("website")])
    found += brew(pkgs)
    if which("winget"):
        with ThreadPoolExecutor(4) as pool:
            found += pool.map(winget, [(p["id"], s["winget"]) for p in pkgs for s in p.get("win") or [] if "winget" in s])
    found = [f for f in found if f]
    print("\n".join(found) or "everything is there")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
