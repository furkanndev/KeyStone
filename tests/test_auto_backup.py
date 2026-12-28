"""Automatic backups: only when due, never with secrets (there is no one to type a password), never at the cost of others."""
import time

import pytest

from keystone.api import Api
from keystone.backup import archive
from keystone.store import Store

from .conftest import host

DAY = 86400


@pytest.fixture
def api(tmp_path, fake_home, monkeypatch):
    a = Api(Store(tmp_path / "cfg" / "keystone.json"))
    a.info = a.jobs.info = host()
    (tmp_path / "out").mkdir()
    a.store.set_settings(backup_dir=str(tmp_path / "out"), backup_every=7)
    a.store.update(a.store.active()["id"], backup=["git_ssh"])
    return a


def finish(api, snap):
    end = time.monotonic() + 20
    while not api.jobs.jobs[snap["id"]].ended and time.monotonic() < end:
        time.sleep(0.01)
    return api.jobs.jobs[snap["id"]]


def test_runs_when_due_and_leaves_secrets_out(api, tmp_path):
    job = finish(api, api._auto_backup())
    assert job.state == "done"
    (f,) = (tmp_path / "out" / "auto").glob("*.ksbak")
    m = archive.peek(f)
    assert {"browsers", "fonts"} <= set(m["items"]) <= Api.AUTO_ITEMS and m["encrypted"] is False


def test_items_that_can_hold_secrets_are_not_on_the_list():
    from keystone.backup.items import BY_ID
    assert Api.AUTO_ITEMS <= set(BY_ID)
    assert not [i for i in Api.AUTO_ITEMS if BY_ID[i].sensitive]
    # stream keys, API keys in settings.json, tokens in profiles and commands, whatever is in the user's folders
    assert not Api.AUTO_ITEMS & {"obs", "editors", "jetbrains", "terminals", "shell", "env", "app_configs", "app_settings",
                                 "scheduled_tasks", "network", "custom_paths", "user_folders", "downloads"}


def test_not_again_until_the_interval_has_passed(api):
    finish(api, api._auto_backup())
    assert api._auto_backup() is None
    api.store.set_settings(backup_auto_last=int(time.time()) - 7 * DAY - 1)
    assert api._auto_backup() is not None


def test_off_by_default(tmp_path, fake_home):
    assert Api(Store(tmp_path / "k.json"))._auto_backup() is None


def test_waits_for_an_unplugged_disk(api, tmp_path):
    api.store.set_settings(backup_dir=str(tmp_path / "usb-not-here"))
    assert api._auto_backup() is None
    assert not (tmp_path / "usb-not-here").exists() and api.store.settings["backup_auto_last"] == 0


def test_waits_while_something_else_runs(api, monkeypatch):
    from keystone.jobs import Job
    busy = Job("install", "install", [])
    busy.state = "running"
    api.jobs.jobs["x"] = busy
    assert api._auto_backup() is None


def test_never_removes_the_users_own_backups(api, tmp_path):
    mine = tmp_path / "out" / "2020-01-01_0000_pc.ksbak"
    mine.write_bytes(b"x")
    api.store.set_settings(backup_keep=1)
    for _ in range(2):
        api.store.set_settings(backup_auto_last=0)
        finish(api, api._auto_backup())
    assert mine.exists()


def test_a_failed_run_is_tried_again(api, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr("keystone.jobs.backup_mod.backup", boom)
    assert finish(api, api._auto_backup()).state == "failed"
    assert api.store.settings["backup_auto_last"] == 0


def test_automatic_backups_show_up_in_the_list(api):
    finish(api, api._auto_backup())
    (b,) = api.list_backups()
    assert b["auto"] is True
