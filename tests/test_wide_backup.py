"""The sweep over every app's settings and the additional Windows items. Nothing here touches the real registry,
power plan or Task Scheduler."""
import json
import os
import re
import shutil
import sqlite3
from pathlib import Path

import pytest

from keystone import backup
from keystone.backup.base import Ctx
from keystone.backup.items import BY_ID, appdata, winextra
from keystone.core import proc
from keystone.core.proc import CancelToken, Result

from .conftest import host

ENV = ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME")


def use_home(monkeypatch, home: Path, windows=False) -> Path:
    for var in ENV:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    if windows:
        monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
        monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    home.mkdir(parents=True, exist_ok=True)
    return home


def put(path: Path, data: str | bytes = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


@pytest.fixture(autouse=True)
def no_real_registry(monkeypatch):
    monkeypatch.setattr(appdata, "_vendor_keys", lambda: [])
    monkeypatch.setattr(appdata, "reg_exists", lambda key, missing=True: False)


def ctx(d: Path, info, log=None, **options) -> Ctx:
    d.mkdir(parents=True, exist_ok=True)
    return Ctx(d, info, (log if log is not None else []).append, CancelToken(), options={"lang": "en", **options}, item="all_apps")


# ----------------------------------------------------------------------------- all_apps

def test_settings_survive_a_move_to_another_user_folder(tmp_path, monkeypatch):
    old = use_home(monkeypatch, tmp_path / "olduser", windows=True)
    put(old / "AppData/Roaming/Foo/config.json", '{"a": 1}')
    put(old / "AppData/Local/Foo/Foo.exe_Url_x1/1.0.0.0/user.config", "<configuration/>")    # .NET settings
    put(old / "AppData/LocalLow/Bar/Game/prefs", "volume=3")
    put(old / ".bazrc.d/main.toml", "x = 1")
    info = host("windows")
    res = backup.backup(info, ["all_apps"], tmp_path / "out", "pw", lambda m: None, lambda *a: None, CancelToken(), "en")
    assert res["items"]["all_apps"]["ok"] and res["items"]["all_apps"]["count"] == 3      # Foo, Bar, bazrc.d

    new = use_home(monkeypatch, tmp_path / "newuser", windows=True)
    put(new / "AppData/Roaming/Foo/config.json", '{"a": 2}')
    out = backup.restore(info, Path(res["path"]), "pw", None, lambda m: None, lambda *a: None, CancelToken(), "en")
    assert out["items"]["all_apps"] == {"ok": True, "restored": 4, "registry": 0, "failed": 0}
    assert (new / "AppData/Roaming/Foo/config.json").read_text() == '{"a": 1}'
    assert (new / "AppData/Roaming/Foo/config.json.keystone-old").read_text() == '{"a": 2}'
    assert (new / "AppData/Local/Foo/Foo.exe_Url_x1/1.0.0.0/user.config").exists()
    assert (new / "AppData/LocalLow/Bar/Game/prefs").read_text() == "volume=3"
    assert (new / ".bazrc.d/main.toml").exists()


def test_caches_programs_and_session_files_are_left_out(tmp_path, monkeypatch):
    home = use_home(monkeypatch, tmp_path / "h", windows=True)
    app = home / "AppData/Roaming/Foo"
    put(app / "settings.ini")
    for junk in ("Cache/a.json", "GPUCache/index", "logs/x.json", "node_modules/p/package.json", "app-1.2.3/resources.json",
                 "Local State", "Cookies", "foo.exe", "lib.dll", "song.mp3", "iconcache.db", "old.ini.keystone-old"):
        put(app / junk)
    put(app / "huge.json", b"x" * (appdata.TEXT_MAX + 1))
    put(home / "AppData/Local/Packages/Store.App/LocalState/a.json")
    put(home / "AppData/Local/Google/Chrome/User Data/Default/Preferences")
    c = ctx(tmp_path / "s", host("windows"))
    assert BY_ID["all_apps"].backup(c)["apps"] == {"Foo": {"files": 1, "registry": 0, "skipped": 0}}
    assert [p.name for p in c.dir.rglob("*") if p.is_file()] == ["settings.ini"]


def test_paths_of_other_items_are_not_taken_twice(tmp_path, monkeypatch):
    home = use_home(monkeypatch, tmp_path / "h", windows=True)
    put(home / "AppData/Roaming/Notepad++/config.xml")                 # app_settings
    put(home / "AppData/Roaming/obs-studio/basic/scene.json")          # obs
    put(home / "AppData/Roaming/obs-studio/user.ini")                  # nobody's
    c = ctx(tmp_path / "s", host("windows"))
    BY_ID["all_apps"].backup(c)
    assert [p.name for p in c.dir.rglob("*") if p.is_file()] == ["user.ini"]


def test_only_the_chosen_apps_are_backed_up(tmp_path, monkeypatch):
    home = use_home(monkeypatch, tmp_path / "h")
    put(home / ".config/alpha/a.conf")
    put(home / ".config/Beta/b.conf")
    put(home / ".local/share/beta/state.json")
    put(home / ".config/kwinrc", "[Windows]")                          # KDE keeps loose files
    found = BY_ID["all_apps"].detect(host("linux"))
    assert {(p["id"], p["count"]) for p in found["parts"]} == {("alpha", 1), ("beta", 2), ("~/.config", 1)}
    c = ctx(tmp_path / "s", host("linux"), parts={"all_apps": ["beta"]})
    assert list(BY_ID["all_apps"].backup(c)["apps"]) == ["Beta"]


def test_macos_preferences_are_matched_exactly(tmp_path, monkeypatch):
    home = use_home(monkeypatch, tmp_path / "h")
    put(home / "Library/Preferences/bar.plist")
    put(home / "Library/Preferences/org.foobar.plist")
    put(home / "Library/Preferences/com.apple.finder.plist")
    found = BY_ID["all_apps"].detect(host("macos"))
    assert {(p["name"], p["count"]) for p in found["parts"]} == {("bar", 1), ("org.foobar", 1)}


def test_database_is_saved_with_its_pending_changes(tmp_path, monkeypatch):
    home = use_home(monkeypatch, tmp_path / "h")
    db = put(home / ".config/app/state.db", b"")
    live = sqlite3.connect(db)                                          # the app is still running
    live.execute("pragma journal_mode=wal")
    live.execute("create table t(v)")
    live.execute("insert into t values ('kept')")
    live.commit()
    c = ctx(tmp_path / "s", host("linux"))
    meta = BY_ID["all_apps"].backup(c)
    live.close()
    assert [p.name for p in c.dir.rglob("*") if p.is_file()] == ["state.db"]

    put(db, "other")
    put(db.with_name("state.db-wal"), "stale log")
    BY_ID["all_apps"].restore(c, meta)
    assert not db.with_name("state.db-wal").exists()
    con = sqlite3.connect(db)
    assert con.execute("select v from t").fetchall() == [("kept",)]
    con.close()


def test_a_locked_file_does_not_stop_the_rest(tmp_path, monkeypatch):
    home = use_home(monkeypatch, tmp_path / "h")
    put(home / ".config/app/a.json")
    put(home / ".config/app/b.json")
    real_copy, real_restore = appdata.copy_file, appdata.restore_file

    def locked(fn):
        def wrapper(src, dst, *a):
            if src.name == "a.json":
                raise PermissionError("in use")
            return fn(src, dst, *a)
        return wrapper

    info, log = host("linux"), []
    monkeypatch.setattr(appdata, "copy_file", locked(real_copy))
    meta = BY_ID["all_apps"].backup(ctx(tmp_path / "s", info, log))
    assert meta["apps"]["app"] == {"files": 1, "registry": 0, "skipped": 1} and "1 could not be copied" in log[0]

    monkeypatch.setattr(appdata, "copy_file", real_copy)
    c = ctx(tmp_path / "s2", info)
    meta = BY_ID["all_apps"].backup(c)
    shutil.rmtree(home / ".config")
    monkeypatch.setattr(appdata, "restore_file", locked(real_restore))
    assert BY_ID["all_apps"].restore(c, meta) == {"restored": 1, "registry": 0, "failed": 1}
    assert (home / ".config/app/b.json").exists()


def test_apps_not_measured_in_time_stay_selectable(tmp_path, monkeypatch):
    home = use_home(monkeypatch, tmp_path / "h")
    put(home / ".config/app/a.json")
    monkeypatch.setattr(appdata, "DETECT_SECONDS", -1)
    assert [p["id"] for p in BY_ID["all_apps"].detect(host("linux"))["parts"]] == ["app"]


def test_links_are_not_followed(tmp_path, monkeypatch):
    home = use_home(monkeypatch, tmp_path / "h")
    put(tmp_path / "elsewhere/secret.json")
    put(home / ".config/app/a.json")
    link, target = home / ".config/app/link", tmp_path / "elsewhere"
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))      # what Windows itself uses inside AppData; needs no admin
    else:
        link.symlink_to(target, target_is_directory=True)
    assert BY_ID["all_apps"].backup(ctx(tmp_path / "s", host("linux")))["apps"]["app"]["files"] == 1


def test_registry_settings_join_the_app_and_come_back(tmp_path, monkeypatch):
    home = use_home(monkeypatch, tmp_path / "h", windows=True)
    put(home / "AppData/Roaming/Foo/a.ini")
    monkeypatch.setattr(appdata, "_vendor_keys", lambda: ["Foo", "Microsoft", "Classes", "Solo", "Denied"])
    calls = []

    def fake(cmd, **kw):
        calls.append(cmd)
        if cmd[1] == "export":
            if cmd[2].endswith("Denied"):
                return Result(1, "")
            Path(cmd[3]).write_text(cmd[2])
        return Result(0, "")
    monkeypatch.setattr(proc, "run", fake)
    item, c = BY_ID["all_apps"], ctx(tmp_path / "s", host("windows"))
    assert {p["id"]: p["count"] for p in item.detect(c.info)["parts"]} == {"foo": 2, "solo": 1, "denied": 1}
    meta = item.backup(c)
    assert [r["key"] for r in meta["registry"]] == [r"HKCU\Software\Foo", r"HKCU\Software\Solo"]
    assert meta["apps"]["Denied"]["skipped"] == 1
    calls.clear()
    assert item.restore(c, meta)["registry"] == 2
    assert [x[:2] for x in calls] == [["reg", "import"]] * 2


# ----------------------------------------------------------------------------- Windows items

A, B, C, D = (f"{n}0000000-0000-0000-0000-000000000000" for n in "1234")
QUERY = f"""Güç Düzeni GUID'si: {A}  (Dengeli)
  GUID Diğer Adı: SCHEME_BALANCED
  Alt Grup GUID'si: {B}  (Uyku)
    Güç Ayarı GUID'si: {C}  (Sonra uyku)
      En Düşük Olası Ayar: 0x00000000
      En Yüksek Olası Ayar: 0xffffffff
      Olası Ayar artışı: 0x00000001
    Geçerli AC Güç Ayarı Dizini: 0x00000708
    Geçerli DC Güç Ayarı Dizini: 0x00000258

    Güç Ayarı GUID'si: {D}  (Kapak)
      Olası Ayar Dizini: 000
    Geçerli AC Güç Ayarı Dizini: 0x00000001
    Geçerli DC Güç Ayarı Dizini: 0x00000002
"""


def test_power_plan_writes_only_what_differs(tmp_path, monkeypatch):
    assert winextra.parse_power(QUERY) == {"scheme": A, "values": {f"{B}/{C}": [1800, 600], f"{B}/{D}": [1, 2]}}
    calls, text = [], [QUERY]
    monkeypatch.setattr(proc, "run", lambda cmd, **kw: calls.append(cmd) or Result(0, text[0]))
    c = ctx(tmp_path / "s", host("windows"))
    meta = winextra.PowerPlan().backup(c)
    text[0] = QUERY.replace("0x00000258", "0x0000012c")                  # the new PC sleeps sooner on battery
    calls.clear()
    assert winextra.PowerPlan().restore(c, meta) == {"restored": 1, "failed": 0}
    assert [x for x in calls if "value" in x[1]] == [["powercfg", "/setdcvalueindex", "SCHEME_CURRENT", B, C, "600"]]


def test_scheduled_tasks_keep_existing_and_run_as_the_new_user(tmp_path, monkeypatch):
    xml = "<Task><UserId>S-1-5-21-1-2-3-1001</UserId><UserId>S-1-5-18</UserId></Task>"
    tasks = [{"path": p, "xml": xml} for p in ("\\My backup", "\\Old one", "\\FooUpdateTask", "\\X_S-1-5-21-1-2",
                                               "\\Mozilla\\Firefox Default Browser Agent 1")]
    made = []

    def fake(cmd, **kw):
        if cmd[0] == "schtasks":
            made.append((cmd[3], Path(cmd[5]).read_text(encoding="utf-16")))
        return Result(0, json.dumps(tasks))
    monkeypatch.setattr(proc, "run", fake)
    monkeypatch.setenv("USERDOMAIN", "NEWPC")
    monkeypatch.setenv("USERNAME", "R&D")
    item, c = winextra.ScheduledTasks(), ctx(tmp_path / "s", host("windows"))
    assert [p["name"] for p in item.detect(c.info)["parts"]] == ["My backup", "Old one"]
    meta = item.backup(c)
    assert meta["count"] == 2
    tasks[:] = [{"path": "\\old ONE", "xml": xml}]
    assert item.restore(c, meta) == {"restored": 1, "failed": []}
    assert made == [("\\My backup", "<Task><UserId>NEWPC\\R&amp;D</UserId><UserId>S-1-5-18</UserId></Task>")]


def test_taskbar_saves_pins_with_their_shortcuts(tmp_path, monkeypatch):
    home = use_home(monkeypatch, tmp_path / "h", windows=True)
    item, info, calls = winextra.Taskbar(), host("windows"), []
    lnk = put(item._pins(info) / "Files.lnk")
    start = put(item._start(info), "pins")

    def fake(cmd, **kw):
        calls.append(cmd)
        if cmd[:2] == ["reg", "export"]:
            Path(cmd[3]).write_text("reg")
        return Result(0, "")
    monkeypatch.setattr(proc, "run", fake)
    monkeypatch.setattr(winextra, "reg_exists", lambda key: True)
    assert [p["id"] for p in item.detect(info)["parts"]] == ["pins", "start", "layout"]
    c = ctx(tmp_path / "s", info)
    meta = item.backup(c)
    lnk.unlink()
    start.write_text("new")
    calls.clear()
    assert item.restore(c, meta) == {"restored": 3}
    assert lnk.exists() and start.read_text() == "pins"
    assert calls[-1][0] == "powershell"                                  # Explorer restarts last
    shutil.rmtree(home / "AppData/Local/Packages")                        # Windows 10 has no such file
    assert item.restore(c, meta) == {"restored": 2}


def test_network_detects_nothing_without_drives_or_proxy(monkeypatch):
    item = winextra.NetworkSettings()
    monkeypatch.setattr(item, "_drives", lambda: [])
    monkeypatch.setattr(item, "_proxy", lambda: {})
    assert item.detect(host("windows")) is None
    monkeypatch.setattr(item, "_drives", lambda: ["Z"])
    assert item.detect(host("windows"))["parts"][0]["name"]["en"] == "Network drives (Z:)"


def test_windows_setting_order_is_stable():
    """Part ids and file names in existing backups are positions in this list."""
    from keystone.backup.items.more import SETTING_KEYS, SETTINGS
    assert SETTING_KEYS[0] == r"HKCU\Control Panel\Desktop" and SETTING_KEYS[13] == r"HKCU\Console"
    assert len(set(SETTING_KEYS)) == len(SETTINGS) and all(tr and en for _k, tr, en in SETTINGS)


# ----------------------------------------------------------------------------- version

def test_version_is_the_same_everywhere():
    from keystone import __version__
    root = Path(__file__).resolve().parent.parent
    assert f'version = "{__version__}"' in (root / "pyproject.toml").read_text(encoding="utf-8")
    html = (root / "keystone/ui/index.html").read_text(encoding="utf-8")
    assert set(re.findall(r"\?v=([\d.]+)", html)) == {__version__} and 'id="ver"' in html
