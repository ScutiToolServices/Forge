import type { Api, Backup, Health, PhoneApp, PhoneAppName, Sandbox, SandboxNow, Setting, SshKey, Token } from './api'
import { ApiError, HttpClient } from './http'
import type { RequestOptions } from './http'

/** The admin API. The password lives only here, in memory. After a reload the session cookie, which scripts cannot read, takes its place. */
export function forgeApi(onSessionEnd: () => void): Api {
  let password = ''
  /** Undefined: not asked yet whether the cookie still works. */
  let active: boolean | undefined
  let session = new AbortController()
  const http = new HttpClient({
    // Relative to the page, so it works below a proxy path.
    base: '',
    headers: (): Record<string, string> => password ? { 'X-Admin-Password': password } : { 'X-Forge-Session': '1' },
    onSessionEnd() {
      if (!active) return
      end()
      onSessionEnd()
    },
  })

  function end() {
    password = ''
    active = false
    session.abort()
    session = new AbortController()
  }
  /** Signing out also stops what still runs. */
  const send = <T = void>(path: string, options: RequestOptions = {}) => http.request<T>(path, { ...options, signal: session.signal })
  const sandbox = (name: string) => `forge/admin/sandboxes/${encodeURIComponent(name)}`

  async function signIn(candidate: string) {
    password = candidate
    try {
      await send('forge/admin/session', { method: 'POST', signIn: true })
      active = true
    } catch (error) {
      password = ''
      throw error
    }
  }

  return {
    signedIn: async () => active ??= (await send<{ signed_in: boolean }>('forge/admin/session')).signed_in,
    needsSetup: async () => (await send<{ needs_setup: boolean }>('admin/state')).needs_setup,
    async setUp(code, candidate) {
      await send('admin/setup', { method: 'POST', body: { code, password: candidate }, signIn: true })
      await signIn(candidate)
    },
    signIn,
    async signOut() {
      try {
        await send('forge/admin/session', { method: 'DELETE', signIn: true })
      } catch (error) {
        if (!(error instanceof ApiError && (error.status === 401 || error.status === 403))) throw error // it had ended already
      }
      end()
    },
    listSandboxes: async () => (await send<{ sandboxes: Sandbox[] }>('forge/admin/sandboxes')).sandboxes,
    createSandbox: (fields) => send<Sandbox>('forge/admin/sandboxes', { method: 'POST', body: fields, slow: true }),
    startSandbox: (name) => send(`${sandbox(name)}/start`, { method: 'POST', slow: true }),
    stopSandbox: (name) => send(`${sandbox(name)}/stop`, { method: 'POST', slow: true }),
    restartSandbox: (name) => send(`${sandbox(name)}/restart`, { method: 'POST', slow: true }),
    deleteSandbox: (name) => send(sandbox(name), { method: 'DELETE', slow: true }),
    editSandbox: (name, changes) => send<Sandbox>(sandbox(name), { method: 'PATCH', body: changes, slow: true }),
    getNow: (name) => send<SandboxNow>(`${sandbox(name)}/now`),
    rebuildSandbox: (name) => send(`${sandbox(name)}/rebuild`, { method: 'POST' }),
    backUp: (name) => send(`${sandbox(name)}/backups`, { method: 'POST' }),
    restore: (name, file) => send(`${sandbox(name)}/restore`, { method: 'POST', body: { file } }),
    listBackups: async (name) => (await send<{ backups: Backup[] }>(`${sandbox(name)}/backups`, { slow: true })).backups,
    removeDevice: (name, app, ref) => send(`${sandbox(name)}/phone/${app}/devices/${encodeURIComponent(ref)}`, { method: 'DELETE' }),
    getCodexDevices: (name) => send(`${sandbox(name)}/phone/codex/devices`),
    getPhone: (name) => send<Record<PhoneAppName | 'bridge', PhoneApp>>(`${sandbox(name)}/phone`),
    pairDevice: (name, app) => send(`${sandbox(name)}/phone/${app}/pair`, { method: 'POST', slow: true }),
    startPhone: (name, app) => send(`${sandbox(name)}/phone/${app}`, { method: 'POST', slow: true }),
    stopPhone: (name, app) => send(`${sandbox(name)}/phone/${app}`, { method: 'DELETE', slow: true }),
    sendPhoneCode: (name, app, code) => send(`${sandbox(name)}/phone/${app}/code`, { method: 'POST', body: { code } }),
    shareSandbox: (name, grants) => send<Sandbox>(sandbox(name), { method: 'PATCH', body: { grants } }),
    openPort: async (name, port) => (await send<{ url: string }>(`${sandbox(name)}/open`, { method: 'POST', body: { port } })).url,
    async openTerminal(name, size) {
      const { ticket } = await send<{ ticket: string }>(`${sandbox(name)}/terminal`, { method: 'POST' })
      const socket = new WebSocket(new URL(`forge/terminal/${encodeURIComponent(name)}`, document.baseURI).href.replace(/^http/, 'ws'))
      socket.addEventListener('open', () => socket.send(JSON.stringify({ ticket, ...size() })))
      return socket
    },
    uploadZip: async (name, dest, zip) => (await send<{ files: number }>(`${sandbox(name)}/upload?${new URLSearchParams({ dest })}`, { method: 'POST', body: zip, slow: true })).files,
    downloadZip: (name, path) => send<Blob>(`${sandbox(name)}/download?${new URLSearchParams({ path })}`, { file: true, slow: true }),
    listKeys: async () => (await send<{ keys: SshKey[] }>('forge/admin/keys')).keys,
    addKey: (fields) => send<SshKey>('forge/admin/keys', { method: 'POST', body: fields }),
    deleteKey: (id) => send(`forge/admin/keys/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    listTokens: async () => (await send<{ tokens: Token[] }>('admin/tokens')).tokens,
    createToken: (fields) => send<Token & { token: string }>('admin/tokens', { method: 'POST', body: fields }),
    revokeToken: (id) => send(`admin/tokens/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    getSettings: async () => (await send<{ settings: Setting[] }>('admin/settings')).settings,
    saveSettings: async (values) => (await send<{ settings: Setting[] }>('admin/settings', { method: 'PUT', body: { values } })).settings,
    getHealth: () => send<Health>('health'),
    buildImage: () => send('admin/download', { method: 'POST', slow: true }),
    getBuildLog: async () => (await send<{ log: string }>('forge/admin/build-log')).log,
  }
}
