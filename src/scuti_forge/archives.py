"""ZIP and TAR conversion for uploads and downloads; archives are untrusted."""

from __future__ import annotations

import io
import stat
import tarfile
import zipfile

from .checks import DRIVE_PREFIX
from .types import Invalid

MAX_ZIP_BYTES = 200 * 1024 * 1024
_SKIP_ZIP_PARTS = frozenset({".secrets", "secrets", "node_modules", ".venv"})


def _skip_zip_entry(name: str) -> bool:
    for part in name.split("/"):
        if part in _SKIP_ZIP_PARTS:
            return True
        if part == ".env" or (part.startswith(".env.") and part != ".env.example"):
            return True
    return False


class _ZipEntryReader:
    def __init__(self, source, limit: int) -> None:
        self._source = source
        self._limit = limit
        self.total = 0

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            size = 65536
        chunk = self._source.read(size)
        if chunk:
            self.total += len(chunk)
            if self.total > self._limit:
                raise Invalid("zip archive is too large")
        return chunk


def _zip_entry_kind(info: zipfile.ZipInfo) -> tuple[bool, int]:
    mode = (info.external_attr >> 16) & 0xFFFF
    file_type = stat.S_IFMT(mode)
    if file_type == stat.S_IFLNK:
        raise Invalid("links are not allowed in zip uploads")
    if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise Invalid("unsupported zip entry")
    is_dir = info.is_dir() or file_type == stat.S_IFDIR or info.filename.endswith("/")
    return is_dir, mode


def _zip_entry_name(raw: str, is_dir: bool) -> str | None:
    if not raw or "\x00" in raw or "\\" in raw:
        raise Invalid("invalid zip entry")
    if raw.startswith("/") or DRIVE_PREFIX.match(raw):
        raise Invalid("invalid zip entry")
    parts = raw.split("/")
    if any(part == ".." for part in parts):
        raise Invalid("invalid zip entry")
    clean = [part for part in parts if part not in ("", ".")]
    if not clean:
        if is_dir:
            return None
        raise Invalid("invalid zip entry")
    return "/".join(clean)


def _tar_folder(name: str, mode: int) -> tarfile.TarInfo:
    member = tarfile.TarInfo(name)
    member.type = tarfile.DIRTYPE
    member.mode = mode
    member.uid = 1000
    member.gid = 1000
    return member


def build_upload_tar(data: bytes) -> tuple[bytes, list[str], int]:
    tar_buffer = io.BytesIO()
    names: list[str] = []
    files = 0
    total_actual = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = []
            declared = 0
            for info in archive.infolist():
                is_dir, mode = _zip_entry_kind(info)
                raw_name = info.filename
                if raw_name is None:
                    raise Invalid("invalid zip entry")
                name = _zip_entry_name(raw_name, is_dir)
                size = info.file_size
                if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                    raise Invalid("invalid zip entry")
                declared += size
                if declared > MAX_ZIP_BYTES:
                    raise Invalid("zip archive is too large")
                entries.append((info, name, is_dir, mode))
            with tarfile.open(fileobj=tar_buffer, mode="w", format=tarfile.PAX_FORMAT) as tar:
                folders: set[str] = set()
                for info, name, is_dir, mode in entries:
                    if name is None or _skip_zip_entry(name):
                        continue
                    parts = name.split("/")
                    for depth in range(1, len(parts)):
                        parent = "/".join(parts[:depth])
                        if parent not in folders:
                            tar.addfile(_tar_folder(parent, 0o755))
                            folders.add(parent)
                    if is_dir:
                        tar.addfile(_tar_folder(name, (mode & 0o777) or 0o755))
                        folders.add(name)
                        names.append(name)
                        continue
                    with archive.open(info) as source:
                        reader = _ZipEntryReader(source, MAX_ZIP_BYTES - total_actual)
                        member = tarfile.TarInfo(name)
                        member.type = tarfile.REGTYPE
                        member.size = info.file_size
                        member.mode = (mode & 0o777) or 0o644
                        member.uid = 1000
                        member.gid = 1000
                        member.uname = ""
                        member.gname = ""
                        member.mtime = 0
                        tar.addfile(member, reader)
                        if reader.total != info.file_size:
                            raise Invalid("invalid zip entry")
                        if source.read(1):
                            raise Invalid("invalid zip entry")
                    total_actual += reader.total
                    names.append(name)
                    files += 1
    except Invalid:
        raise
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        tarfile.TarError,
        RuntimeError,
        NotImplementedError,
        EOFError,
        OSError,
        ValueError,
    ) as exc:
        raise Invalid("invalid zip archive") from exc
    return tar_buffer.getvalue(), names, files


def _tar_entry_name(name: str) -> str | None:
    if not name or "\x00" in name or "\\" in name:
        raise Invalid("invalid archive entry")
    if name.startswith("/") or DRIVE_PREFIX.match(name):
        raise Invalid("invalid archive entry")
    parts = name.split("/")
    if any(part == ".." for part in parts):
        raise Invalid("invalid archive entry")
    clean = [part for part in parts if part not in ("", ".")]
    if not clean:
        return None
    return "/".join(clean)


def _empty_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED):
        pass
    return buffer.getvalue()


def tar_to_zip(tar_bytes: bytes) -> bytes:
    if not tar_bytes:
        return _empty_zip()
    if len(tar_bytes) > MAX_ZIP_BYTES:
        raise Invalid("download is too large")
    total = 0
    out = io.BytesIO()
    try:
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as archive:
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zipped:
                for member in archive:
                    name = _tar_entry_name(member.name)
                    if name is None or member.isdir():
                        continue
                    if not member.isfile():
                        continue
                    if member.size < 0 or total + member.size > MAX_ZIP_BYTES:
                        raise Invalid("download is too large")
                    source = archive.extractfile(member)
                    if source is None:
                        continue
                    info = zipfile.ZipInfo(name)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    mode = (member.mode & 0o777) or 0o644
                    info.external_attr = (stat.S_IFREG | mode) << 16
                    size = 0
                    with source, zipped.open(info, "w") as target:
                        while True:
                            chunk = source.read(65536)
                            if not chunk:
                                break
                            size += len(chunk)
                            if total + size > MAX_ZIP_BYTES:
                                raise Invalid("download is too large")
                            target.write(chunk)
                    if size != member.size:
                        raise Invalid("invalid archive entry")
                    total += size
    except Invalid:
        raise
    except (tarfile.TarError, zipfile.BadZipFile, EOFError, OSError, ValueError) as exc:
        raise Invalid("invalid archive") from exc
    return out.getvalue()
