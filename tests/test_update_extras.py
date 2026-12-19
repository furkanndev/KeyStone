"""Self-update checks, macOS display-sleep tweak and the extra backup items."""
import hashlib
import json
import re
from pathlib import Path

import pytest

from keystone import updater
from keystone.backup import backup as run_backup, restore as run_restore
from keystone.backup.items import BY_ID
from keystone.backup.items import extra
from keystone.core.proc import CancelToken, Result
from keystone.tweaks import macos
from keystone.tweaks.engine import Backends

from .conftest import host


# ----------------------------------------------------------------------------- updater

def _release(tag="v9.9.9", assets=None, legacy=False, **kw):
    base = f"{updater.DOWNLOAD_PREFIX}{tag}/"
    assets = assets if assets is not None else [
        {"name": n, "size": 10, "browser_download_url": base + n} 
        for n in (updater.asset_names(o, tag[1:])[legacy] for o in updater.ASSETS)]
    return {"tag_name": tag, "draft": False, "prerelease": False, "body": "notes", "assets": assets, **kw}


def test_version_compare():
    assert updater.parse_version("v3.10.1") == (3, 10, 1)
    assert updater.is_newer("v3.10.0", "3.9.9")
    assert not updater.is_newer("v3.1.6", "3.2.6")        # a local build ahead of GitHub is not "outdated"
    assert not updater.is_newer("junk", "3.1.6")


def test_check_finds_update_and_right_asset():
    r = updater.check("windows", fetch=lambda url: _release(), current="3.1.6")
    assert r["ok"] and r["available"] and r["latest"] == "9.9.9"
    assert r["asset"]["name"] == "KeyStone-9.9.9-windows-x64.exe"
    # Releases up to 3.2.7 only have names without a version; a name with another version is not ours.
    assert updater.check("linux", fetch=lambda url: _release(legacy=True), current="3.1.6")["asset"]["name"] == "keystone-linux-x64"
    base = updater.DOWNLOAD_PREFIX + "v9.9.9/"
    other = [{"name": n, "size": 1, "browser_download_url": base + n} for n in ("KeyStone-9.9.8-windows-x64.exe",)]
    assert updater.check("windows", fetch=lambda url: _release(assets=other), current="3.1.6")["asset"] is None


def test_release_workflow_publishes_the_names_the_updater_looks_for():
    """3.2.6 and 3.2.7 only know the unversioned names, so both have to be in every release."""
    yml = (Path(__file__).resolve().parent.parent / ".github/workflows/release.yml").read_text(encoding="utf-8")
    assert 'asset="${{ matrix.prefix }}-$version-${{ matrix.suffix }}"' in yml
    assert '"out/${{ matrix.prefix }}-${{ matrix.suffix }}"' in yml
    pairs = re.findall(r"prefix: (\S+)\n\s+suffix: (\S+)", yml)
    assert {f"{p}-{{v}}-{s}" for p, s in pairs} == set(updater.ASSETS.values())
    assert {f"{p}-{s}" for p, s in pairs} == {"KeyStone-windows-x64.exe", "KeyStone-macos-arm64.zip", "keystone-linux-x64"}


def test_check_up_to_date_and_failures():
    assert not updater.check("linux", fetch=lambda u: _release("v3.1.6"), current="3.1.6")["available"]
    assert not updater.check("linux", fetch=lambda u: _release(prerelease=True), current="3.1.6")["available"]

    def boom(url):
        raise OSError("offline")
    r = updater.check("linux", fetch=boom)
    assert r["ok"] is False and not r["available"]


def test_check_ignores_assets_from_other_hosts():
    evil = [{"name": "KeyStone-windows-x64.exe", "size": 1, "browser_download_url": "https://evil.example/x.exe"}]
    r = updater.check("windows", fetch=lambda u: _release(assets=evil), current="3.1.6")
    assert r["asset"] is None and not r["can_self_update"]


def test_download_rejects_foreign_url(tmp_path):
    with pytest.raises(ValueError):
        updater.download({"name": "a", "url": "https://evil.example/a", "size": 1}, tmp_path)


def test_download_verifies_digest(tmp_path, monkeypatch):
    payload = b"x" * 100

    class Resp:
        headers = {"Content-Length": "100"}
        def __init__(self): self.buf = [payload, b""]
        def read(self, n): return self.buf.pop(0)
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda *a, **k: Resp())
    asset = {"name": "k.exe", "url": updater.DOWNLOAD_PREFIX + "v1/k.exe", "size": 100,
             "digest": "sha256:" + hashlib.sha256(payload).hexdigest()}
    assert updater.download(asset, tmp_path).read_bytes() == payload
    bad = {**asset, "digest": "sha256:" + "0" * 64}
    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda *a, **k: Resp())
    with pytest.raises(RuntimeError):
        updater.download(bad, tmp_path / "b")
    assert not (tmp_path / "b" / "k.exe").exists()


def test_swap_executable_and_rollback(tmp_path):
    exe, new = tmp_path / "KeyStone.exe", tmp_path / "new.exe"
    exe.write_bytes(b"old")
    new.write_bytes(b"new")
    aside = updater.swap_executable(new, exe)
    assert exe.read_bytes() == b"new" and aside.read_bytes() == b"old"
    # A failing swap puts the original back.
    exe.write_bytes(b"old")
    with pytest.raises(OSError):
        updater.swap_executable(tmp_path / "missing.exe", exe)
    assert exe.read_bytes() == b"old"


def test_update_renames_a_versioned_executable(tmp_path):
    def target(name, latest="3.2.10"):
        return updater.updated_name(tmp_path / name, latest, "3.2.7").name
    assert target("KeyStone-3.2.7-windows-x64.exe") == "KeyStone-3.2.10-windows-x64.exe"
    assert target("KeyStone-3.2.7.exe") == "KeyStone-3.2.10.exe"
    for other in ("KeyStone.exe", "KeyStone-windows-x64.exe", "KeyStone-3.2.71.exe", "KeyStone-13.2.7.exe"):
        assert target(other) == other
    assert target("KeyStone-3.2.7.exe", "../../x") == "KeyStone-3.2.7.exe"

    exe, new = tmp_path / "KeyStone-3.2.7.exe", tmp_path / "new"
    exe.write_bytes(b"old")
    new.write_bytes(b"new")
    renamed = updater.updated_name(exe, "3.2.8", "3.2.7")
    with pytest.raises(OSError):
        updater.swap_executable(tmp_path / "missing", exe, renamed)
    assert exe.read_bytes() == b"old" and not renamed.exists()
    updater.swap_executable(new, exe, renamed)
    assert renamed.read_bytes() == b"new" and not exe.exists()
    assert updater.updated_name(tmp_path / "KeyStone-3.2.7.exe", "3.2.8", "3.2.7").name == "KeyStone-3.2.7.exe"   # taken


def test_api_update_flow(tmp_path, monkeypatch):
    from keystone.api import Api
    from keystone.store import Store
    api = Api(store=Store(tmp_path / "k.json"))
    monkeypatch.setattr(updater, "check", lambda os_name: {
        "ok": True, "current": "3.1.6", "latest": "9.9.9", "available": True, "page": "https://x", "notes": "",
        "asset": {"name": "a", "url": updater.DOWNLOAD_PREFIX + "a", "size": 1, "digest": ""}, "can_self_update": False})
    opened = []
    monkeypatch.setattr(api, "open_url", lambda u: opened.append(u) or True)
    events = []
    api.subscribe(events.append)
    import time
    api.update_check(True)
    for _ in range(50):
        if api.update_status()["state"] == "available":
            break
        time.sleep(0.05)
    assert api.update_status()["latest"] == "9.9.9" and any(e["type"] == "update" for e in events)
    assert api.update_install() == {"ok": True, "manual": True} and opened == ["https://x"]
    assert api.store.settings["auto_update"] is True and api.store.settings["auto_update_install"] is False


# ----------------------------------------------------------------------------- macOS display sleep

class PmsetShell:
    def __init__(self, ac=10, batt=2):
        self.ac, self.batt, self.calls = ac, batt, []

    def __call__(self, cmd, **kw):
        self.calls.append(list(cmd))
        if cmd[:3] == ["pmset", "-g", "custom"]:
            return Result(0, f"Battery Power:\n displaysleep         {self.batt}\nAC Power:\n displaysleep         {self.ac}\n")
        script = cmd[-1]
        if "pmset" in script:
            parts = script.split(";")
            self.batt = int(parts[0].split()[-1])
            self.ac = int(parts[1].split()[-1])
        return Result(0, "")


def test_parse_display_sleep():
    assert macos.parse_display_sleep("Battery Power:\n displaysleep 2\nAC Power:\n displaysleep 10\n") == {"battery": 2, "ac": 10}
    assert macos.parse_display_sleep("AC Power:\n displaysleep 0\n") == {"ac": 0}


def test_macos_display_sleep_roundtrip(monkeypatch):
    from keystone.core import proc
    monkeypatch.setattr(proc, "elevate", lambda c, env_vars=None: list(c))
    monkeypatch.setattr(proc, "elevated_env", lambda: {})
    sh = PmsetShell()
    b = Backends(run=sh)
    t = next(x for x in macos.TWEAKS if x.id == "mac_display_sleep")
    assert t.state(b) is False and macos.get_display_sleep_seconds(b) == 600
    macos.DisplaySleep(1800).apply(b)
    assert (sh.batt, sh.ac) == (30, 30) and t.state(b) is True
    macos.DisplaySleep(0).apply(b)                      # 0 = never
    assert sh.ac == 0
    macos.DisplaySleep(1800).revert(b)
    assert (sh.batt, sh.ac) == (2, 10) and t.state(b) is False


# ----------------------------------------------------------------------------- backup extras

NEW_IDS = ["terminals", "app_configs", "cloud_cli", "gpg", "thunderbird", "custom_paths"]


@pytest.mark.parametrize("os_", ["windows", "macos", "linux"])
def test_new_items_register_and_detect_nothing_on_empty_home(tmp_path, monkeypatch, os_):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for var in ("APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.delenv(var, raising=False)
    info = host(os_)
    for iid in NEW_IDS:
        item = BY_ID[iid]
        assert item.supported(info) and item.meta(info)["name"]["tr"] and item.meta(info)["name"]["en"]
        assert item.detect(info) is None


def test_cloud_and_gpg_are_sensitive():
    assert BY_ID["cloud_cli"].sensitive and BY_ID["gpg"].sensitive and BY_ID["thunderbird"].sensitive


def test_terminals_cloud_gpg_roundtrip(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".config" / "nvim").mkdir(parents=True)
    (home / ".config" / "nvim" / "init.lua").write_text("vim.o.number = true")
    (home / ".tmux.conf").write_text("set -g mouse on")
    (home / ".aws").mkdir()
    (home / ".aws" / "credentials").write_text("[default]\nkey=1")
    (home / ".aws" / "cli" / "cache").mkdir(parents=True)
    (home / ".aws" / "cli" / "cache" / "tok.json").write_text("{}")
    (home / ".gnupg").mkdir()
    (home / ".gnupg" / "pubring.kbx").write_text("pub")
    (home / ".gnupg" / "S.gpg-agent").write_text("sock")
    for k, v in (("HOME", home), ("USERPROFILE", home)):
        monkeypatch.setenv(k, str(v))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    info = host("linux")
    ids = ["terminals", "cloud_cli", "gpg"]
    out = tmp_path / "out"
    res = run_backup(info, ids, out, "pw", lambda m: None, lambda *a: None, CancelToken(), "en")
    assert all(res["items"][i]["ok"] for i in ids)
    import shutil
    shutil.rmtree(home)
    home.mkdir()
    r = run_restore(info, Path(res["path"]), "pw", ids, lambda m: None, lambda *a: None, CancelToken(), "en")
    assert all(r["items"][i]["ok"] for i in ids)
    assert (home / ".config" / "nvim" / "init.lua").read_text() == "vim.o.number = true"
    assert (home / ".aws" / "credentials").exists() and not (home / ".aws" / "cli" / "cache" / "tok.json").exists()
    assert (home / ".gnupg" / "pubring.kbx").exists() and not (home / ".gnupg" / "S.gpg-agent").exists()


def test_custom_paths_backup_restore_and_home_guard(tmp_path, monkeypatch):
    home = tmp_path / "home"
    proj = home / "projects" / "notes"
    proj.mkdir(parents=True)
    (proj / "a.txt").write_text("hello")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    extra.set_paths_provider(lambda: [str(proj), str(tmp_path / "missing"), "relative/dir"])
    try:
        info = host("linux")
        found = BY_ID["custom_paths"].detect(info)
        assert [p["name"] for p in found["parts"]] == [str(proj)]
        res = run_backup(info, ["custom_paths"], tmp_path / "out", None, lambda m: None, lambda *a: None, CancelToken(), "en")
        (proj / "a.txt").unlink()
        run_restore(info, Path(res["path"]), None, ["custom_paths"], lambda m: None, lambda *a: None, CancelToken(), "en")
        assert (proj / "a.txt").read_text() == "hello"
        # An archive that names a path outside the home folder is not written there.
        outside = tmp_path / "elsewhere"
        meta = {"entries": {"p0": {"path": str(outside / "x"), "file": False, "count": 1}}}
        from keystone.backup.base import Ctx
        d = tmp_path / "ctx"
        (d / "p0").mkdir(parents=True)
        (d / "p0" / "f.txt").write_text("evil")
        BY_ID["custom_paths"].restore(Ctx(d, info, lambda m: None, CancelToken()), meta)
        assert not outside.exists()
    finally:
        extra.set_paths_provider(lambda: [])


def test_prune_old_backups(tmp_path):
    import os
    names = [f"2026-01-0{i}_1200_pc.ksbak" for i in range(1, 6)]
    for i, n in enumerate(names):
        (tmp_path / n).write_text("x")
        os.utime(tmp_path / n, (1000 + i, 1000 + i))
    (tmp_path / "my-own.ksbak").write_text("keep me")
    assert extra.prune_old_backups(tmp_path, 2, lambda m: None) == 3
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(names[3:] + ["my-own.ksbak"])
    assert extra.prune_old_backups(tmp_path, 0, lambda m: None) == 0
