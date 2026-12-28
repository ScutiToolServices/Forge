import { onBeforeUnmount, onMounted, ref } from 'vue'
import type { Ref } from 'vue'
import { FitAddon } from '@xterm/addon-fit'
import { Terminal } from '@xterm/xterm'
import '@xterm/xterm/css/xterm.css'
import { useApi } from '../api/api'
import { refresh } from '../lib/data'
import { errorText } from '../lib/format'

/** Close codes of the server. */
const FAILED = 4500
const ENDED = 4000
/** The server lets go of a page that sent nothing for some minutes. */
const ALIVE_MS = 30_000

/** One terminal on the page. The shell itself stays in the sandbox when the page goes. */
export function useTerminal(name: string, host: Ref<HTMLElement | undefined>) {
  const api = useApi()
  const state = ref<'connecting' | 'open' | 'closed'>('connecting')
  const message = ref('')
  const fit = new FitAddon()
  const encoder = new TextEncoder()
  let terminal: Terminal
  let socket: WebSocket | undefined
  let gone = false

  const send = (data: string | Uint8Array<ArrayBuffer>) => { if (socket?.readyState === WebSocket.OPEN) socket.send(data) }
  const type = (text: string) => { terminal.input(text) }

  function closed(text: string) {
    state.value = 'closed'
    message.value = text
  }

  async function connect() {
    state.value = 'connecting'
    let opened: WebSocket
    try {
      opened = await api.openTerminal(name, () => ({ cols: terminal.cols, rows: terminal.rows }))
    } catch (error) {
      if (!gone) closed(errorText(error))
      return
    }
    if (gone) return opened.close()
    socket = opened
    opened.binaryType = 'arraybuffer'
    opened.onmessage = ({ data }: MessageEvent<ArrayBuffer>) => {
      if (state.value !== 'open') {
        state.value = 'open'
        terminal.reset()
        terminal.focus()
        refresh(api, 'sandboxes').catch(() => {}) // it may have started
      }
      terminal.write(new Uint8Array(data))
    }
    opened.onclose = ({ code, reason }) => {
      if (gone) return
      closed(code === ENDED ? 'The shell ended.' : code === FAILED && reason ? reason : 'The connection was lost. Programs in the terminal still run.')
    }
  }

  const watcher = new ResizeObserver(() => fit.fit())
  const alive = setInterval(() => send('{}'), ALIVE_MS)

  onMounted(() => {
    const { color, backgroundColor, fontFamily } = getComputedStyle(host.value!)
    terminal = new Terminal({
      fontFamily, fontSize: 13, scrollback: 10_000, cursorBlink: true,
      theme: { foreground: color, background: backgroundColor, cursor: color },
    })
    terminal.loadAddon(fit)
    // Ctrl+V pastes, and Ctrl+C copies while text is selected; the browser does both.
    terminal.attachCustomKeyEventHandler(({ ctrlKey, altKey, key }) =>
      !(ctrlKey && !altKey && (key.toLowerCase() === 'v' || (key.toLowerCase() === 'c' && terminal.hasSelection()))))
    terminal.onData((text) => send(encoder.encode(text)))
    terminal.onResize(({ cols, rows }) => send(JSON.stringify({ cols, rows })))
    terminal.open(host.value!)
    fit.fit()
    watcher.observe(host.value!)
    void connect()
  })
  onBeforeUnmount(() => {
    gone = true
    clearInterval(alive)
    watcher.disconnect()
    socket?.close()
    terminal.dispose()
  })

  return { state, message, connect, type }
}
