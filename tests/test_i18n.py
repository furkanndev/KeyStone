"""The interface strings: both languages complete, and every string the code asks for exists."""
import re
from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "keystone" / "ui"


def strings() -> dict[str, dict[str, str]]:
    text = (UI / "i18n.js").read_text(encoding="utf-8")
    tr, en = text.split("\n  en: {", 1)
    pair = re.compile(r'(?:^|[,{])\s*([a-z]\w*):\s*"((?:[^"\\]|\\.)*)"', re.M)
    return {"tr": dict(pair.findall(tr)), "en": dict(pair.findall(en))}


def test_both_languages_have_the_same_strings_and_placeholders():
    s = strings()
    assert len(s["tr"]) > 300
    assert set(s["tr"]) == set(s["en"])
    for k in s["tr"]:
        assert set(re.findall(r"\{\w+\}", s["tr"][k])) == set(re.findall(r"\{\w+\}", s["en"][k])), k


def test_every_string_used_by_the_interface_exists():
    known = strings()["en"]
    code = "".join((UI / f).read_text(encoding="utf-8") for f in ("app.js", "splash.js"))
    used = set(re.findall(r'\bt\("(\w+)"(?!\s*\+)', code)) | set(re.findall(r'"(sp_\w+)"', code))
    assert used - set(known) == set()


def test_every_reason_a_plan_or_job_can_give_has_a_text():
    from keystone.pkg.windows import REASONS
    known = strings()["en"]
    for r in {*REASONS.values(), "reboot", "still_installed", "auth"}:
        assert f"note_{r}" in known
    for r in ("duplicate", "needs_manager", "unsupported", "unknown", "skip", "other_os"):
        assert f"pl_r_{r}" in known
