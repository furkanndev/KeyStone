"""What outlives the program: an interrupted install can go on, and every job leaves a log."""
import json
import threading
import time

import pytest

from keystone import jobs
from keystone.api import Api
from keystone.core.proc import Cancelled
from keystone.store import Store

from .conftest import host
from .test_backup_safety import FakeWinget

ODD = {"id": "gh_x", "name": "Odd", "win": [{"winget": "Acme.Odd"}]}


def wait(cond, seconds=5):
    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        time.sleep(0.01)
    assert cond()


class Stuck(FakeWinget):
    """Installs the first app, then hangs on the second one, as if the PC lost power there."""

    def __init__(self):
        super().__init__()
        self.go, self.seen, self.token = threading.Event(), [], None

    def install(self, srcs, log, token=None):
        self.seen.append(srcs[0].id)
        log("working on " + srcs[0].id)
        if len(self.seen) == 2:
            while not self.go.wait(0.01):
                if token.cancelled:
                    raise Cancelled
        return True, ""


@pytest.fixture
def stuck(tmp_path):
    m = Stuck()
    yield m, jobs.JobManager(host("windows"), lambda: {"winget": m}, lambda: {"lang": "en"}, data_dir=tmp_path)
    m.go.set()


def test_an_interrupted_install_is_remembered(stuck, tmp_path):
    m, jm = stuck
    jm.install(["git", "vscode", "gh_x"], custom=[ODD])
    wait(lambda: len(m.seen) == 2)
    after_reboot = jobs.JobManager(host("windows"), lambda: {"winget": FakeWinget()}, dict, data_dir=tmp_path)
    assert [a["id"] for a in after_reboot.interrupted()] == ["vscode", "gh_x"]     # git was finished
    assert jm.interrupted() == []                                                  # still running here


def test_resuming_installs_the_rest_once(stuck, tmp_path, monkeypatch):
    m, jm = stuck
    jm.install(["git", "vscode", "gh_x"], custom=[ODD])
    wait(lambda: len(m.seen) == 2)
    w = FakeWinget()
    ran = []
    monkeypatch.setattr(w, "install", lambda srcs, log, token=None: (ran.append(srcs[0].id) or True, ""))
    new = jobs.JobManager(host("windows"), lambda: {"winget": w}, dict, data_dir=tmp_path)
    assert new.resume_interrupted() == 2
    wait(lambda: all(j.ended for j in new.jobs.values()))
    assert ran[-1] == "Acme.Odd" and len(ran) == 2
    assert jobs.JobManager(host("windows"), dict, dict, data_dir=tmp_path).interrupted() == []


@pytest.mark.parametrize("end", ["finish", "cancel"])
def test_a_job_that_ended_is_not_offered(stuck, tmp_path, end):
    m, jm = stuck
    jid = jm.install(["git", "vscode"])["id"]
    wait(lambda: len(m.seen) == 2)
    m.go.set() if end == "finish" else jm.cancel(jid)
    wait(lambda: jm.jobs[jid].ended)
    assert jobs.JobManager(host("windows"), dict, dict, data_dir=tmp_path).interrupted() == []


def test_declining_forgets_it(stuck, tmp_path):
    m, jm = stuck
    jm.install(["git", "vscode"])
    wait(lambda: len(m.seen) == 2)
    jobs.JobManager(host("windows"), dict, dict, data_dir=tmp_path).forget_interrupted()
    assert jobs.JobManager(host("windows"), dict, dict, data_dir=tmp_path).interrupted() == []


def test_backup_passwords_are_never_written(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs.backup_mod, "backup", lambda *a, **k: {})
    jm = jobs.JobManager(host("windows"), dict, dict, data_dir=tmp_path)
    jid = jm.backup(["hosts"], str(tmp_path / "b"), "s3cret-pw")["id"]
    wait(lambda: jm.jobs[jid].ended)
    assert not any("s3cret-pw" in f.read_text(encoding="utf-8") for f in tmp_path.rglob("*") if f.is_file())


def test_the_log_is_on_disk_while_the_job_still_runs(stuck, tmp_path):
    m, jm = stuck
    jm.install(["git", "vscode"])
    wait(lambda: len(m.seen) == 2)
    (f,) = (tmp_path / "logs").glob("*.log")
    assert "working on Git.Git" in f.read_text(encoding="utf-8")


def test_the_log_ends_with_what_happened_and_old_logs_go(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    for i in range(60):
        (logs / f"2020-01-01_0000{i:02}_x.log").write_text("old")
    (logs / "notes.txt").write_text("mine")
    jm = jobs.JobManager(host("windows"), dict, lambda: {"lang": "en"}, data_dir=tmp_path)
    jid = jm.install(["git"])["id"]
    wait(lambda: jm.jobs[jid].ended)
    wait(lambda: len(list(logs.glob("*.log"))) == jobs.KEEP_LOGS)
    newest = max(logs.glob("*.log"))
    assert "git: skipped (unsupported)" in newest.read_text(encoding="utf-8")
    assert (logs / "notes.txt").exists()


def test_report_leaves_out_who_and_where(tmp_path, monkeypatch, fake_home):
    api = Api(Store(tmp_path / "cfg" / "keystone.json"))
    api.info = host("windows")
    (tmp_path / "cfg" / "logs").mkdir()
    (tmp_path / "cfg" / "logs" / "2026-01-01_000000_a.log").write_text(f"saved to {fake_home}\\x on test-pc", encoding="utf-8")
    api.store.set_settings(vt_api_key="KEY123")
    r = api.error_report()
    assert "saved to ~" in r["text"] and str(fake_home) not in r["text"] and "test-pc" not in r["text"] and "KEY123" not in r["text"]
    assert "KeyStone 3" in r["text"] and r["name"].endswith(".txt")


def test_a_full_or_read_only_disk_does_not_stop_jobs(tmp_path):
    (tmp_path / "logs").write_text("a file where the folder should be")
    (tmp_path / "pending").write_text("same")
    jm = jobs.JobManager(host("windows"), dict, dict, data_dir=tmp_path)
    jid = jm.install(["git"])["id"]
    wait(lambda: jm.jobs[jid].ended)
    assert jm.jobs[jid].state == "done"
