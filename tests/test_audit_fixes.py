"""Bugs found by reading the code end to end, each pinned down by what went wrong for the user."""
import json
import os
import re
import time
from pathlib import Path

import pytest

from keystone import jobs, updater
from keystone.api import Api
from keystone.backup import archive, base
from keystone.backup.base import Ctx
from keystone.backup.items import more, wifi
from keystone.backup.items.extra import prune_old_backups
from keystone.core import proc
from keystone.core.proc import CancelToken, Result
from keystone.pkg.base import Source
from keystone.pkg.linux import Apt, Flatpak, Snap
from keystone.pkg.windows import Winget
from keystone.store import Store
from keystone.tweaks.engine import Backends
from keystone.tweaks import windows as win

from .conftest import host

ROOT = Path(__file__).resolve().parent.parent


def ctx(d, info=None):
    logs = []
    c = Ctx(d, info or host(), logs.append, CancelToken(), options={"lang": "en"})
    c.logs = logs
    return c


def wait(jm):
    end = time.monotonic() + 5
    while time.monotonic() < end and not all(j.ended for j in jm.jobs.values()):
        time.sleep(0.01)


# ---------------------------------------------------------------- the user's files

def test_downloading_setups_keeps_the_users_yaml_files(tmp_path, monkeypatch):
    (tmp_path / "docker-compose.yaml").write_text("mine")
    m = Winget()
    monkeypatch.setattr(m, "path", lambda: "winget")

    def stream(cmd, *a, **k):
        (tmp_path / "Git.Git_2.yaml").write_text("manifest")
        return 0
    monkeypatch.setattr(proc, "stream", stream)
    jm = jobs.JobManager(host("windows"), dict, dict)
    ok, _ = jm._one(jobs.Job("install", "download", []), "git", Source("winget", "Git.Git"), "download", str(tmp_path), {"winget": m})
    assert ok and sorted(f.name for f in tmp_path.iterdir()) == ["docker-compose.yaml"]


def test_starting_after_an_update_keeps_originals_saved_by_a_restore(tmp_path, monkeypatch):
    exe = tmp_path / "KeyStone-3.2.10.exe"
    for n in ("KeyStone-3.2.10.exe", "KeyStone-3.2.9.exe.keystone-old", "notes.txt.keystone-old", "tool.exe.keystone-old",
              "Renamed.exe" + updater.OLD_SUFFIX):
        (tmp_path / n).write_text("x")
    monkeypatch.setattr(updater, "exe_path", lambda: exe)
    updater.cleanup_old()
    assert sorted(f.name for f in tmp_path.iterdir()) == ["KeyStone-3.2.10.exe", "notes.txt.keystone-old", "tool.exe.keystone-old"]


@pytest.mark.parametrize("content", ["{broken", "[]", '{"settings": []}'])
def test_a_damaged_settings_file_is_kept_aside(tmp_path, content):
    f = tmp_path / "keystone.json"
    f.write_text(content)
    s = Store(f)
    assert s.active() and s.settings["lang"]
    assert [x.read_text() for x in tmp_path.glob("keystone.damaged-*.json")] == [content]


def test_old_backups_of_another_computer_are_not_cleaned_up(tmp_path):
    for i, h in enumerate(("laptop", "pc", "pc")):
        f = tmp_path / f"2026-01-0{i + 1}_1000_{h}.ksbak"
        f.write_text("x")
        os.utime(f, (i, i))
    assert prune_old_backups(tmp_path, 1, lambda s: None, "en", "pc") == 1
    assert sorted(f.name for f in tmp_path.iterdir()) == ["2026-01-01_1000_laptop.ksbak", "2026-01-03_1000_pc.ksbak"]


# ---------------------------------------------------------------- installs

def test_one_unknown_package_does_not_fail_the_whole_batch(monkeypatch):
    m, have = Apt(), set()

    def install(srcs, log, token=None):
        if any(s.id == "vlc" for s in srcs):
            return False, "exit 100"            # apt: Unable to locate package
        have.update(s.id for s in srcs)
        return True, ""
    monkeypatch.setattr(m, "install", install)
    monkeypatch.setattr(m, "installed", lambda: set(have))
    each = []

    def one_by_one(srcs, log, token=None):
        each.append([s.id for s in srcs])
        have.update(s.id for s in srcs if s.id != "vlc")
        return False, "exit 100"
    monkeypatch.setattr(m, "install_each", one_by_one)
    jm = jobs.JobManager(host("linux"), lambda: {"apt": m}, dict)
    j = jm.jobs[jm.install(["git", "vlc"])["id"]]
    wait(jm)
    assert {k: v["state"] for k, v in j.items.items()} == {"git": "done", "vlc": "failed"}
    assert each == [["git", "vlc"]]             # one command, so one more password prompt at most


def test_a_batch_that_worked_is_not_repeated(monkeypatch):
    m, ran = Apt(), []
    monkeypatch.setattr(m, "install", lambda srcs, log, token=None: (ran.append(len(srcs)) or True, ""))
    monkeypatch.setattr(m, "install_each", lambda *a, **k: ran.append("each"))
    monkeypatch.setattr(m, "installed", lambda: set())             # e.g. the list could not be read
    jm = jobs.JobManager(host("linux"), lambda: {"apt": m}, dict)
    jm.install(["git", "vlc"])
    wait(jm)
    assert ran == [2]


def test_installing_one_by_one_is_a_single_elevated_command(monkeypatch):
    seen = []
    monkeypatch.setattr(proc, "elevate", lambda cmd: ["SUDO", *cmd])
    monkeypatch.setattr(proc, "elevated_env", dict)
    monkeypatch.setattr(proc, "stream", lambda cmd, *a, **k: seen.append(cmd) or 0)
    from keystone.pkg.linux import Dnf
    Dnf().install_each([Source("dnf", "git"), Source("dnf", "a;b")], lambda s: None)
    (cmd,) = seen
    assert cmd[:3] == ["SUDO", "sh", "-c"] and cmd[3] == "dnf install -y git; dnf install -y 'a;b'"


@pytest.mark.parametrize("ids,wanted", [([], []), (["fonts"], ["fonts"]), (None, None)])
def test_nothing_ticked_restores_nothing(monkeypatch, ids, wanted):
    from keystone.backup.items import BY_ID
    got = []
    monkeypatch.setattr(jobs.backup_mod, "restore", lambda info, path, pw, i, *a: got.append(i) or {})
    jm = jobs.JobManager(host("linux"), dict, dict)
    jm.restore("x", None, ids)
    wait(jm)
    assert got == [list(BY_ID) if wanted is None else wanted]


def test_a_declined_password_is_asked_once(monkeypatch):
    m, asked = Snap(), []
    monkeypatch.setattr(m, "install", lambda srcs, log, token=None: (asked.append(1) and False, "auth"))
    apps = [{"id": i, "name": i, "linux": {"snap": i}} for i in ("a", "b", "c")]
    jm = jobs.JobManager(host("linux"), lambda: {"snap": m}, dict)
    j = jm.jobs[jm.install(["a", "b", "c"], custom=apps)["id"]]
    wait(jm)
    assert len(asked) == 1 and {v["note"] for v in j.items.values()} == {"auth"}


def test_setups_run_from_a_folder_with_an_apostrophe(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(proc, "stream", lambda cmd, *a, **k: seen.append(cmd[-1]) or 0)
    jm = jobs.JobManager(host("windows"), dict, dict)
    p = tmp_path / "O'Brien.exe"
    p.write_text("x")
    jm._run_silent(jobs.Job("install", "install", []), Source("url", "https://x/y.exe", "", "/S"), str(p))
    assert "O''Brien.exe'" in seen[0]


def test_exported_script_keeps_the_options_an_app_needs(tmp_path, monkeypatch):
    api = Api(Store(tmp_path / "k.json"))
    api.info = host("linux")
    monkeypatch.setattr(api, "_managers", lambda: {"snap": Snap(), "flatpak": Flatpak()})
    monkeypatch.setattr(api.store, "custom_apps", lambda pid=None: [{"id": "c", "name": "c", "linux": {"snap": "code --classic"}}])
    assert "sudo snap install code --classic" in api.export_script(["c"])["text"]


def test_adding_a_github_app_does_not_touch_the_programs_own_files(tmp_path, monkeypatch, fake_home):
    import io
    api = Api(Store(tmp_path / "k.json"))
    monkeypatch.setattr("keystone.core.paths.resource", lambda *p: tmp_path.joinpath("bundle", *p))
    monkeypatch.setattr("keystone.api.github.repo_info", lambda *a, **k: {"ok": False})

    class R(io.BytesIO):
        headers = {"Content-Type": "image/png"}
    monkeypatch.setattr("keystone.api.urllib.request.urlopen", lambda *a, **k: R(b"img"))
    r = api.add_github_app("a/b", name="B", desc="d", icon_url="https://x/i.png")
    assert r["app"]["icon_url"].startswith("data:image/png")
    shipped = tmp_path / "bundle/ui/assets/apps/gh_a_b.png"
    assert not shipped.exists()
    shipped.parent.mkdir(parents=True)
    shipped.write_text("shipped with KeyStone")
    api.remove_custom_app("gh_a_b")
    assert shipped.exists()


# ---------------------------------------------------------------- backups

def _stage(tmp_path):
    s = tmp_path / "stage"
    s.mkdir()
    archive.write_manifest(s, {}, {})
    return s


def test_a_file_dated_before_1980_does_not_fail_the_backup(tmp_path):
    s = _stage(tmp_path)
    (s / "old.txt").write_text("x")
    os.utime(s / "old.txt", (0, 0))
    d, _ = archive.unpack(archive.pack(s, tmp_path / "b.ksbak"))
    assert (d / "old.txt").read_text() == "x"


def test_an_encrypted_backup_never_writes_plain_data_to_the_target(tmp_path, monkeypatch):
    out, seen = tmp_path / "usb", []
    real = archive.crypto.encrypt_stream

    def spy(src, dst, pw):
        seen.extend(f.name for f in out.iterdir())
        real(src, dst, pw)
    monkeypatch.setattr(archive.crypto, "encrypt_stream", spy)
    archive.pack(_stage(tmp_path), out / "b.ksbak", "pw")
    assert not [n for n in seen if n.endswith(".zip")]
    assert [f.name for f in out.iterdir()] == ["b.ksbak"]


def test_a_failed_backup_leaves_nothing_behind(tmp_path, monkeypatch):
    def boom(*a):
        raise OSError("disk full")
    monkeypatch.setattr(archive.crypto, "encrypt_stream", boom)
    with pytest.raises(OSError):
        archive.pack(_stage(tmp_path), tmp_path / "usb" / "b.ksbak", "pw")
    assert list((tmp_path / "usb").iterdir()) == []


def test_two_backups_in_one_minute_are_both_kept(tmp_path, fake_home):
    from keystone import backup
    run = lambda: backup.backup(host(), ["fonts"], tmp_path / "o", None, lambda s: None, lambda *a: None, CancelToken(), "en")  # noqa: E731
    a, b = run()["path"], run()["path"]
    assert a != b and os.path.exists(a) and os.path.exists(b)


class Tree(more.TreeItem):
    skip_dirs = ("logs",)

    def __init__(self, where):
        self.where = where

    def locations(self, info):
        return {"t": self.where}


def test_a_changed_file_of_the_same_size_is_restored(tmp_path):
    live = tmp_path / "live"
    live.mkdir()
    (live / "a.ini").write_text("on=1")
    (tmp_path / "bk").mkdir()
    c = ctx(tmp_path / "bk")
    meta = Tree(live).backup(c)
    (live / "a.ini").write_text("on=0")
    Tree(live).restore(c, meta)
    assert (live / "a.ini").read_text() == "on=1"


def test_one_locked_file_does_not_stop_the_restore(tmp_path, monkeypatch):
    live = tmp_path / "live"
    live.mkdir()
    for n in "abc":
        (live / n).write_text("1")
    (tmp_path / "bk").mkdir()
    c = ctx(tmp_path / "bk")
    meta = Tree(live).backup(c)
    for n in "abc":
        (live / n).write_text("2")
    real = base.restore_file

    def locked(src, dst, private=False):
        if dst.name == "b":
            raise PermissionError("in use")
        return real(src, dst, private)
    monkeypatch.setattr(more, "restore_file", locked)
    r = Tree(live).restore(c, meta)
    assert (live / "a").read_text() + (live / "c").read_text() == "11"
    assert r["failed"] == 1 and any("1 " in ln and "could not" in ln for ln in c.logs)


def test_the_name_of_a_parent_folder_does_not_exclude_everything(tmp_path):
    live = tmp_path / "logs" / "app"
    (live / "logs").mkdir(parents=True)
    (live / "a").write_text("x")
    (live / "logs" / "l").write_text("x")
    (tmp_path / "bk").mkdir()
    c = ctx(tmp_path / "bk")
    Tree(live).backup(c)
    assert [f.name for f in (tmp_path / "bk").rglob("*") if f.is_file()] == ["a"]


def test_big_files_are_compared_without_loading_them(tmp_path, monkeypatch):
    (tmp_path / "a").write_bytes(b"x" * 10)
    (tmp_path / "b").write_bytes(b"x" * 10)
    monkeypatch.setattr(Path, "read_bytes", lambda self: pytest.fail("whole file read into memory"))
    assert base.restore_file(tmp_path / "a", tmp_path / "b") is False


XML = ('<?xml version="1.0"?><WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1"><name>Home</name><SSIDConfig><SSID>'
       '<name>Home</name></SSID></SSIDConfig><MSM><security><authEncryption><authentication>WPA2PSK</authentication></authEncryption>'
       '<sharedKey><protected>{}</protected><keyMaterial>01000000D08C</keyMaterial></sharedKey></security></MSM></WLANProfile>')


def test_a_wifi_key_windows_kept_encrypted_is_not_taken_for_the_password():
    assert wifi.parse_windows_xml(XML.format("true"))["key"] == ""
    assert wifi.parse_windows_xml(XML.format("false"))["key"] == "01000000D08C"


def test_wifi_backup_says_which_passwords_are_missing(tmp_path, monkeypatch):
    def run(cmd, **k):
        (tmp_path / "windows-xml" / "h.xml").write_text(XML.format("true"))
        return Result(0, "")
    monkeypatch.setattr(proc, "run", run)
    c = ctx(tmp_path, host("windows"))
    meta = wifi.Wifi().backup(c)
    assert meta["missing"] == 1 and any("administrator" in ln for ln in c.logs)


def test_opera_bookmarks_go_where_this_opera_keeps_them(tmp_path, monkeypatch):
    from keystone.backup.items import browsers
    marks = {"roots": {"bookmark_bar": {"type": "folder", "children": [{"type": "url", "name": "a", "url": "https://a"}]}}}
    (tmp_path / "bk").mkdir()
    (tmp_path / "bk" / "B").write_text(json.dumps(marks))
    (tmp_path / "bk" / "bookmarks.html").write_text("")
    monkeypatch.setattr(browsers.paths, "desktop_dir", lambda: tmp_path)
    for bid, sub in (("opera", "Default"), ("opera_gx", "")):
        prof = tmp_path / bid
        (prof / sub).mkdir(parents=True)
        monkeypatch.setattr(browsers, "_expand", lambda d, prof=prof: prof)
        browsers.Browsers().restore(ctx(tmp_path / "bk", host("windows")), {"profiles": [{"browser": bid, "profile": "Default", "file": "B"}]})
        assert (prof / sub / "Bookmarks").exists(), bid


# ---------------------------------------------------------------- tweaks, versions

def test_store_apps_are_not_called_removed_when_windows_does_not_answer():
    win._appx_forget()
    b = Backends(run=lambda *a, **k: Result(124, "timeout"))
    assert win.Appx(["Microsoft.Copilot"]).check(b) is None
    win._appx_forget()


def test_every_place_names_the_same_version():
    from keystone import __version__
    assert re.search(r'^version = "(.+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)[1] == __version__
    assert set(re.findall(r"\?v=([\d.]+)", (ROOT / "keystone/ui/index.html").read_text(encoding="utf-8"))) == {__version__}


# ---------------------------------------------------------------- catalogue

def test_no_app_installs_another_app():
    from keystone import catalog
    owner = {}
    for p in catalog.load():
        seen = [s["winget"].lower() for s in p.get("win") or [] if "winget" in s]
        assert len(seen) == len(set(seen)), p["id"]
        for w in seen:
            owner.setdefault(w, []).append(p["id"])
    shared = {w: ids for w, ids in owner.items() if len(ids) > 1}
    assert shared.pop("idrix.veracrypt", None) is None and shared == {}


def test_profiles_and_backups_follow_a_replaced_entry(tmp_path):
    from keystone import catalog
    (tmp_path / "k.json").write_text(json.dumps({"profiles": [{"id": "p", "name": "P", "apps": ["open_hardware_monitor", "libre_hardware_monitor", "git"]}]}))
    assert Store(tmp_path / "k.json").active()["apps"] == ["libre_hardware_monitor", "git"]
    (row,) = catalog.map_for_restore(["open_hardware_monitor"], host("windows"), {"winget": Winget()})
    assert row["to"] == "libre_hardware_monitor"
    assert set(catalog.RENAMED.values()) <= set(catalog.by_id())


def test_hardware_tests_are_there():
    from keystone import catalog
    cat = catalog.by_id()
    for i in ("occt", "prime95", "memtest86plus", "ycruncher", "3dmark", "cinebench_r23"):
        assert cat[i]["category"] == "hardware_test" and cat[i]["desc"]["tr"] and cat[i]["desc"]["en"]
        # a preset must not open a row of web pages
        assert ("hardware" in cat[i]["presets"]) != bool(cat[i].get("web_only"))


def test_winget_is_found_when_it_is_not_on_the_path(monkeypatch):
    monkeypatch.setattr(proc, "IS_WIN", True)
    monkeypatch.setattr(proc, "which", lambda n: r"C:\Apps\winget.exe")
    assert proc.located(["winget", "install"]) == [r"C:\Apps\winget.exe", "install"]
    assert proc.located(["reg", "query"]) == ["reg", "query"]
    monkeypatch.setattr(proc, "which", lambda n: None)
    assert proc.located(["winget"]) == ["winget"]
