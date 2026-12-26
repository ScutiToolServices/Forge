"""The image that every sandbox starts from: its files, build and build log."""

from __future__ import annotations

import asyncio
import io
import tarfile
from collections import deque
from importlib.metadata import version as dist_version
from pathlib import Path

import aiohttp
from aiodocker import Docker, DockerError

from .docker_errors import fail, is_unreachable
from .types import BackendDown, ForgeError

IMAGE_REPOSITORY = "scuti-forge-sandbox"
IMAGE_DIR = Path(__file__).resolve().parent / "image"
LOG_LINES = 400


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


class SandboxImage:
    def __init__(self) -> None:
        self.name = f"{IMAGE_REPOSITORY}:{_package_version()}"
        self._lines: deque[str] = deque(maxlen=LOG_LINES)

    async def exists(self, client: Docker) -> bool:
        try:
            await client.images.inspect(self.name)
            return True
        except DockerError as exc:
            if getattr(exc, "status", None) == 404:
                return False
            fail(exc, action="Could not check the sandbox image")
        except (aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Could not check the sandbox image")

    async def build(self, client: Docker) -> None:
        archive = await asyncio.to_thread(_image_context, IMAGE_DIR)
        self._lines.clear()
        try:
            async for item in client.images.build(
                fileobj=archive,
                encoding="gzip",
                path_dockerfile="Dockerfile",
                tag=self.name,
                rm=True,
                forcerm=True,
                pull=False,
                stream=True,
            ):
                text = item.get("stream") or item.get("error") or ""
                self._lines.extend(line for line in text.splitlines() if line.strip())
                if item.get("error") or item.get("errorDetail"):
                    raise ForgeError("Sandbox image build failed")
        except DockerError as exc:
            if is_unreachable(exc):
                raise BackendDown("Docker is not reachable") from None
            self._lines.append(str(getattr(exc, "message", "") or "Docker refused the build"))
            raise ForgeError("Sandbox image build failed") from None
        except (aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Sandbox image build failed")

    def log(self) -> str:
        return "\n".join(self._lines)
