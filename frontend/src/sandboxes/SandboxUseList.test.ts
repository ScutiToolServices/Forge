import { createApp, h } from 'vue'
import { expect, test, vi } from 'vitest'
import type { Sandbox, SandboxNow } from '../api/api'
import SandboxUseList from './SandboxUseList.vue'

vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })

test('usage meters use sandbox limits and distinguish unavailable data from zero', () => {
  const sandbox = { state: 'running', limits: { cpus: 2, memory_mb: 4096, pids: 512 } } as Sandbox
  const now: SandboxNow = {
    usage: { cpu_percent: 150, memory_mb: 217, processes: 0 },
    disk: { jobs: 1, workspace_mb: null, home_mb: 1, free_mb: 5, total_mb: 100 },
    outdated: false,
    work: null,
  }
  const host = document.createElement('div')
  const app = createApp(() => h(SandboxUseList, { sandbox, now, error: '' }))
  app.mount(host)
  expect([...host.querySelectorAll('progress')].map(bar => [bar.value, bar.max])).toEqual([
    [1.5, 2], [217, 4096], [0, 512],
  ])
  expect(host.textContent).toContain('1 running job')
  expect(host.textContent).toContain('Unknown')
  expect(host.querySelector('[role="status"]')).not.toBeNull()
  app.unmount()
})
