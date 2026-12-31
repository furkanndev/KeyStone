"""Build a standalone KeyStone for the current OS with PyInstaller.

    python tools/build.py            ->  dist/KeyStone.exe | dist/KeyStone.app | dist/keystone
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEP = os.pathsep
sys.path.insert(0, str(ROOT))
from keystone import __version__  # noqa: E402


def _write_win_version_file(path: Path, version: str) -> Path:
    parts = [int(p) for p in version.split(".")[:4]]
    while len(parts) < 4:
        parts.append(0)
    ver_tuple = tuple(parts)
    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={ver_tuple},
    prodvers={ver_tuple},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          '040904B0',
          [
            StringStruct('CompanyName', 'KeyStone'),
            StringStruct('FileDescription', 'KeyStone'),
            StringStruct('FileVersion', '{version}'),
            StringStruct('InternalName', 'KeyStone'),
            StringStruct('OriginalFilename', 'KeyStone-{version}.exe'),
            StringStruct('ProductName', 'KeyStone'),
            StringStruct('ProductVersion', '{version}')
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def main() -> None:
    os.chdir(ROOT)
    # Only the scratch folder is wiped; dist/ keeps earlier versions (PyInstaller replaces just this version's own output).
    shutil.rmtree("build", ignore_errors=True)
    name = f"KeyStone-{__version__}" if sys.platform != "linux" else f"keystone-{__version__}"
    args = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--name", name,
        "--add-data", f"keystone/ui{SEP}ui",
        "--add-data", f"keystone/data{SEP}data",
        "--collect-submodules", "keystone",
        "--exclude-module", "tkinter",
        "--exclude-module", "PyQt5", "--exclude-module", "PyQt6", "--exclude-module", "PySide6",
    ]
    if sys.platform == "win32":
        ver_file = _write_win_version_file(ROOT / "build" / "version_info.txt", __version__)
        args += ["--onefile", "--windowed", "--icon", "keystone/ui/assets/icon.ico",
                 "--version-file", str(ver_file),
                 "--hidden-import", "webview.platforms.edgechromium"]
    elif sys.platform == "darwin":
        args += ["--windowed", "--icon", "keystone/ui/assets/icon.icns" if Path("keystone/ui/assets/icon.icns").exists()
                 else "keystone/ui/assets/icon.png",
                 "--osx-bundle-identifier", "dev.furkann.keystone",
                 "--hidden-import", "webview.platforms.cocoa"]
    else:
        args += ["--onefile", "--hidden-import", "webview.platforms.gtk"]
    args += ["--paths", ".", "tools/launcher.py"]
    print("$", " ".join(args))
    subprocess.check_call(args)
    out = ROOT / "dist"
    print("built:", ", ".join(p.name for p in out.iterdir()), f"({platform.system()} {platform.machine()})")


if __name__ == "__main__":
    main()
