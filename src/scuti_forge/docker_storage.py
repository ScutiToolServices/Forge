"""Backups of a sandbox, and the move of an old home folder into its own volume."""

from __future__ import annotations

import contextlib
from typing import Any

import aiohttp
from aiodocker import Docker, DockerError

from .docker_config import HOME, HOME_PREFIX, LIST, LOAD, SAVE, folder_mount, helper_config, home_mount, workspace_mount
from .docker_errors import fail
from .docker_helper import run_helper
from .types import Backup, ForgeError, Sandbox

COPY_IMAGE = "forge-home-copy"
WORK_TIMEOUT = 6 * 3600.0


async def has_volume(client: Docker, name: str) -> bool:
    try:
        await client.volumes.get(name)
        return True
    except DockerError as exc:
        if getattr(exc, "status", None) == 404:
            return False
        fail(exc, action="Could not check the storage of the sandbox")
    except (aiohttp.ClientError, OSError) as exc:
        fail(exc, action="Could not check the storage of the sandbox")


async def delete_volume(client: Docker, name: str) -> None:
    try:
        await (await client.volumes.get(name)).delete()
    except DockerError as exc:
        if getattr(exc, "status", None) != 404:
            fail(exc, action="Could not delete the storage of the sandbox")
    except (aiohttp.ClientError, OSError) as exc:
        fail(exc, action="Could not delete the storage of the sandbox")


async def _data_mounts(client: Docker, sandbox: Sandbox, read_only: bool) -> list[dict[str, Any]]:
    # Naming a missing volume would make an empty one, and a backup would lack the home folder.
    if not await has_volume(client, f"{HOME_PREFIX}{sandbox.name}"):
        raise ForgeError("Rebuild this sandbox once first: its home folder cannot be backed up or restored before that")
    return [workspace_mount(sandbox, "/data/workspace", read_only), home_mount(sandbox.name, "/data/home", read_only)]


async def save(client: Docker, image: str, sandbox: Sandbox, folder: str, file: str, keep: int) -> None:
    mounts = [*await _data_mounts(client, sandbox, True), folder_mount(folder, "/backup")]
    config = helper_config(image, SAVE, sandbox.name, file, str(keep), mounts=mounts, caps=["DAC_OVERRIDE"])
    await run_helper(client, config, "Could not write the backup", WORK_TIMEOUT)


async def load(client: Docker, image: str, sandbox: Sandbox, folder: str, file: str) -> None:
    mounts = [*await _data_mounts(client, sandbox, False), folder_mount(folder, "/backup", True)]
    caps = ["CHOWN", "DAC_OVERRIDE", "FOWNER"]
    config = helper_config(image, LOAD, sandbox.name, file, mounts=mounts, caps=caps)
    await run_helper(client, config, "Could not restore the backup", WORK_TIMEOUT)


async def find(client: Docker, image: str, name: str, folder: str) -> list[Backup]:
    config = helper_config(image, LIST, name, mounts=[folder_mount(folder, "/backup", True)], caps=["DAC_OVERRIDE"])
    lines = (await run_helper(client, config, "Could not read the backup folder")).splitlines()
    found = [line.rpartition(" ") for line in lines]
    return [Backup(file, int(size)) for file, _, size in found if file and size.isdigit()]


async def move_home(client: Docker, container: Any, name: str) -> None:
    """Copy the home folder of a container made before homes had a volume. Docker fills an
    empty volume from the image, so a throw-away image of the container does the copy."""
    volume, image = f"{HOME_PREFIX}{name}", f"{COPY_IMAGE}:{name}"
    await delete_volume(client, volume)
    try:
        await container.commit(repository=COPY_IMAGE, tag=name)
        check = helper_config(image, f'[ -n "$(ls -A {HOME})" ]', mounts=[home_mount(name)], caps=["DAC_OVERRIDE"])
        await run_helper(client, check, "Could not keep the home folder", WORK_TIMEOUT)
    except BaseException as exc:
        with contextlib.suppress(Exception):
            await delete_volume(client, volume)
        if isinstance(exc, (DockerError, aiohttp.ClientError, OSError)):
            fail(exc, action="Could not keep the home folder")
        raise
    finally:
        # It holds the sign-ins of the sandbox.
        with contextlib.suppress(DockerError, aiohttp.ClientError, OSError):
            await client.images.delete(image, force=True)
