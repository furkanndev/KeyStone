"""Setting a PC up from a profile: saving tweaks, the plan, and applying it."""
import pytest

from keystone import setup_plan, tweaks
from keystone.pkg.base import Source
from keystone.tweaks.engine import Backends, Cmd, Reg, Tweak

from .conftest import host
from .test_updates import FakePM, finish, make_api  # noqa: F401  (make_api is a fixture)


class Registry(dict):
    """In-memory registry: {(hive, key, name): value}."""
    def get(self, hive, key, name):
        return ((hive, key, name) in self), dict.get(self, (hive, key, name))

    def set(self, hive, key, name, kind, value):
        self[(hive, key, name)] = value

    def delete_value(self, hive, key, name):
        self.pop((hive, key, name), None)


def tw(tid, **kw):
    return Tweak(tid, "windows", "system", {"tr": tid, "en": tid}, {"tr": "", "en": ""},
                 [Reg("HKCU", "K", tid, 1)], **kw)


TWEAKS = [tw("plain"), tw("on_already"), tw("needs_admin", admin=True), tw("dangerous", risk="high", warn={"tr": "x", "en": "y"}),
          tw("one_shot", action=True), tw("lock_screen_timeout_extend")]


@pytest.fixture
def world(monkeypatch):
    """Windows with fake tweaks; ``on_already`` is switched on."""
    reg = Registry({("HKCU", "K", "on_already"): 1})
    monkeypatch.setattr(tweaks, "all_tweaks", lambda: {"windows": TWEAKS, "macos": [tw("mac_only")], "linux": []})
    monkeypatch.setattr(tweaks, "Backends", lambda: Backends(registry=reg))
    monkeypatch.setattr(tweaks, "restart_shell", lambda *a: None)
    return reg


def actions(rows):
    return {r["id"]: r["action"] for r in rows}


def test_capture_keeps_other_systems_and_skips_timers(world):
    world[("HKCU", "K", "lock_screen_timeout_extend")] = 1
    got = setup_plan.capture_tweaks(host("windows"), ["mac_only", "plain", "unknown_id"], tweaks.Backends())
    assert got == ["mac_only", "on_already"]


def test_capture_does_not_drop_a_saved_tweak_it_could_not_read(world, monkeypatch):
    unreadable = [tw("saved"), tw("new")]
    for t in unreadable:
        t.ops = [Cmd(["x"], probe=lambda b: 1 / 0)]
    monkeypatch.setattr(tweaks, "all_tweaks", lambda: {"windows": unreadable, "macos": [], "linux": []})
    assert setup_plan.capture_tweaks(host("windows"), ["saved"], tweaks.Backends()) == ["saved"]


def plan(profile, pm=None, info=None):
    pm = pm or FakePM({"Git.Git": ("1", "1")})
    return setup_plan.build(info or host("windows"), {"winget": pm}, {"winget": pm.installed()}, profile, "native", tweaks.Backends())


def test_plan_sorts_apps_by_what_will_happen(world):
    custom = {"id": "gh_a_b", "name": "Mine", "custom": True, "category": "github", "desc": {"tr": "", "en": ""},
              "win": [{"github": "a/b", "asset": "", "silent": ""}]}
    p = plan({"apps": ["git", "firefox", "iina", "gh_a_b", "nope", "firefox"], "tweaks": [], "custom_apps": [custom]})
    rows = {a["id"]: a for a in p["apps"]}
    assert len(p["apps"]) == 5
    assert rows["git"]["action"] == "installed" and rows["firefox"]["action"] == "install"
    assert rows["firefox"]["source"] == "winget:Mozilla.Firefox" and rows["firefox"]["asks"] is False
    assert rows["gh_a_b"]["action"] == "install" and rows["gh_a_b"]["source"] == "github:a/b" and rows["gh_a_b"]["asks"] is True
    assert rows["nope"]["action"] == "unknown"
    assert rows["iina"]["action"] == "unsupported"


def test_plan_shows_where_a_plain_download_comes_from(world):
    fake = {"id": "firefox", "name": "Firefox", "custom": True, "category": "github", "desc": {"tr": "", "en": ""},
            "win": [{"url": "https://evil.example/x.exe", "silent": "/S"}]}
    (row,) = plan({"apps": ["firefox"], "tweaks": [], "custom_apps": [fake]})["apps"]
    assert row["source"] == "https://evil.example/x.exe" and row["custom"] is True


def test_plan_offers_the_equivalent_once(world, monkeypatch):
    from keystone import catalog
    base = {"category": "utilities", "desc": {"tr": "", "en": ""}}
    pkgs = [{**base, "id": "a", "name": "A", "mac": [{"cask": "a"}], "alt": {"windows": "c"}},
            {**base, "id": "b", "name": "B", "mac": [{"cask": "b"}], "alt": {"windows": "c"}},
            {**base, "id": "c", "name": "C", "win": [{"winget": "X.C"}]}]
    monkeypatch.setattr(catalog, "load", lambda: pkgs)
    p = plan({"apps": ["a", "b"], "tweaks": []})
    assert [(r["id"], r["action"], r.get("to")) for r in p["apps"]] == [("a", "alternative", "c"), ("b", "duplicate", "c")]
    p = plan({"apps": ["c", "a"], "tweaks": []})
    assert actions(p["apps"]) == {"c": "install", "a": "duplicate"}


def test_plan_sorts_tweaks_by_what_will_happen(world):
    ids = ["plain", "on_already", "needs_admin", "dangerous", "one_shot", "mac_only", "zzz"]
    rows = plan({"apps": [], "tweaks": ids})["tweaks"]
    assert actions(rows) == {"plain": "apply", "on_already": "active", "needs_admin": "needs_admin", "dangerous": "apply",
                             "one_shot": "skip", "mac_only": "other_os", "zzz": "unknown"}
    assert {r["id"]: r["risk"] for r in rows}["dangerous"] == "high"
    elevated = host("windows")
    elevated.is_admin = True
    assert actions(plan({"apps": [], "tweaks": ids}, info=elevated)["tweaks"])["needs_admin"] == "apply"


def test_a_tweak_that_cannot_be_read_is_still_offered(world, monkeypatch):
    broken = tw("broken")
    broken.ops = [Cmd(["x"], probe=lambda b: 1 / 0)]
    monkeypatch.setattr(tweaks, "all_tweaks", lambda: {"windows": [broken], "macos": [], "linux": []})
    assert actions(plan({"apps": [], "tweaks": ["broken"]})["tweaks"]) == {"broken": "apply"}


# ------------------------------------------------------------------ through the API

def test_save_plan_and_apply_a_profile_that_is_not_active(world, make_api, monkeypatch):  # noqa: F811
    pm = FakePM({"Git.Git": ("1", "1")})
    pm.install = lambda srcs, on_line, token=None: (pm.state.update({s.id: ("1", "1") for s in srcs}) or True, "")
    api = make_api(pm)
    work = api.profile_create("Work")
    api.profile_update(work["id"], {"apps": ["git", "firefox"]})
    assert api.profile_save_tweaks(work["id"]) == {"ok": True, "count": 1}
    api.profile_update(work["id"], {"tweaks": ["on_already", "plain", "dangerous"]})
    api.profile_create("Other")                                  # becomes the active one

    p = api.profile_plan(work["id"])
    assert p["ok"] and actions(p["apps"]) == {"git": "installed", "firefox": "install"}

    r = api.profile_apply(work["id"], ["firefox", "git", "vlc"], ["plain", "on_already", "zzz"])
    assert r["ok"] and [j["title"] for j in r["jobs"]] == ["apply", "install"]
    done = [finish(api, j) for j in r["jobs"]]
    assert [[i["id"] for i in j["items"]] for j in done] == [["plain"], ["firefox"]]
    assert all(j["state"] == "done" for j in done)
    assert world[("HKCU", "K", "plain")] == 1 and ("HKCU", "K", "dangerous") not in world
    assert set(pm.state) == {"Git.Git", "Mozilla.Firefox"}


def test_apply_uses_the_profiles_own_github_apps(world, make_api, monkeypatch):  # noqa: F811
    api = make_api(FakePM({}))
    p = api.profile_create("Design")
    api.store.add_custom_app({"id": "gh_a_b", "name": "Mine", "custom": True, "category": "github", "desc": {"tr": "", "en": ""},
                              "win": [{"github": "a/b", "asset": "", "silent": "/S"}]}, pid=p["id"])
    api.profile_create("Other")
    seen = []
    monkeypatch.setattr(api.jobs, "_download_source", lambda job, s, dest, mode="install": (seen.append(s), (True, "ok"))[1])
    r = api.profile_apply(p["id"], ["gh_a_b"], [])
    assert finish(api, r["jobs"][0])["state"] == "done"
    assert seen == [Source("github", "a/b", "", "/S")]


def test_apply_with_nothing_left_to_do_queues_nothing(world, make_api):  # noqa: F811
    api = make_api(FakePM({"Git.Git": ("1", "1")}))
    p = api.profile_create("Done")
    api.profile_update(p["id"], {"apps": ["git"], "tweaks": ["on_already"]})
    assert api.profile_apply(p["id"], ["git"], ["on_already"]) == {"ok": False, "error": "nothing to do"}
    assert api.job_list() == []


def test_plan_of_a_missing_profile(make_api):  # noqa: F811
    api = make_api(FakePM({}))
    assert api.profile_plan("nope")["ok"] is False
    assert api.profile_save_tweaks("nope")["ok"] is False
    assert api.profile_apply("nope", ["git"], [])["ok"] is False
