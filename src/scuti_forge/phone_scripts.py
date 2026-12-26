"""Scripts that run inside a sandbox to connect Claude Code and Codex to the phone."""

FOLDER = "/tmp/forge/phone"
TMUX = "tmux -u -L forge-phone"

# Arguments: app, sandbox name. The app's own script comes on stdin.
START_SCRIPT = rf'''
set -u
umask 077
mkdir -p {FOLDER} && cd {FOLDER} || exit 1
{TMUX} kill-session -t "=$1" 2>/dev/null
cat > "$1.sh" && rm -f "$1.log" "$1.pair" "$1.paired" && printf starting > "$1.step" || exit 1
open() {{ {TMUX} new-session -d -s "$1" -x 1000 -y 50 bash {FOLDER}/"$1.sh" "$1" "$2"; }}
open "$@" 2>/dev/null || {{ sleep 1; open "$@"; }}  # the tmux server may still be closing
'''

# Runs as a job for as long as the session lives, because a job keeps the sandbox from stopping when idle.
AWAKE_COMMAND = (
    f"id=$({TMUX} display-message -p -t '={{app}}:' '#{{{{session_id}}}}') || exit 0; "
    f'while {TMUX} has-session -t "$id" 2>/dev/null; do sleep 5; done'
)

# Use the desktop server's socket without taking ownership of its process.
CODEX_PROXY = r'''
import hashlib, json, subprocess, sys
from websockets.sync.client import unix_connect

def send(method, params=None, request_id=None):
    message = {"method": method}
    if params is not None:
        message["params"] = params
    if request_id is not None:
        message["id"] = request_id
    socket.send(json.dumps(message))
    if request_id is None:
        return
    for line in socket:
        response = json.loads(line)
        if response.get("id") == request_id:
            if "result" not in response:
                sys.exit("Codex rejected " + method)
            return response["result"]
    sys.exit("Codex disconnected during " + method)

info = json.loads(subprocess.check_output(["codex", "app-server", "daemon", "version"]))
with unix_connect(info["socketPath"], uri="ws://localhost/", open_timeout=5, close_timeout=1) as socket:
    send("initialize", {"clientInfo": {"name": "forge", "version": "1"},
                        "capabilities": {"experimentalApi": True}}, 1)
    send("initialized")
    action = sys.argv[1]
    if action == "devices":
        status = send("remoteControl/status/read", request_id=2)
        params = {"environmentId": status["environmentId"], "limit": 50}
        clients = []
        for request_id in range(3, 7):
            page = send("remoteControl/client/list", params, request_id)
            clients.extend(page["data"])
            if not page.get("nextCursor"):
                break
            params["cursor"] = page["nextCursor"]
        if len(sys.argv) > 2:
            for client in clients:
                client_id = client["clientId"]
                if hashlib.sha256(client_id.encode()).hexdigest() == sys.argv[2]:
                    send("remoteControl/client/revoke", {
                        "environmentId": params["environmentId"], "clientId": client_id,
                    }, 7)
                    sys.exit()
            sys.exit("Device no longer paired")
        print(json.dumps(clients))
        sys.exit()
    if action == "status":
        result = send("remoteControl/pairing/status", {"pairingCode": sys.stdin.read()}, 2)
        print(json.dumps(result["claimed"]))
        sys.exit()
    result = send("remoteControl/" + action, {"ephemeral": True}, 2)
    if action == "enable":
        status = result["status"]
        while status == "connecting":
            event = json.loads(socket.recv())
            if event.get("method") == "remoteControl/status/changed":
                status = event["params"]["status"]
        if status != "connected":
            sys.exit("Codex remote control could not connect (" + status + "). Check account access and network.")
'''

DEVICE_SCRIPT = rf'''
export PATH="$HOME/.local/bin:$PATH"
PYTHONPATH="{FOLDER}/ws15" timeout 12 python3 - devices "$@" <<'PY'
{CODEX_PROXY}
PY
'''

_CODEX_CONTROL = rf'''
remote_control() {{
  local library={FOLDER}/ws15
  if [ ! -d "$library/websockets" ]; then
    timeout 45 python3 -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: \
      --target "$library" websockets==15.0.1 || return 1
  fi
  PYTHONPATH="$library" timeout 30 python3 - "$1" <<'PY'
{CODEX_PROXY}
PY
}}
shared={FOLDER}/codex.shared
'''

STOP_SCRIPT = _CODEX_CONTROL + rf'''
{TMUX} kill-session -t "=$1" 2>/dev/null
rm -f {FOLDER}/"$1.step"
if [ "$1" = codex ]; then
  export PATH="$HOME/.local/bin:$PATH"
  if [ -f "$shared" ]; then
    remote_control disable && rm -f "$shared"
  else
    timeout 15 codex remote-control stop >/dev/null 2>&1
  fi
fi
exit 0
'''

ANSWER_SCRIPT = rf'{TMUX} send-keys -t "=$1:" -l -- "$2" && {TMUX} send-keys -t "=$1:" Enter'

LOOK_SCRIPT = rf'''
import hashlib, json, os, subprocess, sys

def codex_status(screen):
    for line in reversed(screen.splitlines()):
        if not line.startswith("Forge pairing: "):
            continue
        try:
            token = json.loads(line.removeprefix("Forge pairing: "))["pairingCode"]
            if not isinstance(token, str) or not 1 <= len(token) <= 512:
                return screen
            fingerprint = hashlib.sha256(token.encode()).hexdigest()
            if read("codex.paired") == fingerprint:
                return "Forge paired"
            env = dict(os.environ, PYTHONPATH="{FOLDER}/ws15", PATH=os.path.expanduser("~/.local/bin:") + os.environ["PATH"])
            result = subprocess.run([sys.executable, "-c", {CODEX_PROXY!r}, "status"], input=token,
                                    text=True, capture_output=True, env=env, timeout=7)
            if result.returncode == 0 and result.stdout.strip() == "true":
                with open("{FOLDER}/codex.paired", "w") as marker:
                    marker.write(fingerprint)
                return "Forge paired"
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
            pass
        return screen
    return screen

def tmux(*args):
    return subprocess.run([*"{TMUX}".split(), *args], capture_output=True, text=True, errors="replace")

def read(file):
    try:
        with open("{FOLDER}/" + file, errors="replace") as handle:
            return handle.read(20000)
    except OSError:
        return ""

found = {{}}
for app in sys.argv[1:]:
    step = read(app + ".step")
    screen = tmux("capture-pane", "-p", "-J", "-t", "=" + app + ":")
    if step == "failed":
        found[app] = [step, read(app + ".log")]
    elif screen.returncode == 0:
        content = screen.stdout
        if app == "codex" and step == "on":
            content = codex_status(read("codex.pair") or content)
        found[app] = [step, content]
print(json.dumps(found))
'''

_COMMON = rf'''
app="$1" name="$2"
export PATH="$HOME/.local/bin:$PATH"
step() {{ printf %s "$1" > "{FOLDER}/$app.step"; }}
screen() {{ tmux capture-pane -p -J -t "$TMUX_PANE" | grep -v '^ *$'; }}
fail() {{ screen | grep -v '^Forge pairing: ' > "{FOLDER}/$app.log"; step failed; exit 1; }}
install() {{
  step installing
  for try in 1 2 3; do
    curl -fsSL "$1" | "$2" && command -v "$app" >/dev/null && return
    sleep 3
  done
  fail
}}
cd /workspace || fail
'''

CLAUDE_SCRIPT = _COMMON + r'''
command -v claude >/dev/null || install https://claude.ai/install.sh bash
claude auth status >/dev/null 2>&1 || { step signin; claude auth login || fail; }
clear
step starting
# The press on the page is the yes to its questions: trust /workspace, turn on Remote Control.
(
  for try in $(seq 60); do
    sleep 2
    case "$(screen | tail -n 1)" in *'[y/N]'*|*'(y/n)'*) tmux send-keys -t "$TMUX_PANE" y Enter ;; esac
    case "$(screen)" in *claude.ai/code*) step on; exit ;; esac
  done
) &
claude remote-control --name "Forge $name" --spawn same-dir
fail
'''

PAIR_SCRIPT = r'''
set -eu
umask 077
export PATH="$HOME/.local/bin:$PATH"
cd /tmp/forge/phone
[ "$(cat codex.step)" = on ]
tmux -u -L forge-phone has-session -t '=codex:'
pairing=$(timeout 25 codex remote-control pair --json 2>/dev/null)
printf '%s' "$pairing" | python3 -c 'import json, sys; print("Forge pairing:", json.dumps(json.load(sys.stdin)))' > codex.next
mv codex.next codex.pair
'''

CODEX_SCRIPT = _COMMON + _CODEX_CONTROL + r'''
export CODEX_NON_INTERACTIVE=1
command -v codex >/dev/null || install https://chatgpt.com/codex/install.sh sh
mkdir -p ~/.codex
# The command sandbox of Codex cannot run inside this container.
[ -e ~/.codex/config.toml ] || printf 'sandbox_mode = "danger-full-access"\n' > ~/.codex/config.toml
codex login status >/dev/null 2>&1 || { step signin; codex login --device-auth || fail; }
clear
step starting
if output=$(codex remote-control start 2>&1); then
  rm -f "$shared"
else
  if [[ "$output" != *"app server is running but is not managed by codex app-server daemon"* ]]; then
    printf '%s\n' "$output"
    fail
  fi
  touch "$shared" || fail
  remote_control enable || { echo "Could not connect to the existing Codex server."; fail; }
  clear
fi
for try in 1 2 3; do
  if pairing=$(codex remote-control pair --json 2>/dev/null); then
    printf '%s' "$pairing" | python3 -c 'import json, sys; print("Forge pairing:", json.dumps(json.load(sys.stdin)))' || fail
    break
  fi
  if [ "$try" = 3 ]; then echo "Could not create a Codex pairing code."; fail; fi
  sleep 3
done
step on
while pgrep -f 'codex.*app-server' >/dev/null; do sleep 10; done
fail
'''

APP_SCRIPTS = {"claude": CLAUDE_SCRIPT, "codex": CODEX_SCRIPT}
