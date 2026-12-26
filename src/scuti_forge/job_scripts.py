"""Scripts that run inside a sandbox to start, read and stop jobs."""

LAUNCH_SCRIPT = r'''
set -u
job="$1"
cwd="$2"
cmd="$3"
case "$job" in
  ''|*[!A-Za-z0-9_-]*) exit 1 ;;
esac
dir="/tmp/forge/jobs/$job"
mkdir -p -- "$dir" || exit 1
: > "$dir/log" || exit 1
rm -f -- "$dir/exit" "$dir/exit.tmp" "$dir/pid" "$dir/pid.tmp" || exit 1
case "$cwd" in
  /*) ;;
  *) cwd="/workspace/$cwd" ;;
esac
setsid /bin/sh -c '
jobdir="$1"
cwd="$2"
cmd="$3"
printf "%s\n" "$$" > "$jobdir/pid.tmp" && mv -f -- "$jobdir/pid.tmp" "$jobdir/pid"
if cd -- "$cwd"; then
  /bin/sh -c "$cmd"
  ec=$?
else
  ec=126
fi
printf "%s\n" "$ec" > "$jobdir/exit.tmp"
mv -f -- "$jobdir/exit.tmp" "$jobdir/exit"
' forge-job "$dir" "$cwd" "$cmd" </dev/null >>"$dir/log" 2>&1 &
exit 0
'''

ALIVE_SCRIPT = r'''
import os

def alive(jobdir):
    try:
        with open(os.path.join(jobdir, "pid"), encoding="ascii") as handle:
            pid = int(handle.read().strip())
    except (OSError, ValueError):
        return True  # not written yet: the job is still launching
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as handle:
            return os.fsencode(jobdir) in handle.read()  # a restart reuses PIDs, so match the job folder
    except OSError:
        return False
'''

JOB_SCRIPT = ALIVE_SCRIPT + r'''
import os
import sys

root = "/tmp/forge/jobs"
job = sys.argv[1]
offset = int(sys.argv[2])
if not job or job in (".", "..") or "/" in job or "\\" in job or "\x00" in job:
    sys.exit(3)
jobdir = os.path.join(root, job)
if not os.path.isdir(jobdir):
    sys.exit(3)
exit_path = os.path.join(jobdir, "exit")
log_path = os.path.join(jobdir, "log")
def exit_code():
    try:
        with open(exit_path, "r", encoding="ascii") as handle:
            return int(handle.read().strip())
    except (FileNotFoundError, ValueError):
        return None
    except OSError:
        sys.exit(1)
code = exit_code()
if code is None and not alive(jobdir):
    code = exit_code()  # it may have finished between the two checks
    if code is None:
        code = 137
done = code is not None
try:
    size = os.path.getsize(log_path)
except FileNotFoundError:
    size = 0
except OSError:
    sys.exit(1)
if offset < 0:
    offset = 0
if offset > size:
    offset = size
data = b""
if size > offset:
    try:
        with open(log_path, "rb") as handle:
            handle.seek(offset)
            data = handle.read(min(100000, size - offset))
    except OSError:
        sys.exit(1)
next_offset = offset + len(data)
header = ("%d %s %d\n" % (1 if done else 0, str(code) if done else "-", next_offset)).encode("ascii")
sys.stdout.buffer.write(header + data)
'''

KILL_SCRIPT = ALIVE_SCRIPT + r'''
import os
import signal
import sys
import time

root = "/tmp/forge/jobs"
job = sys.argv[1]
if not job or job in (".", "..") or "/" in job or "\\" in job or "\x00" in job:
    sys.exit(3)
jobdir = os.path.join(root, job)
if not os.path.isdir(jobdir):
    sys.exit(3)
exit_path = os.path.join(jobdir, "exit")
pid_path = os.path.join(jobdir, "pid")
if os.path.exists(exit_path):
    sys.exit(0)
pid = None
deadline = time.monotonic() + 2.5
while time.monotonic() < deadline:
    if os.path.exists(exit_path):
        sys.exit(0)
    try:
        with open(pid_path, "r", encoding="ascii") as handle:
            value = int(handle.read().strip())
        if value > 1:
            pid = value
            break
    except (FileNotFoundError, ValueError, OSError):
        pass
    time.sleep(0.05)
if pid is not None and alive(jobdir):
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    except PermissionError:
        sys.exit(1)
    deadline = time.monotonic() + 3.0
    alive = True
    while time.monotonic() < deadline:
        try:
            os.killpg(pid, 0)
        except (ProcessLookupError, PermissionError):
            alive = False
            break
        time.sleep(0.05)
    if alive:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError:
            sys.exit(1)
if not os.path.exists(exit_path):
    try:
        tmp = exit_path + ".kill.tmp"
        with open(tmp, "w", encoding="ascii") as handle:
            handle.write("143\n")
        os.replace(tmp, exit_path)
    except OSError:
        pass
sys.exit(0)
'''

SCAN_JOBS_SCRIPT = ALIVE_SCRIPT + r'''
import os
import sys

root = sys.argv[1]
try:
    entries = list(os.scandir(root))
except FileNotFoundError:
    sys.exit(0)
except OSError:
    sys.exit(1)
for entry in entries:
    try:
        if entry.is_dir(follow_symlinks=False) and not os.path.exists(os.path.join(entry.path, "exit")) and alive(entry.path):
            sys.exit(3)
    except OSError:
        sys.exit(1)
sys.exit(0)
'''

DISK_SCRIPT = ALIVE_SCRIPT + r'''
import json
import os
import shutil
import subprocess

root = "/tmp/forge/jobs"
jobs = 0
if os.path.isdir(root):
    for entry in os.scandir(root):
        if entry.is_dir(follow_symlinks=False) and not os.path.exists(os.path.join(entry.path, "exit")) and alive(entry.path):
            jobs += 1

def size(path):
    try:
        out = subprocess.run(["du", "-sxm", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10).stdout
        return int(out.split()[0])
    except (subprocess.SubprocessError, OSError, ValueError, IndexError):
        return None

free = shutil.disk_usage("/workspace")
print(json.dumps({
    "jobs": jobs,
    "workspace_mb": size("/workspace"),
    "home_mb": size("/home/agent"),
    "free_mb": free.free // 1048576,
    "total_mb": free.total // 1048576,
}))
'''
