import { computed, watch } from 'vue'
import { useApi } from '../api/api'
import { refresh } from '../lib/data'
import { usePoll } from '../lib/usePoll'
import { toast } from '../ui/toast'

const POLL_MS = 4000
export const WORK = {
  rebuild: { doing: 'Rebuilding', done: 'was rebuilt', stops: true },
  backup: { doing: 'Backing up', done: 'was backed up', stops: false },
  restore: { doing: 'Restoring a backup', done: 'was restored', stops: true },
}

/** Live use of one sandbox and the slow work on it, which goes on without this page. */
export function useSandboxNow(name: string) {
  const api = useApi()
  const { data: now, error, restart } = usePoll(() => api.getNow(name), POLL_MS)
  const work = computed(() => now.value?.work ?? undefined)
  const working = computed(() => work.value?.running ? WORK[work.value.action] : undefined)
  watch(work, (is, was) => {
    if (!is || is.running || !was?.running) return
    if (!is.error) toast(`${name} ${WORK[is.action].done}.`, 'positive')
    refresh(api, 'sandboxes').catch(() => {}) // the page shows its own load error
  })
  return { now, error, restart, work, working }
}
