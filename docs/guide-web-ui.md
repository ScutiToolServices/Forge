# Web page

Open `http://<host>:29409/`. The old address `/admin/` leads there.

## First run

Start Forge, copy the setup code from the log and choose a password of 12 to 200 characters. Forgotten password: `run.bat`, option 4.

The password is kept only while the page is open: after a reload, log in again.

## Sandboxes

The list shows every sandbox with its state. Open one to see its owner, limits and workspace, and to **start**, **stop** or **delete** it. Delete removes the sandbox files. A mounted folder is kept.

**New sandbox** (plus button) asks for a name, an owner and whether it has network. It can also mount a folder of the Forge server, below one of the allowed mount folders in Settings. The page fills it in from the name; clear it to use Forge's own storage. Forge makes the folder if it is missing, and code in the sandbox can then change the files in it. The limits come from Settings.

After **Create** the page shows how to connect from another device: SSH setup, the Claude desktop app, Codex, copying files and `tmux`. **Connect** in the sandbox shows these steps again.

- **Files**: upload a ZIP file, which is unpacked in the workspace, or download the workspace or one folder as ZIP. At most 200 MB. An upload leaves out `.env` files, `node_modules` and `.venv`; a download holds everything. A stopped sandbox starts first.
- **Shared with**: the tokens that may use the sandbox besides its owner. They can also delete it.
- **Web app**: makes a link to a port of the sandbox. It works for one hour, only in a browser on the PC that runs Forge.

## SSH keys

Paste the line from the `.pub` file and choose the owner. The steps beside the form tell how to find or make the key on the other device. An **Admin** key opens every sandbox; the key of a token opens only those the token may use.

## Tokens

Create one token per agent. A token is shown once, with the commands that set up Claude Code, Codex, opencode or `curl`. The terminal icon on a token shows them again, without the token. Calls per minute and expiry are optional.

## Settings

Allowed mount folders, maximum sandboxes and the default limits. **Sandbox image** shows if Docker answers and if the image is built; **Build** builds it, which takes some minutes. Forge has no model. The theme is here too.

## Try it

The page has no playground.

## Problems

See [Problems](guide-docker-same-device.md#problems).
