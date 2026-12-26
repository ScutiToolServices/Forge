"""Background jobs in a sandbox: start, follow and stop."""

from __future__ import annotations

import asyncio
import secrets

from .checks import check_job, check_name, check_offset, check_timeout
from .job_scripts import JOB_SCRIPT, KILL_SCRIPT, LAUNCH_SCRIPT, SCAN_JOBS_SCRIPT
from .runner import Runner
from .types import ForgeError, Invalid, JobStatus, NotFound

JOB_POLL_INTERVAL = 0.05


class SandboxJobs:
    def __init__(self, runner: Runner) -> None:
        self._runner = runner

    async def _job_status(self, name: str, job: str, offset: int) -> JobStatus:
        result = await self._runner.backend.exec(
            name,
            ["python3", "-I", "-c", JOB_SCRIPT, job, str(offset)],
            timeout=30.0,
        )
        self._runner.touch(name)
        if result.exit_code == 3:
            raise NotFound(f"job {job} not found")
        if result.exit_code != 0:
            raise ForgeError("sandbox job operation failed")
        if not result.output:
            return JobStatus(job=job, done=False, exit_code=None, output="", offset=offset)
        head, separator, body = result.output.partition(b"\n")
        if not separator:
            raise ForgeError("sandbox job operation failed")
        fields = head.split(b" ")
        if len(fields) != 3:
            raise ForgeError("sandbox job operation failed")
        try:
            done = fields[0] == b"1"
            exit_code = None if fields[1] == b"-" else int(fields[1])
            next_offset = int(fields[2])
        except ValueError as exc:
            raise ForgeError("sandbox job operation failed") from exc
        if not done:
            exit_code = None
        return JobStatus(
            job=job,
            done=done,
            exit_code=exit_code,
            output=body.decode("utf-8", "replace"),
            offset=next_offset,
        )

    async def run(
        self,
        name: str,
        command: str,
        timeout: float = 60,
        cwd: str = "/workspace",
    ) -> JobStatus:
        check_name(name)
        if not isinstance(command, str) or "\x00" in command:
            raise Invalid("invalid command")
        if not isinstance(cwd, str) or not cwd or "\x00" in cwd:
            raise Invalid("invalid cwd")
        timeout = check_timeout(timeout)
        await self._runner.ensure_started(name)
        job = secrets.token_hex(12)
        check_job(job)
        launch = await self._runner.backend.exec(
            name,
            ["/bin/sh", "-c", LAUNCH_SCRIPT, "forge-job", job, cwd, command],
            timeout=30.0,
        )
        if launch.exit_code != 0:
            raise ForgeError("could not start job")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            status = await self._job_status(name, job, 0)
            if status.done:
                return status
            remaining = deadline - loop.time()
            if remaining <= 0:
                return status
            await asyncio.sleep(min(JOB_POLL_INTERVAL, remaining))

    async def job(self, name: str, job: str, offset: int = 0) -> JobStatus:
        check_name(name)
        check_job(job)
        offset = check_offset(offset)
        await self._runner.ensure_started(name)
        return await self._job_status(name, job, offset)

    async def kill(self, name: str, job: str) -> None:
        check_name(name)
        check_job(job)
        await self._runner.ensure_started(name)
        result = await self._runner.backend.exec(
            name,
            ["python3", "-I", "-c", KILL_SCRIPT, job],
            timeout=30.0,
        )
        if result.exit_code == 3:
            raise NotFound(f"job {job} not found")
        if result.exit_code != 0:
            raise ForgeError("sandbox job operation failed")
        self._runner.touch(name)

    async def has_unfinished(self, name: str) -> bool:
        result = await self._runner.backend.exec(
            name,
            ["python3", "-I", "-c", SCAN_JOBS_SCRIPT, "/tmp/forge/jobs"],
            timeout=10.0,
        )
        return result.exit_code != 0
