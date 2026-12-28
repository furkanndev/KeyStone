"""Runs the interface tests (tests/ui, plain Node, no packages)."""
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="Node.js is not installed")
def test_interface():
    r = subprocess.run([NODE, "--test", "app.test.js"], cwd=Path(__file__).parent / "ui", capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stdout[-6000:] + r.stderr[-2000:]
