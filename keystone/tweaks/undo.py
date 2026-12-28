"""Remembers what a tweak replaced, so switching it off brings back the user's own setting.

Before a tweak is applied, each of its operations is asked for the current value (``Op.capture``). Operations that
cannot tell (commands, app removals) and tweaks switched on before this existed fall back to their built-in undo.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from .engine import Backends, Tweak

FILE = "tweak_undo.json"


class UndoStore:
    """``{tweak id: {operation slot: captured value}}``, kept in ``path`` (or only in memory without one)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._data: dict[str, dict] = {}
        if path:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self._data = {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}
            except (OSError, ValueError):
                pass

    def _put(self, tid: str, record: dict | None) -> None:
        with self._lock:
            if record:
                self._data[tid] = record
            else:
                self._data.pop(tid, None)
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=1), encoding="utf-8")
                os.replace(tmp, self.path)

    def apply(self, t: Tweak, b: Backends) -> None:
        old = self._data.get(t.id, {})
        ops = [(op, op.slot()) for op in t.ops if op.slot()]
        on = {slot for op, slot in ops if op.at_target(b)}
        # Everything already in effect and no record: the originals are unknown, so do not mistake these for them.
        if ops and (old or len(on) < len(ops)):
            record = {}
            for op, slot in ops:
                got = old[slot] if slot in on and slot in old else op.capture(b)
                if got is not None:
                    record[slot] = got
            self._put(t.id, record)         # before anything changes, so a crash half-way loses nothing
        t.apply(b)

    def revert(self, t: Tweak, b: Backends) -> None:
        saved = self._data.get(t.id)
        if not saved:
            return t.revert(b)
        for op in reversed(t.ops):
            was = saved.get(op.slot())
            if was is None:
                op.revert(b)
            elif op.at_target(b):           # otherwise it was changed by hand since; leave that alone
                op.put_back(b, was)
        if t.state(b):                      # the user's own values amount to the tweak: off still has to mean off
            t.revert(b)
        self._put(t.id, None)
