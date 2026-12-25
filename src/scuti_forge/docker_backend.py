"""Docker backend for scuti_forge, built on aiodocker."""

from __future__ import annotations

import asyncio
import contextlib
import io
import re
import socket
import tarfile
from importlib.metadata import version as dist_version
from pathlib import Path
from typing import Any, NoReturn

import aiohttp
import aiodocker
from aiodocker import Docker, DockerError

from scuti_forge.types import (
    BackendDown,
    ExecResult,
    Exists,
    ForgeError,
    Limits,
    NotFound,
    Sandbox,
)

CONTAINER_PREFIX = "forge-sb-"
VOLUME_PREFIX = "forge-ws-"
NETWORK_NAME = "forge-sandboxes"
SANDBOX_LABEL = "scuti.forge"
IMAGE_REPOSITORY = "scuti-forge-sandbox"
MAX_EXEC_OUTPUT = 10 * 1024 * 1024
PING_TIMEOUT = 3.0
STDERR_STREAM = 2
FOLDER_TIMEOUT = 60.0
# A folder with files keeps its owner: other programs of the host may need it.
_OWN_EMPTY_FOLDER = 'files=$(ls -A /folder) && [ -z "$files" ] && chown 1000:1000 /folder; exit 0'


def _package_version() -> str:
    try:
        return dist_version("scuti-forge")
    except Exception:
        pass
    try:
        version_file = Path(__file__).resolve().parents[2] / "VERSION"
        return version_file.read_text(encoding="utf-8").strip() or "0.0.0"
    except OSError:
        return "0.0.0"


def _container_name(name: str) -> str:
    return f"{CONTAINER_PREFIX}{name}"


def _mount_source(path: str) -> str:
    """Return the bind source form Docker Desktop's Linux API accepts for a host path."""
    match = re.match(r"^([A-Za-z]):[\\/](.*)$", path)
    if match:
        drive = match.group(1).lower()
        rest = match.group(2).replace("\\", "/").strip("/")
        if not rest:
            return f"/run/desktop/mnt/host/{drive}"
        return f"/run/desktop/mnt/host/{drive}/{rest}"
    if path.startswith("\\\\"):
        return path.replace("\\", "/")
    return path


def _is_unreachable(exc: BaseException) -> bool:
    if isinstance(exc, DockerError):
        return getattr(exc, "status", None) == 900
    return isinstance(exc, (aiohttp.ClientError, OSError, asyncio.TimeoutError))


def _fail(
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
        if _is_unreachable(exc):
            raise BackendDown("Docker is not reachable") from None
        raise ForgeError(action) from None
    if _is_unreachable(exc):
        raise BackendDown("Docker is not reachable") from None
    raise exc


def _missing_archive(exc: DockerError, name: str) -> str:
    message = getattr(exc, "message", "") or ""
    if "No such container" in message:
        return f"Sandbox {name} not found"
    return "File not found"


def _transport_of(inner: Any) -> Any:
    response = getattr(inner, "_resp", None)
    connection = getattr(response, "connection", None)
    return getattr(connection, "transport", None)


def _consume_task(task: asyncio.Task[Any]) -> None:
    if not task.cancelled():
        task.exception()


def _image_context(image_dir: Path) -> io.BytesIO:
    if not image_dir.is_dir():
        raise ForgeError("Sandbox image files are missing")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path in sorted(image_dir.rglob("*")):
            if path.is_file():
                archive.add(path, arcname=path.relative_to(image_dir).as_posix())
    buffer.seek(0)
    return buffer


class _DockerStream:
    """A Stream over one Docker exec session, with or without a TTY."""

    def __init__(self, exec_instance: Any, inner: Any, tty: bool) -> None:
        self._exec = exec_instance
        self._inner = inner
        self._tty = tty
        self._buffer = bytearray()
        self._eof = False
        self._closed = False
        self._started = False
        self._exit_code: int | None = None

    async def _ensure_started(self) -> None:
        if self._started:
            return
        try:
            # aiodocker starts the exec on the first stream use; an empty write triggers it.
            await self._inner.write_in(b"")
        except (DockerError, aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Sandbox stream failed")
        self._started = True

    async def read(self, size: int = 65536) -> bytes:
        if size <= 0 or self._closed:
            return b""
        if not self._buffer:
            data, _ = await self.read_tagged()
            self._buffer.extend(data)
        chunk = bytes(self._buffer[:size])
        del self._buffer[:size]
        return chunk

    async def read_tagged(self) -> tuple[bytes, bool]:
        while not self._closed and not self._eof:
            try:
                message = await self._inner.read_out()
            except (DockerError, aiohttp.ClientError, OSError) as exc:
                _fail(exc, action="Sandbox stream failed")
            except RuntimeError:
                raise ForgeError("Sandbox stream failed") from None
            if message is None:
                self._eof = True
            elif message.data:
                return bytes(message.data), message.stream == STDERR_STREAM
        return b"", False

    async def write(self, data: bytes) -> None:
        if not data:
            return
        if self._closed:
            raise ForgeError("Sandbox stream is closed")
        try:
            await self._inner.write_in(data)
        except (DockerError, aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Sandbox stream write failed")
        except RuntimeError:
            raise ForgeError("Sandbox stream is closed") from None

    async def write_eof(self) -> None:
        if self._closed:
            return
        await self._ensure_started()
        transport = _transport_of(self._inner)
        if transport is None:
            return
        try:
            if transport.can_write_eof():
                transport.write_eof()
                return
        except (NotImplementedError, AttributeError, OSError, RuntimeError):
            pass
        try:
            sock = transport.get_extra_info("socket")
        except Exception:
            sock = None
        if sock is not None:
            with contextlib.suppress(OSError, AttributeError):
                sock.shutdown(socket.SHUT_WR)

    async def resize(self, cols: int, rows: int) -> None:
        if not self._tty or self._closed:
            return
        try:
            await self._exec.resize(h=max(1, int(rows)), w=max(1, int(cols)))
        except (DockerError, aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Could not resize the terminal")

    async def wait(self) -> int:
        if self._exit_code is not None:
            return self._exit_code
        while True:
            try:
                info = await self._exec.inspect()
            except (DockerError, aiohttp.ClientError, OSError) as exc:
                _fail(
                    exc,
                    missing="Exec session not found",
                    action="Could not read the exec status",
                )
            if not info.get("Running"):
                self._exit_code = int(info.get("ExitCode") or 0)
                return self._exit_code
            await asyncio.sleep(0.05)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            await self._inner.close()
        except Exception:
            response = getattr(self._inner, "_resp", None)
            if response is not None:
                with contextlib.suppress(Exception):
                    response.close()


class DockerBackend:
    """Backend that runs each sandbox as one Docker container."""

    def __init__(self, url: str | None = None) -> None:
        self._url = url
        self._docker: Docker | None = None
        self._client_lock = asyncio.Lock()
        self._network_lock = asyncio.Lock()
        self._network_ready = False
        self._image_dir = Path(__file__).resolve().parent / "image"
        self.image = f"{IMAGE_REPOSITORY}:{_package_version()}"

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

    async def _image_exists(self, client: Docker) -> bool:
        try:
            await client.images.inspect(self.image)
            return True
        except DockerError as exc:
            if getattr(exc, "status", None) == 404:
                return False
            _fail(exc, action="Could not check the sandbox image")
        except (aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Could not check the sandbox image")

    async def image_ready(self) -> bool:
        client = await self._get_client()
        return await self._image_exists(client)

    async def build_image(self) -> None:
        client = await self._get_client()
        archive = await asyncio.to_thread(_image_context, self._image_dir)
        try:
            result = await client.images.build(
                fileobj=archive,
                encoding="gzip",
                path_dockerfile="Dockerfile",
                tag=self.image,
                rm=True,
                forcerm=True,
                pull=False,
                stream=False,
            )
        except DockerError as exc:
            if _is_unreachable(exc):
                raise BackendDown("Docker is not reachable") from None
            raise ForgeError("Sandbox image build failed") from None
        except (aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Sandbox image build failed")
        if isinstance(result, list) and any(
            isinstance(item, dict) and (item.get("error") or item.get("errorDetail"))
            for item in result
        ):
            raise ForgeError("Sandbox image build failed")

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
                    _fail(exc, action="Could not create the sandbox network")
            except (aiohttp.ClientError, OSError) as exc:
                _fail(exc, action="Could not create the sandbox network")
            self._network_ready = True

    def _container_config(self, sandbox: Sandbox) -> dict[str, Any]:
        limits: Limits = sandbox.limits
        if sandbox.mount is not None:
            mount = {
                "Type": "bind",
                "Source": _mount_source(sandbox.mount),
                "Target": "/workspace",
            }
        else:
            mount = {
                "Type": "volume",
                "Source": f"{VOLUME_PREFIX}{sandbox.name}",
                "Target": "/workspace",
            }
        host_config = {
            "Init": True,
            "NetworkMode": NETWORK_NAME if sandbox.network else "none",
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges:true"],
            "Privileged": False,
            "PublishAllPorts": False,
            "NanoCpus": int(limits.cpus * 1_000_000_000),
            "Memory": limits.memory_mb * 1024 * 1024,
            "PidsLimit": limits.pids,
            "Mounts": [mount],
        }
        return {
            "Image": self.image,
            "Cmd": ["sleep", "infinity"],
            "User": "1000:1000",
            "WorkingDir": "/workspace",
            "Labels": {SANDBOX_LABEL: "1"},
            "HostConfig": host_config,
        }

    def _folder_config(self, folder: str) -> dict[str, Any]:
        return {
            "Image": self.image,
            "Cmd": ["/bin/sh", "-c", _OWN_EMPTY_FOLDER],
            "User": "0:0",
            "WorkingDir": "/",
            "HostConfig": {
                "NetworkMode": "none",
                "CapDrop": ["ALL"],
                "CapAdd": ["CHOWN"],
                "SecurityOpt": ["no-new-privileges:true"],
                "Mounts": [
                    {
                        "Type": "bind",
                        "Source": _mount_source(folder),
                        "Target": "/folder",
                        "BindOptions": {"CreateMountpoint": True},
                    }
                ],
            },
        }

    async def _prepare_folder(self, client: Docker, folder: str) -> None:
        """Make a missing host folder and give a new or empty one to the sandbox user."""
        try:
            helper = await client.containers.create(self._folder_config(folder))
            try:
                await helper.start()
                await asyncio.wait_for(helper.wait(), FOLDER_TIMEOUT)
            finally:
                await helper.delete(force=True)
        except DockerError as exc:
            _fail(exc, action="Could not make the folder on the server")
        except (aiohttp.ClientError, OSError) as exc:  # TimeoutError is an OSError
            _fail(exc, action="Could not make the folder on the server")

    async def create(self, sandbox: Sandbox) -> None:
        client = await self._get_client()
        if not await self._image_exists(client):
            raise NotFound("Sandbox image is not built; build it first")
        if sandbox.network:
            await self._ensure_network(client)
        if sandbox.mount is not None:
            await self._prepare_folder(client, sandbox.mount)
        try:
            await client.containers.create(
                self._container_config(sandbox), name=_container_name(sandbox.name)
            )
        except DockerError as exc:
            if getattr(exc, "status", None) == 409:
                raise Exists(f"Sandbox {sandbox.name} already exists") from None
            if getattr(exc, "status", None) == 404:
                raise NotFound("Sandbox image is not built; build it first") from None
            _fail(exc, action="Could not create sandbox")
        except (aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Could not create sandbox")

    async def _container(self, client: Docker, name: str) -> Any:
        try:
            return await client.containers.get(_container_name(name))
        except DockerError as exc:
            _fail(
                exc,
                missing=f"Sandbox {name} not found",
                action="Could not inspect sandbox",
            )
        except (aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Could not inspect sandbox")

    async def start(self, name: str) -> None:
        client = await self._get_client()
        container = await self._container(client, name)
        try:
            await container.start()
        except DockerError as exc:
            _fail(
                exc,
                missing=f"Sandbox {name} not found",
                action="Could not start sandbox",
            )
        except (aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Could not start sandbox")

    async def stop(self, name: str) -> None:
        client = await self._get_client()
        container = await self._container(client, name)
        try:
            await container.stop(t=5)
        except DockerError as exc:
            _fail(
                exc,
                missing=f"Sandbox {name} not found",
                action="Could not stop sandbox",
            )
        except (aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Could not stop sandbox")

    async def delete(self, name: str) -> None:
        client = await self._get_client()
        try:
            container = await client.containers.get(_container_name(name))
        except DockerError as exc:
            if getattr(exc, "status", None) != 404:
                _fail(exc, action="Could not delete sandbox")
        except (aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Could not delete sandbox")
        else:
            try:
                await container.delete(force=True)
            except DockerError as exc:
                if getattr(exc, "status", None) != 404:
                    _fail(exc, action="Could not delete sandbox")
            except (aiohttp.ClientError, OSError) as exc:
                _fail(exc, action="Could not delete sandbox")

        # Only the named workspace volume is removed; a bind-mounted host folder is never touched.
        try:
            volume = await client.volumes.get(f"{VOLUME_PREFIX}{name}")
        except DockerError as exc:
            if getattr(exc, "status", None) != 404:
                _fail(exc, action="Could not delete the sandbox volume")
        except (aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Could not delete the sandbox volume")
        else:
            try:
                await volume.delete()
            except DockerError as exc:
                if getattr(exc, "status", None) != 404:
                    _fail(exc, action="Could not delete the sandbox volume")
            except (aiohttp.ClientError, OSError) as exc:
                _fail(exc, action="Could not delete the sandbox volume")

    async def state(self, name: str) -> str:
        client = await self._get_client()
        try:
            container = await client.containers.get(_container_name(name))
            info = await container.show()
        except DockerError as exc:
            if getattr(exc, "status", None) == 404:
                return "missing"
            _fail(exc, action="Could not inspect sandbox")
        except (aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Could not inspect sandbox")
        return "running" if info.get("State", {}).get("Running") else "stopped"

    async def open_stream(self, name: str, argv: list[str], tty: bool = False) -> _DockerStream:
        client = await self._get_client()
        container = await self._container(client, name)
        try:
            exec_instance = await container.exec(
                cmd=list(argv), stdout=True, stderr=True, stdin=True, tty=tty
            )
        except DockerError as exc:
            if getattr(exc, "status", None) == 409:
                raise ForgeError(f"Sandbox {name} is not running") from None
            _fail(
                exc,
                missing=f"Sandbox {name} not found",
                action="Could not start a sandbox process",
            )
        except (aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Could not start a sandbox process")
        stream = _DockerStream(exec_instance, exec_instance.start(), tty)
        try:
            await stream._ensure_started()
        except BaseException:
            with contextlib.suppress(Exception):
                await stream.close()
            raise
        return stream

    async def _run_exec(self, stream: _DockerStream, stdin: bytes) -> ExecResult:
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
    async def _read_exec_output(stream: _DockerStream) -> bytes:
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
        stream: _DockerStream | None = None
        try:
            async with asyncio.timeout(timeout):
                stream = await self.open_stream(name, argv, tty=False)
                return await self._run_exec(stream, stdin)
        except TimeoutError:
            # shortcut: the process keeps running; the exec PID is a host PID, so kill from inside when it matters.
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
                raise NotFound(_missing_archive(exc, name)) from None
            _fail(exc, action="Could not write files into the sandbox")
        except (aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Could not write files into the sandbox")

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
                raise NotFound(_missing_archive(exc, name)) from None
            _fail(exc, action="Could not read files from the sandbox")
        except (aiohttp.ClientError, OSError) as exc:
            _fail(exc, action="Could not read files from the sandbox")
        return b"".join(chunks)

    async def close(self) -> None:
        docker = self._docker
        self._docker = None
        self._network_ready = False
        if docker is None:
            return
        with contextlib.suppress(Exception):
            await docker.close()
