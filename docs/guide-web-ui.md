# Web page

Open `http://<host>:29409/`. The old address `/admin/` leads there.

## First run

Start Forge, copy the setup code from the log and choose a password of 12 to 200 characters. Forgotten password: `run.bat`, option 4.

You stay logged in on a device for 30 days, also after a reload, a restart or an update of Forge. **Sign out** ends it on that device. A password reset ends it on all devices. The browser keeps a sign-in cookie, never the password. Anyone who uses the unlocked device in that time can open Forge, so sign out on a shared one.

## Sandboxes

The list shows every sandbox with its state. On a wide screen the button at its top collapses it. Open one to see its owner, limits and workspace, and to **start**, **restart**, **stop** or **delete** it. A restart ends everything that runs in it and keeps all files. Delete removes the sandbox files and its home folder with the sign-ins. A mounted folder and backups are kept.

**Use now** shows the CPU, memory, processes, running jobs and disk of a running sandbox, and the free disk of the server.

**New sandbox** (plus button) asks for a name, an owner and its [network](../README.md#network-of-a-sandbox). It can also mount a folder of the Forge server, below one of the allowed mount folders in Settings. The page fills it in from the name; clear it to use Forge's own storage. Forge makes the folder if it is missing, and code in the sandbox can then change the files in it. The limits come from Settings.

After **Create** the page shows how to connect from another device: SSH setup, the Claude desktop app, Codex, copying files and `tmux`. **Connect** in the sandbox shows these steps again.

- **Terminal**: a command window in `/workspace`, also on a phone. It reaches only the sandbox, and needs no SSH key. Programs keep running when you close it, and every device shows the same window. While it is open, the sandbox does not stop when idle. A stopped sandbox starts first.
- **Limits and network**: change the idle stop, CPUs, memory, processes and network. Another network rebuilds the sandbox.
- **All devices**: the same Claude and Codex chats on your phone and every computer. [How it works](../README.md#a-sandbox-on-all-your-devices).
- **Files**: upload a ZIP file, which is unpacked in the workspace, or download the workspace or one folder as ZIP. At most 200 MB. An upload leaves out `.env` files, `node_modules` and `.venv`; a download holds everything. A stopped sandbox starts first.
- **Shared with**: the tokens that may use the sandbox besides its owner. They cannot delete it.
- **Web app**: opens a port of the sandbox. On another device the page gives an SSH command to run first, or a link when **Domain for web app links** is set. A link works for one hour.
- **Backups**: make one, or restore an earlier one. Turn on **Backups** in Settings first. [What a backup holds](../README.md#rebuild-and-backups).
- **Rebuild**: make the sandbox again from the current image. The line tells when it is behind. Also brings back a sandbox whose container is gone.

## SSH keys

Paste the line from the `.pub` file and choose the owner. The steps beside the form tell how to find or make the key on the other device. An **Admin** key opens every sandbox; the key of a token opens only those the token may use.

## Tokens

Create one token per agent. A token is shown once, with the commands that set up Claude Code, Codex, opencode or `curl`. The terminal icon on a token shows them again, without the token. Calls per minute and expiry are optional.

## Settings

Allowed mount folders, maximum sandboxes, the default limits, backups and the domain for web app links. **Sandbox image** shows if Docker answers and if the image is built; **Build** builds it, which takes some minutes, and **Build log** shows how it went. Existing sandboxes need a **Rebuild** after it. Forge has no model. The theme is here too.

## Try it

The page has no playground.

## Problems

See [Problems](guide-docker-same-device.md#problems).
