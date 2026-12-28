"""Entry point.

    keystone                       open the app (native window, or browser fallback)
    keystone --serve [--port N]    browser mode
    keystone info                  show detected system and package managers
    keystone list [--installed]    list catalogue apps available on this OS
    keystone install ID [ID...]    install apps without the GUI
    keystone update [ID...|--all]  show app updates, or install them
    keystone profile NAME install  install a saved profile's apps
    keystone profile NAME apply    install its apps and switch its tweaks on (--plan: only show)
    keystone backup [-o DIR] [--items a,b] [--password]
    keystone restore FILE [--password] [--items a,b]
    keystone tweaks [apply|revert ID...]
"""
from __future__ import annotations

import argparse
import getpass
import sys
import threading

from . import __version__


def _wait(api, *snaps: dict) -> int:
    """Block until the jobs (and any follow-up jobs) finish, printing their log."""
    if any("id" not in s for s in snaps):       # refused by the API, e.g. nothing to do
        print(next(s for s in snaps if "id" not in s).get("error", "nothing to do"), file=sys.stderr)
        return 1
    done = threading.Event()
    watching = {s["id"] for s in snaps}
    failed = False

    def on(ev: dict) -> None:
        nonlocal failed
        if ev["type"] == "log" and ev["job"] in watching:
            print(ev["line"], flush=True)
        elif ev["type"] == "job":
            j = ev["job"]
            if j["state"] in ("queued", "running"):
                watching.add(j["id"])
            elif j["id"] in watching and j["state"] in ("done", "failed", "cancelled"):
                failed |= j["state"] != "done" or (j["title"] == "upgrade" and any(i["state"] == "failed" for i in j["items"]))
                watching.discard(j["id"])
                if not watching:
                    done.set()

    api.subscribe(on)
    for s in snaps:                             # one may have ended before we were listening
        job = api.jobs.jobs[s["id"]]
        if job.ended or job.state == "cancelled":
            on({"type": "job", "job": job.snapshot()})
    try:
        while not done.wait(0.5):
            pass
    except KeyboardInterrupt:
        for j in list(watching):
            api.job_cancel(j)
        done.wait(10)
        return 130
    return 1 if failed else 0


def _apply_profile(api, prof: dict, only_plan: bool) -> int:
    plan = api.profile_plan(prof["id"])
    if not plan["ok"]:
        print(plan["error"], file=sys.stderr)
        return 1
    risky = {t["id"] for t in plan["tweaks"] if t["action"] == "apply" and t["risk"] != "low"}
    for r in plan["apps"]:
        print(f"{r['action']:<14} {r['id']}" + (f" -> {r['to']}" if r.get("to") else "") + (f"  ({r['source']})" if r.get("source") else ""))
    for r in plan["tweaks"]:
        print(f"{'risky, skipped' if r['id'] in risky else r['action']:<14} {r['id']}")
    if only_plan:
        return 0
    r = api.profile_apply(prof["id"], [a["id"] for a in plan["apps"]], [t["id"] for t in plan["tweaks"] if t["id"] not in risky])
    return _wait(api, *r["jobs"]) if r["ok"] else 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="keystone", description="KeyStone — set up, tune and migrate any PC.")
    ap.add_argument("--version", action="version", version=f"KeyStone {__version__}")
    ap.add_argument("--serve", action="store_true", help="run in the browser instead of a native window")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--view", default="", help="initial view to show (apps, tweaks, startup, os, backup, settings)")
    ap.add_argument("--tweak", default="", help="target tweak to focus / highlight")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("info")
    p_list = sub.add_parser("list")
    p_list.add_argument("--installed", action="store_true")
    p_inst = sub.add_parser("install")
    p_inst.add_argument("ids", nargs="+")
    p_upd = sub.add_parser("update")
    p_upd.add_argument("ids", nargs="*")
    p_upd.add_argument("--all", action="store_true")
    p_prof = sub.add_parser("profile")
    p_prof.add_argument("name")
    p_prof.add_argument("action", choices=["install", "tweaks", "apply", "show"])
    p_prof.add_argument("--plan", action="store_true", help="with apply: only show what would happen")
    p_bak = sub.add_parser("backup")
    p_bak.add_argument("-o", "--output", default="")
    p_bak.add_argument("--items", default="")
    p_bak.add_argument("--password", action="store_true", help="encrypt (asks for a password)")
    p_res = sub.add_parser("restore")
    p_res.add_argument("file")
    p_res.add_argument("--items", default="")
    p_res.add_argument("--password", action="store_true")
    p_res.add_argument("--plan", action="store_true", help="only show what would happen")
    p_tw = sub.add_parser("tweaks")
    p_tw.add_argument("action", nargs="?", choices=["apply", "revert"])
    p_tw.add_argument("ids", nargs="*")
    args = ap.parse_args(argv)

    if args.cmd is None:
        from .api import Api
        from .core.proc import get_relaunch_intent
        intent = get_relaunch_intent() or {}
        initial_view = args.view or intent.get("view", "")
        target_tweak = args.tweak or intent.get("tweak", "")
        api = Api(initial_view=initial_view, target_tweak=target_tweak)
        if not args.serve:
            from . import app
            if app.available():
                app.run(api=api, debug=args.debug)
                return 0
            print("Native window unavailable (pywebview missing) — opening in your browser.", file=sys.stderr)
        from .server import serve
        serve(api, args.port, open_browser=not args.no_browser)
        return 0

    from .api import Api
    api = Api()
    if args.cmd == "info":
        s = api.info
        print(f"{s.os_name} ({s.arch}) · {s.hostname} · admin={s.is_admin} · desktop={s.desktop or '-'}")
        for m in api.bootstrap()["managers"]:
            print(f"  {'✓' if m['available'] else '·'} {m['label']}")
        return 0
    if args.cmd == "list":
        import time
        api.scan()
        while api._scanning:
            time.sleep(0.2)
        for p in api.get_catalog()["packages"]:
            if p["status"] in ("installed", "available") and (not args.installed or p["status"] == "installed"):
                src = p["sources"][0]["label"] if p["sources"] else "-"
                print(f"{'●' if p['status'] == 'installed' else '○'} {p['id']:<26} {p['name']:<40} {src}")
        return 0
    if args.cmd == "install":
        return _wait(api, api.install(args.ids))
    if args.cmd == "update":
        api._find_updates()
        st = api.updates_status()
        for label in st["failed"]:
            print(f"could not check: {label}", file=sys.stderr)
        if not (args.ids or args.all):
            for e in st["items"]:
                print(f"{e['id']:<40} {e['installed'] or '?'} -> {e['latest']}")
            return 1 if st["state"] == "error" else 0
        return _wait(api, api.updates_install([e["id"] for e in st["items"]] if args.all else args.ids))
    if args.cmd == "profile":
        prof = next((p for p in api.store.profiles() if p["name"].lower() == args.name.lower()), None)
        if not prof:
            print(f"profile not found: {args.name}", file=sys.stderr)
            return 2
        if args.action == "show":
            print(prof)
            return 0
        if args.action == "apply":
            return _apply_profile(api, prof, args.plan)
        if args.action == "install":
            return _wait(api, api.install(prof["apps"]))
        return _wait(api, api.tweaks_run([t for t in prof["tweaks"]], "apply"))
    if args.cmd == "backup":
        ids = [i for i in args.items.split(",") if i] or [i["id"] for i in api.backup_items()
                                                          if i.get("supported") and i.get("found")
                                                          and (api.info.is_admin or not i.get("needs_admin"))]
        target = api.backup_target(args.output)
        if target["system_disk"]:
            print(f"warning: {target['path']} is on the system disk; formatting this computer erases it. "
                  "Copy the backup elsewhere or use -o.", file=sys.stderr)
        pw = getpass.getpass("Backup password: ") if args.password else ""
        return _wait(api, api.backup_start(ids, args.output, pw))
    if args.cmd == "restore":
        pw = getpass.getpass("Backup password: ") if args.password else ""
        if args.plan:
            import json
            print(json.dumps(api.restore_plan(args.file, pw), indent=1, ensure_ascii=False))
            return 0
        ids = [i for i in args.items.split(",") if i] or None
        return _wait(api, api.restore_start(args.file, pw, ids))
    if args.cmd == "tweaks":
        if not args.action:
            for t in api.get_tweaks():
                mark = {True: "●", False: "○", None: "·"}[t["state"]]
                print(f"{mark} {t['id']:<32} {t['name']['en']}")
            return 0
        return _wait(api, api.tweaks_run(args.ids, args.action))
    return 0


if __name__ == "__main__":
    sys.exit(main())
