<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { PhoneApp, PhoneAppName, PhoneDevice } from '../api/api'
import { errorText, relative } from '../lib/format'
import { useLastHeight } from '../lib/last-size'
import { usePoll } from '../lib/usePoll'
import { forgeAddress } from '../lib/setup'
import AlertBox from '../ui/AlertBox.vue'
import CodeBlock from '../ui/CodeBlock.vue'
import ConfirmDialog from '../ui/ConfirmDialog.vue'
import Icon from '../ui/Icon.vue'
import InputGroup from '../ui/InputGroup.vue'
import QrCode from '../ui/QrCode.vue'
import { press } from '../ui/usePress'

/** One app of the sandbox for all devices of its account: turns it on, and shows the one thing to do next. */
const props = defineProps<{ sandbox: string; app: PhoneAppName | 'bridge'; now?: PhoneApp }>()
const emit = defineEmits<{ changed: [] }>()
const APPS = {
  bridge: { title: 'ClaudeBridge', where: 'Sign in, then choose the sandbox with the folder button.', needs: 'Needs ClaudeBridge on this server.' },
  claude: { title: 'Claude', where: 'It opens in the Claude app, signed in with the same account.', needs: 'Needs a paid Claude plan.' },
  codex: { title: 'Codex', where: 'Use the same ChatGPT account. To pair manually, open Remote, add a device and enter the code below.', needs: 'Needs a ChatGPT account.' },
}
const WAITS: Partial<Record<PhoneApp['step'], string>> = {
  installing: 'Installing. The first time takes a few minutes; you can close this window.',
  starting: 'Connecting…',
}
const api = useApi()
const id = useId()
const text = computed(() => APPS[props.app])
const step = computed(() => props.now?.step)
const address = forgeAddress(location)
const bridge = `http://${address.host}:29654/web/`
const scan = computed(() => {
  if (props.app === 'codex') return props.now?.link
  if (!props.now?.invite) return ''
  return `${address.url}/#device=${props.now.invite}&${encodeURIComponent(props.now.link)}`
})
const { data: clients, error: clientError, restart: refreshClients } = usePoll(
  () => props.app === 'codex' && step.value === 'on' ? api.getCodexDevices(props.sandbox) : Promise.resolve([]),
  30_000,
)
watch(step, () => {
  if (props.app !== 'codex') return
  clients.value = undefined // the empty list from before it was on
  void refreshClients()
})
const devices = computed(() => props.app === 'codex' ? clients.value : props.now?.devices)
const { element, room } = useLastHeight(`${props.app}.${props.sandbox}`, () => !!props.now && (step.value !== 'on' || !!devices.value || !!clientError.value))
const selected = ref<PhoneDevice>()
const removing = computed({
  get: () => !!selected.value,
  set: (open) => { if (!open) selected.value = undefined },
})
const action = computed(() => props.app === 'codex' ? 'Unpair' : 'Remove record')
const paired = computed(() => props.now?.paired && (props.app !== 'codex' || clients.value?.length !== 0))

async function removeDevice() {
  const device = selected.value
  if (!device) return
  await api.removeDevice(props.sandbox, props.app, device.ref)
  if (props.app === 'codex') {
    clients.value = clients.value?.filter(client => client.ref !== device.ref)
    await refreshClients()
  } else {
    emit('changed')
  }
}

const idle = computed(() => step.value === 'off' || step.value === 'failed')
const answer = ref('')
const error = ref('')
const busy = ref(false)
watch(step, () => { error.value = '' })

async function run(event: Event, work: () => Promise<void>, loading: string, done: string) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  const button = event instanceof SubmitEvent ? event.submitter! : event.currentTarget
  const result = await press(button as HTMLElement, async () => {
    await work()
    emit('changed')
  }, { lazy: true, loading, done })
  if (result && !result.ok) error.value = errorText(result.error)
  busy.value = false
}
const pair = (event: Event) => run(event, () => api.pairDevice(props.sandbox, props.app), 'Creating…', 'Ready')
function turn(event: Event, action: 'start' | 'stop') {
  const { app, sandbox } = props
  if (app === 'bridge') return
  if (action === 'start') return run(event, () => api.startPhone(sandbox, app), 'Starting', 'Started')
  return run(event, () => api.stopPhone(sandbox, app), 'Stopping', 'Stopped')
}
function send(event: Event) {
  if (!answer.value.trim()) {
    error.value = 'Paste the code first.'
    return
  }
  return run(event, async () => {
    if (props.app === 'bridge') return
    await api.sendPhoneCode(props.sandbox, props.app, answer.value.trim())
    answer.value = ''
  }, 'Sending', 'Sent')
}
</script>

<template>
  <section ref="element" class="app" :class="{ waiting: !now }" :style="room" :aria-labelledby="`${id}-title`">
    <header>
      <h3 :id="`${id}-title`" class="grow">{{ text.title }}</h3>
      <span v-if="paired" class="state positive" role="status">Paired</span>
      <span v-else-if="step === 'on' && app !== 'bridge'" class="state positive" role="status">On</span>
      <a v-if="app === 'bridge'" class="secondary" :href="bridge" target="_blank" rel="noopener noreferrer">Open</a>
      <button v-else-if="!now" class="secondary" type="button" disabled>Turn on</button>
      <button v-else-if="idle" key="on" class="secondary" type="button" :disabled="busy" :data-widest="'Starting...\nStarted'" @click="turn($event, 'start')">Turn on</button>
      <button v-else key="off" class="secondary" type="button" :disabled="busy" :data-widest="'Stopping...\nStopped'" @click="turn($event, 'stop')">{{ step === 'on' ? 'Turn off' : 'Cancel' }}</button>
    </header>
    <div v-if="!now" class="skeleton line" />
    <p v-else-if="step === 'off'" class="small muted">{{ text.needs }}</p>
    <template v-else-if="step === 'failed'">
      <AlertBox tone="error" title="It did not work">
        <template v-if="now.error.includes('not managed')">The Codex app of another device already uses this sandbox. Stop and start the sandbox, then turn this on first.</template>
        <template v-else>Press Turn on to try again.</template>
      </AlertBox>
      <CodeBlock :text="now.error" label="Copy the message" tabindex="0" />
    </template>
    <template v-else-if="step === 'signin'">
      <p v-if="!now.link" role="status">Getting the sign-in page…</p>
      <template v-else-if="app === 'claude'">
        <p><a :href="now.link" target="_blank" rel="noopener noreferrer">Open the sign-in page</a> and allow it. If the page then shows a code, paste it here.</p>
        <form class="answer" novalidate @submit.prevent="send">
          <InputGroup v-model="answer" class="mono" action="clear" aria-label="Code from the sign-in page" autocomplete="off" spellcheck="false" placeholder="Code from the sign-in page" :disabled="busy" :aria-describedby="`${id}-error`" />
          <button class="secondary" type="submit" :disabled="busy" :data-widest="'Sending...\nFailed'">Send</button>
        </form>
      </template>
      <template v-else>
        <p><a :href="now.link" target="_blank" rel="noopener noreferrer">Open the sign-in page</a> and enter this code. Then wait here.</p>
        <CodeBlock v-if="now.code" :text="now.code" label="Copy the code" />
      </template>
    </template>
    <template v-else-if="step === 'on'">
      <div class="devices">
        <h4>{{ app === 'codex' ? 'Paired devices' : 'Devices that opened a link' }}</h4>
        <p v-if="clientError" class="small error" role="status">Device list unavailable.</p>
        <p v-else-if="!devices" class="small muted" role="status">Checking devices…</p>
        <p v-else-if="!devices.length" class="small muted">{{ app === 'codex' ? 'No paired devices.' : 'No links opened since Forge started.' }}</p>
        <ul v-else class="list-group">
          <li v-for="device in devices" :key="device.ref">
            <button v-if="device.ref" type="button" class="row-open grow" aria-haspopup="dialog"
              :aria-label="`${action} for ${device.name}`" @click="selected = device">{{ device.name }}</button>
            <span v-else class="grow">{{ device.name }}</span>
            <span class="state" :class="{ positive: device.online }">{{ device.online ? 'Online (estimated)' : 'Status unknown' }}</span>
            <span v-if="device.seen" class="small muted">{{ app === 'codex' ? 'Seen' : 'Opened' }} {{ relative(device.seen) }}</span>
            <button v-if="device.ref" type="button" class="icon-button error" aria-haspopup="dialog"
              :aria-label="`${action} for ${device.name}`" :title="action" @click="selected = device">
              <Icon name="trash" />
            </button>
          </li>
        </ul>
        <p v-if="devices?.length && app === 'codex'" class="small muted">Online means Codex saw activity in the last minute.</p>
      </div>
      <div v-if="scan" class="scan">
        <QrCode :text="scan" :label="`QR code that opens ${text.title}`" />
        <div>
          <p><strong class="wide">{{ app === 'codex' ? 'Scan to pair Codex in ChatGPT.' : 'Scan to open ' + text.title + '.' }}</strong><a class="narrow" :href="scan" target="_blank" rel="noopener noreferrer">{{ app === 'codex' ? 'Pair in ChatGPT' : 'Open ' + text.title }}</a></p>
          <p v-if="app !== 'codex' || now.code">{{ text.where }}</p>
          <p class="wide"><a :href="scan" target="_blank" rel="noopener noreferrer">Open it on this device</a></p>
        </div>
      </div>
      <p v-else-if="app !== 'codex' || now.code">{{ text.where }}</p>
      <p v-if="now.paired && app !== 'codex'" class="small muted">Link opened. Sign in on that device to finish connecting.</p>
      <button v-if="!scan && !now.code" class="secondary pair" type="button" :disabled="busy" :data-widest="'Creating…\nReady\nGet pairing code\nAdd another device'" @click="pair">{{ paired ? 'Add another device' : 'Get pairing code' }}</button>
      <div v-if="app === 'claude'" class="steps">
        <p><strong>On every other device:</strong></p>
        <ol>
          <li>Open <a href="https://claude.ai/code" target="_blank" rel="noopener noreferrer">claude.ai/code</a>, or <strong>Code</strong> in the Claude app, with the same account.</li>
          <li>Choose <strong>Forge {{ sandbox }}</strong>, under Remote Control or Devices.</li>
          <li>Start a chat, or open one from the list.</li>
        </ol>
        <p class="small muted">Up to 32 chats at the same time. They all work in /workspace, so do not let two chats change the same file. Chats that you start over SSH are not in this list.</p>
      </div>
      <template v-if="app === 'codex'">
        <CodeBlock v-if="now.code" :text="now.code" label="Copy the code" />
        <p v-if="now.link || now.code" class="small muted">Pairing works once and expires soon.</p>

      </template>
      <p v-if="app === 'bridge'" class="small muted">Add {{ sandbox }} once under SSH connections if it’s missing.</p>
      <p v-else class="small muted">It turns on again when the sandbox starts, until you turn it off. While it is on, the sandbox does not stop when idle.</p>
    </template>
    <template v-else>
      <p role="status">{{ WAITS[step!] }}</p>
      <progress class="progress" :aria-label="`Turning on ${text.title}`" />
    </template>
    <p v-if="error" :id="`${id}-error`" class="field-error" role="alert">{{ error }}</p>
    <ConfirmDialog v-model:open="removing" :title="`${action}?`" :action="action" :work="removeDevice">
      <template v-if="app === 'codex'">“{{ selected?.name }}” will lose Codex access to {{ sandbox }} until you pair it again.</template>
      <template v-else>Remove “{{ selected?.name }}” from Forge’s scan history. This device stays signed in to {{ text.title }}.</template>
    </ConfirmDialog>
  </section>
</template>

<style scoped>
.app { display: grid; grid-template-columns: minmax(0, 1fr); align-content: start; gap: 8px; padding: 12px; border: 1px solid var(--line); border-radius: var(--radius); overflow-wrap: anywhere; }
.app.waiting { grid-template-rows: auto minmax(18px, 1fr); align-content: stretch; }
.pair { justify-self: start; }
header, .answer { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }
h3, h4, p { margin: 0; }
.devices { display: grid; gap: 6px; min-width: 0; }
.devices .list-group { border: 0; }
.devices .list-group > li { position: relative; display: flex; align-items: center; gap: 8px; padding: 6px 0; }
.devices .list-group > li > .row-open { width: auto; }
.devices .list-group > li > .icon-button { position: relative; } /* above the press area of the row */
.devices li:has(.row-open:hover) { background: var(--hover); }
.devices li:has(.row-open:active) { background: var(--pressed-bg); }
.devices .grow { min-width: 0; font-weight: 600; }
.devices li .small { text-align: end; }
@media (max-width: 767px) {
  .devices .list-group > li { display: grid; grid-template-columns: minmax(0, 1fr) auto 44px; }
  .devices .list-group > li > .icon-button { grid-column: 3; grid-row: 1 / span 2; }
  .devices li .small { grid-column: 1 / 3; text-align: start; }
}
.answer > .input-group { flex: 1; min-width: 0; }
.line { min-height: 18px; background: var(--hover); }
.steps { display: grid; gap: 4px; }
ol { margin: 0; padding-left: 20px; }
.scan { display: flex; align-items: center; gap: 16px; }
.scan > div { display: grid; gap: 8px; min-width: 0; }
.narrow { display: none; }
@media (max-width: 767px) { .wide { display: none; } .narrow { display: inline; } }
</style>
