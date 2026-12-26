"""Scripts that run inside a sandbox to connect Claude Code and Codex to the phone."""

FOLDER = "/tmp/forge/phone"
TMUX = "tmux -u -L forge-phone"

# Arguments: app, sandbox name. The app's own script comes on stdin.
START_SCRIPT = rf'''
set -u
umask 077
mkdir -p {FOLDER} && cd {FOLDER} || exit 1
{TMUX} kill-session -t "=$1" 2>/dev/null
cat > "$1.sh" && rm -f "$1.log" && printf starting > "$1.step" || exit 1
open() {{ {TMUX} new-session -d -s "$1" -x 1000 -y 50 bash {FOLDER}/"$1.sh" "$1" "$2"; }}
open "$@" 2>/dev/null || {{ sleep 1; open "$@"; }}  # the tmux server may still be closing
'''

# Runs as a job for as long as the session lives, because a job keeps the sandbox from stopping when idle.
AWAKE_COMMAND = (
    f"id=$({TMUX} display-message -p -t '={{app}}:' '#{{{{session_id}}}}') || exit 0; "
    f'while {TMUX} has-session -t "$id" 2>/dev/null; do sleep 5; done'
)

STOP_SCRIPT = rf'''
{TMUX} kill-session -t "=$1" 2>/dev/null
rm -f {FOLDER}/"$1.step"
[ "$1" != codex ] || PATH="$HOME/.local/bin:$PATH" timeout 15 codex remote-control stop >/dev/null 2>&1
exit 0
'''

ANSWER_SCRIPT = rf'{TMUX} send-keys -t "=$1:" -l -- "$2" && {TMUX} send-keys -t "=$1:" Enter'

LOOK_SCRIPT = rf'''
import json, subprocess, sys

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
        found[app] = [step, screen.stdout]
print(json.dumps(found))
'''

_COMMON = rf'''
app="$1" name="$2"
export PATH="$HOME/.local/bin:$PATH"
step() {{ printf %s "$1" > "{FOLDER}/$app.step"; }}
screen() {{ tmux capture-pane -p -J -t "$TMUX_PANE" | grep -v '^ *$'; }}
fail() {{ screen > "{FOLDER}/$app.log"; step failed; exit 1; }}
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

CODEX_SCRIPT = _COMMON + r'''
export CODEX_NON_INTERACTIVE=1
command -v codex >/dev/null || install https://chatgpt.com/codex/install.sh sh
mkdir -p ~/.codex
# The command sandbox of Codex cannot run inside this container.
[ -e ~/.codex/config.toml ] || printf 'sandbox_mode = "danger-full-access"\n' > ~/.codex/config.toml
codex login status >/dev/null 2>&1 || { step signin; codex login --device-auth || fail; }
clear
step starting
codex remote-control start || fail
for try in 1 2 3; do codex remote-control pair && break; [ "$try" = 3 ] && fail; sleep 3; done
step on
while pgrep -f 'codex.*app-server' >/dev/null; do sleep 10; done
fail
'''

APP_SCRIPTS = {"claude": CLAUDE_SCRIPT, "codex": CODEX_SCRIPT}
