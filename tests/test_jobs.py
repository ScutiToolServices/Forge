"""Run the real job scripts on this machine. Linux only (they need /proc and setsid); stdlib only."""
import subprocess
import sys
import tempfile
import time
import unittest

from scuti_forge import job_scripts


@unittest.skipUnless(sys.platform == "linux", "job scripts need Linux")
class JobScripts(unittest.TestCase):
    def launch(self, command):
        self.job = f"test-{time.monotonic_ns()}"
        subprocess.run(["/bin/sh", "-c", job_scripts.LAUNCH_SCRIPT, "forge-job", self.job, tempfile.gettempdir(), command],
                       check=True)

    def status(self):
        out = subprocess.run([sys.executable, "-I", "-c", job_scripts.JOB_SCRIPT, self.job, "0"],
                             check=True, capture_output=True).stdout
        head, _, body = out.partition(b"\n")
        done, code, _offset = head.split()
        return done == b"1", code, body

    def unfinished(self):
        return subprocess.run([sys.executable, "-I", "-c", job_scripts.SCAN_JOBS_SCRIPT, "/tmp/forge/jobs"]).returncode == 3

    def wait_for(self, check):
        for _ in range(100):
            if check():
                return
            time.sleep(0.05)
        self.fail("timed out")

    def test_finish_kill_and_lost_job(self):
        self.launch("echo hi; exit 7")
        self.wait_for(lambda: self.status()[0])
        self.assertEqual(self.status(), (True, b"7", b"hi\n"))

        self.launch("sleep 30")
        time.sleep(0.3)
        self.assertFalse(self.status()[0])
        self.assertTrue(self.unfinished())
        subprocess.run([sys.executable, "-I", "-c", job_scripts.KILL_SCRIPT, self.job], check=True)
        self.assertEqual(self.status()[:2], (True, b"143"))

        # A container stop kills the job before it writes an exit code.
        self.launch("sleep 30")
        pid_file = f"/tmp/forge/jobs/{self.job}/pid"
        self.wait_for(lambda: __import__("os").path.exists(pid_file))
        time.sleep(0.2)
        subprocess.run(["pkill", "-KILL", "-s", open(pid_file).read().strip()], check=False)
        self.wait_for(lambda: self.status()[0])
        self.assertEqual(self.status()[1], b"137")


if __name__ == "__main__":
    unittest.main()
