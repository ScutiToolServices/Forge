"""Connects Claude Code and Codex in a sandbox to the other devices of their account."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, replace
from urllib.parse import urlencode

from .jobs import SandboxJobs
from .phone_scripts import ANSWER_SCRIPT, APP_SCRIPTS, AWAKE_COMMAND, DEVICE_SCRIPT, LOOK_SCRIPT, PAIR_SCRIPT, START_SCRIPT, STOP_SCRIPT
from .runner import Runner
from .types import ForgeError, Invalid, Sandbox

logger = logging.getLogger(__name__)
RETRY_SECONDS = 300.0  # doubles with every failure in a row

STEPS = ("installing", "signin", "starting", "on", "failed")
# The screen comes from the sandbox: only these sites may become a link on the page.
LINK_RE = re.compile(r"https://(?:claude\.ai|claude\.com|platform\.claude\.com|auth\.openai\.com)/[\w\-./?=&%#:+~]+")
CODEX_CODES = {
    "signin": re.compile(r"^\s*([A-Z0-9]{4,5}-[A-Z0-9]{4,6})\s*$", re.MULTILINE),
    "on": re.compile(r"pairing code[^:\n]*:\s*([A-Za-z0-9-]{4,40})", re.IGNORECASE),
}
ANSWER_RE = re.compile(r"[\w.~#-]{10,1000}")


@dataclass(frozen=True)
class Device:
    name: str
    seen: int | None
    online: bool | None = None
    ref: str = ""


def codex_devices(clients: list[dict]) -> list[Device]:
    now = time.time()
    devices = []
    for client in clients:
        if not isinstance(client, dict):
            continue
        label = next((value.strip() for key in ("displayName", "deviceModel", "platform", "deviceType")
                      if isinstance(value := client.get(key), str) and value.strip()), "Codex device")
        seen = client.get("lastSeenAt")
        if type(seen) is not int or not 0 < seen < 10**14:
            seen = None
        elif seen > 10**12:
            seen //= 1000
        client_id = client.get("clientId")
        ref = hashlib.sha256(client_id.encode()).hexdigest() if isinstance(client_id, str) and client_id else ""
        devices.append(Device(label[:100], seen, True if seen and 0 <= now - seen <= 60 else None, ref))
    return devices


@dataclass(frozen=True)
class PhoneApp:
    step: str = "off"  # off, or one of STEPS
    link: str = ""
    code: str = ""
    error: str = ""
    paired: bool = False
    invite: str = ""
    devices: tuple[Device, ...] = ()


def _codex_pairing(screen: str) -> PhoneApp | None:
    for line in reversed(screen.splitlines()):
        if not line.startswith("Forge pairing: "):
            continue
        try:
            data = json.loads(line.removeprefix("Forge pairing: "))
        except ValueError:
            return PhoneApp("on")
        if not isinstance(data, dict):
            return PhoneApp("on")
        expires = data.get("expiresAt")
        if not isinstance(expires, int):
            return PhoneApp("on")
        if expires > 10**12:
            expires //= 1000
        if expires <= time.time():
            return PhoneApp("on")
        manual = data.get("manualPairingCode")
        code = manual if isinstance(manual, str) and re.fullmatch(r"[A-Za-z0-9-]{4,40}", manual) else ""
        token = data.get("pairingCode")
        if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,512}", token):
            return PhoneApp("on", code=code)
        link = "https://chatgpt.com/codex/pair?" + urlencode({"pairing_code": token})
        return PhoneApp("on", link=link, code=code)
    return None


def read_screen(app: str, step: str, screen: str) -> PhoneApp:
    if step not in STEPS:
        return PhoneApp()
    if step == "failed":
        lines = [line.rstrip() for line in screen.splitlines() if line.strip()]
        return PhoneApp(step, error="\n".join(lines[-8:])[-2000:] or "It stopped without a message.")
    if app == "codex" and step == "on":
        if screen == "Forge paired":
            return PhoneApp("on", paired=True)
        pairing = _codex_pairing(screen)
        if pairing is not None:
            return pairing
    link = LINK_RE.search(screen) if step in ("signin", "on") else None
    code = CODEX_CODES[step].search(screen) if app == "codex" and step in CODEX_CODES else None
    return PhoneApp(step, link=link[0] if link else "", code=code[1] if code else "")


class Phone:
    def __init__(self, runner: Runner, jobs: SandboxJobs, lock: asyncio.Lock) -> None:
        self._runner = runner
        self._jobs = jobs
        self._lock = lock  # for changes of a record
        self._turning = asyncio.Lock()  # a press on the page and an automatic start take turns
        self._retry: dict[tuple[str, str], tuple[float, float]] = {}  # not before, next wait

    async def look(self, name: str) -> dict[str, PhoneApp]:
        """Never starts the sandbox and never counts as activity."""
        await self._runner.record(name)
        off = {app: PhoneApp() for app in APP_SCRIPTS}
        if name in self._runner.closed or await self._runner.backend.state(name) != "running":
            return off
        result = await self._runner.exec_py(name, LOOK_SCRIPT, *APP_SCRIPTS, timeout=15)
        try:
            found = json.loads(result.output)
            return off | {app: read_screen(app, *map(str, found[app])) for app in APP_SCRIPTS if app in found}
        except (ValueError, TypeError) as exc:
            raise ForgeError("the sandbox did not answer") from exc

    async def codex_devices(self, name: str) -> list[Device]:
        await self._runner.record(name)
        if name in self._runner.closed or await self._runner.backend.state(name) != "running":
            return []
        result = await self._runner.backend.exec(name, ["/bin/sh", "-c", DEVICE_SCRIPT], timeout=15)
        if result.exit_code == 0:
            try:
                clients = json.loads(result.output)
                if isinstance(clients, list):
                    return codex_devices(clients)
            except ValueError:
                pass
        raise ForgeError("Codex device list unavailable.")

    async def unpair_codex(self, name: str, ref: str) -> None:
        async with self._turning:
            if (await self.look(name))["codex"].step != "on":
                raise Invalid("Turn Codex on first.")
            result = await self._runner.backend.exec(
                name, ["/bin/sh", "-c", DEVICE_SCRIPT, "forge-phone", ref], timeout=15,
            )
            if result.exit_code != 0:
                raise ForgeError("Could not unpair this device. Refresh the device list and try again.")

    async def pair_codex(self, name: str) -> None:
        async with self._turning:
            if (await self.look(name))["codex"].step != "on":
                raise Invalid("Turn Codex on first.")
            await self._sh(name, PAIR_SCRIPT)

    async def start(self, name: str, app: str) -> None:
        """Again for an app that is on: makes a new connection. From now on it starts with the sandbox."""
        _script(app)
        if not (await self._runner.record(name)).network:
            raise Invalid("this sandbox has no network")
        async with self._turning:
            await self._runner.ensure_started(name)
            self._retry.pop((name, app), None)
            await self._open(name, app)
            await self._remember(name, app, True)

    def retry_now(self, name: str) -> None:
        for app in APP_SCRIPTS:
            self._retry.pop((name, app), None)

    async def run_due(self) -> None:
        """Turns the apps on again that were on before their sandbox stopped or their connection broke."""
        for record in await self._runner.store.list_all():
            if record.phone and record.network:
                try:
                    await self._keep(record)
                except Exception:
                    logger.exception("Could not connect sandbox %s again", record.name)

    async def _keep(self, record: Sandbox) -> None:
        name = record.name
        if name in self._runner.closed or await self._runner.backend.state(name) != "running":
            self.retry_now(name)
            return
        async with self._turning:
            wanted = (await self._runner.record(name)).phone
            found = await self.look(name)
            for app in wanted:
                step = found[app].step
                if step == "on":
                    self._retry.pop((name, app), None)
                elif step == "off" or (step == "failed" and time.monotonic() >= self._retry.get((name, app), (0.0, 0.0))[0]):
                    await self._open(name, app)

    async def _open(self, name: str, app: str) -> None:
        _, wait = self._retry.get((name, app), (0.0, RETRY_SECONDS))
        self._retry[name, app] = (time.monotonic() + wait, wait * 2)
        await self._sh(name, START_SCRIPT, app, name, stdin=_script(app).encode())
        await self._jobs.run(name, AWAKE_COMMAND.format(app=app), timeout=0)

    async def _remember(self, name: str, app: str, on: bool) -> None:
        async with self._lock:
            record = await self._runner.record(name)
            others = tuple(one for one in record.phone if one != app)
            await self._runner.store.update(replace(record, phone=(*others, app) if on else others))

    async def answer(self, name: str, app: str, code: str) -> None:
        """Types the code of the sign-in page."""
        _script(app)
        code = code.strip() if isinstance(code, str) else ""
        if not ANSWER_RE.fullmatch(code):
            raise Invalid("this is not a sign-in code")
        if (await self.look(name))[app].step != "signin":
            raise Invalid("it does not wait for a code")
        await self._sh(name, ANSWER_SCRIPT, app, code)

    async def stop(self, name: str, app: str) -> None:
        _script(app)
        self._runner.check_open(name)
        async with self._turning:
            await self._remember(name, app, False)
            if await self._runner.backend.state(name) == "running":
                await self._sh(name, STOP_SCRIPT, app)

    async def _sh(self, name: str, script: str, *args: str, stdin: bytes = b"") -> None:
        result = await self._runner.backend.exec(name, ["/bin/sh", "-c", script, "forge-phone", *args], stdin=stdin, timeout=30)
        if result.exit_code != 0:
            raise ForgeError("the sandbox could not do this")


def _script(app: str) -> str:
    if app not in APP_SCRIPTS:
        raise Invalid("unknown app")
    return APP_SCRIPTS[app]
