"""Switching a tweak off brings back what was there before, not a value KeyStone assumes."""
import time

import pytest

from keystone.core.proc import Result
from keystone.tweaks import undo
from keystone.tweaks.engine import DELETE, Backends, Defaults, GSettings, Reg, RegKey, Tweak

from .conftest import host
from .test_tweaks import FakeRegistry, FakeShell

K = r"Software\Test"


def tw(*ops, **kw):
    return Tweak("t1", "windows", "system", {"en": "T", "tr": "T"}, {"en": "", "tr": ""}, list(ops), **kw)


@pytest.fixture
def store(tmp_path):
    return undo.UndoStore(tmp_path / "tweak_undo.json")


def test_registry_value_comes_back(store, tmp_path):
    b = Backends(registry=FakeRegistry())
    b.registry.set("HKCU", K, "Delay", "SZ", "123")
    t = tw(Reg("HKCU", K, "Delay", "0", "SZ", undo="400"))
    store.apply(t, b)
    assert b.registry.get("HKCU", K, "Delay") == (True, "0")
    undo.UndoStore(tmp_path / "tweak_undo.json").revert(t, b)          # also after a restart of KeyStone
    assert b.registry.get("HKCU", K, "Delay") == (True, "123")


def test_value_that_did_not_exist_is_removed_again(store):
    b = Backends(registry=FakeRegistry())
    t = tw(Reg("HKCU", K, "X", 1, undo=0))
    store.apply(t, b)
    store.revert(t, b)
    assert b.registry.get("HKCU", K, "X") == (False, None)


def test_applying_twice_keeps_the_first_original(store):
    b = Backends(registry=FakeRegistry())
    b.registry.set("HKCU", K, "X", "DWORD", 7)
    t = tw(Reg("HKCU", K, "X", 1))
    store.apply(t, b)
    store.apply(t, b)
    store.revert(t, b)
    assert b.registry.get("HKCU", K, "X") == (True, 7)


def test_a_half_applied_tweak_still_knows_its_originals(store):
    b = Backends(registry=FakeRegistry())
    b.registry.set("HKCU", K, "A", "DWORD", 5)
    fail = [True]
    real = b.registry.set

    def flaky(hive, key, name, kind, value):
        if name == "B" and fail[0]:
            raise PermissionError
        real(hive, key, name, kind, value)
    b.registry.set = flaky
    t = tw(Reg("HKCU", K, "A", 1), Reg("HKCU", K, "B", 1))
    with pytest.raises(PermissionError):
        store.apply(t, b)
    fail[0] = False
    store.apply(t, b)
    store.revert(t, b)
    assert b.registry.get("HKCU", K, "A") == (True, 5)


def test_without_a_record_the_built_in_default_is_used(store):
    b = Backends(registry=FakeRegistry())
    b.registry.set("HKCU", K, "X", "DWORD", 1)                 # switched on by an older KeyStone
    t = tw(Reg("HKCU", K, "X", 1, undo=0))
    store.apply(t, b)
    store.revert(t, b)
    assert b.registry.get("HKCU", K, "X") == (True, 0)


def test_a_value_changed_by_hand_afterwards_is_left_alone(store):
    b = Backends(registry=FakeRegistry())
    b.registry.set("HKCU", K, "X", "DWORD", 7)
    t = tw(Reg("HKCU", K, "X", 1), Reg("HKCU", K, "Y", 1))
    store.apply(t, b)
    b.registry.set("HKCU", K, "X", "DWORD", 9)
    store.revert(t, b)
    assert b.registry.get("HKCU", K, "X") == (True, 9)
    assert b.registry.get("HKCU", K, "Y") == (False, None)


def test_the_switch_always_goes_off(store):
    """The only visible value was already set before: putting it back would leave the switch on."""
    b = Backends(registry=FakeRegistry())
    b.registry.set("HKCU", K, "X", "DWORD", 1)
    t = tw(Reg("HKCU", K, "X", 1, undo=0), Reg("HKCU", K, "Hidden", 1, checkable=False))
    store.apply(t, b)
    store.revert(t, b)
    assert t.state(b) is False


def test_unknown_value_types_fall_back_to_the_default(store):
    b = Backends(registry=FakeRegistry())
    b.registry.vals[("HKCU", K.lower(), "X")] = b"\x01"
    t = tw(Reg("HKCU", K, "X", 1, undo=DELETE))
    store.apply(t, b)
    store.revert(t, b)
    assert b.registry.get("HKCU", K, "X") == (False, None)


def test_a_key_that_was_there_before_is_not_deleted(store):
    b = Backends(registry=FakeRegistry())
    b.registry.set("HKCU", K, "mine", "SZ", "keep")
    t = tw(RegKey("HKCU", K + r"\Sub", delete_root=K))
    store.apply(t, b)
    store.revert(t, b)
    assert b.registry.get("HKCU", K, "mine") == (True, "keep")
    assert t.state(b) is False


class TypedShell(FakeShell):
    types = {("dom", "tilesize"): "integer"}

    def __call__(self, cmd, **kw):
        if cmd[:2] == ["defaults", "read-type"]:
            k = tuple(cmd[2:])
            return Result(0, f"Type is {self.types[k]}\n") if k in self.types and k in self.store else Result(1, "")
        return super().__call__(cmd, **kw)


def test_macos_and_gnome_values_come_back(store):
    sh = TypedShell()
    b = Backends(run=sh)
    sh.store[("dom", "tilesize")] = "64"
    sh.store[("org.x", "scheme")] = "'mine'"
    t = tw(Defaults("dom", "tilesize", "int", 32), Defaults("dom", "new", "bool", True, undo=False), GSettings("org.x", "scheme", "'dark'"))
    store.apply(t, b)
    store.revert(t, b)
    assert sh.store == {("dom", "tilesize"): "64", ("org.x", "scheme"): "'mine'"}


def test_damaged_record_file_is_ignored(tmp_path):
    f = tmp_path / "u.json"
    f.write_text("{broken")
    b = Backends(registry=FakeRegistry())
    t = tw(Reg("HKCU", K, "X", 1))
    s = undo.UndoStore(f)
    s.apply(t, b)
    s.revert(t, b)
    assert b.registry.get("HKCU", K, "X") == (False, None)


# ------------------------------------------------------------------ through the job queue

def _run(monkeypatch, tmp_path, t, info, action="apply", settings=None, run=None):
    from keystone import jobs
    reg = FakeRegistry()
    reg.set("HKCU", K, "X", "DWORD", 7)
    b = Backends(registry=reg, run=run or (lambda *a, **k: Result(0, "")))
    monkeypatch.setattr(jobs.tweaks, "by_id", lambda i: {t.id: t})
    monkeypatch.setattr(jobs.tweaks, "Backends", lambda: b)
    jm = jobs.JobManager(info, dict, lambda: {"lang": "en", **(settings or {})}, data_dir=tmp_path)
    for a in (action, "revert"):
        jid = jm.tweaks([t.id], a)["id"]
        end = time.monotonic() + 5
        while not jm.jobs[jid].ended and time.monotonic() < end:
            time.sleep(0.01)
        yield reg, jm.jobs[jid]


def test_jobs_remember_and_restore(monkeypatch, tmp_path):
    steps = _run(monkeypatch, tmp_path, tw(Reg("HKCU", K, "X", 1)), host("windows"))
    assert next(steps)[0].get("HKCU", K, "X") == (True, 1)
    assert next(steps)[0].get("HKCU", K, "X") == (True, 7)


@pytest.mark.parametrize("risk,admin,on,wanted", [("high", True, True, True), ("low", True, True, False),
                                                  ("high", False, True, False), ("high", True, False, False)])
def test_restore_point_before_risky_tweaks(monkeypatch, tmp_path, risk, admin, on, wanted):
    from dataclasses import replace
    calls = []

    def run(cmd, **k):
        calls.append(" ".join(cmd))
        return Result(0, "created")
    info = replace(host("windows"), is_admin=admin)
    _, job = next(_run(monkeypatch, tmp_path, tw(Reg("HKCU", K, "X", 1), risk=risk), info, settings={"restore_point": on}, run=run))
    assert any("Checkpoint-Computer" in c for c in calls) is wanted
    assert job.state == "done"


def test_a_failed_restore_point_is_reported_and_does_not_block(monkeypatch, tmp_path):
    from dataclasses import replace
    info = replace(host("windows"), is_admin=True)
    _, job = next(_run(monkeypatch, tmp_path, tw(Reg("HKCU", K, "X", 1), risk="high"), info, settings={"restore_point": True},
                       run=lambda *a, **k: Result(1, "disabled")))
    assert job.state == "done" and any("restore point" in ln.lower() and "disabled" in ln for ln in job.log)
