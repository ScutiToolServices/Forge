import { expect, test } from 'vitest'
import { connectSteps, folderSteps, forgeAddress, tokenSteps, tunnelCommand } from './setup'

const box = { name: 'box', idle_minutes: 0, network: true, mount: '/data/box' }
const at = (href: string) => forgeAddress(new URL(href) as unknown as Location)
const code = (steps: { code?: string }[]) => steps.map((step) => step.code ?? '').join('\n')

test('commands use the address of the page, but not the one of a proxy', () => {
  expect(at('http://server.local:8080/#/keys')).toEqual({ host: 'server.local', url: 'http://server.local:8080' })
  expect(at('http://hub.local:29880/s/forge/').url).toBe('http://hub.local:29409')
})

test('a folder with special letters cannot add a command', () => {
  expect(code(folderSteps("/data/a'b; rm x"))).toContain("chown -R 1000:1000 '/data/a'\\''b; rm x'")
  expect(code(folderSteps('/data/project'))).toContain('chown -R 1000:1000 /data/project')
  expect(code(folderSteps('D:/Projects/x'))).not.toContain('sudo')
})

test('the steps warn about what stops the work', () => {
  const place = at('http://server.local:29409/')
  expect(code(connectSteps(place, box))).toContain('HostName server.local')
  expect(JSON.stringify(connectSteps(place, box))).not.toContain('idle minutes')
  expect(JSON.stringify(connectSteps(place, box))).toContain('same folder as /data/box')
  expect(code(connectSteps(place, box))).toMatch(/^ssh -t forge-box "test -d \/home\/agent && [^"$`]*codex login --device-auth"$/m)
  expect(JSON.stringify(connectSteps(place, { ...box, network: false }))).toContain('Codex cannot run in it')
  expect(JSON.stringify(connectSteps(place, { ...box, idle_minutes: 30, network: false }))).toMatch(/no network.*30 idle minutes/)
  expect(tunnelCommand(place, 'box', 3000)).toBe('ssh -N -L 3000:localhost:3000 -p 29410 box@server.local')
  expect(code(tokenSteps(place, 'fg_x'))).toContain('/mcp --header "X-Internal-Token: fg_x"')
})
