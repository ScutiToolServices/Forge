"""What Docker is asked to make: the sandbox itself and its short-lived helpers."""

from __future__ import annotations

import re
from typing import Any

from .types import Limits, Sandbox

CONTAINER_PREFIX = "forge-sb-"
OLD_PREFIX = "forge-old-"     # the container before a rebuild, until the new one is made
VOLUME_PREFIX = "forge-ws-"
HOME_PREFIX = "forge-home-"
NETWORK_NAME = "forge-sandboxes"
SANDBOX_LABEL = "scuti.forge"
LAN_LABEL = "scuti.forge.lan"
HOME = "/home/agent"
# The usual DNS server is the router, which a sandbox without local network cannot reach.
PUBLIC_DNS = ["1.1.1.1", "9.9.9.9"]

# A folder with files keeps its owner: other programs of the host may need it.
OWN_EMPTY_FOLDER = 'files=$(ls -A /folder) && [ -z "$files" ] && chown 1000:1000 /folder; exit 0'

# The gateway is the server itself and the next hop. A route would also drop its ARP requests, and with them the
# network of the sandbox after a quiet minute, so rules refuse what programs can open: TCP, UDP, DCCP, SCTP, UDP-Lite.
BLOCK_LAN = r"""
set -eu
gateway=$(ip -4 route show default | awk '{print $3; exit}')
for protocol in 6 17 33 132 136; do
  rule=$((100 + protocol))
  ip rule add pref "$rule" to "${gateway:?}/32" ipproto "$protocol" unreachable 2>/dev/null ||
    ip rule show pref "$rule" | grep -q unreachable
done
for net in 10.0.0.0/8 100.64.0.0/10 169.254.0.0/16 172.16.0.0/12 192.168.0.0/16 224.0.0.0/4; do
  ip route replace unreachable "$net"
done
ip route del unreachable "$gateway/32" 2>/dev/null || true
"""

# tar answers 1 when a file changed while it was read: the rest is good.
SAVE = r"""
set -eu
umask 077
dir="/backup/${1:?}"
mkdir -p -- "$dir"
code=0
tar -C /data --numeric-owner --exclude=./home/.cache -czf "$dir/$2.part" . || code=$?
if [ "$code" -gt 1 ]; then rm -f -- "${dir:?}/${2:?}.part"; exit "$code"; fi
mv -- "$dir/$2.part" "$dir/$2"
if [ "$3" -gt 0 ]; then
  ls -1 "$dir" | grep -E '^[0-9]{8}-[0-9]{6}\.tar\.gz$' | sort -r | tail -n "+$(($3 + 1))" |
    while read -r old; do rm -f -- "${dir:?}/${old:?}"; done
fi
"""
LOAD = 'exec tar -C /data --numeric-owner -xpzf "/backup/$1/$2"'
LIST = r"""
cd "/backup/$1" 2>/dev/null || exit 0
for file in *.tar.gz; do
  if [ -f "$file" ]; then stat -c '%n %s' -- "$file"; fi
done
"""


def mount_source(path: str) -> str:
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


def folder_mount(folder: str, target: str, read_only: bool = False) -> dict[str, Any]:
    return {
        "Type": "bind",
        "Source": mount_source(folder),
        "Target": target,
        "ReadOnly": read_only,
        "BindOptions": {"CreateMountpoint": True},
    }


def workspace_mount(sandbox: Sandbox, target: str = "/workspace", read_only: bool = False) -> dict[str, Any]:
    if sandbox.mount is not None:
        return {"Type": "bind", "Source": mount_source(sandbox.mount), "Target": target, "ReadOnly": read_only}
    return {"Type": "volume", "Source": f"{VOLUME_PREFIX}{sandbox.name}", "Target": target, "ReadOnly": read_only}


def home_mount(name: str, target: str = HOME, read_only: bool = False) -> dict[str, Any]:
    return {"Type": "volume", "Source": f"{HOME_PREFIX}{name}", "Target": target, "ReadOnly": read_only}


def limit_config(limits: Limits) -> dict[str, int]:
    memory = limits.memory_mb * 1024 * 1024
    return {
        "NanoCpus": int(limits.cpus * 1_000_000_000),
        "Memory": memory,
        "MemorySwap": memory * 2,  # Docker's own default, but an update must name it
        "PidsLimit": limits.pids,
    }


def sandbox_config(sandbox: Sandbox, image: str) -> dict[str, Any]:
    guarded = sandbox.network and not sandbox.lan
    host_config: dict[str, Any] = {
        "Init": True,
        "NetworkMode": NETWORK_NAME if sandbox.network else "none",
        "CapDrop": ["ALL"],
        "SecurityOpt": ["no-new-privileges:true"],
        "Privileged": False,
        "PublishAllPorts": False,
        **limit_config(sandbox.limits),
        # An empty home volume gets the home folder of the image.
        "Mounts": [workspace_mount(sandbox), home_mount(sandbox.name)],
    }
    if guarded:
        host_config["Dns"] = PUBLIC_DNS
    return {
        "Image": image,
        "Cmd": ["sleep", "infinity"],
        "User": "1000:1000",
        "WorkingDir": "/workspace",
        "Labels": {SANDBOX_LABEL: "1", LAN_LABEL: "off" if guarded else "on"},
        "HostConfig": host_config,
    }


def helper_config(
    image: str,
    script: str,
    *args: str,
    mounts: list[dict[str, Any]] | None = None,
    caps: list[str] | None = None,
    network: str = "none",
) -> dict[str, Any]:
    """A root container for one fixed script. No sandbox code runs in it."""
    return {
        "Image": image,
        "Cmd": ["/bin/sh", "-c", script, "forge-helper", *args],
        "User": "0:0",
        "WorkingDir": "/",
        "HostConfig": {
            "NetworkMode": network,
            "CapDrop": ["ALL"],
            "CapAdd": caps or [],
            "SecurityOpt": ["no-new-privileges:true"],
            "Mounts": mounts or [],
        },
    }
