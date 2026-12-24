"""The command line parts that go through the job queue."""
from keystone import __main__ as cli

from .test_setup_plan import world  # noqa: F401
from .test_updates import FakePM, make_api  # noqa: F401


def run(monkeypatch, api, *argv):
    monkeypatch.setattr("keystone.api.Api", lambda *a, **kw: api)
    return cli.main(list(argv))


def test_update_lists_then_installs(make_api, monkeypatch, capsys):  # noqa: F811
    pm = FakePM({"Git.Git": ("1", "2"), "Mozilla.Firefox": ("5", "6")})
    api = make_api(pm)
    assert run(monkeypatch, api, "update") == 0
    assert "git" in capsys.readouterr().out and pm.ran == []
    assert run(monkeypatch, api, "update", "git") == 0
    assert pm.ran == [["fake-upgrade", "Git.Git"]]
    assert run(monkeypatch, api, "update", "--all") == 0
    assert pm.ran[1:] == [["fake-upgrade", "Mozilla.Firefox"]]
    assert run(monkeypatch, api, "update", "--all") == 1        # nothing left


def test_update_exit_code_tells_when_one_of_them_failed(make_api, monkeypatch):  # noqa: F811
    api = make_api(FakePM({"Git.Git": ("1", "2"), "Mozilla.Firefox": ("5", "6")}, codes={"Mozilla.Firefox": 1}))
    assert run(monkeypatch, api, "update", "--all") == 1


def test_update_reports_a_failed_check(make_api, monkeypatch, capsys):  # noqa: F811
    assert run(monkeypatch, make_api(FakePM({}, fail=True)), "update") == 1
    assert "could not check: winget" in capsys.readouterr().err


def test_profile_apply_skips_risky_tweaks_and_plan_changes_nothing(world, make_api, monkeypatch, capsys):  # noqa: F811
    api = make_api(FakePM({"Git.Git": ("1", "1")}))
    p = api.profile_create("Work")
    api.profile_update(p["id"], {"apps": ["git"], "tweaks": ["plain", "dangerous"]})
    assert run(monkeypatch, api, "profile", "work", "apply", "--plan") == 0
    assert "risky, skipped dangerous" in capsys.readouterr().out and ("HKCU", "K", "plain") not in world
    assert run(monkeypatch, api, "profile", "work", "apply") == 0
    assert world[("HKCU", "K", "plain")] == 1 and ("HKCU", "K", "dangerous") not in world
