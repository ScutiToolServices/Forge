# Changelog

## Unreleased

- **Terminal** in each sandbox: a command window on the web page, on a computer or a phone, without SSH. Programs in it keep running when you close it.
- The sandbox image has `ffmpeg`, fonts and the system libraries of headless Chrome, so a sandbox can render videos and test web pages. After this update, press **Build** in Settings, then **Rebuild** in each sandbox.
- The web page keeps you logged in for 30 days on a device, also after a reload, a restart or an update. **Sign out** ends it on that device, a password reset on all devices.
- **All devices** in a sandbox: one button each to use the same Claude and Codex chats on your phone and every computer, and a link to ClaudeBridge on the same server. Once on, it turns on again whenever the sandbox starts. QR codes open Claude and ClaudeBridge on the phone.
- A **Restart** button for each sandbox.
- **Rebuild** makes a sandbox again from the current image and keeps its files, home folder and sign-ins. The page shows when a sandbox is behind. After this update, press **Build** in Settings, then **Rebuild** in each sandbox.
- Backups of the workspace and the home folder, by hand or every few hours, to a folder on the server. Turn them on in Settings. A restore saves the present state first.
- Idle stop, CPUs, memory, processes and network of a sandbox can be changed after it is made.
- New network choice “Internet only”: sandbox code cannot reach the server, the router or other devices at home.
- A sandbox with “Internet only” no longer loses its network for some seconds after a quiet minute.
- A sandbox shows its CPU, memory, processes, jobs and disk use, and the free disk of the server.
- Web apps open from other devices, with an SSH command or with links through a domain set in Settings.
- Pages keep their size while they load: the placeholders have the shape of what follows.
- Progress of a rebuild, backup or restore stays in view under the name of the sandbox. The list of sandboxes can be collapsed.
- Settings shows the log of the image build.
- Commands and logs wrap long lines.
- Only the owner of a sandbox and the admin can delete it. A token it is shared with no longer can.
- A command that Forge gives up on is also stopped in the sandbox.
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
