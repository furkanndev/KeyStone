"""What jobs leave on disk: a log of each one, and what an install still had to do when the program stopped.

Every write is best effort. A full or read-only disk must never stop a job.
"""
from __future__ import annotations

import json
import os
import platform
from datetime import datetime
from pathlib import Path

from . import __version__

KEEP_LOGS = 40
OPEN = ("queued", "running")


class JobRecords:
    def __init__(self, data_dir: Path | None) -> None:
        self.logs = data_dir / "logs" if data_dir else None
        self.pending = data_dir / "pending" if data_dir else None
        self._left: list[tuple[Path, dict]] = []        # installs an earlier run of the program did not finish
        for f in sorted(self.pending.glob("*.json")) if self.pending and self.pending.is_dir() else []:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("apps"):
                    self._left.append((f, data))
            except (OSError, ValueError):
                pass

    # -- unfinished installs ----------------------------------------------------
    def remember(self, job) -> None:
        """Note the apps ``job`` still has to install; forgets the job once there are none."""
        if not self.pending or job.resume is None:
            return
        apps = [{"id": i, "name": job.items[i]["name"]} for i in job.order if job.items[i]["state"] in OPEN]
        f = self.pending / f"{job.id}.json"
        try:
            if not apps:
                f.unlink(missing_ok=True)
                return
            self.pending.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps({"apps": apps, "custom": job.resume}, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, f)
        except OSError:
            pass

    def forget(self, job) -> None:
        if self.pending:
            try:
                (self.pending / f"{job.id}.json").unlink(missing_ok=True)
            except OSError:
                pass

    def interrupted(self) -> list[dict]:
        return [a for _, d in self._left for a in d["apps"]]

    def take(self) -> list[dict]:
        """The unfinished installs, handed over once."""
        out, self._left = self._left, []
        for f, _ in out:
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass
        return [d for _, d in out]

    # -- logs -------------------------------------------------------------------
    def open_log(self, job) -> None:
        if not self.logs:
            return
        try:
            self.logs.mkdir(parents=True, exist_ok=True)
            old = sorted(self.logs.glob("*.log"))
            for f in old[:max(0, len(old) - KEEP_LOGS + 1)]:
                f.unlink(missing_ok=True)
            name = f"{datetime.now():%Y-%m-%d_%H%M%S}_{job.title}_{job.id}.log"
            job.file = open(self.logs / name, "w", encoding="utf-8", errors="replace", buffering=1)     # line by line
            job.file.write(f"KeyStone {__version__} · {platform.platform()} · {job.kind}/{job.title}\n")
        except OSError:
            job.file = None

    def line(self, job, text: str) -> None:
        if job.file:
            try:
                job.file.write(f"{datetime.now():%H:%M:%S} {text}\n")
            except (OSError, ValueError):
                job.file = None

    def close_log(self, job) -> None:
        for i in job.order:
            it = job.items[i]
            self.line(job, f"{i}: {it['state']}" + (f" ({it['note']})" if it["note"] else ""))
        self.line(job, f"== {job.state} {job.error}".rstrip())
        if job.file:
            try:
                job.file.close()
            except OSError:
                pass
            job.file = None

    def recent(self, count: int = 10, limit: int = 60_000) -> list[tuple[str, str]]:
        """(name, last part of the text) of the newest logs, newest first."""
        out = []
        for f in sorted(self.logs.glob("*.log"), reverse=True)[:count] if self.logs and self.logs.is_dir() else []:
            try:
                out.append((f.name, f.read_text(encoding="utf-8", errors="replace")[-limit:]))
            except OSError:
                pass
        return out
