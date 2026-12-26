import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { createMemoryHistory } from 'vue-router'
import { NAV } from '../app.config'
import { building, buildImage } from '../lib/image'
import { createAppRouter, sessionEnded } from '../router'
import { toasts } from '../ui/toast'
import { forgeApi } from './forge'

const PASSWORD = 'correct horse battery'
let cookie = false
const server = vi.fn<(path: string, options: RequestInit) => { status: number; body: unknown }>()
const answer = (body: unknown, status = 200) => ({ status, body })

// jsdom has no AbortSignal.any; here the session signal is enough.
AbortSignal.any ??= ([first]) => first

beforeEach(() => {
  server.mockImplementation((path, { headers, method }) => path === 'admin/state' ? answer({ needs_setup: false })
    : path === 'forge/admin/session' && method === 'GET' ? answer({ signed_in: cookie })
    : (headers as Record<string, string>)['X-Admin-Password'] === PASSWORD ? answer({}) : answer({ detail: 'Wrong password or setup code.' }, 401))
  vi.stubGlobal('fetch', async (path: string, options: RequestInit) => {
    const { status, body } = server(path, options)
    options.signal?.throwIfAborted()
    return new Response(JSON.stringify(body), { status })
  })
})
afterEach(() => { cookie = false; vi.unstubAllGlobals(); server.mockReset(); toasts.length = 0 })

test('a wrong password keeps the user signed out and does not count as a session that ended', async () => {
  const ended = vi.fn()
  const api = forgeApi(ended)
  await expect(api.signIn('wrong')).rejects.toThrow('Wrong password or setup code.')
  expect(await api.signedIn()).toBe(false)
  expect(ended).not.toHaveBeenCalled()
  await api.signIn(PASSWORD)
  expect(await api.signedIn()).toBe(true)
})

test('after a reload the cookie signs in without the password, until sign-out', async () => {
  cookie = true
  const api = forgeApi(() => {})
  expect(await api.signedIn()).toBe(true)
  expect(server.mock.lastCall![1].headers).toEqual({ 'X-Forge-Session': '1' })
  server.mockImplementationOnce(() => { throw new Error('offline') })
  await expect(api.signOut()).rejects.toThrow('could not be reached')
  expect(await api.signedIn()).toBe(true)
  await api.signOut()
  expect(server.mock.lastCall![1].method).toBe('DELETE')
  expect(await api.signedIn()).toBe(false)
})

test('errors of both admin APIs are readable', async () => {
  const api = forgeApi(() => {})
  await api.signIn(PASSWORD)
  server.mockReturnValueOnce(answer({ error: 'sandbox not found' }, 404))
  await expect(api.startSandbox('box')).rejects.toThrow('sandbox not found')
  expect(server.mock.lastCall![0]).toBe('forge/admin/sandboxes/box/start')
  server.mockReturnValueOnce(answer({ detail: 'Unknown setting.' }, 422))
  await expect(api.saveSettings({ x: 1 })).rejects.toThrow('Unknown setting.')
})

test('a ZIP file goes up as raw bytes and comes down as a file', async () => {
  const api = forgeApi(() => {})
  await api.signIn(PASSWORD)
  const zip = new File(['x'], 'site.zip')
  server.mockReturnValueOnce(answer({ files: 3 }))
  expect(await api.uploadZip('box', 'a & b', zip)).toBe(3)
  const [path, options] = server.mock.lastCall!
  expect(path).toBe('forge/admin/sandboxes/box/upload?dest=a+%26+b')
  expect(options.body).toBe(zip)
  expect(options.headers).toMatchObject({ 'Content-Type': 'application/octet-stream', 'X-Admin-Password': PASSWORD })
  expect((await api.downloadZip('box', '.')).size).toBeGreaterThan(0)
  server.mockReturnValueOnce(answer({ error: 'download is too large' }, 400))
  await expect(api.downloadZip('box', '.')).rejects.toThrow('download is too large')
})

test.each([401, 403])('a password that stopped working (%i) leads to login and back to the same page', async (status) => {
  const api = forgeApi(() => sessionEnded(router))
  const router = createAppRouter(api, createMemoryHistory())
  await router.push('/tokens')
  expect(router.currentRoute.value.fullPath).toBe('/login?next=/tokens')
  await api.signIn(PASSWORD)
  await router.push('/tokens')
  expect(router.currentRoute.value.path).toBe('/tokens')
  server.mockReturnValueOnce(answer({ error: 'Admin setup is required' }, status))
  await expect(api.listSandboxes()).rejects.toThrow('setup is required')
  await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe('/login?next=/tokens'))
  expect(await api.signedIn()).toBe(false)
})

test('a failed image build says so in words about the image', async () => {
  const api = forgeApi(() => {})
  await api.signIn(PASSWORD)
  server.mockReturnValueOnce(answer({ ok: false, message: 'Could not download the built-in model.' }, 503))
  await expect(buildImage(api)).rejects.toThrow()
  expect(toasts[0]).toMatchObject({ tone: 'error', text: expect.stringContaining('sandbox image could not be built') })
  expect(building.value).toBe(false)
})

test.each([[true, 'positive'], [false, 'error']])('a build that outlives the proxy is followed to its end (image %s)', async (image, tone) => {
  const api = forgeApi(() => {})
  await api.signIn(PASSWORD)
  vi.useFakeTimers()
  try {
    server.mockReturnValueOnce(answer({ detail: 'service unreachable: ReadTimeout' }, 502))
      .mockReturnValueOnce(answer({ docker: true, image: false, building: true }))
      .mockReturnValueOnce(answer({ docker: true, image, building: false }))
    const build = buildImage(api).catch(() => {})
    await vi.advanceTimersByTimeAsync(3000)
    expect(building.value).toBe(true)
    expect(toasts).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(3000)
    await build
    expect(toasts[0].tone).toBe(tone)
    expect(building.value).toBe(false)
  } finally { vi.useRealTimers() }
})

test('every navigation item has a page', () => {
  const router = createAppRouter(forgeApi(() => {}), createMemoryHistory())
  for (const { to } of NAV) expect(router.resolve(to).name, to).not.toBe('not-found')
})
