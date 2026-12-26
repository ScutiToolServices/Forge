"""Connects Claude Code and Codex in a sandbox to their phone apps."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .jobs import SandboxJobs
from .phone_scripts import ANSWER_SCRIPT, APP_SCRIPTS, AWAKE_COMMAND, LOOK_SCRIPT, START_SCRIPT, STOP_SCRIPT
from .runner import Runner
from .types import ForgeError, Invalid

STEPS = ("installing", "signin", "starting", "on", "failed")
# The screen comes from the sandbox: only these sites may become a link on the page.
LINK_RE = re.compile(r"https://(?:claude\.ai|claude\.com|platform\.claude\.com|auth\.openai\.com)/[\w\-./?=&%#:+~]+")
CODEX_CODES = {
    "signin": re.compile(r"^\s*([A-Z0-9]{4,5}-[A-Z0-9]{4,6})\s*$", re.MULTILINE),
    "on": re.compile(r"pairing code[^:\n]*:\s*([A-Za-z0-9-]{4,40})", re.IGNORECASE),
}
ANSWER_RE = re.compile(r"[\w.~#-]{10,1000}")


@dataclass(frozen=True)
class PhoneApp:
    step: str = "off"  # off, or one of STEPS
    link: str = ""
    code: str = ""
    error: str = ""


def read_screen(app: str, step: str, screen: str) -> PhoneApp:
    if step not in STEPS:
        return PhoneApp()
    if step == "failed":
        lines = [line.rstrip() for line in screen.splitlines() if line.strip()]
        return PhoneApp(step, error="\n".join(lines[-8:])[-2000:] or "It stopped without a message.")
    link = LINK_RE.search(screen) if step in ("signin", "on") else None
    code = CODEX_CODES[step].search(screen) if app == "codex" and step in CODEX_CODES else None
    return PhoneApp(step, link=link[0] if link else "", code=code[1] if code else "")


class Phone:
    def __init__(self, runner: Runner, jobs: SandboxJobs) -> None:
        self._runner = runner
        self._jobs = jobs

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

    async def start(self, name: str, app: str) -> None:
        """Again for an app that is on: makes a new connection."""
        script = _script(app)
        if not (await self._runner.record(name)).network:
            raise Invalid("this sandbox has no network")
        await self._runner.ensure_started(name)
        await self._sh(name, START_SCRIPT, app, name, stdin=script.encode())
        await self._jobs.run(name, AWAKE_COMMAND.format(app=app), timeout=0)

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
        await self._runner.record(name)
        self._runner.check_open(name)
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
