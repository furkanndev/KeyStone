"""Third-party Windows drivers, exported before a format and reinstalled afterwards.

Backup:  dism /online /export-driver /destination:<folder>
Restore: pnputil /add-driver <package>.inf /install, once per exported package
Both need administrator rights.
"""
from __future__ import annotations

import os
from pathlib import Path

from ...core import proc
from ...core.system import WINDOWS, SystemInfo
from ..base import SAME, Ctx, Item, dir_size

# 259: nothing newer to install, 1641 / 3010: done, restart needed.
PNPUTIL_OK = (0, 259, 1641, 3010)
PNPUTIL_REBOOT = (1641, 3010)


def _published_infs() -> list[Path]:
    """Third-party driver packages are published as %SystemRoot%\\INF\\oemNN.inf (readable without admin)."""
    return list((Path(os.environ.get("SystemRoot", r"C:\Windows")) / "INF").glob("oem*.inf"))


def _require_admin(ctx: Ctx) -> None:
    if not ctx.info.is_admin:
        raise RuntimeError(ctx.t("Sürücü işlemleri yönetici yetkisi ister; KeyStone'u yönetici olarak başlatın.",
                                 "Driver backup and restore need administrator rights; run KeyStone as administrator."))


class Drivers(Item):
    id = "drivers"
    name = {"tr": "Aygıt sürücüleri", "en": "Device drivers"}
    desc = {"tr": "Format öncesi üçüncü taraf sürücüleri DISM ile dışa aktarır, sonrasında geri kurar. Yönetici izni gerekir; "
                  "birkaç GB olabilir ve geçici olarak bunun yaklaşık 3 katı boş alan ister.",
            "en": "Exports third-party drivers with DISM before a format and reinstalls them afterwards. Needs admin rights; "
                  "can be several GB and temporarily needs about 3x that in free space."}
    oses = (WINDOWS,)
    restore_on = SAME
    heavy = True

    def meta(self, info):
        return {**super().meta(info), "heavy": True, "needs_admin": True}

    def detect(self, info):
        n = len(_published_infs())
        # The size is unknown until DISM has exported the packages.
        return {"count": n, "size": None, "detail": ""} if n else None

    def backup(self, ctx: Ctx) -> dict:
        _require_admin(ctx)
        ctx.log(ctx.t("Sürücüler dışa aktarılıyor, birkaç dakika sürebilir…", "Exporting drivers, this can take a few minutes…"))

        def line(text: str) -> None:
            if not text.startswith("["):          # DISM progress bar
                ctx.log(text)

        # /English keeps the output readable: localised console text uses the OEM code page.
        code = proc.stream(["dism", "/English", "/Online", "/Export-Driver", f"/Destination:{ctx.dir}"], line, ctx.token)
        if code != 0:
            raise RuntimeError(f"dism exit code {code}")
        count = sum(1 for d in ctx.dir.iterdir() if d.is_dir())
        ctx.log(ctx.t(f"{count} sürücü paketi yedeklendi", f"{count} driver packages backed up"))
        return {"count": count, "size": dir_size(ctx.dir)}

    def restore(self, ctx: Ctx, meta: dict) -> dict:
        _require_admin(ctx)
        infs = sorted(ctx.dir.rglob("*.inf"))
        installed, failed, reboot = 0, [], False
        # One package at a time, so a driver that will not install does not hide the result of the others.
        for inf in infs:
            ctx.token.check()
            # The output is localised (and garbled outside English), so report names and exit codes only.
            code = proc.stream(["pnputil", "/add-driver", str(inf), "/install"], lambda _: None, ctx.token)
            if code in PNPUTIL_OK:
                installed += 1
                reboot = reboot or code in PNPUTIL_REBOOT
                ctx.log(f"✓ {inf.name}")
            else:
                failed.append(inf.name)
                ctx.log(f"✗ {inf.name} (pnputil {code})")
        if not installed:
            raise RuntimeError(ctx.t("Hiçbir sürücü kurulamadı", "No driver could be installed"))
        ctx.log(ctx.t(f"{installed} sürücü kuruldu, {len(failed)} başarısız", f"{installed} drivers installed, {len(failed)} failed"))
        if reboot:
            ctx.log(ctx.t("Sürücüler için bilgisayarı yeniden başlatın", "Restart the computer to finish installing drivers"))
        return {"restored": installed, "failed": failed, "reboot": reboot}
