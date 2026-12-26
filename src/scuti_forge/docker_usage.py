"""Docker's statistics as the use of one sandbox."""

from __future__ import annotations

from typing import Any

from .types import Usage


def read_usage(stats: dict[str, Any]) -> Usage:
    cpu, before = stats.get("cpu_stats") or {}, stats.get("precpu_stats") or {}
    used = (cpu.get("cpu_usage") or {}).get("total_usage", 0) - (before.get("cpu_usage") or {}).get("total_usage", 0)
    passed = cpu.get("system_cpu_usage", 0) - before.get("system_cpu_usage", 0)
    memory = stats.get("memory_stats") or {}
    # Files that Linux keeps in memory go when the space is needed.
    cache = (memory.get("stats") or {}).get("inactive_file", 0)
    return Usage(
        cpu_percent=round(used / passed * cpu.get("online_cpus", 1) * 100, 1) if passed > 0 else 0.0,
        memory_mb=max(0, memory.get("usage", 0) - cache) // (1024 * 1024),
        processes=(stats.get("pids_stats") or {}).get("current", 0),
    )
