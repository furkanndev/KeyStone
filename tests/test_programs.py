"""Apps that no package manager knows (GitHub, direct downloads) are found in Windows' own list of programs."""
import threading

import pytest

from keystone import catalog, setup_plan, tweaks
from keystone.pkg import programs

from .conftest import host
from .test_updates import FakePM, finish, make_api  # noqa: F401  (make_api is a fixture)

CUSTOM = {"id": "gh_a_b", "name": "My Tool", "custom": True, "category": "github", "desc": {"tr": "", "en": ""},
          "win": [{"github": "a/b", "asset": "", "silent": ""}]}


@pytest.mark.parametrize("shown, name", [
    ("AuraPDF", "AuraPDF"), ("RustDesk 1.4.5", "RustDesk"), ("Cheat Engine 7.5", "Cheat Engine"),
    ("My-Tool v2.0.1 (x64)", "My Tool"), ("My Tool version 3.1", "My Tool"), ("My Tool (User)", "My Tool"),
    ("SketchUp 2026", "SketchUp"), ("McAfee® Total Protection", "McAfee Total Protection")])
def test_same_app(shown, name):
    assert programs.app_key(shown) == programs.app_key(name) != ""


@pytest.mark.parametrize("shown, name", [
    ("RustDesk Server", "RustDesk"), ("AuraPDF Viewer", "AuraPDF"), ("My Tool 2", "My Tool"), ("Tool", "My Tool")])
def test_different_app(shown, name):
    assert programs.app_key(shown) != programs.app_key(name)


def test_names_without_letters_never_match(monkeypatch):
    monkeypatch.setattr(programs, "_display_names", lambda: ["", "  ", "®", "1.2.3", "Git"])
    assert programs.registered(host("windows")) == {"git"}


def test_only_windows_is_read(monkeypatch):
    monkeypatch.setattr(programs, "_display_names", lambda: ["Git"])
    assert programs.registered(host("macos")) == programs.registered(host("linux")) == set()


def view(names, winget=()):
    installed = {"winget": set(winget), programs.KEY: {programs.app_key(n) for n in names}}
    return {p["id"]: p for p in catalog.view(host("windows"), {"winget": FakePM({})}, installed, custom_apps=[CUSTOM])}


def test_view_finds_apps_without_a_manager():
    v = view(["AuraPDF", "My Tool 1.0.2"])
    assert v["aurapdf"]["status"] == v["gh_a_b"]["status"] == "installed"
    assert v["rustdesk"]["status"] == "available"


def test_view_leaves_manager_apps_to_the_manager():
    """winget says what it can update and remove; a name alone must not turn its apps to installed."""
    v = view(["Git", "Mozilla Firefox"], winget=["git.git"])
    assert v["git"]["status"] == "installed" and v["firefox"]["status"] == "available"


def test_only_manager_apps_can_be_uninstalled():
    v = view(["AuraPDF"], winget=["git.git"])
    assert v["git"]["removable"] is True
    assert v["aurapdf"]["removable"] is False and v["rustdesk"]["removable"] is False


def test_plan_does_not_offer_them_again():
    pm = FakePM({})
    p = setup_plan.build(host("windows"), {"winget": pm}, {"winget": set(), programs.KEY: {"mytool"}},
                         {"apps": ["gh_a_b", "rustdesk"], "tweaks": [], "custom_apps": [CUSTOM]}, "native", tweaks.Backends())
    assert {a["id"]: a["action"] for a in p["apps"]} == {"gh_a_b": "installed", "rustdesk": "install"}


def scan(api):
    done = threading.Event()
    api.subscribe(lambda ev: done.set() if ev["type"] == "catalog" else None)
    api.scan()
    assert done.wait(20) and api._scanning is False
    return {p["id"]: p for p in api.get_catalog()["packages"]}


def test_scan_finds_them_and_uninstall_refuses_them(make_api, monkeypatch):
    monkeypatch.setattr(programs, "_display_names", lambda: ["AuraPDF"])
    pm = FakePM({"Git.Git": ("1", "1")})
    api = make_api(pm)
    v = scan(api)
    assert v["aurapdf"]["status"] == v["git"]["status"] == "installed" and v["rustdesk"]["status"] == "available"
    assert api.uninstall_plan("aurapdf")["ok"] is False and api.uninstall("aurapdf")["ok"] is False
    assert pm.ran == []


def test_scan_ends_when_the_list_cannot_be_read(make_api, monkeypatch):
    monkeypatch.setattr(programs, "_display_names", lambda: 1 / 0)
    v = scan(make_api(FakePM({"Git.Git": ("1", "1")})))
    assert v["git"]["status"] == "installed" and v["aurapdf"]["status"] == "available"
