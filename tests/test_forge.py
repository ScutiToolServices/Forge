"""Package tests with a fake backend; no Docker needed."""
import io
import tarfile
import time
import zipfile

import pytest

from scuti_forge import BackendDown, Exists, Forge, Invalid, LimitReached, NotFound, check_mount
from scuti_forge.docker_backend import DockerBackend
from scuti_forge.docker_config import sandbox_config
from scuti_forge.docker_image import SandboxImage
from scuti_forge.archives import build_upload_tar
from scuti_forge.types import Backup, ExecResult, Sandbox, Usage


class FakeBackend:
    def __init__(self):
        self.states = {}
        self.jobs_running = False
        self.fail_create = self.fail_rebuild = False
        self.rebuilt, self.saved = [], []
        self.limits = self.restored = None

    async def create(self, sandbox):
        if self.fail_create:
            raise BackendDown("Docker is not reachable")
        self.states[sandbox.name] = "stopped"

    async def start(self, name):
        self.states[name] = "running"

    async def stop(self, name):
        self.states[name] = "stopped"

    async def delete(self, name):
        self.states.pop(name, None)

    async def state(self, name):
        return self.states.get(name, "missing")

    async def rebuild(self, sandbox):
        self.rebuilt.append(sandbox)
        if self.fail_rebuild:
            raise BackendDown("Docker is not reachable")

    async def outdated(self, name):
        return False

    async def set_limits(self, name, limits):
        self.limits = limits

    async def usage(self, name):
        return Usage(12.5, 300, 4)

    async def backup(self, sandbox, folder, file, keep):
        self.saved.append((sandbox.name, folder, file, keep))

    async def backups(self, name, folder):
        return [Backup(file, 10) for box, _, file, _ in self.saved if box == name] + [Backup("notes.tar.gz", 1)]

    async def restore(self, sandbox, folder, file):
        self.restored = (sandbox.name, file, self.states[sandbox.name])

    def build_log(self):
        return "Step 1/9"

    async def exec(self, name, argv, stdin=b"", timeout=60):
        return ExecResult(3 if self.jobs_running else 0, b"")

    async def close(self):
        pass


@pytest.fixture
async def forge(tmp_path):
    forge = Forge(FakeBackend(), tmp_path, max_sandboxes=2)
    await forge.open()
    yield forge
    await forge.close()


async def test_names_limits_and_failed_create(forge):
    for bad in ("A", "a b", "../x", "x" * 40):
        with pytest.raises(Invalid):
            await forge.create(bad, "admin")
    forge.backend.fail_create = True
    with pytest.raises(BackendDown):
        await forge.create("one", "admin")
    forge.backend.fail_create = False
    assert await forge.list() == []
    await forge.create("one", "admin")
    with pytest.raises(Exists):
        await forge.create("one", "admin")
    await forge.create("two", "admin")
    with pytest.raises(LimitReached):
        await forge.create("six", "admin")
    await forge.delete("one")
    with pytest.raises(NotFound):
        await forge.get("one")


async def test_idle_stop_respects_holds_and_jobs(forge):
    await forge.create("box", "admin", idle_minutes=1)
    await forge.start("box")

    async def reap_when_idle():
        forge._runner.last_active["box"] = time.time() - 120
        await forge._reap_once()
        return forge.backend.states["box"]

    async with forge.hold("box"):
        assert await reap_when_idle() == "running"
    forge.backend.jobs_running = True
    assert await reap_when_idle() == "running"
    forge.backend.jobs_running = False
    assert await reap_when_idle() == "stopped"


async def test_paths_cannot_leave_workspace(forge):
    await forge.create("box", "admin")
    for path in ("..", "../etc/passwd", "/etc/passwd", "/workspace/../etc", "C:\\x", "a\\b"):
        with pytest.raises(Invalid):
            await forge.read_file("box", path)


def test_mount_check():
    roots = ["D:\\code", "/srv/code"]
    assert check_mount("d:/Code/app", roots) == "d:\\Code\\app"
    assert check_mount("/srv/code/app", roots) == "/srv/code/app"
    for bad in ("D:\\", "D:\\other", "D:\\code\\..\\windows", "D:\\codex", "/srv/codex", "/", "code/app"):
        with pytest.raises(Invalid):
            check_mount(bad, roots)
    with pytest.raises(Invalid):
        check_mount("D:\\code\\app", [])


def _zip(*names):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name in names:
            archive.writestr(name, b"x")
    return out.getvalue()


def test_upload_owns_parents_and_skips_secrets():
    data, names, files = build_upload_tar(
        _zip("a/b/c.txt", ".env", "a/.env.local", ".env.example", "node_modules/x", "secrets/key")
    )
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        members = {member.name: member for member in tar.getmembers()}
    assert set(members) == {"a", "a/b", "a/b/c.txt", ".env.example"}
    assert all(member.uid == 1000 and member.gid == 1000 for member in members.values())
    assert members["a"].isdir() and files == 2
    for bad in ("../x", "/x", "a/../../x", "C:/x"):
        with pytest.raises(Invalid):
            build_upload_tar(_zip(bad))


def test_container_is_contained():
    config = sandbox_config(Sandbox("box", "admin", 0.0, network=False), "image")
    host = config["HostConfig"]
    assert config["User"] == "1000:1000"
    assert host["CapDrop"] == ["ALL"] and host["Privileged"] is False
    assert host["SecurityOpt"] == ["no-new-privileges:true"]
    assert host["NetworkMode"] == "none"
    assert [mount["Source"] for mount in host["Mounts"]] == ["forge-ws-box", "forge-home-box"]
    assert not {"Binds", "PortBindings", "CapAdd"} & set(host)


class FakeHelper:
    def __init__(self, calls):
        self.calls = calls

    async def start(self):
        self.calls.append("start")

    async def wait(self):
        self.calls.append("wait")
        return {"StatusCode": 0}

    async def log(self, **_):
        return []

    async def delete(self, force=False):
        self.calls.append("delete")


async def test_mounted_folder_is_made_before_the_sandbox(monkeypatch):
    calls, configs = [], []

    class Containers:
        async def create(self, config, name=None):
            configs.append(config)
            calls.append(name or "helper")
            return FakeHelper(calls)

    class Client:
        containers = Containers()

    async def ready(*_):
        return True

    async def client(*_):
        return Client()

    monkeypatch.setattr(DockerBackend, "_get_client", client)
    monkeypatch.setattr(SandboxImage, "exists", ready)
    await DockerBackend().create(Sandbox("box", "admin", 0, network=False, mount="/data/box"))
    assert calls == ["helper", "start", "wait", "delete", "forge-sb-box"]
    helper = configs[0]["HostConfig"]
    assert (helper["CapDrop"], helper["CapAdd"], helper["NetworkMode"]) == (["ALL"], ["CHOWN"], "none")
    assert helper["Mounts"][0]["Source"] == "/data/box" and helper["Mounts"][0]["BindOptions"]["CreateMountpoint"]
    assert "CapAdd" not in configs[1]["HostConfig"]
