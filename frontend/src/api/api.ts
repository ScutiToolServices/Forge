import { inject } from 'vue'
import type { InjectionKey } from 'vue'

export interface Sandbox {
  name: string
  /** "admin" or the id of a token. */
  owner: string
  /** Unix seconds. */
  created: number
  network: boolean
  limits: { cpus: number; memory_mb: number; pids: number }
  /** 0: never stops by itself. */
  idle_minutes: number
  /** The host folder used as workspace. */
  mount: string | null
  /** Ids of other tokens that may use it. */
  grants: string[]
  state: 'running' | 'stopped' | 'missing'
}
/** `mount` is a host folder below one of the allowed folders. */
export interface NewSandbox { name: string; owner: string; network: boolean; mount?: string }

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
  kind: 'int' | 'float' | 'text'
  value: number | string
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
  deleteSandbox(name: string): Promise<void>
  /** `grants` replaces the whole list. */
  shareSandbox(name: string, grants: string[]): Promise<Sandbox>
  /** The address works for an hour, only in a browser on the PC that runs Forge. */
  openPort(name: string, port: number): Promise<string>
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
  saveSettings(values: Record<string, number | string>): Promise<Setting[]>
  getHealth(): Promise<Health>
  /** Answers when the image is built, which takes minutes. */
  buildImage(): Promise<void>
}

export const apiKey: InjectionKey<Api> = Symbol('api')
export const useApi = () => inject(apiKey)!
