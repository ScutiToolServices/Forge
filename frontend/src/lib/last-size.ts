import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { APP } from '../app.config'

const keyOf = (name: string) => `${APP.key}.size.${name}`

export function lastSize(name: string, first: number) {
  const saved = Number.parseInt(localStorage.getItem(keyOf(name)) ?? '', 10)
  return saved >= 0 ? saved : first
}
export const saveSize = (name: string, value: number) => localStorage.setItem(keyOf(name), String(value))

/** How many placeholder rows a list shows while it loads: as many as it had last time, at least one. */
export function useLastCount(name: string, count: () => number | undefined, first = 3) {
  const last = ref(lastSize(name, first))
  watch(count, (now) => {
    if (now === undefined) return
    last.value = now
    saveSize(name, now)
  }, { immediate: true })
  return computed(() => Math.max(1, last.value))
}

/** Until `ready`, an element keeps the height it had here last time. Put `element` and `room` on it.
 * `first` is the height before anything was saved. */
export function useLastHeight(id: string, ready: () => boolean, first = { phone: 0, wide: 0 }) {
  const screen = innerWidth < 768 ? 'phone' : 'wide'
  const name = `${id}.${screen}`
  const element = ref<HTMLElement>()
  const last = ref(lastSize(name, first[screen]))
  const room = computed(() => ready() || !last.value ? undefined : { minHeight: `${last.value}px` })
  const watcher = new ResizeObserver(() => {
    const height = element.value?.offsetHeight
    if (!height || !ready()) return
    last.value = height
    saveSize(name, height)
  })
  watch(element, (now) => {
    watcher.disconnect()
    if (now) watcher.observe(now)
  }, { flush: 'post' })
  onBeforeUnmount(() => watcher.disconnect())
  return { element, room }
}
