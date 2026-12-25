# Changelog

## Unreleased

- The Codex app can connect to a sandbox: SSH sessions now set `SHELL`, which the app requires.
- The connect steps of a sandbox and the README tell how to run Codex in it, from the Codex app or a terminal. One command on your PC sets it up.
- Forge makes the mounted folder on the server when it creates a sandbox, with the right owner. The page fills in the folder from the name. A folder that already has files keeps its owner.
- New sandboxes, SSH keys and tokens come with steps for the other device and the server, with commands to copy. **Connect** on a sandbox and the terminal icon on a token show them again.
- A sandbox shows both names of its workspace: the folder on the server and `/workspace`. The home folder in a new sandbox has a link to it.
- SSH commands return standard error on its own channel, and the sandbox user owns its home folder. SSH sessions of the Claude desktop app need this. Build the sandbox image again and create existing sandboxes again.
- The sandbox image has `tmux`, so several Claude Code chats can each keep a shell open in one sandbox.
- New web page with a sidebar, light and dark mode and a phone layout. Sandboxes, SSH keys, tokens, settings and the image build are together at `/`; `/admin/` leads there.
- The page creates sandboxes, also on a mounted folder, shares them with tokens, opens their ports, moves files as ZIP and adds SSH keys.
- First version: sandboxes over API, MCP and SSH, with copied or mounted workspaces, web app links and per-agent tokens.
