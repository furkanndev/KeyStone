"""More Windows settings: taskbar and Start pins, network drives and proxy, power plan, scheduled tasks."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from ...core import proc
from ...core.system import WINDOWS, SystemInfo
from ..base import SAME, Ctx, Item, copy_file, restore_file
from .extra import _local
from .more import _config_root, reg_exists, restart_explorer


def _parts(*items: tuple[str, str, str, int]) -> dict | None:
    """Detection result from (part id, Turkish label, English label, size)."""
    if not items:
        return None
    parts = [{"id": i, "name": {"tr": tr, "en": en}, "group": "", "count": 1, "size": size} for i, tr, en, size in items]
    return {"count": len(parts), "size": sum(p["size"] for p in parts), "detail": "", "parts": parts}


# ----------------------------------------------------------------------------- taskbar and Start

class Taskbar(Item):
    id = "taskbar"
    name = {"tr": "Görev çubuğu ve Başlat", "en": "Taskbar and Start"}
    desc = {"tr": "Görev çubuğuna ve Başlat menüsüne sabitlenenler, görev çubuğunun konumu ve gizlenme ayarı.",
            "en": "Pins on the taskbar and Start menu, plus the taskbar's position and auto-hide setting."}
    oses = (WINDOWS,)
    restore_on = SAME
    LAYOUT = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\StuckRects3"
    PINS = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Taskband"

    @staticmethod
    def _pins(info: SystemInfo) -> Path:
        return _config_root(info) / "Microsoft" / "Internet Explorer" / "Quick Launch" / "User Pinned" / "TaskBar"

    @staticmethod
    def _start(info: SystemInfo) -> Path:
        return _local(info) / "Packages" / "Microsoft.Windows.StartMenuExperienceHost_cw5n1h2txyewy" / "LocalState" / "start2.bin"

    def detect(self, info):
        found = []
        if self._pins(info).is_dir():
            found.append(("pins", "Görev çubuğuna sabitlenenler", "Taskbar pins", 32 * 1024))
        if self._start(info).is_file():
            found.append(("start", "Başlat menüsüne sabitlenenler", "Start menu pins", self._start(info).stat().st_size))
        if found and reg_exists(self.LAYOUT):
            found.append(("layout", "Görev çubuğu konumu", "Taskbar position", 1024))
        return _parts(*found)

    def backup(self, ctx: Ctx) -> dict:
        chosen = ctx.selected()
        done = []
        for part in ("pins", "start", "layout"):
            if chosen is not None and part not in chosen:
                continue
            if part == "start":
                ok = self._start(ctx.info).is_file()
                if ok:
                    copy_file(self._start(ctx.info), ctx.dir / "start2.bin")
            else:
                key = self.PINS if part == "pins" else self.LAYOUT
                ok = proc.run(["reg", "export", key, str(ctx.dir / f"{part}.reg"), "/y"], timeout=30).ok
            if ok and part == "pins":
                # The registry value only refers to these shortcuts; one without the other pins nothing.
                for f in self._pins(ctx.info).glob("*.lnk"):
                    copy_file(f, ctx.dir / "pins" / f.name)
            if ok:
                done.append(part)
        return {"count": len(done), "parts": done}

    def restore(self, ctx: Ctx, meta: dict) -> dict:
        n = 0
        for part in meta.get("parts", []):
            if part == "start":
                target = self._start(ctx.info)
                if not target.parent.is_dir():
                    ctx.log(ctx.t("Başlat menüsü sabitlenenleri bu Windows sürümünde desteklenmiyor",
                                  "Start menu pins are not supported on this Windows version"))
                    continue
                restore_file(ctx.dir / "start2.bin", target)
                proc.run(["taskkill", "/F", "/IM", "StartMenuExperienceHost.exe"], timeout=15)
                n += 1
                continue
            if part == "pins":
                for f in (ctx.dir / "pins").glob("*.lnk"):
                    restore_file(f, self._pins(ctx.info) / f.name)
            if part in ("pins", "layout"):
                n += proc.run(["reg", "import", str(ctx.dir / f"{part}.reg")], timeout=30).ok
        restart_explorer()
        return {"restored": n}


# ----------------------------------------------------------------------------- network

class NetworkSettings(Item):
    id = "network"
    name = {"tr": "Ağ sürücüleri ve proxy", "en": "Network drives and proxy"}
    desc = {"tr": "Harfe bağlı ağ sürücüleri ve proxy ayarları. Parolalar alınmaz; sürücüler yeniden oturum açınca görünür.",
            "en": "Mapped network drives and proxy settings. Passwords are not included; drives show up after signing in again."}
    oses = (WINDOWS,)
    restore_on = SAME
    DRIVES = "Network"
    PROXY = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    PROXY_VALUES = ("ProxyEnable", "ProxyServer", "ProxyOverride", "AutoConfigURL")

    def _drives(self) -> list[str]:
        import winreg  # type: ignore
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.DRIVES) as k:
                return [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
        except OSError:
            return []

    def _proxy(self) -> dict:
        import winreg  # type: ignore
        out = {}
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.PROXY) as k:
                for name in self.PROXY_VALUES:
                    try:
                        out[name] = winreg.QueryValueEx(k, name)[0]
                    except OSError:
                        pass
        except OSError:
            pass
        # Windows always writes ProxyEnable=0; on its own that means "no proxy".
        return out if any(v for v in out.values()) else {}

    def detect(self, info):
        try:
            drives, proxy = self._drives(), self._proxy()
        except ImportError:
            return None
        found = []
        if drives:
            names = ", ".join(f"{d}:" for d in drives)
            found.append(("drives", f"Ağ sürücüleri ({names})", f"Network drives ({names})", 1024))
        if proxy:
            found.append(("proxy", "Proxy", "Proxy", 256))
        return _parts(*found)

    def backup(self, ctx: Ctx) -> dict:
        chosen = ctx.selected()
        drives = self._drives() if chosen is None or "drives" in chosen else []
        if drives and not proc.run(["reg", "export", "HKCU\\" + self.DRIVES, str(ctx.dir / "drives.reg"), "/y"], timeout=30).ok:
            raise RuntimeError("reg export failed")
        proxy = self._proxy() if chosen is None or "proxy" in chosen else {}
        (ctx.dir / "proxy.json").write_text(json.dumps(proxy), encoding="utf-8")
        return {"count": len(drives) + bool(proxy), "drives": drives}

    def restore(self, ctx: Ctx, meta: dict) -> dict:
        n = 0
        if meta.get("drives"):
            n += proc.run(["reg", "import", str(ctx.dir / "drives.reg")], timeout=30).ok
        proxy = json.loads((ctx.dir / "proxy.json").read_text(encoding="utf-8"))
        if proxy:
            import winreg  # type: ignore
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.PROXY) as k:
                for name in self.PROXY_VALUES:
                    if name in proxy:
                        v = proxy[name]
                        winreg.SetValueEx(k, name, 0, winreg.REG_DWORD if isinstance(v, int) else winreg.REG_SZ, v)
            n += 1
        return {"restored": n}


# ----------------------------------------------------------------------------- power plan

GUID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"


def parse_power(text: str) -> dict:
    """``powercfg /query`` output -> {"scheme": guid, "values": {"subgroup/setting": [plugged in, on battery]}}.

    The wording is localised, so only indentation, GUIDs and hex numbers are used.
    """
    scheme = sub = setting = ""
    values: dict[str, list[int]] = {}
    hexes: list[int] = []

    def flush() -> None:
        # The current values follow the optional minimum / maximum / increment lines.
        if setting and len(hexes) >= 2:
            values[f"{sub}/{setting}"] = hexes[-2:]

    for line in text.splitlines():
        guid = re.search(GUID, line)
        if guid:
            depth = len(line) - len(line.lstrip())
            flush()
            hexes, setting = [], ""
            if depth == 0:
                scheme = guid.group(0)
            elif depth <= 2:
                sub = guid.group(0)
            else:
                setting = guid.group(0)
            continue
        m = re.search(r"\b0x([0-9a-fA-F]+)\s*$", line)
        if m:
            hexes.append(int(m.group(1), 16))
    flush()
    return {"scheme": scheme, "values": values}


class PowerPlan(Item):
    id = "power_plan"
    name = {"tr": "Güç planı", "en": "Power plan"}
    desc = {"tr": "Etkin güç planının ayarları: ekran ve uyku süreleri, kapak ve güç düğmesi, işlemci sınırları.",
            "en": "Settings of the active power plan: display and sleep timers, lid and power button, processor limits."}
    oses = (WINDOWS,)
    restore_on = SAME

    @staticmethod
    def _query() -> dict:
        return parse_power(proc.run(["powercfg", "/query", "SCHEME_CURRENT"], timeout=30).out)

    def detect(self, info):
        n = len(self._query()["values"])
        return {"count": n, "size": n * 100, "detail": ""} if n else None

    def backup(self, ctx: Ctx) -> dict:
        data = self._query()
        if not data["values"]:
            raise RuntimeError("powercfg returned no settings")
        (ctx.dir / "power.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
        return {"count": len(data["values"])}

    def restore(self, ctx: Ctx, meta: dict) -> dict:
        data = json.loads((ctx.dir / "power.json").read_text(encoding="utf-8"))
        if re.fullmatch(GUID, str(data.get("scheme", ""))):
            # Fails harmlessly for a plan that only existed on the old computer; its values go into the current one.
            proc.run(["powercfg", "/setactive", data["scheme"]], timeout=15)
        now = self._query()["values"]
        changed = failed = 0
        for key, pair in data.get("values", {}).items():
            if key not in now:                # hardware this computer does not have
                continue
            ctx.token.check()
            sub, setting = key.split("/")
            for cmd, old, new in zip(("/setacvalueindex", "/setdcvalueindex"), now[key], pair):
                if old != new:
                    ok = proc.run(["powercfg", cmd, "SCHEME_CURRENT", sub, setting, str(int(new))], timeout=15).ok
                    changed += ok
                    failed += not ok
        proc.run(["powercfg", "/setactive", "SCHEME_CURRENT"], timeout=15)
        ctx.log(ctx.t(f"{changed} güç ayarı değiştirildi", f"{changed} power settings changed"))
        if failed:
            ctx.log(ctx.t(f"{failed} güç ayarı yazılamadı", f"{failed} power settings could not be written"))
        return {"restored": changed, "failed": failed}


# ----------------------------------------------------------------------------- scheduled tasks

LIST_TASKS = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$s = New-Object -ComObject Schedule.Service; $s.Connect()
function Walk($f) {
  foreach ($t in $f.GetTasks(0)) { [pscustomobject]@{ path = $t.Path; xml = $t.Xml } }
  foreach ($c in $f.GetFolders(0)) { if ($c.Path -ne '\Microsoft') { Walk $c } }
}
ConvertTo-Json -Compress -InputObject @(Walk $s.GetFolder('\'))
"""
# Re-created by the program that owns them, or tied to the old account's SID.
NOT_MINE = re.compile(r"update|S-1-5-21-|^\\(Mozilla\\|PlatformExperiencesHelper|CreateExplorerShellUnelevatedTask$)", re.I)
ACCOUNT = re.compile(r"<UserId>(?!S-1-5-(?:18|19|20)<)[^<]*</UserId>")


class ScheduledTasks(Item):
    id = "scheduled_tasks"
    name = {"tr": "Zamanlanmış görevler", "en": "Scheduled tasks"}
    desc = {"tr": "Görev Zamanlayıcı'daki kendi görevleriniz. Windows'un ve güncelleyicilerin görevleri alınmaz; var olan görev değiştirilmez.",
            "en": "Your own Task Scheduler tasks. Windows' and updaters' tasks are left out; an existing task is never replaced."}
    oses = (WINDOWS,)
    restore_on = SAME

    @staticmethod
    def _tasks() -> dict[str, str]:
        r = proc.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", LIST_TASKS], timeout=60)
        try:
            data = json.loads(r.out.lstrip("\ufeff").strip())
        except ValueError:
            return {}
        return {t["path"]: t["xml"] for t in data if t.get("path") and t.get("xml")}

    def _mine(self) -> dict[str, str]:
        return {p: x for p, x in self._tasks().items() if not NOT_MINE.search(p)}

    def detect(self, info):
        tasks = self._mine()
        if not tasks:
            return None
        parts = [{"id": p, "name": p.lstrip("\\"), "group": "", "count": 1, "size": len(x)} for p, x in sorted(tasks.items())]
        return {"count": len(parts), "size": sum(p["size"] for p in parts), "parts": parts,
                "detail": ", ".join(p["name"] for p in parts[:3])}

    def backup(self, ctx: Ctx) -> dict:
        chosen = ctx.selected()
        tasks = {p: x for p, x in self._mine().items() if chosen is None or p in chosen}
        (ctx.dir / "tasks.json").write_text(json.dumps(tasks, ensure_ascii=False, indent=1), encoding="utf-8")
        ctx.log(", ".join(p.lstrip("\\") for p in tasks) or "—")
        return {"count": len(tasks)}

    def restore(self, ctx: Ctx, meta: dict) -> dict:
        tasks = json.loads((ctx.dir / "tasks.json").read_text(encoding="utf-8"))
        have = {p.casefold() for p in self._tasks()}
        # Tasks name the account they run as; the old account does not exist here.
        me = "\\".join(x for x in (os.environ.get("USERDOMAIN", ""), os.environ.get("USERNAME", "")) if x)
        me = me.replace("&", "&amp;").replace("<", "&lt;")
        made, failed = 0, []
        for path, xml in tasks.items():
            ctx.token.check()
            if path.casefold() in have:
                ctx.log(ctx.t(f"↷ {path}: zaten var", f"↷ {path}: already there"))
                continue
            f = ctx.dir / "task.xml"
            f.write_text(ACCOUNT.sub(lambda _m: f"<UserId>{me}</UserId>", xml), encoding="utf-16")
            ok = proc.run(["schtasks", "/create", "/tn", path, "/xml", str(f)], timeout=30).ok
            ctx.log(f"{'✓' if ok else '✗'} {path}")
            if ok:
                made += 1
            else:
                failed.append(path)
        if failed and not ctx.info.is_admin:
            ctx.log(ctx.t("Bazı görevler yönetici izni ister; KeyStone'u yönetici olarak açıp yeniden deneyin.",
                          "Some tasks need administrator rights; run KeyStone as administrator and try again."))
        return {"restored": made, "failed": failed}
