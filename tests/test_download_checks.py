"""A download is only run when it arrived whole, over https, and without a broken signature."""
import io
import time

import pytest

from keystone import catalog, jobs
from keystone.core import proc
from keystone.core.proc import Cancelled
from keystone.pkg.base import Source

from .conftest import host


class Resp(io.BytesIO):
    def __init__(self, body, length=None, url="https://x.example/setup.exe"):
        super().__init__(body)
        from email.message import Message
        self.headers = Message()
        if length is not None:
            self.headers["Content-Length"] = str(length)
        self.url = url

    def geturl(self):
        return self.url


@pytest.fixture
def jm(monkeypatch):
    m = jobs.JobManager(host("windows"), dict, lambda: {"lang": "en"})
    m.ran = []
    monkeypatch.setattr(proc, "stream", lambda cmd, *a, **k: m.ran.append(cmd) or 0)
    monkeypatch.setattr(jobs, "file_signature", lambda p: {"signature": "valid", "publisher": "ACME", "status": "Valid"})
    return m


def get(jm, monkeypatch, tmp_path, resp, src=None, mode="install"):
    monkeypatch.setattr(jobs.urllib.request, "urlopen", lambda *a, **k: resp)
    job = jobs.Job("install", "install", [{"id": "a", "name": "A"}])
    return *jm._download_source(job, src or Source("url", "https://x.example/setup.exe", "", "/S"), str(tmp_path), mode), job


def test_whole_file_is_run(jm, monkeypatch, tmp_path):
    ok, _, job = get(jm, monkeypatch, tmp_path, Resp(b"x" * 10, 10))
    assert ok and len(jm.ran) == 1
    assert any("ACME" in ln for ln in job.log)


def test_truncated_file_is_deleted_and_not_run(jm, monkeypatch, tmp_path):
    ok, why, _ = get(jm, monkeypatch, tmp_path, Resp(b"x" * 10, 11))
    assert (ok, why, jm.ran, list(tmp_path.iterdir())) == (False, "download", [], [])


def test_cancelling_leaves_no_partial_file(jm, monkeypatch, tmp_path):
    r = Resp(b"x" * 200000, 200000)
    job = jobs.Job("install", "install", [{"id": "a", "name": "A"}])
    real = r.read

    def read(n=-1):
        job.token.cancel()
        return real(n)
    r.read = read
    monkeypatch.setattr(jobs.urllib.request, "urlopen", lambda *a, **k: r)
    with pytest.raises(Cancelled):
        jm._download_source(job, Source("url", "https://x.example/setup.exe"), str(tmp_path))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("url,final", [("http://x.example/setup.exe", "http://x.example/setup.exe"),
                                       ("https://x.example/setup.exe", "http://evil.example/setup.exe")])
def test_plain_http_is_refused(jm, monkeypatch, tmp_path, url, final):
    ok, _, _ = get(jm, monkeypatch, tmp_path, Resp(b"x", 1, final), Source("url", url, "", "/S"))
    assert not ok and jm.ran == [] and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("status", ["HashMismatch", "NotTrusted"])
def test_altered_or_distrusted_file_is_never_run(jm, monkeypatch, tmp_path, status):
    monkeypatch.setattr(jobs, "file_signature", lambda p: {"signature": "invalid", "publisher": "ACME", "status": status})
    ok, why, _ = get(jm, monkeypatch, tmp_path, Resp(b"x", 1))
    assert (ok, why, jm.ran, list(tmp_path.iterdir())) == (False, "signature", [], [])


@pytest.mark.parametrize("sig", [{"signature": "unsigned", "publisher": "", "status": "NotSigned"}, None,
                                 {"signature": "invalid", "publisher": "Me", "status": "UnknownError"}])      # self-signed
def test_unsigned_or_unknown_is_said_but_allowed(jm, monkeypatch, tmp_path, sig):
    monkeypatch.setattr(jobs, "file_signature", lambda p: sig)
    ok, _, job = get(jm, monkeypatch, tmp_path, Resp(b"x", 1))
    assert ok and any(ln.startswith("⚠") for ln in job.log)


def test_catalogue_hash_is_enforced(jm, monkeypatch, tmp_path):
    good = "2d711642b726b04401627ca9fbac32f5c8530fb1903cc4db02258717921a4881"       # sha256 of b"x"
    src = Source("url", "https://x.example/setup.exe", "", "/S", sha256=good)
    assert get(jm, monkeypatch, tmp_path, Resp(b"x", 1), src)[0]
    assert not get(jm, monkeypatch, tmp_path, Resp(b"y", 1), src)[0]
    assert len(jm.ran) == 1


def test_no_catalogue_download_uses_plain_http():
    assert [p["id"] for p in catalog.load() for s in p.get("win", []) if s.get("url", "").startswith("http:")] == []


def test_signature_check_judges_the_file(monkeypatch, tmp_path):
    import json
    from keystone.startup import signatures
    f = tmp_path / "a.exe"
    f.write_bytes(b"x")
    monkeypatch.setattr(proc, "run", lambda cmd, **k: proc.Result(0, json.dumps({str(f): {"status": "HashMismatch", "subject": "", "target": str(f)}})))
    assert signatures.file_signature(str(f))["status"] == "HashMismatch"
    monkeypatch.setattr(proc, "run", lambda cmd, **k: proc.Result(1, "no"))
    assert signatures.file_signature(str(f)) is None


def test_a_home_page_is_opened_not_downloaded():
    """An entry whose only "download" is the vendor's page would save that page and report success."""
    wrong = [p["id"] for p in catalog.load() if p.get("web_only") for s in p.get("win") or [] if s.get("url") == p["website"]]
    assert wrong == []
