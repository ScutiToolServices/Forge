/** One thing to do outside this page. */
export interface SetupStep {
  title: string
  where: 'On the other device' | 'On the Forge server' | 'In Forge'
  text: string
  code?: string
  /** What to expect, or what to do when it fails. */
  note?: string
}
export interface Address { host: string; url: string }

/** shortcut: the published SSH port is not known here, tell the page when SERVICE_SSH_PORT is often changed. */
export const SSH_PORT = 29410
const HTTP_PORT = 29409
const PORT_NOTE = `If SERVICE_SSH_PORT was changed on the server, use that port instead of ${SSH_PORT}.`

/** How other devices reach Forge. Below a proxy path the page's own address is not Forge's. */
export function forgeAddress({ hostname, origin, pathname }: Pick<Location, 'hostname' | 'origin' | 'pathname'>): Address {
  return { host: hostname, url: pathname === '/' ? origin : `http://${hostname}:${HTTP_PORT}` }
}
export const isLocal = ({ host }: Address) => /^(localhost|127\.|\[::1\])/.test(host)

const shellQuote = (text: string) => /^[\w/.:-]+$/.test(text) ? text : `'${text.replaceAll("'", "'\\''")}'`

export function folderSteps(folder: string): SetupStep[] {
  const windows = /^[A-Za-z]:[\\/]/.test(folder)
  const steps: SetupStep[] = [
    {
      title: 'Allow a location, once', where: 'In Forge',
      text: 'Open Settings and add a folder to “Allowed mount folders”, such as /DATA/ForgeWorkspaces. Sandboxes can then use folders in it.',
      note: 'Choose a folder only for sandboxes, never one that holds system files or secrets.',
    },
    {
      title: 'Check the folder and press Create', where: 'In Forge',
      text: 'It follows the name of the sandbox, and you can change it. Forge makes the folder on the server if it is missing, and lets the sandbox write to it.',
      note: 'The folder of a sandbox cannot be changed later. Deleting the sandbox keeps it.',
    },
  ]
  if (!windows) steps.push({
    title: 'Only for a folder that already has files', where: 'On the Forge server',
    text: 'Forge does not change the owner of existing files. If the sandbox cannot save, run this in a terminal of the server.',
    code: `sudo chown -R 1000:1000 ${shellQuote(folder)}`,
    note: 'This changes the owner of everything in the folder. Do not use it on files that other programs of the server need.',
  })
  return steps
}

// Runs through ssh from any shell, so no $ and no double quotes. /home/agent exists only in a sandbox.
const CODEX_SETUP = `test -d /home/agent && curl -fsSL https://chatgpt.com/codex/install.sh | CODEX_NON_INTERACTIVE=1 sh && { test -e ~/.codex/config.toml || printf 'sandbox_mode = \\042danger-full-access\\042\\n' > ~/.codex/config.toml; } && ~/.local/bin/codex login --device-auth`

export function keySteps({ host }: Address): SetupStep[] {
  return [
    {
      title: 'Look for a key', where: 'On the other device',
      text: 'Open a terminal (PowerShell on Windows). This shows the public key, if there is one.',
      code: 'cat ~/.ssh/id_ed25519.pub',
      note: 'If it shows a line that starts with ssh-ed25519, go to step 3.',
    },
    {
      title: 'Make a key', where: 'On the other device',
      text: 'Press Enter to accept the file. A passphrase protects the key, but programs that connect by themselves then need an SSH agent.',
      code: 'ssh-keygen -t ed25519',
      note: 'If it asks to overwrite a file, answer n: the old key would be lost. Then do step 1 again.',
    },
    {
      title: 'Add the public key', where: 'In Forge',
      text: 'Copy the whole line from step 1 into “Public key”, choose the owner and press Add key.',
      note: 'Never copy the file without .pub. That is the private key and stays on the device.',
    },
    {
      title: 'Test it', where: 'On the other device',
      text: 'Use the name of a sandbox that the owner may use.',
      code: `ssh -p ${SSH_PORT} <sandbox>@${host}`,
      note: `“Permission denied” means a wrong sandbox name, a missing key or an owner without access. ${PORT_NOTE}`,
    },
  ]
}

export function connectSteps({ host }: Address, sandbox: { name: string; idle_minutes: number; network: boolean; mount: string | null }): SetupStep[] {
  const alias = `forge-${sandbox.name}`
  return [
    {
      title: 'Give the device access', where: 'In Forge',
      text: 'Add the public key of the device on the SSH keys page. Its owner must be Admin, the owner of this sandbox or a token it is shared with.',
      note: 'One key is enough for all sandboxes of that owner.',
    },
    {
      title: 'Save the connection', where: 'On the other device',
      text: 'Add this to the file ~/.ssh/config. Make the file if it is not there. On Windows it is C:\\Users\\<you>\\.ssh\\config, without .txt at the end.',
      code: `Host ${alias}\n  HostName ${host}\n  Port ${SSH_PORT}\n  User ${sandbox.name}\n  IdentityFile ~/.ssh/id_ed25519`,
      note: PORT_NOTE,
    },
    {
      title: 'Read the server’s fingerprint', where: 'On the Forge server',
      text: 'The device asks for it in the next step.',
      code: `ssh-keyscan -p ${SSH_PORT} localhost | ssh-keygen -lf -`,
    },
    {
      title: 'Connect once', where: 'On the other device',
      text: 'Compare the fingerprint with the one from step 3. Type yes only if they are the same.',
      code: `ssh ${alias}`,
      note: 'You are in /workspace. Files there are kept when the sandbox stops. Type exit to leave.',
    },
    {
      title: 'Use it in the Claude desktop app', where: 'On the other device',
      text: `In the Code tab, open the environment menu of a new session and choose “Add SSH connection”. Enter ${alias} as SSH host, test it and add it. Then choose the folder /workspace, or a project folder in it.${sandbox.mount ? ` It is the same folder as ${sandbox.mount} on the server.` : ''}`,
      note: sandbox.network
        ? 'If the login is refused, set “SSH key” to ~/.ssh/id_ed25519. The app installs Claude Code in the sandbox and signs it in there, so do not share this sandbox.'
        : 'This sandbox has no network, so Claude Code cannot run in it. Create one with network for this.',
    },
    {
      title: 'Set up Codex in it', where: 'On the other device',
      text: 'Only for Codex. This installs Codex in the sandbox and shows a link and a code to sign in.',
      code: `ssh -t ${alias} "${CODEX_SETUP}"`,
      note: sandbox.network
        ? 'If ChatGPT refuses the code, allow device code login in its security settings. The command sandbox of Codex cannot run inside Forge, so the line turns it off: Codex can then use all files and the network of this sandbox. It stays signed in there, so do not share this sandbox.'
        : 'This sandbox has no network, so Codex cannot run in it. Create one with network for this.',
    },
    {
      title: 'Use it in the Codex app', where: 'On the other device',
      text: `Open Settings, then Connections. Add or turn on ${alias}, then choose the folder /workspace, or a project folder in it.`,
      note: `Without the app, connect with ssh ${alias} and run codex.`,
    },
    {
      title: 'Copy a project into it', where: 'On the other device',
      text: 'This copies the folder my-project into the workspace.',
      code: `scp -r my-project ${alias}:/workspace/`,
    },
    {
      title: 'Keep a terminal open', where: 'On the other device',
      text: 'What runs in tmux goes on after you disconnect. The same command brings you back. Press Ctrl+B, then D to leave.',
      code: `ssh -t ${alias} tmux new -A -s work`,
      note: sandbox.idle_minutes
        ? `This sandbox stops after ${sandbox.idle_minutes} idle minutes, which ends everything in it. For long work press Edit in the sandbox and set “Idle stop” to 0.`
        : undefined,
    },
  ]
}

/** Shows a web app of the sandbox on the device that runs it, through SSH. */
export const tunnelCommand = ({ host }: Address, sandbox: string, port: number) => `ssh -N -L ${port}:localhost:${port} -p ${SSH_PORT} ${sandbox}@${host}`

export function tokenSteps({ url }: Address, token = '<token>'): SetupStep[] {
  const header = `X-Internal-Token: ${token}`
  return [
    {
      title: 'Test the token', where: 'On the other device',
      text: 'Run this in a terminal. On Windows write curl.exe instead of curl.',
      code: `curl -H "${header}" ${url}/api/sandboxes`,
      note: 'The answer is a list of sandboxes, empty at first. “Invalid or missing token” means that the token is wrong, expired or revoked. No answer means that the device cannot reach the server: check the address and the firewall.',
    },
    {
      title: 'Claude Code', where: 'On the other device',
      text: 'Adds the Forge tools to every project of this user. Start a new chat after it.',
      code: `claude mcp add --transport http --scope user forge ${url}/mcp --header "${header}"`,
      note: 'Check it with: claude mcp list',
    },
    {
      title: 'Codex', where: 'On the other device',
      text: 'Add this to ~/.codex/config.toml, then start Codex again.',
      code: `[mcp_servers.forge]\nurl = "${url}/mcp"\nhttp_headers = { "X-Internal-Token" = "${token}" }`,
    },
    {
      title: 'opencode', where: 'On the other device',
      text: 'Add this to opencode.json.',
      code: JSON.stringify({ mcp: { forge: { type: 'remote', url: `${url}/mcp`, headers: { 'X-Internal-Token': token } } } }, null, 2),
    },
    {
      title: 'SSH for the same agent', where: 'In Forge',
      text: 'A token does not work for SSH. Add a key of that device on the SSH keys page and choose this token as its owner.',
      note: url.startsWith('http://') ? 'This address is not encrypted. Use the token only in a network you trust or over a VPN.' : undefined,
    },
  ]
}
