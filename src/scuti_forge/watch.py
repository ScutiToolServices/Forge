"""What a sandbox uses right now."""

from __future__ import annotations

import json
import time
from typing import Any

from .job_scripts import DISK_SCRIPT
from .runner import Runner
from .types import ForgeError

DISK_SECONDS = 60.0


class SandboxWatch:
    def __init__(self, runner: Runner) -> None:
        self._runner = runner
        self._disk: dict[str, tuple[float, dict[str, Any] | None]] = {}

    def forget(self, name: str) -> None:
        self._disk.pop(name, None)

    async def look(self, name: str) -> dict[str, Any]:
        """Never starts the sandbox and never counts as activity."""
        backend = self._runner.backend
        state = await backend.state(name)
        running = state == "running" and name not in self._runner.closed
        usage = await backend.usage(name) if running else None
        return {
            "usage": usage,
            "disk": await self._read_disk(name) if running else None,
            "outdated": state != "missing" and name not in self._runner.closed and await backend.outdated(name),
        }

    async def _read_disk(self, name: str) -> dict[str, Any] | None:
        at, disk = self._disk.get(name, (0.0, None))
        if time.monotonic() - at < DISK_SECONDS and at:
            return disk
        try:
            result = await self._runner.exec_py(name, DISK_SCRIPT, timeout=25.0)
            value = json.loads(result.output) if result.exit_code == 0 else None
        except (ForgeError, ValueError):
            value = None  # a very large folder takes too long to count
        disk = value if isinstance(value, dict) else None
        self._disk[name] = (time.monotonic(), disk)
        return disk
