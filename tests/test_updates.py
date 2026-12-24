"""App updates and uninstall. Every package manager here is a fake or fed captured output."""
import json
import threading

import pytest

from keystone.api import Api
from keystone.core import proc
from keystone.pkg.base import CheckFailed, Outdated, PackageManager, Source
from keystone.pkg.linux import Apt, Dnf, Flatpak, Pacman, Snap, Zypper
from keystone.pkg.macos import Brew
from keystone.pkg.windows import Winget
from keystone.store import Store

from .conftest import host


def outputs(monkeypatch, table):
    """Answer proc.run from ``table``: the first key found in the command line wins."""
    calls = []

    def run(cmd, *a, **kw):
        line = " ".join(map(str, cmd))
        calls.append(line)
        for key, (code, out) in table.items():
            if key in line:
                return proc.Result(code, out)
        return proc.Result(1, "unexpected: " + line)
    monkeypatch.setattr(proc, "run", run)
    return calls


# ------------------------------------------------------------------ winget

INSTALLED = {"Git.Git": "2.55.0.5", "Microsoft.VCRedist.2015+.x64": "14.52.37025.0", "Rustlang.Rustup": "1.29.2",
             "Discord.Discord": "1.0.9", "Microsoft.VisualStudio.BuildTools.Preview": "18.1", "Mozilla.Firefox": "145.0"}


def winget(monkeypatch, table, code=0):
    m = Winget()
    monkeypatch.setattr(m, "path", lambda: "winget")

    def run(cmd, *a, **kw):
        if "export" in cmd:
            with open(cmd[cmd.index("-o") + 1], "w", encoding="utf-8") as fh:
                json.dump({"Sources": [{"SourceDetails": {"Name": "winget"},
                                        "Packages": [{"PackageIdentifier": k, "Version": v} for k, v in INSTALLED.items()]}]}, fh)
            return proc.Result(0, "")
        assert "upgrade" in cmd
        return proc.Result(code, table)
    monkeypatch.setattr(proc, "run", run)
    return m


ENGLISH = """   -
Name                                                         Id                           Version       Available     Source
---------------------------------------------------------------------------------------------------------------------------
Git                                                          Git.Git                      2.55.0.5      2.56.1.2      winget
Microsoft Visual C++ v14 Redistributable (x64) - 14.52.37025 Microsoft.VCRedist.2015+.x64 14.52.37025.0 14.52.37029.0 winget
Rustup: the Rust toolchain installer                         Rustlang.Rustup              1.29.2        1.29.3        winget
3 upgrades available.

The following packages have an upgrade available, but require explicit targeting for upgrade:
Name    Id              Version Available Source
------------------------------------------------
Discord Discord.Discord 1.0.9   1.0.12    winget
"""


def test_winget_reads_columns_one_space_apart(monkeypatch):
    got = {o.source.id: (o.name, o.installed, o.latest) for o in winget(monkeypatch, ENGLISH).outdated()}
    assert got == {
        "Git.Git": ("Git", "2.55.0.5", "2.56.1.2"),
        "Microsoft.VCRedist.2015+.x64": ("Microsoft Visual C++ v14 Redistributable (x64) - 14.52.37025", "14.52.37025.0", "14.52.37029.0"),
        "Rustlang.Rustup": ("Rustup: the Rust toolchain installer", "1.29.2", "1.29.3"),
        "Discord.Discord": ("Discord", "1.0.9", "1.0.12"),
    }


def test_winget_does_not_depend_on_the_language_or_the_source_column(monkeypatch):
    turkish = ("Ad              Kimlik          Sürüm  Kullanılabilir\n----------------------------------\n"
               "Mozilla Firefox Mozilla.Firefox < 145.0 146.0.1\n1 yükseltme kullanılabilir.\n")
    (o,) = winget(monkeypatch, turkish).outdated()
    assert (o.source.id, o.name, o.installed, o.latest) == ("Mozilla.Firefox", "Mozilla Firefox", "< 145.0", "146.0.1")


def test_winget_finds_a_truncated_id_only_when_it_is_unambiguous(monkeypatch):
    table = ("Build Tools Microsoft.VisualStudio.BuildT… 18.1 18.2 winget\n"
             "Something   M… 1 2 winget\n")
    assert [o.source.id for o in winget(monkeypatch, table).outdated()] == ["Microsoft.VisualStudio.BuildTools.Preview"]


def test_winget_check_after_a_scan_does_not_list_everything_again(monkeypatch):
    m = winget(monkeypatch, ENGLISH)
    exports = []
    real = m._export
    monkeypatch.setattr(m, "_export", lambda p: exports.append(p) or real(p))
    m.installed()
    assert len(m.outdated()) == 4 and len(exports) == 1


def test_winget_no_updates_is_an_empty_list_but_a_failed_check_is_not(monkeypatch):
    assert winget(monkeypatch, "No installed package found matching input criteria.", 0x8A150014).outdated() == []
    with pytest.raises(CheckFailed):
        winget(monkeypatch, "timeout after 180s", 124).outdated()


def test_winget_change_result_does_not_call_a_skipped_update_done():
    m = Winget()
    assert m.change_result(0) == (True, "")
    assert m.change_result(3010) == (True, "reboot")
    assert m.change_result(-1978334967) == (True, "reboot")         # 0x8A150109 as Windows reports it
    assert m.change_result(-1978335189) == (False, "not_applicable")  # 0x8A15002B
    assert m.change_result(0x8A150101) == (False, "in_use")
    assert m.change_result(0x8A15010C) == (False, "cancelled")
    assert m.change_result(1) == (False, "exit 1")


# ------------------------------------------------------------------ macOS and Linux

def test_brew_outdated(monkeypatch):
    data = {"formulae": [{"name": "git", "installed_versions": ["2.50"], "current_version": "2.51"}],
            "casks": [{"name": "firefox", "installed_versions": ["145.0"], "current_version": "146.0"}]}
    m = Brew()
    monkeypatch.setattr(m, "path", lambda: "brew")
    outputs(monkeypatch, {"brew update": (0, ""), "brew outdated": (0, "Warning: noise\n" + json.dumps(data))})
    got = m.outdated()
    assert [(o.source.kind, o.source.id, o.installed, o.latest) for o in got] == [
        ("formula", "git", "2.50", "2.51"), ("cask", "firefox", "145.0", "146.0")]
    assert [m.lists_app(o.source) for o in got] == [False, True]


@pytest.mark.parametrize("manager, table, expected", [
    (Apt(), {"apt list": (0, "Listing...\nvlc/noble-updates 3.0.21-1 amd64 [upgradable from: 3.0.20-3]\n")},
     ("vlc", "3.0.20-3", "3.0.21-1")),
    (Dnf(), {"dnf": (100, "\nvlc.x86_64    1:3.0.21-1.fc42    updates\nObsoleting Packages\nold.x86_64  1  updates\n")},
     ("vlc", "", "1:3.0.21-1.fc42")),
    (Zypper(), {"zypper": (0, "S | Repository | Name | Current Version | Available Version | Arch\n"
                              "--+------------+------+-----------------+-------------------+-------\n"
                              "v | Main       | vlc  | 3.0.20          | 3.0.21            | x86_64\n")},
     ("vlc", "3.0.20", "3.0.21")),
    (Pacman(), {"pacman -Qu": (0, "vlc 3.0.20-1 -> 3.0.21-1\nheld 1 -> 2 [ignored]\n")}, ("vlc", "3.0.20-1", "3.0.21-1")),
    (Flatpak(), {"flatpak remote-ls": (0, "org.videolan.VLC\tVLC\t3.0.21\n")}, ("org.videolan.VLC", "", "3.0.21")),
    (Snap(), {"snap refresh --list": (0, "Name  Version  Rev  Size  Publisher  Notes\nvlc   3.0.21   99   1MB   videolan   -\n")},
     ("vlc", "", "3.0.21")),
])
def test_linux_managers_report_outdated(monkeypatch, manager, table, expected):
    monkeypatch.setattr("keystone.pkg.linux.which", lambda n: None)
    outputs(monkeypatch, table)
    (o,) = manager.outdated()
    assert (o.source.id, o.installed, o.latest) == expected
    assert o.source.pm == manager.name


@pytest.mark.parametrize("manager", [Apt(), Dnf(), Zypper(), Flatpak(), Snap()])
def test_linux_check_failure_is_not_an_empty_list(monkeypatch, manager):
    outputs(monkeypatch, {"": (124, "timeout")})
    with pytest.raises(CheckFailed):
        manager.outdated()


def test_pacman_without_updates_exits_one(monkeypatch):
    monkeypatch.setattr("keystone.pkg.linux.which", lambda n: None)
    outputs(monkeypatch, {"pacman -Qu": (1, "")})
    assert Pacman().outdated() == []


def test_every_manager_can_build_an_upgrade_command():
    for m in (Apt(), Dnf(), Zypper(), Pacman(), Flatpak(), Snap()):
        cmd = m.upgrade_cmd([Source(m.name, "vlc")])
        assert cmd and "vlc" in " ".join(cmd), m.name


# ------------------------------------------------------------------ update list, change job, API

class FakePM(PackageManager):
    """A package manager whose state is a dict {id: (installed version, latest version)}."""
    name = label = "winget"

    def __init__(self, state, codes=None, fail=False):
        self.state, self.codes, self.fail, self.ran = dict(state), codes or {}, fail, []

    def available(self):
        return True

    def installed(self):
        return {k.lower() for k in self.state}

    def outdated(self):
        if self.fail:
            raise CheckFailed("offline")
        return [Outdated(Source(self.name, k), k, a, b) for k, (a, b) in self.state.items() if a != b]

    def lists_app(self, src):
        return True

    def upgrade_cmd(self, sources):
        return ["fake-upgrade", *[s.id for s in sources]]

    def uninstall_cmd(self, sources):
        return ["fake-uninstall", *[s.id for s in sources]]

    def stream(self, cmd, on_line, token=None, env=None, cwd=None):
        self.ran.append(cmd)
        code = 0
        for pid in cmd[1:]:
            c = self.codes.get(pid, 0)
            code = code or c
            if c == 0 and cmd[0] == "fake-upgrade":
                self.state[pid] = (self.state[pid][1],) * 2
            elif c == 0:
                self.state.pop(pid)
        return code


@pytest.fixture
def make_api(tmp_path, monkeypatch, fake_home):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))

    def build(pm):
        api = Api(Store(tmp_path / "cfg" / "keystone.json"))
        api.info = api.jobs.info = host("windows")
        api._managers = api.jobs.managers_fn = lambda: {pm.name: pm}
        api._installed = {pm.name: pm.installed()}
        monkeypatch.setattr(proc, "stream", pm.stream)
        return api
    return build


def finish(api, snap):
    """Wait for a job and return its final snapshot."""
    assert "id" in snap, snap
    done = threading.Event()
    api.subscribe(lambda ev: done.set() if ev["type"] == "job" and ev["job"]["id"] == snap["id"] and ev["job"]["ended"] else None)
    job = api.jobs.jobs[snap["id"]]
    assert job.ended or done.wait(20)
    return job.snapshot()


VC64, VC86 = "Microsoft.VCRedist.2015+.x64", "Microsoft.VCRedist.2015+.x86"


def test_update_list_names_catalogue_apps_and_keeps_the_others(make_api):
    api = make_api(FakePM({"Git.Git": ("1", "2"), "Rustlang.Rustup": ("1", "2"), "Mozilla.Firefox": ("5", "5"),
                           VC64: ("1", "2"), VC86: ("1", "2")}))
    api._find_updates()
    st = api.updates_status()
    assert st["state"] == "ready" and st["checked"] and not st["failed"]
    by = {e["id"]: e for e in st["items"]}
    assert set(by) == {"git", "vcredist_aio", "winget:Rustlang.Rustup"}
    assert (by["git"]["name"], by["git"]["installed"], by["git"]["latest"], by["git"]["outside"]) == ("Git", "1", "2", False)
    assert by["vcredist_aio"]["packages"] == [f"winget:{VC64}", f"winget:{VC86}"]
    assert by["winget:Rustlang.Rustup"]["outside"] is True
    json.dumps(st)      # must be safe to hand to the interface


def test_libraries_outside_the_catalogue_are_not_listed(make_api, monkeypatch):
    pm = FakePM({"Git.Git": ("1", "2"), "libfoo": ("1", "2")})
    monkeypatch.setattr(pm, "lists_app", lambda src: False)
    api = make_api(pm)
    api._find_updates()
    assert [e["id"] for e in api.updates_status()["items"]] == ["git"]


def test_a_failed_check_is_an_error_and_keeps_the_last_list(make_api):
    pm = FakePM({"Git.Git": ("1", "2")})
    api = make_api(pm)
    api._find_updates()
    pm.fail = True
    api._find_updates()
    st = api.updates_status()
    assert st["state"] == "error" and st["failed"] == ["winget"] and [e["id"] for e in st["items"]] == ["git"]


def test_an_unexpected_error_does_not_leave_the_check_running_forever(make_api, monkeypatch):
    api = make_api(FakePM({"Git.Git": ("1", "2")}))
    monkeypatch.setattr("keystone.updates.collect", lambda *a: 1 / 0)
    api._find_updates()
    assert api.updates_status()["state"] == "error"


def test_no_package_manager_is_not_up_to_date(make_api):
    api = make_api(FakePM({}))
    api._managers = lambda: {}
    api._find_updates()
    assert api.updates_status()["state"] == "error"


def test_upgrade_uses_the_installed_source_not_the_first_one(make_api):
    pm = FakePM({VC64: ("1", "2"), "Rustlang.Rustup": ("1", "2")})
    api = make_api(pm)
    api._find_updates()
    j = finish(api, api.updates_install(["vcredist_aio", "winget:Rustlang.Rustup"]))
    assert (j["title"], j["state"]) == ("upgrade", "done")
    assert pm.ran == [["fake-upgrade", VC64], ["fake-upgrade", "Rustlang.Rustup"]]


def test_only_updates_that_were_found_can_be_installed(make_api):
    pm = FakePM({"Git.Git": ("1", "2")})
    api = make_api(pm)
    api._find_updates()
    assert api.updates_install(["winget:Evil.App", "firefox", "--all"])["ok"] is False
    assert pm.ran == []


def test_failed_upgrade_says_why_and_stays_in_the_list(make_api, monkeypatch):
    pm = FakePM({"Git.Git": ("1", "2"), "Mozilla.Firefox": ("5", "6")}, codes={"Mozilla.Firefox": 0x8A150101})
    pm.change_result = Winget().change_result
    api = make_api(pm)
    api._find_updates()
    monkeypatch.setattr(api, "scan", lambda force=False: {})
    j = finish(api, api.updates_install(["git", "firefox"]))
    assert {i["id"]: (i["state"], i["note"]) for i in j["items"]}["firefox"] == ("failed", "in_use")
    for _ in range(100):
        if [e["id"] for e in api.updates_status()["items"]] == ["firefox"]:
            break
        threading.Event().wait(0.02)
    assert [e["id"] for e in api.updates_status()["items"]] == ["firefox"]


def test_an_app_already_being_updated_is_not_queued_twice(make_api, monkeypatch):
    pm = FakePM({"Git.Git": ("1", "2")})
    api = make_api(pm)
    api._find_updates()
    gate = threading.Event()
    real = pm.stream
    monkeypatch.setattr(proc, "stream", lambda *a, **kw: (gate.wait(10), real(*a, **kw))[1])
    first = api.updates_install(["git"])
    assert api.updates_install(["git"])["ok"] is False
    gate.set()
    finish(api, first)
    assert len(pm.ran) == 1


def test_batch_managers_upgrade_in_one_command_and_report_each_app(make_api):
    pm = FakePM({"Git.Git": ("1", "2"), "Mozilla.Firefox": ("5", "6")}, codes={"Mozilla.Firefox": 1})
    pm.batch = True
    api = make_api(pm)
    api._find_updates()
    j = finish(api, api.updates_install(["git", "firefox"]))
    assert pm.ran == [["fake-upgrade", "Mozilla.Firefox", "Git.Git"]] or pm.ran == [["fake-upgrade", "Git.Git", "Mozilla.Firefox"]]
    assert {i["id"]: i["state"] for i in j["items"]} == {"git": "done", "firefox": "failed"}


def test_uninstall_removes_every_installed_source_and_only_those(make_api):
    pm = FakePM({VC64: ("1", "1"), VC86: ("1", "1"), "Git.Git": ("1", "1")})
    api = make_api(pm)
    plan = api.uninstall_plan("vcredist_aio")
    assert plan["ok"] and plan["packages"] == [f"winget:{VC64}", f"winget:{VC86}"]
    j = finish(api, api.uninstall("vcredist_aio"))
    assert (j["title"], j["state"]) == ("uninstall", "done")
    assert pm.ran == [["fake-uninstall", VC64], ["fake-uninstall", VC86]] and set(pm.state) == {"Git.Git"}


def test_uninstall_refuses_what_is_not_installed(make_api):
    api = make_api(FakePM({"Git.Git": ("1", "1")}))
    for pid in ("firefox", "nope", "winget:Git.Git"):
        assert api.uninstall_plan(pid)["ok"] is False and api.uninstall(pid)["ok"] is False


def test_an_uninstaller_that_left_the_app_behind_is_a_failure(make_api, monkeypatch):
    pm = FakePM({"Git.Git": ("1", "1")})
    api = make_api(pm)
    monkeypatch.setattr(proc, "stream", lambda *a, **kw: 0)       # reports success, removes nothing
    j = finish(api, api.uninstall("git"))
    assert (j["items"][0]["state"], j["items"][0]["note"]) == ("failed", "still_installed")


def test_install_job_no_longer_takes_change_modes(make_api):
    api = make_api(FakePM({}))
    with pytest.raises(KeyError):
        api.install(["git"], "uninstall")
