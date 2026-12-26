"""Docker errors as Forge errors, without host details."""

from __future__ import annotations

import asyncio
from typing import NoReturn

import aiohttp
from aiodocker import DockerError

from .types import BackendDown, ForgeError, NotFound


def is_unreachable(exc: BaseException) -> bool:
    if isinstance(exc, DockerError):
        return getattr(exc, "status", None) == 900
    return isinstance(exc, (aiohttp.ClientError, OSError, asyncio.TimeoutError))


def fail(
    exc: BaseException,
    *,
    missing: str = "Sandbox not found",
    action: str = "Docker request failed",
) -> NoReturn:
    """Map a Docker or transport exception to a safe ForgeError without host details."""
    if isinstance(exc, ForgeError):
        raise exc
    if isinstance(exc, DockerError):
        if getattr(exc, "status", None) == 404:
            raise NotFound(missing) from None
        if is_unreachable(exc):
            raise BackendDown("Docker is not reachable") from None
        raise ForgeError(action) from None
    if is_unreachable(exc):
        raise BackendDown("Docker is not reachable") from None
    raise exc


def missing_archive(exc: DockerError, name: str) -> str:
    message = getattr(exc, "message", "") or ""
    if "No such container" in message:
        return f"Sandbox {name} not found"
    return "File not found"
