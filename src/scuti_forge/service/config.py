"""Forge settings: environment for startup only, saved runtime settings in the data folder."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scuti_forge import BackupPlan
from scuti_tool_common.runtime import Config, LiveSettings, Setting


BACKUP_FOLDER = "/DATA/ForgeBackups"


@dataclass(frozen=True)
class Settings:
    host: str = "0.0.0.0"
    port: int = 29409
    public_port: int | None = None
    ssh_port: int = 29410
    data_dir: Path = Path(".data")
    # Defaults for new sandboxes; these only seed the saved settings schema.
    max_sandboxes: int = 10
    mount_roots: str = ""
    cpus: float = 2.0
    memory_mb: int = 4096
    pids: int = 512
    idle_minutes: int = 30
    backups: bool = False
    backup_folder: str = BACKUP_FOLDER
    backup_hours: int = 0
    backup_keep: int = 7
    link_domain: str = ""

    def __post_init__(self) -> None:
        if self.public_port is None:
            object.__setattr__(self, "public_port", self.port)
        object.__setattr__(self, "data_dir", Path(self.data_dir))


def _from_environment() -> Settings:
    env = os.environ.get
    port = int(env("SERVICE_PORT", "29409"))
    public = env("SERVICE_PUBLIC_PORT", "").strip()
    return Settings(
        host=env("SERVICE_HOST", "0.0.0.0"),
        port=port,
        public_port=int(public) if public else port,
        ssh_port=int(env("SERVICE_SSH_PORT", "29410")),
        data_dir=Path(env("SERVICE_DATA_DIR") or ".data"),
    )


def load_settings() -> Settings:
    return _from_environment()


def parse_mount_roots(text: Any) -> tuple[str, ...]:
    """Accept a JSON string list, one folder per line, or an already parsed sequence."""
    if isinstance(text, (list, tuple)):
        return tuple(str(item).strip() for item in text if str(item).strip())
    if not isinstance(text, str):
        return ()
    stripped = text.strip()
    if not stripped:
        return ()
    if stripped.startswith("["):
        try:
            value = json.loads(stripped)
        except ValueError:
            value = None
        if isinstance(value, list):
            return tuple(item.strip() for item in value if isinstance(item, str) and item.strip())
    return tuple(line.strip() for line in stripped.splitlines() if line.strip())


def schema(base: Settings) -> list[Setting]:
    roots = base.mount_roots if isinstance(base.mount_roots, str) else "\n".join(base.mount_roots)
    return [
        Setting("mount_roots", "Allowed mount folders", "text", roots,
                help="Host folders the admin may mount into a sandbox, one per line. Empty disallows mounts."),
        Setting("max_sandboxes", "Maximum sandboxes", "int", base.max_sandboxes, minimum=1, maximum=10000),
        Setting("cpus", "Default CPUs per sandbox", "float", base.cpus, minimum=0.1, maximum=256),
        Setting("memory_mb", "Default memory per sandbox (MB)", "int", base.memory_mb, minimum=64, maximum=1048576),
        Setting("pids", "Default process limit per sandbox", "int", base.pids, minimum=16, maximum=1000000),
        Setting("idle_minutes", "Default idle stop (minutes)", "int", base.idle_minutes, minimum=0, maximum=100000,
                help="Stop a sandbox after this many idle minutes. 0 never stops."),
        Setting("backups", "Backups", "bool", base.backups,
                help="Lets you back up and restore sandboxes. Off also stops the scheduled ones; made backups stay."),
        Setting("backup_folder", "Backup folder", "text", base.backup_folder,
                help="A folder on the server, apart from the folders of sandboxes. Backups hold the sign-ins and "
                     f"secrets of a sandbox. Empty uses {BACKUP_FOLDER}."),
        Setting("backup_hours", "Hours between backups", "int", base.backup_hours, minimum=0, maximum=8760,
                help="0 makes backups only when you ask for one."),
        Setting("backup_keep", "Backups to keep per sandbox", "int", base.backup_keep, minimum=1, maximum=1000,
                help="Each new backup deletes the oldest ones above this number."),
        Setting("link_domain", "Domain for web app links", "text", base.link_domain,
                help="Lets other devices open web apps. All names below it must lead to this server, such as "
                     "192-168-1-5.sslip.io for the address 192.168.1.5. Empty: links work only on the server itself."),
    ]


def make_config(base: Settings) -> Config:
    return Config(base.data_dir / "settings.json", schema(base))


# LiveSettings attribute -> (saved setting key, conversion)
FIELDS = {
    "mount_roots": ("mount_roots", parse_mount_roots),
    "max_sandboxes": ("max_sandboxes", int),
    "cpus": ("cpus", float),
    "memory_mb": ("memory_mb", int),
    "pids": ("pids", int),
    "idle_minutes": ("idle_minutes", int),
    "backups": ("backups", bool),
    "backup_folder": ("backup_folder", lambda text: str(text).strip() or BACKUP_FOLDER),
    "backup_hours": ("backup_hours", int),
    "backup_keep": ("backup_keep", int),
    "link_domain": ("link_domain", lambda text: str(text).strip().strip(".").lower()),
}


def live(base: Settings, config: Config) -> Any:
    return LiveSettings(base, config, FIELDS)


def backup_plan(settings: Any) -> BackupPlan:
    folder = settings.backup_folder if settings.backups else ""
    return BackupPlan(folder, int(settings.backup_hours), int(settings.backup_keep))


def apply_settings(forge: Any, settings: Any) -> None:
    """Copy saved runtime settings that the manager reads at create time."""
    forge.max_sandboxes = int(settings.max_sandboxes)
    roots = settings.mount_roots
    forge.mount_roots = parse_mount_roots(roots) if isinstance(roots, str) else tuple(roots)
