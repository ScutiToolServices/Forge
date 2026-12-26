"""Shared types and errors for Forge.

Sandbox output and files are untrusted data: errors hold no host paths and no keys.
"""

from __future__ import annotations

from dataclasses import dataclass

NAME_RE = r"^[a-z][a-z0-9-]{1,30}$"      # sandbox name; also its ID, SSH user and subdomain part


@dataclass(frozen=True)
class Limits:
    cpus: float = 2.0
    memory_mb: int = 4096
    pids: int = 512


@dataclass(frozen=True)
class Sandbox:
    name: str
    owner: str                            # caller token id, or "admin"
    created: float
    network: bool = True
    limits: Limits = Limits()
    idle_minutes: int = 30                # 0 = never stop
    mount: str | None = None              # host folder used as /workspace
    grants: tuple[str, ...] = ()          # other token ids allowed to use it
    state: str = "stopped"                # running | stopped | missing
    lan: bool = True                      # with network: may reach the local network too
    backed_up: float = 0.0                # last backup, 0 = never
    phone: tuple[str, ...] = ()           # apps that turn on again when it starts


@dataclass(frozen=True)
class Usage:
    cpu_percent: float                    # 100 is one full CPU
    memory_mb: int
    processes: int


@dataclass(frozen=True)
class Backup:
    file: str
    size: int                             # bytes


@dataclass(frozen=True)
class ExecResult:
    exit_code: int
    output: bytes                         # stdout and stderr together


@dataclass(frozen=True)
class JobStatus:
    job: str
    done: bool
    exit_code: int | None
    output: str                           # from the requested offset, at most 100,000 bytes
    offset: int                           # pass back to read the rest


class ForgeError(Exception):
    """Base error; the message is safe to show."""


class NotFound(ForgeError):
    """The requested sandbox, job or file does not exist."""


class Exists(ForgeError):
    """A sandbox with this name already exists."""


class Invalid(ForgeError):
    """The request is malformed or not allowed."""


class Busy(ForgeError):
    """A rebuild, backup or restore of this sandbox is running."""


class LimitReached(ForgeError):
    """A configured limit has been reached."""


class BackendDown(ForgeError):
    """The sandbox backend is unreachable."""
