"""Scripts that run inside a sandbox to reach files, never outside /workspace."""

READ_SCRIPT = r'''
import errno
import os
import stat
import sys

root = os.path.realpath("/workspace")
path = sys.argv[1]
offset = int(sys.argv[2])
limit = int(sys.argv[3])
try:
    real = os.path.realpath(path)
    if os.path.commonpath([root, real]) != root:
        raise ValueError
except (ValueError, OSError):
    sys.exit(2)
try:
    info = os.stat(real)
    if not stat.S_ISREG(info.st_mode):
        sys.exit(2)
    with open(real, "rb") as handle:
        handle.seek(offset)
        data = handle.read(limit)
except OSError as exc:
    sys.exit(3 if exc.errno in (errno.ENOENT, errno.ENOTDIR) else 1)
sys.stdout.buffer.write(data)
'''

WRITE_SCRIPT = r'''
import os
import stat
import sys

root = os.path.realpath("/workspace")
path = sys.argv[1]
try:
    real = os.path.realpath(path)
    if os.path.commonpath([root, real]) != root:
        raise ValueError
except (ValueError, OSError):
    sys.exit(2)
try:
    info = os.lstat(real)
    if not stat.S_ISREG(info.st_mode):
        sys.exit(2)
except FileNotFoundError:
    pass
except OSError:
    sys.exit(1)
data = sys.stdin.buffer.read(int(sys.argv[2]))
try:
    parent = os.path.dirname(real)
    os.makedirs(parent, exist_ok=True)
    if os.path.realpath(path) != real:
        sys.exit(2)
    with open(real, "wb") as handle:
        handle.write(data)
except OSError:
    sys.exit(1)
'''

LIST_SCRIPT = r'''
import errno
import json
import os
import stat
import sys

root = os.path.realpath("/workspace")
path = sys.argv[1]
try:
    real = os.path.realpath(path)
    if os.path.commonpath([root, real]) != root:
        raise ValueError
except (ValueError, OSError):
    sys.exit(2)
try:
    info = os.stat(real)
except OSError as exc:
    sys.exit(3 if exc.errno in (errno.ENOENT, errno.ENOTDIR) else 1)
if not stat.S_ISDIR(info.st_mode):
    sys.exit(2)
try:
    entries = list(os.scandir(real))
except OSError:
    sys.exit(1)
out = []
for entry in sorted(entries, key=lambda item: item.name):
    try:
        info = entry.stat(follow_symlinks=False)
    except OSError:
        continue
    out.append({"name": entry.name, "dir": entry.is_dir(follow_symlinks=False), "size": int(info.st_size)})
sys.stdout.write(json.dumps(out, ensure_ascii=True))
'''

RESOLVE_SCRIPT = r'''
import os
import sys

root = os.path.realpath("/workspace")
path = sys.argv[1]
try:
    real = os.path.realpath(path)
    if os.path.commonpath([root, real]) != root:
        sys.exit(2)
    if not os.path.exists(real):
        sys.exit(3)
except (ValueError, OSError):
    sys.exit(2)
sys.stdout.write(real)
'''

PREPARE_DIR_SCRIPT = r'''
import os
import sys

root = os.path.realpath("/workspace")
path = sys.argv[1]
try:
    real = os.path.realpath(path)
    if os.path.commonpath([root, real]) != root:
        sys.exit(2)
    if os.path.exists(real):
        if not os.path.isdir(real):
            sys.exit(2)
    else:
        os.makedirs(real, exist_ok=True)
    final = os.path.realpath(path)
    if os.path.commonpath([root, final]) != root:
        sys.exit(2)
except ValueError:
    sys.exit(2)
except OSError:
    sys.exit(1)
sys.stdout.write(final)
'''

CHECK_EXTRACT_SCRIPT = r'''
import json
import os
import stat
import sys

root = os.path.realpath("/workspace")
dest = sys.argv[1]
try:
    if os.path.commonpath([root, os.path.realpath(dest)]) != root:
        sys.exit(2)
    names = json.loads(sys.stdin.buffer.read(int(sys.argv[2])))
except (ValueError, OSError):
    sys.exit(2)
if not isinstance(names, list):
    sys.exit(2)
for name in names:
    if not isinstance(name, str) or not name:
        sys.exit(2)
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        sys.exit(2)
    cur = dest
    for part in parts:
        cur = os.path.join(cur, part)
        try:
            info = os.lstat(cur)
        except FileNotFoundError:
            break
        except OSError:
            sys.exit(2)
        if stat.S_ISLNK(info.st_mode):
            real = os.path.realpath(cur)
            if os.path.commonpath([root, real]) != root:
                sys.exit(2)
sys.exit(0)
'''
