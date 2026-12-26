"""Mount path checks that work the same for Windows and POSIX paths on any host."""

from __future__ import annotations

import re
from pathlib import PurePosixPath, PureWindowsPath
from typing import Sequence

from .types import Invalid

_DRIVE_ABS = re.compile(r"^[A-Za-z]:[\\/]")


def _has_parent_part(path: str, windows: bool) -> bool:
    parts = re.split(r"[\\/]", path) if windows else path.split("/")
    return any(part == ".." for part in parts)


def _is_windows(path: str) -> bool:
    return bool(_DRIVE_ABS.match(path)) or path.startswith("\\\\")


def _parse(path: str, windows: bool):
    if not isinstance(path, str) or not path or "\x00" in path:
        return None
    if windows:
        if not _is_windows(path) or _has_parent_part(path, True):
            return None
        parsed = PureWindowsPath(path)
        if not parsed.is_absolute():
            return None
        return parsed
    if not path.startswith("/") or _has_parent_part(path, False):
        return None
    parsed = PurePosixPath(path)
    if not parsed.is_absolute():
        return None
    return parsed


def _is_under(path, root, windows: bool) -> bool:
    path_anchor = path.parts[0]
    root_anchor = root.parts[0]
    if windows:
        if path_anchor.casefold() != root_anchor.casefold():
            return False
    elif path_anchor != root_anchor:
        return False
    if len(root.parts) > len(path.parts):
        return False
    if windows:
        return all(
            a.casefold() == b.casefold()
            for a, b in zip(path.parts[1 : len(root.parts)], root.parts[1:])
        )
    return all(a == b for a, b in zip(path.parts[1 : len(root.parts)], root.parts[1:]))


def overlaps(one: str, other: str) -> bool:
    """Whether one folder is the other one or lies inside it."""
    windows = _is_windows(one)
    first, second = _parse(one, windows), _parse(other, windows)
    if first is None or second is None:
        return False
    return _is_under(first, second, windows) or _is_under(second, first, windows)


def check_mount(path: str, roots: Sequence[str]) -> str:
    """Return a normalized absolute mount path strictly inside one allowed root."""
    if not isinstance(path, str) or not path or "\x00" in path:
        raise Invalid("invalid mount path")
    windows = _is_windows(path)
    parsed = _parse(path, windows)
    if parsed is None:
        raise Invalid("mount path must be absolute and contain no '..'")
    if len(parsed.parts) <= 1:
        raise Invalid("mount path cannot be a filesystem or drive root")
    for root_text in roots:
        root = _parse(root_text, windows)
        if root is None:
            continue
        if _is_under(parsed, root, windows):
            return str(parsed)
    raise Invalid("mount path is not under an allowed root")
