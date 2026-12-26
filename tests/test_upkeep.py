"""Rebuild, backup, restore and the Docker requests behind them; no Docker needed."""
import asyncio
import sqlite3
import time

import pytest
from aiodocker import DockerError

from scuti_forge import BackendDown, BackupPlan, Busy, Forge, ForgeError, Invalid, Limits, Sandbox
from scuti_forge import docker_backend, docker_storage
from scuti_forge.docker_backend import DockerBackend, _bounded
from scuti_forge.docker_config import LAN_LABEL, NETWORK_NAME, PUBLIC_DNS, sandbox_config
from scuti_forge.docker_image import SandboxImage
from scuti_forge.docker_usage import read_usage
from tests.test_forge import FakeBackend


@pytest.fixture
async def forge(tmp_path):
    forge = Forge(FakeBackend(), tmp_path, mount_roots=["/data"])
    await forge.open()
    await forge.create("box", "admin", mount="/data/box")
    await forge.start("box")
    yield forge
    await forge.close()


async def finish(forge, name="box"):
    async with asyncio.timeout(5):
        while forge.upkeep.work(name).running:
            await asyncio.sleep(0)
    return forge.upkeep.work(name)


async def test_network_change_is_kept_only_when_the_rebuild_worked(forge):
    forge.backend.fail_rebuild = True
    await forge.update("box", lan=False)
    assert "not reachable" in (await finish(forge)).error
    assert (await forge.get("box")).lan is True
    assert forge.backend.states["box"] == "running"
    forge.backend.fail_rebuild = False
    await forge.update("box", lan=False)
    with pytest.raises(Busy):
        await forge.start("box")
    with pytest.raises(Busy):
        await forge.delete("box")
    await forge.update("box", grants=("friend",))
    assert (await finish(forge)).error == ""
    box = await forge.get("box")
    assert (box.lan, box.grants, box.state) == (False, ("friend",), "running")


async def test_limits_change_without_a_rebuild(forge):
    await forge.update("box", limits=Limits(1, 512, 100), idle_minutes=0)
    assert forge.backend.limits == Limits(1, 512, 100) == (await forge.get("box")).limits
    assert forge.backend.rebuilt == []
    with pytest.raises(Invalid):
        await forge.update("box", limits=Limits(0, 512, 100))


async def test_restore_saves_first_and_never_deletes_backups(forge):
    with pytest.raises(Invalid):
        await forge.upkeep.backup("box")
    forge.upkeep.plan = lambda: BackupPlan("/data/box/backups")
    with pytest.raises(Invalid):
        await forge.upkeep.backup("box")
    forge.upkeep.plan = lambda: BackupPlan("/backups", keep=3)
    await forge.upkeep.backup("box")
    await finish(forge)
    (saved,) = await forge.upkeep.backups("box")
    for bad in ("../other/20260101-000000.tar.gz", "notes.tar.gz", None):
        with pytest.raises(Invalid):
            await forge.upkeep.restore("box", bad)
    await forge.upkeep.restore("box", saved.file)
    assert (await finish(forge)).error == ""
    assert [keep for *_, keep in forge.backend.saved] == [3, 0]
    assert forge.backend.restored == ("box", saved.file, "stopped")
    assert forge.backend.states["box"] == "running"


async def test_scheduled_backup_runs_once_when_due(forge):
    await forge.upkeep.run_due()
    assert forge.upkeep.work("box") is None
    forge.upkeep.plan = lambda: BackupPlan("/backups", hours=24)
    for _ in range(2):
        await forge.upkeep.run_due()
        await finish(forge)
    assert len(forge.backend.saved) == 1
    assert time.time() - (await forge.get("box")).backed_up < 60


async def test_an_older_data_folder_gets_the_new_columns(tmp_path):
    with sqlite3.connect(tmp_path / "forge.db") as db:
        db.execute("CREATE TABLE sandboxes (name TEXT PRIMARY KEY, owner TEXT, created REAL, network INTEGER, cpus REAL, "
                   "memory_mb INTEGER, pids INTEGER, idle_minutes INTEGER, mount TEXT, grants TEXT)")
        db.execute("INSERT INTO sandboxes VALUES ('old', 'admin', 1, 1, 2, 4096, 512, 30, NULL, '[]')")
    db.close()
    forge = Forge(FakeBackend(), tmp_path)
    await forge.open()
    (old,) = await forge.list()
    assert (old.lan, old.backed_up) == (True, 0)
    await forge.close()


def test_internet_only_uses_public_dns():
    guarded = sandbox_config(Sandbox("box", "admin", 0, lan=False), "image")
    assert guarded["Labels"][LAN_LABEL] == "off"
    assert guarded["HostConfig"]["Dns"] == PUBLIC_DNS and guarded["HostConfig"]["NetworkMode"] == NETWORK_NAME
    assert "CapAdd" not in guarded["HostConfig"]
    assert "Dns" not in sandbox_config(Sandbox("box", "admin", 0), "image")["HostConfig"]


def test_use_and_time_limit():
    usage = read_usage({
        "cpu_stats": {"cpu_usage": {"total_usage": 300}, "system_cpu_usage": 2000, "online_cpus": 4},
        "precpu_stats": {"cpu_usage": {"total_usage": 100}, "system_cpu_usage": 1000},
        "memory_stats": {"usage": 300 * 1048576, "stats": {"inactive_file": 100 * 1048576}},
        "pids_stats": {"current": 7},
    })
    assert (usage.cpu_percent, usage.memory_mb, usage.processes) == (80.0, 200, 7)
    assert read_usage({}).cpu_percent == 0
    assert _bounded(["ls"], 1.5) == ["timeout", "-s", "KILL", "3", "ls"]


class Container:
    def __init__(self, docker, config):
        self.docker, self.data = docker, config

    def __getitem__(self, key):
        return self.data[key]

    async def rename(self, name):
        old = next(key for key, value in self.docker.boxes.items() if value is self)
        self.docker.boxes[name] = self.docker.boxes.pop(old)

    async def stop(self, t):
        self.data["State"]["Running"] = False

    async def delete(self, force=False):
        self.docker.boxes = {key: value for key, value in self.docker.boxes.items() if value is not self}

    async def exec(self, **_):
        self.docker.steps.append("exec")
        return self

    def start(self):
        return self

    async def write_in(self, data):
        self.docker.steps.append("process")


class FakeDocker:
    """Containers by name, enough for a rebuild and for one process."""

    def __init__(self):
        self.boxes, self.steps, self.refuse = {}, [], False
        self.containers = self

    async def get(self, name):
        if name not in self.boxes:
            raise DockerError(404, "No such container")
        return self.boxes[name]

    async def create(self, config, name=None):
        if self.refuse:
            raise DockerError(500, "no space")
        self.boxes[name] = Container(self, {"State": {"Running": False}, "Mounts": [{"Destination": "/home/agent"}], "new": True})


@pytest.fixture
def docker(monkeypatch):
    docker = FakeDocker()

    async def client(*_):
        return docker

    async def ready(*_):
        return True

    monkeypatch.setattr(DockerBackend, "_get_client", client)
    monkeypatch.setattr(SandboxImage, "exists", ready)
    return docker


async def test_rebuild_keeps_the_old_container_until_the_new_one_is_made(docker, monkeypatch):
    moved = []

    async def move_home(client, container, name):
        moved.append(name)

    monkeypatch.setattr(docker_storage, "move_home", move_home)
    old = Container(docker, {"State": {"Running": True}, "Mounts": []})
    docker.boxes["forge-sb-box"] = old
    box, backend = Sandbox("box", "admin", 0, network=False), DockerBackend()
    docker.refuse = True
    with pytest.raises(Exception, match="Could not create sandbox"):
        await backend.rebuild(box)
    assert docker.boxes == {"forge-sb-box": old}
    # Cut off between the rename and the new container.
    docker.boxes = {"forge-old-box": old}
    docker.refuse = False
    await backend.rebuild(box)
    assert list(docker.boxes) == ["forge-sb-box"] and docker.boxes["forge-sb-box"]["new"]
    assert moved == ["box", "box"]


async def test_local_network_is_blocked_before_a_process_starts(docker, monkeypatch):
    state = {"Running": True, "StartedAt": "first"}
    docker.boxes["forge-sb-box"] = Container(docker, {"Id": "abc", "State": state, "Config": {"Labels": {LAN_LABEL: "off"}}})
    helpers = []

    async def run_helper(client, config, action, timeout=60):
        docker.steps.append("block")
        helpers.append(config["HostConfig"])

    monkeypatch.setattr(docker_backend, "run_helper", run_helper)
    backend = DockerBackend()
    await backend.open_stream("box", ["ls"])
    await backend.open_stream("box", ["ls"])
    assert docker.steps == ["exec", "block", "process", "exec", "process"]
    assert (helpers[0]["NetworkMode"], helpers[0]["CapAdd"]) == ("container:abc", ["NET_ADMIN"])
    state["StartedAt"] = "second"

    async def fails(*_, **__):
        raise BackendDown("no")

    monkeypatch.setattr(docker_backend, "run_helper", fails)
    docker.steps.clear()
    with pytest.raises(BackendDown):
        await backend.open_stream("box", ["ls"])
    assert docker.steps == ["exec"]


async def test_backup_never_leaves_out_a_home_folder(monkeypatch):
    async def no_volume(client, name):
        return False

    async def run_helper(*args):
        pytest.fail("a backup without the home folder was made")

    monkeypatch.setattr(docker_storage, "has_volume", no_volume)
    monkeypatch.setattr(docker_storage, "run_helper", run_helper)
    with pytest.raises(ForgeError, match="Rebuild this sandbox once first"):
        await docker_storage.save(None, "image", Sandbox("box", "admin", 0), "/backups", "one.tar.gz", 7)
