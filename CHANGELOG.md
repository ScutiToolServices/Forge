# Changelog

## Unreleased

- SSH commands return standard error on its own channel, and the sandbox user owns its home folder. SSH sessions of the Claude desktop app need this. Build the sandbox image again and create existing sandboxes again.
- The sandbox image has `tmux`, so several Claude Code chats can each keep a shell open in one sandbox.
- New web page with a sidebar, light and dark mode and a phone layout. Sandboxes, SSH keys, tokens, settings and the image build are together at `/`; `/admin/` leads there.
- The page creates sandboxes, also on a mounted folder, shares them with tokens, opens their ports, moves files as ZIP and adds SSH keys.
- First version: sandboxes over API, MCP and SSH, with copied or mounted workspaces, web app links and per-agent tokens.
