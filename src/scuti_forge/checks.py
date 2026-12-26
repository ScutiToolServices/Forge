"""Checks of caller input, before anything reaches a sandbox."""

from __future__ import annotations

import math
import posixpath
import re

from .types import NAME_RE, Invalid, Limits

JOB_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
MAX_JOB_TIMEOUT = 600.0
DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")


def check_name(name: str) -> None:
    if not isinstance(name, str) or re.fullmatch(NAME_RE, name) is None:
        raise Invalid("invalid sandbox name")


def check_owner(owner: str) -> str:
    if not isinstance(owner, str) or not owner or "\x00" in owner:
        raise Invalid("invalid owner")
    return owner


def check_idle_minutes(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise Invalid("invalid idle_minutes")
    return value


def check_limits(limits: Limits | None) -> Limits:
    if limits is None:
        return Limits()
    if not isinstance(limits, Limits):
        raise Invalid("invalid limits")
    cpus = limits.cpus
    if (
        isinstance(cpus, bool)
        or not isinstance(cpus, (int, float))
        or not math.isfinite(cpus)
        or cpus <= 0
    ):
        raise Invalid("invalid limits")
    if isinstance(limits.memory_mb, bool) or not isinstance(limits.memory_mb, int) or limits.memory_mb <= 0:
        raise Invalid("invalid limits")
    if isinstance(limits.pids, bool) or not isinstance(limits.pids, int) or limits.pids <= 0:
        raise Invalid("invalid limits")
    return Limits(cpus=float(cpus), memory_mb=int(limits.memory_mb), pids=int(limits.pids))


def check_timeout(timeout: float) -> float:
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout < 0
        or timeout > MAX_JOB_TIMEOUT
    ):
        raise Invalid("invalid timeout")
    return float(timeout)


def check_offset(offset: int) -> int:
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise Invalid("invalid offset")
    return offset


def check_limit(limit: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise Invalid("invalid limit")
    return limit


def check_job(job: str) -> str:
    if not isinstance(job, str) or JOB_RE.fullmatch(job) is None:
        raise Invalid("invalid job id")
    return job


def workspace_path(path: str) -> str:
    if (
        not isinstance(path, str)
        or not path
        or "\x00" in path
        or "\\" in path
        or DRIVE_PREFIX.match(path)
    ):
        raise Invalid("invalid path")
    if path.startswith("/"):
        normalized = posixpath.normpath(path)
        if normalized == "/workspace":
            return normalized
        if not normalized.startswith("/workspace/"):
            raise Invalid("path is outside /workspace")
        return normalized
    normalized = posixpath.normpath(path)
    if normalized == "/" or normalized == ".." or normalized.startswith("../"):
        raise Invalid("path is outside /workspace")
    if normalized == ".":
        return "/workspace"
    return "/workspace/" + normalized
