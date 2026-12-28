import { inject } from 'vue'
import type { InjectionKey } from 'vue'

export interface Limits { cpus: number; memory_mb: number; pids: number }
export interface Sandbox {
  name: string
  /** "admin" or the id of a token. */
  owner: string
  /** Unix seconds. */
  created: number
  network: boolean
  /** With network: it may also reach the local network. */
  lan: boolean
  limits: Limits
  /** 0: never stops by itself. */
  idle_minutes: number
  /** The host folder used as workspace. */
  mount: string | null
  /** Ids of other tokens that may use it. */
  grants: string[]
  state: 'running' | 'stopped' | 'missing'
  /** Unix seconds of the last backup, 0 for none. */
  backed_up: number
}
/** `mount` is a host folder below one of the allowed folders. */
export interface NewSandbox { name: string; owner: string; network: boolean; lan: boolean; mount?: string }
/** Only what changes. Another network rebuilds the sandbox. */
export type SandboxChanges = Partial<Limits & Pick<Sandbox, 'idle_minutes' | 'network' | 'lan'>>

export interface SandboxNow {
  /** Only while it runs, as `disk`. */
  usage: { cpu_percent: number; memory_mb: number; processes: number } | null
  /** A size is null when counting took too long. */
  disk: { jobs: number; workspace_mb: number | null; home_mb: number | null; free_mb: number; total_mb: number } | null
  /** A rebuild would give it a newer image. */
  outdated: boolean
  /** The last or running slow work. */
  work: { action: 'rebuild' | 'backup' | 'restore'; running: boolean; error: string } | null
}
/** An app in the sandbox that a phone can use. */
export type PhoneAppName = 'claude' | 'codex'
export interface PhoneDevice {
  ref: string
  name: string
  seen: number | null
  online: boolean | null
}
export interface PhoneApp {
  step: 'off' | 'installing' | 'signin' | 'starting' | 'on' | 'failed'
  /** Where to sign in, or to open the connection. */
  link: string
  /** To type on the phone or on the sign-in page. */
  code: string
  error: string
  paired: boolean
  invite: string
  devices: PhoneDevice[]
}
/** `size` in bytes. */
export interface Backup { file: string; size: number }

export interface SshKey {
  id: string
  name: string
  public_key: string
  owner: string
  created: number
}
export type NewSshKey = Pick<SshKey, 'name' | 'public_key' | 'owner'>

export interface Token {
  id: string
  name: string
  created: number
  last_used: number | null
  /** Calls per minute. */
  rate?: number
  expires?: number
}
export interface NewToken { name: string; rate?: number; expires_days?: number }

export interface Setting {
  key: string
  label: string
  kind: 'int' | 'float' | 'bool' | 'text'
  value: number | boolean | string
  default: number | boolean | string
  help: string
  minimum: number | null
  maximum: number | null
}

export interface Health { docker: boolean; image: boolean; building: boolean }

export interface Api {
  signedIn(): Promise<boolean>
  /** No password is set yet: the app opens its first-run page. */
  needsSetup(): Promise<boolean>
  setUp(code: string, password: string): Promise<void>
  signIn(password: string): Promise<void>
  signOut(): Promise<void>
  listSandboxes(): Promise<Sandbox[]>
  createSandbox(fields: NewSandbox): Promise<Sandbox>
  startSandbox(name: string): Promise<void>
  stopSandbox(name: string): Promise<void>
  restartSandbox(name: string): Promise<void>
  deleteSandbox(name: string): Promise<void>
  editSandbox(name: string, changes: SandboxChanges): Promise<Sandbox>
  getNow(name: string): Promise<SandboxNow>
  /** These three only start the work; `getNow` tells how it goes. */
  rebuildSandbox(name: string): Promise<void>
  backUp(name: string): Promise<void>
  restore(name: string, file: string): Promise<void>
  listBackups(name: string): Promise<Backup[]>
  removeDevice(name: string, app: PhoneAppName | 'bridge', ref: string): Promise<void>
  getCodexDevices(name: string): Promise<PhoneDevice[]>
  getPhone(name: string): Promise<Record<PhoneAppName | 'bridge', PhoneApp>>
  /** Only starts it; `getPhone` tells how it goes. */
  pairDevice(name: string, app: PhoneAppName | 'bridge'): Promise<void>
  startPhone(name: string, app: PhoneAppName): Promise<void>
  stopPhone(name: string, app: PhoneAppName): Promise<void>
  /** Sends the code that the sign-in page showed. */
  sendPhoneCode(name: string, app: PhoneAppName, code: string): Promise<void>
  /** `grants` replaces the whole list. */
  shareSandbox(name: string, grants: string[]): Promise<Sandbox>
  /** The address works for an hour, and without a link domain in Settings only on the server itself. */
  openPort(name: string, port: number): Promise<string>
  /** Bytes both ways are the text of the shell; JSON to the server is a new `size`. Starts a stopped sandbox. */
  openTerminal(name: string, size: () => { cols: number; rows: number }): Promise<WebSocket>
  /** Answers how many files were written. Starts a stopped sandbox, as `downloadZip` does. */
  uploadZip(name: string, folder: string, zip: File): Promise<number>
  downloadZip(name: string, folder: string): Promise<Blob>
  listKeys(): Promise<SshKey[]>
  addKey(fields: NewSshKey): Promise<SshKey>
  deleteKey(id: string): Promise<void>
  listTokens(): Promise<Token[]>
  /** `token` comes only now; the server keeps no readable copy. */
  createToken(fields: NewToken): Promise<Token & { token: string }>
  revokeToken(id: string): Promise<void>
  getSettings(): Promise<Setting[]>
  /** Answers with all settings as they are now. */
  saveSettings(values: Record<string, Setting['value']>): Promise<Setting[]>
  getHealth(): Promise<Health>
  /** Answers when the image is built, which takes minutes. */
  buildImage(): Promise<void>
  /** The end of the last or running build. */
  getBuildLog(): Promise<string>
}

export const apiKey: InjectionKey<Api> = Symbol('api')
export const useApi = () => inject(apiKey)!
