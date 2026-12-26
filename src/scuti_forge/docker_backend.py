"""Docker backend for scuti_forge, built on aiodocker."""

from __future__ import annotations

import asyncio
import contextlib
import math
from typing import Any

import aiohttp
from aiodocker import Docker, DockerError

from . import docker_storage
from .docker_config import (
    BLOCK_LAN,
    CONTAINER_PREFIX,
    HOME,
    HOME_PREFIX,
    LAN_LABEL,
    NETWORK_NAME,
    OLD_PREFIX,
    OWN_EMPTY_FOLDER,
    SANDBOX_LABEL,
    VOLUME_PREFIX,
    folder_mount,
    helper_config,
    limit_config,
    sandbox_config,
)
from .docker_errors import fail, missing_archive
from .docker_helper import run_helper
from .docker_image import SandboxImage
from .docker_stream import DockerStream
from .docker_usage import read_usage
from .types import Backup, BackendDown, ExecResult, Exists, ForgeError, Limits, NotFound, Sandbox, Usage

MAX_EXEC_OUTPUT = 10 * 1024 * 1024
PING_TIMEOUT = 3.0
_DOCKER_ERRORS = (DockerError, aiohttp.ClientError, OSError)


def _container_name(name: str) -> str:
    return f"{CONTAINER_PREFIX}{name}"


def _consume_task(task: asyncio.Task[Any]) -> None:
    if not task.cancelled():
        task.exception()


def _has_home(container: Any) -> bool:
    return any(mount.get("Destination") == HOME for mount in container["Mounts"])


def _bounded(argv: list[str], timeout: float) -> list[str]:
    """Docker cannot stop an exec, so the process ends itself soon after the caller gave up."""
    return ["timeout", "-s", "KILL", str(math.ceil(timeout) + 1), *argv]


class DockerBackend:
    """Backend that runs each sandbox as one Docker container."""

    def __init__(self, url: str | None = None) -> None:
        self._url = url
        self._docker: Docker | None = None
        self._client_lock = asyncio.Lock()
        self._network_lock = asyncio.Lock()
        self._network_ready = False
        # Sandbox -> the start for which the local network is blocked.
        self._guarded: dict[str, str] = {}
        self._guard_lock = asyncio.Lock()
        self._image = SandboxImage()
        self.image = self._image.name

    async def _get_client(self) -> Docker:
        if self._docker is not None:
            return self._docker
        async with self._client_lock:
            if self._docker is not None:
                return self._docker
            try:
                self._docker = Docker(url=self._url)
            except Exception:
                raise BackendDown("Docker is not reachable") from None
            return self._docker

    async def ping(self) -> bool:
        try:
            client = await self._get_client()
            await asyncio.wait_for(client.version(), PING_TIMEOUT)
            return True
        except Exception:
            return False

    async def image_ready(self) -> bool:
        client = await self._get_client()
        return await self._image.exists(client)

    async def build_image(self) -> None:
        await self._image.build(await self._get_client())

    def build_log(self) -> str:
        return self._image.log()

    async def _ensure_network(self, client: Docker) -> None:
        if self._network_ready:
            return
        async with self._network_lock:
            if self._network_ready:
                return
            try:
                await client.networks.create(
                    {
                        "Name": NETWORK_NAME,
                        "Driver": "bridge",
                        "CheckDuplicate": True,
                        "Options": {"com.docker.network.bridge.enable_icc": "false"},
                        "Labels": {SANDBOX_LABEL: "1"},
                    }
                )
            except DockerError as exc:
                # Another caller, in this process or another, may have created it first.
                if getattr(exc, "status", None) != 409:
                    fail(exc, action="Could not create the sandbox network")
            except (aiohttp.ClientError, OSError) as exc:
                fail(exc, action="Could not create the sandbox network")
            self._network_ready = True

    async def _prepare_folder(self, client: Docker, folder: str) -> None:
        """Make a missing host folder and give a new or empty one to the sandbox user."""
        config = helper_config(self.image, OWN_EMPTY_FOLDER, mounts=[folder_mount(folder, "/folder")], caps=["CHOWN"])
        await run_helper(client, config, "Could not make the folder on the server")

    async def create(self, sandbox: Sandbox) -> None:
        client = await self._get_client()
        if not await self._image.exists(client):
            raise NotFound("Sandbox image is not built; build it first")
        if sandbox.network:
            await self._ensure_network(client)
        if sandbox.mount is not None:
            await self._prepare_folder(client, sandbox.mount)
        try:
            await client.containers.create(
                sandbox_config(sandbox, self.image), name=_container_name(sandbox.name)
            )
        except DockerError as exc:
            if getattr(exc, "status", None) == 409:
                raise Exists(f"Sandbox {sandbox.name} already exists") from None
            if getattr(exc, "status", None) == 404:
                raise NotFound("Sandbox image is not built; build it first") from None
            fail(exc, action="Could not create sandbox")
        except (aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Could not create sandbox")

    async def _find(self, client: Docker, container_name: str) -> Any | None:
        try:
            return await client.containers.get(container_name)
        except DockerError as exc:
            if getattr(exc, "status", None) == 404:
                return None
            fail(exc, action="Could not inspect sandbox")
        except (aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Could not inspect sandbox")

    async def _finish_rebuild(self, client: Docker, name: str) -> Any | None:
        """Clean up after a rebuild that was cut off; answers the container to go on with."""
        current = await self._find(client, _container_name(name))
        old = await self._find(client, f"{OLD_PREFIX}{name}")
        if old is None:
            return current
        if current is None:
            await old.rename(_container_name(name))
            return old
        await old.delete(force=True)
        return current

    async def rebuild(self, sandbox: Sandbox) -> None:
        client = await self._get_client()
        name = sandbox.name
        if not await self._image.exists(client):
            raise NotFound("Sandbox image is not built; build it first")
        try:
            current = await self._finish_rebuild(client, name)
            if current is not None:
                if current["State"]["Running"]:
                    await current.stop(t=5)
                if not _has_home(current):
                    await docker_storage.move_home(client, current, name)
                await current.rename(f"{OLD_PREFIX}{name}")
            try:
                await self.create(sandbox)
            except BaseException:
                if current is not None:
                    await current.rename(_container_name(name))
                raise
            self._guarded.pop(name, None)
            if current is not None:
                await current.delete(force=True)
        except _DOCKER_ERRORS as exc:
            fail(exc, action="Could not rebuild the sandbox")

    async def outdated(self, name: str) -> bool:
        client = await self._get_client()
        container = await self._container(client, name)
        if not _has_home(container):
            return True
        try:
            image = await client.images.inspect(self.image)
        except _DOCKER_ERRORS:
            return False  # there is nothing to rebuild from
        return container["Image"] != image["Id"]

    async def set_limits(self, name: str, limits: Limits) -> None:
        client = await self._get_client()
        try:
            await client._query_json(
                f"containers/{_container_name(name)}/update", method="POST", data=limit_config(limits)
            )
        except _DOCKER_ERRORS as exc:
            fail(exc, missing=f"Sandbox {name} not found", action="Docker refused these limits")

    async def usage(self, name: str) -> Usage | None:
        client = await self._get_client()
        container = await self._container(client, name)
        try:
            found = await container.stats(stream=False)
        except _DOCKER_ERRORS as exc:
            fail(exc, action="Could not read the use of the sandbox")
        return read_usage(found[0]) if found else None

    async def backup(self, sandbox: Sandbox, folder: str, file: str, keep: int) -> None:
        await docker_storage.save(await self._get_client(), self.image, sandbox, folder, file, keep)

    async def backups(self, name: str, folder: str) -> list[Backup]:
        return await docker_storage.find(await self._get_client(), self.image, name, folder)

    async def restore(self, sandbox: Sandbox, folder: str, file: str) -> None:
        await docker_storage.load(await self._get_client(), self.image, sandbox, folder, file)

    async def _container(self, client: Docker, name: str) -> Any:
        try:
            return await client.containers.get(_container_name(name))
        except DockerError as exc:
            fail(
                exc,
                missing=f"Sandbox {name} not found",
                action="Could not inspect sandbox",
            )
        except (aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Could not inspect sandbox")

    async def start(self, name: str) -> None:
        client = await self._get_client()
        container = await self._container(client, name)
        try:
            await container.start()
        except DockerError as exc:
            fail(
                exc,
                missing=f"Sandbox {name} not found",
                action="Could not start sandbox",
            )
        except (aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Could not start sandbox")

    async def stop(self, name: str) -> None:
        client = await self._get_client()
        container = await self._container(client, name)
        try:
            await container.stop(t=5)
        except DockerError as exc:
            fail(
                exc,
                missing=f"Sandbox {name} not found",
                action="Could not stop sandbox",
            )
        except (aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Could not stop sandbox")

    async def delete(self, name: str) -> None:
        client = await self._get_client()
        for container_name in (_container_name(name), f"{OLD_PREFIX}{name}"):
            container = await self._find(client, container_name)
            if container is None:
                continue
            try:
                await container.delete(force=True)
            except DockerError as exc:
                if getattr(exc, "status", None) != 404:
                    fail(exc, action="Could not delete sandbox")
            except (aiohttp.ClientError, OSError) as exc:
                fail(exc, action="Could not delete sandbox")
        self._guarded.pop(name, None)
        # Only the volumes of this sandbox go; a bind-mounted host folder is never touched.
        for prefix in (VOLUME_PREFIX, HOME_PREFIX):
            await docker_storage.delete_volume(client, f"{prefix}{name}")

    async def state(self, name: str) -> str:
        client = await self._get_client()
        try:
            container = await client.containers.get(_container_name(name))
            info = await container.show()
        except DockerError as exc:
            if getattr(exc, "status", None) == 404:
                return "missing"
            fail(exc, action="Could not inspect sandbox")
        except (aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Could not inspect sandbox")
        return "running" if info.get("State", {}).get("Running") else "stopped"

    async def _guard(self, client: Docker, name: str) -> None:
        """Block the local network once for each start, before any process of the caller runs."""
        container = await self._container(client, name)
        started = container["State"]["StartedAt"]
        async with self._guard_lock:
            if self._guarded.get(name) == started:
                return
            config = helper_config(
                self.image, BLOCK_LAN, caps=["NET_ADMIN"], network=f"container:{container['Id']}"
            )
            await run_helper(client, config, "Could not block the local network; build the sandbox image again")
            self._guarded[name] = started

    async def open_stream(self, name: str, argv: list[str], tty: bool = False) -> DockerStream:
        client = await self._get_client()
        container = await self._container(client, name)
        try:
            exec_instance = await container.exec(
                cmd=list(argv), stdout=True, stderr=True, stdin=True, tty=tty
            )
        except DockerError as exc:
            if getattr(exc, "status", None) == 409:
                raise ForgeError(f"Sandbox {name} is not running") from None
            fail(
                exc,
                missing=f"Sandbox {name} not found",
                action="Could not start a sandbox process",
            )
        except (aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Could not start a sandbox process")
        # After the exec is made: it belongs to this start and cannot outlive it.
        if container["Config"]["Labels"].get(LAN_LABEL) == "off":
            await self._guard(client, name)
        stream = DockerStream(exec_instance, exec_instance.start(), tty)
        try:
            await stream.ensure_started()
        except BaseException:
            with contextlib.suppress(Exception):
                await stream.close()
            raise
        return stream

    async def _run_exec(self, stream: DockerStream, stdin: bytes) -> ExecResult:
        async def feed() -> None:
            if stdin:
                await stream.write(stdin)
            await stream.write_eof()

        writer = asyncio.create_task(feed())
        writer.add_done_callback(_consume_task)
        try:
            output = await self._read_exec_output(stream)
        finally:
            if not writer.done():
                writer.cancel()
        exit_code = await stream.wait()
        return ExecResult(exit_code=exit_code, output=output)

    @staticmethod
    async def _read_exec_output(stream: DockerStream) -> bytes:
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = await stream.read(65536)
            if not chunk:
                break
            room = MAX_EXEC_OUTPUT - total
            if room > 0:
                piece = chunk[:room]
                chunks.append(piece)
                total += len(piece)
        return b"".join(chunks)

    async def exec(
        self,
        name: str,
        argv: list[str],
        stdin: bytes = b"",
        timeout: float = 60,
    ) -> ExecResult:
        stream: DockerStream | None = None
        try:
            async with asyncio.timeout(timeout):
                stream = await self.open_stream(name, _bounded(argv, timeout), tty=False)
                return await self._run_exec(stream, stdin)
        except TimeoutError:
            raise ForgeError("Command timed out") from None
        finally:
            if stream is not None:
                with contextlib.suppress(Exception):
                    await stream.close()

    async def put_archive(self, name: str, path: str, tar: bytes) -> None:
        client = await self._get_client()
        container = await self._container(client, name)
        try:
            await container.put_archive(path, tar)
        except DockerError as exc:
            if getattr(exc, "status", None) == 404:
                raise NotFound(missing_archive(exc, name)) from None
            fail(exc, action="Could not write files into the sandbox")
        except (aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Could not write files into the sandbox")

    async def get_archive(self, name: str, path: str, max_bytes: int) -> bytes:
        client = await self._get_client()
        container_name = _container_name(name)
        chunks: list[bytes] = []
        size = 0
        try:
            async with client._query(
                f"containers/{container_name}/archive",
                method="GET",
                params={"path": path},
            ) as response:
                try:
                    async for chunk in response.content.iter_chunked(65536):
                        size += len(chunk)
                        if size > max_bytes:
                            raise ForgeError("File is too large")
                        chunks.append(chunk)
                finally:
                    response.close()
        except ForgeError:
            raise
        except DockerError as exc:
            if getattr(exc, "status", None) == 404:
                raise NotFound(missing_archive(exc, name)) from None
            fail(exc, action="Could not read files from the sandbox")
        except (aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Could not read files from the sandbox")
        return b"".join(chunks)

    async def close(self) -> None:
        docker = self._docker
        self._docker = None
        self._network_ready = False
        if docker is None:
            return
        with contextlib.suppress(Exception):
            await docker.close()
