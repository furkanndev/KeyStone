"""A backup must survive the format it is made for, and must not lose apps without saying so."""
import json

import pytest

from keystone import backup
from keystone.api import Api
from keystone.backup.base import Ctx
from keystone.backup.items.system import Apps
from keystone.core import paths, proc
from keystone.core.proc import CancelToken, Result
from keystone.pkg.base import Source
from keystone.pkg.linux import Flatpak, Snap
from keystone.pkg.macos import Brew
from keystone.pkg.windows import Winget
from keystone.store import Store

from .conftest import host


# ------------------------------------------------------------------ the disk that gets formatted

@pytest.mark.parametrize("folder,erased", [
    (r"C:\Users\me\KeyStone-Backups", True), (r"c:\x", True), (r"D:\Backups", False), (r"\\nas\share\b", False)])
def test_windows_system_drive_is_recognised(folder, erased):
    assert paths.windows_system_drive(folder, "C:") is erased


def test_a_folder_that_does_not_exist_yet_is_judged_by_its_parent(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "home", lambda: tmp_path)
    monkeypatch.setattr(paths.sys, "platform", "linux")
    assert paths.on_system_disk(tmp_path / "not" / "there" / "yet") is True


def test_api_tells_the_interface_about_the_target(tmp_path, monkeypatch):
    api = Api(Store(tmp_path / "keystone.json"))
    monkeypatch.setattr(paths, "on_system_disk", lambda p: "usb" not in str(p))
    assert api.backup_target(str(tmp_path / "x"))["system_disk"] is True
    assert api.backup_target(str(tmp_path / "usb"))["system_disk"] is False
    assert api.backup_target("")["path"] == str(api.store.backup_dir())


# ------------------------------------------------------------------ apps outside the catalogue

class FakeWinget(Winget):
    ids = {"git.git": "Git.Git", "acme.oddtool": "Acme.OddTool"}

    def path(self):
        return "winget"

    def installed(self):
        self._listed = (0.0, self.ids, {"winget"})
        return set(self.ids)


def _apps_backup(tmp_path, monkeypatch, mgrs, info):
    from keystone.backup.items import system
    monkeypatch.setattr(system, "managers_for", lambda i, *a: mgrs)
    d = tmp_path / "apps"
    d.mkdir()
    ctx = Ctx(d, info, lambda s: None, CancelToken(), options={"lang": "en"}, item="apps")
    return ctx, Apps().backup(ctx)


def test_backup_keeps_apps_the_catalogue_does_not_know(tmp_path, monkeypatch):
    ctx, meta = _apps_backup(tmp_path, monkeypatch, {"winget": FakeWinget()}, host("windows"))
    data = json.loads((ctx.dir / "packages.json").read_text(encoding="utf-8"))
    assert "git" in data["catalog"]
    assert data["extra"] == [{"pm": "winget", "id": "Acme.OddTool", "kind": ""}]       # winget needs the exact case
    assert meta["extra"] == 1


def test_restore_queues_them_on_the_same_system(tmp_path, monkeypatch):
    ctx, _ = _apps_backup(tmp_path, monkeypatch, {"winget": FakeWinget()}, host("windows"))
    Apps().restore(ctx, {})
    assert ctx.options["followups"]["install_extra"] == [{"pm": "winget", "id": "Acme.OddTool", "kind": ""}]


def test_another_system_lists_them_as_not_possible():
    data = {"extra": [{"pm": "winget", "id": "Acme.OddTool", "kind": ""}]}
    assert backup.extra_plan(data, {"flatpak": Flatpak()}) == [
        {"pm": "winget", "id": "Acme.OddTool", "kind": "", "action": "skip", "part": False}]


@pytest.mark.parametrize("pkg,part", [("Microsoft.VCRedist.2010.x64", True), ("Microsoft.UI.Xaml.2.8", True), ("Microsoft.AppInstaller", True),
                                      ("Microsoft.WindowsAppRuntime.1.8", True), ("Microsoft.WSL", False), ("Rustlang.Rustup", False)])
def test_runtimes_are_told_apart_from_apps(pkg, part):
    (row,) = backup.extra_plan({"extra": [{"pm": "winget", "id": pkg}]}, {"winget": FakeWinget()})
    assert row["part"] is part


def test_backups_made_before_this_still_name_what_will_be_missing():
    data = {"catalog": ["git"], "managers": {"winget": ["git.git", "acme.oddtool"], "apt": ["libc6"]}}
    rows = backup.extra_plan(data, {"winget": FakeWinget()})
    assert [(r["id"], r["action"]) for r in rows] == [("acme.oddtool", "skip")]


@pytest.mark.parametrize("extra,wanted", [(None, ["Acme.OddTool"]), (["winget:Microsoft.WSL"], ["Microsoft.WSL"]),
                                          (["winget:Microsoft.UI.Xaml.2.8"], ["Microsoft.UI.Xaml.2.8"])])
def test_restore_job_installs_the_chosen_other_apps(tmp_path, monkeypatch, extra, wanted):
    from keystone.jobs import JobManager
    mgr = FakeWinget()
    ran = []
    monkeypatch.setattr(mgr, "install", lambda srcs, log, token=None: (ran.append(srcs[0].id) or True, ""))
    jm = JobManager(host("windows"), lambda: {"winget": mgr}, lambda: {"lang": "en"})
    monkeypatch.setattr("keystone.jobs.backup_mod.restore", lambda *a, **k: {"items": {}, "followups": {
        "install": ["git"], "install_extra": [{"pm": "winget", "id": "Acme.OddTool", "kind": ""},
                            {"pm": "winget", "id": "Microsoft.UI.Xaml.2.8", "kind": ""}, {"pm": "winget", "id": "Microsoft.WSL", "kind": ""}]}})
    if extra is None:
        wanted = ["Acme.OddTool", "Microsoft.WSL"]          # everything but runtimes
    jm.restore("x", None, ["apps"], extra)
    import time
    end = time.monotonic() + 5
    while time.monotonic() < end and not (len(jm.jobs) == 3 and all(j.ended for j in jm.jobs.values())):
        time.sleep(0.01)
    assert ran == ["Git.Git", *wanted]


def test_managers_name_apps_but_not_libraries(monkeypatch):
    out = {"flatpak": "org.Foo.Bar\n", "snap": "Name Version Rev Tracking Publisher Notes\ncore22 1 1 x y base\ncode 1 1 x y classic\n"}
    monkeypatch.setattr(proc, "run", lambda cmd, **k: Result(0, out[cmd[0]]))
    assert Flatpak().user_apps(set()) == [Source("flatpak", "org.Foo.Bar")]
    assert Snap().user_apps(set()) == [Source("snap", "code", "classic")]
    assert Brew().user_apps({"cask:rare", "formula:openssl"}) == [Source("brew", "rare", "cask")]
