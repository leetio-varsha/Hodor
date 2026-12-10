"""Stay quiet while Tiho is on a call.

Tiho (the owner's call assistant) records calls: what Hodor says would land in the system
audio of the call, and what is said to him in its microphone track. Tiho says when a call
is on in `~/Library/Application Support/Tiho/call-state.json`, rewritten atomically on
every change:

    {"call": true, "listening": true, "pid": 4242, "updatedAt": "...", "v": 1}

Hodor is quiet while the chosen field is true AND the process `pid` is a running Tiho: a
crash or a reboot leaves the last state behind and the pid may belong to something else
by then. No file, unreadable JSON, a dead or foreign pid: Hodor works as usual.

The file is replaced by rename, so it is polled by mtime; a watch on the inode would die
with the first write. Contract: Tiho repo, app/README.md, "Other tools on the microphone".
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

STATE = Path(os.environ.get(
    "HODOR_CALL_STATE", Path.home() / "Library" / "Application Support" / "Tiho" / "call-state.json"
))
# `call`: a process is on the microphone right now; false about 5 s after the call ends.
# `listening`: Tiho's tracks are up, which lasts a minute longer. The owner chose `call`.
FIELD = os.environ.get("HODOR_QUIET_ON", "call")
POLL_SECONDS = 0.7


def is_tiho(pid: int) -> bool:
    """`pid` is a running process whose name ends with Tiho."""
    try:
        out = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0 and out.stdout.strip().endswith("Tiho")


class CallState:
    """`quiet()` is cheap to call often: the file is re-read only when its mtime changes,
    and the pid is checked only while the file says a call is on."""

    def __init__(self, path: Path = STATE, field: str = FIELD, is_tiho=is_tiho):
        self.path, self.field, self._is_tiho = path, field, is_tiho
        self._mtime: float | None = None
        self._flag = False
        self._pid: int | None = None

    def _read(self) -> None:
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            self._mtime, self._flag, self._pid = None, False, None
            return
        if mtime == self._mtime:
            return
        self._mtime = mtime
        try:
            data = json.loads(self.path.read_text())
            self._flag = data.get(self.field) is True
            self._pid = int(data["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            self._flag, self._pid = False, None

    def quiet(self) -> bool:
        self._read()
        return bool(self._flag and self._pid and self._is_tiho(self._pid))
