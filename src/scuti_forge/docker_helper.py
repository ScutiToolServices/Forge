"""Runs one short-lived helper container and answers what it printed."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import aiohttp
from aiodocker import Docker, DockerError

from .docker_errors import fail
from .types import ForgeError


async def run_helper(client: Docker, config: dict[str, Any], action: str, timeout: float = 60.0) -> str:
    """`action` is the error text when it does not end with exit code 0."""
    try:
        helper = await client.containers.create(config)
        try:
            await helper.start()
            async with asyncio.timeout(timeout):
                result = await helper.wait()
            output = "".join(await helper.log(stdout=True))
        finally:
            with contextlib.suppress(DockerError, aiohttp.ClientError, OSError):
                await helper.delete(force=True)
    except TimeoutError:
        raise ForgeError(f"{action}: it took too long") from None
    except (DockerError, aiohttp.ClientError, OSError) as exc:
        fail(exc, missing=action, action=action)
    if result.get("StatusCode") != 0:
        raise ForgeError(action)
    return output
