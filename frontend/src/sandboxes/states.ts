import type { Sandbox } from '../api/api'

export const STATES: Record<Sandbox['state'], { label: string; tone: string }> = {
  running: { label: 'Running', tone: 'positive' },
  stopped: { label: 'Stopped', tone: '' },
  missing: { label: 'Missing', tone: 'error' },
}
