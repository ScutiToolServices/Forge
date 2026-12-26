"""Files of a sandbox workspace: read, write, list and move as ZIP."""

from __future__ import annotations

import asyncio
import json

from .archives import MAX_ZIP_BYTES, build_upload_tar, tar_to_zip
from .checks import check_limit, check_name, check_offset, workspace_path
from .file_scripts import (
    CHECK_EXTRACT_SCRIPT,
    LIST_SCRIPT,
    PREPARE_DIR_SCRIPT,
    READ_SCRIPT,
    RESOLVE_SCRIPT,
    WRITE_SCRIPT,
)
from .runner import Runner
from .types import ExecResult, ForgeError, Invalid, NotFound


class SandboxFiles:
    def __init__(self, runner: Runner) -> None:
        self._runner = runner

    def _raise_file_error(self, result: ExecResult) -> None:
        if result.exit_code == 2:
            raise Invalid("invalid path")
        if result.exit_code == 3:
            raise NotFound("file or directory not found")
        raise ForgeError("sandbox file operation failed")

    def _remote_path(self, output: bytes, fallback: str) -> str:
        text = output.decode("utf-8", "replace").strip()
        if not text:
            return fallback
        try:
            return workspace_path(text)
        except Invalid as exc:
            raise ForgeError("sandbox path check failed") from exc

    async def read_file(self, name: str, path: str, offset: int = 0, limit: int = 100_000) -> bytes:
        check_name(name)
        remote = workspace_path(path)
        offset = check_offset(offset)
        limit = check_limit(limit)
        await self._runner.ensure_started(name)
        result = await self._runner.exec_py(name, READ_SCRIPT, remote, str(offset), str(limit))
        if result.exit_code != 0:
            self._raise_file_error(result)
        return result.output

    async def write_file(self, name: str, path: str, data: bytes) -> None:
        check_name(name)
        remote = workspace_path(path)
        if not isinstance(data, (bytes, bytearray)):
            raise Invalid("invalid file data")
        await self._runner.ensure_started(name)
        result = await self._runner.exec_py(name, WRITE_SCRIPT, remote, str(len(data)), stdin=bytes(data))
        if result.exit_code != 0:
            self._raise_file_error(result)

    async def list_files(self, name: str, path: str = ".") -> list[dict]:
        check_name(name)
        remote = workspace_path(path)
        await self._runner.ensure_started(name)
        result = await self._runner.exec_py(name, LIST_SCRIPT, remote)
        if result.exit_code != 0:
            self._raise_file_error(result)
        if not result.output:
            return []
        try:
            entries = json.loads(result.output.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ForgeError("sandbox file operation failed") from exc
        if not isinstance(entries, list):
            raise ForgeError("sandbox file operation failed")
        return entries

    async def upload_zip(self, name: str, data: bytes, dest: str = ".") -> int:
        check_name(name)
        dest_path = workspace_path(dest)
        if not isinstance(data, (bytes, bytearray)):
            raise Invalid("invalid zip data")
        tar_bytes, names, files = await asyncio.to_thread(build_upload_tar, data)
        await self._runner.ensure_started(name)
        prepared = await self._runner.exec_py(name, PREPARE_DIR_SCRIPT, dest_path)
        if prepared.exit_code != 0:
            self._raise_file_error(prepared)
        remote_dest = self._remote_path(prepared.output, dest_path)
        if names:
            payload = json.dumps(names, ensure_ascii=True).encode("utf-8")
            checked = await self._runner.exec_py(name, CHECK_EXTRACT_SCRIPT, remote_dest, str(len(payload)), stdin=payload)
            if checked.exit_code == 2:
                raise Invalid("invalid archive path")
            if checked.exit_code != 0:
                raise ForgeError("sandbox path check failed")
        await self._runner.backend.put_archive(name, remote_dest, tar_bytes)
        self._runner.touch(name)
        return files

    async def download_zip(self, name: str, path: str = ".") -> bytes:
        check_name(name)
        remote = workspace_path(path)
        await self._runner.ensure_started(name)
        resolved = await self._runner.exec_py(name, RESOLVE_SCRIPT, remote)
        if resolved.exit_code != 0:
            self._raise_file_error(resolved)
        remote_path = self._remote_path(resolved.output, remote)
        tar_bytes = await self._runner.backend.get_archive(name, remote_path, MAX_ZIP_BYTES)
        if not isinstance(tar_bytes, (bytes, bytearray)):
            raise ForgeError("sandbox file operation failed")
        self._runner.touch(name)
        return await asyncio.to_thread(tar_to_zip, tar_bytes)
