<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { PhoneApp, PhoneAppName } from '../api/api'
import { errorText } from '../lib/format'
import AlertBox from '../ui/AlertBox.vue'
import CodeBlock from '../ui/CodeBlock.vue'
import InputGroup from '../ui/InputGroup.vue'
import QrCode from '../ui/QrCode.vue'
import { press } from '../ui/usePress'

/** One app of the sandbox for all devices of its account: turns it on, and shows the one thing to do next. */
const props = defineProps<{ sandbox: string; app: PhoneAppName; now?: PhoneApp }>()
const emit = defineEmits<{ changed: [] }>()
const APPS = {
  claude: { title: 'Claude', where: 'It opens in the Claude app, signed in with the same account.', needs: 'Needs a paid Claude plan.' },
  codex: { title: 'Codex', where: 'In the ChatGPT app on your phone, sign in with the same account, open Codex, add a device and enter this code. The device has a name of letters and numbers.', needs: 'Needs a ChatGPT account.' },
}
const WAITS: Partial<Record<PhoneApp['step'], string>> = {
  installing: 'Installing. The first time takes a few minutes; you can close this window.',
  starting: 'Connecting…',
}
const api = useApi()
const id = useId()
const text = computed(() => APPS[props.app])
const step = computed(() => props.now?.step)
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
const start = (event: Event) => run(event, () => api.startPhone(props.sandbox, props.app), 'Starting', 'Started')
const stop = (event: Event) => run(event, () => api.stopPhone(props.sandbox, props.app), 'Stopping', 'Stopped')
function send(event: Event) {
  if (!answer.value.trim()) {
    error.value = 'Paste the code first.'
    return
  }
  return run(event, async () => {
    await api.sendPhoneCode(props.sandbox, props.app, answer.value.trim())
    answer.value = ''
  }, 'Sending', 'Sent')
}
</script>

<template>
  <section class="app" :aria-labelledby="`${id}-title`">
    <header>
      <h3 :id="`${id}-title`" class="grow">{{ text.title }}</h3>
      <span v-if="step === 'on'" class="state positive" role="status">On</span>
      <button v-if="!now" class="secondary" type="button" disabled>Turn on</button>
      <button v-else-if="idle" key="on" class="secondary" type="button" :disabled="busy" :data-widest="'Starting...\nStarted'" @click="start">Turn on</button>
      <button v-else key="off" class="secondary" type="button" :disabled="busy" :data-widest="'Stopping...\nStopped'" @click="stop">{{ step === 'on' ? 'Turn off' : 'Cancel' }}</button>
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
      <div v-if="now.link" class="scan">
        <QrCode :text="now.link" :label="`QR code that opens ${text.title}`" />
        <div>
          <p><strong class="wide">Scan this with the camera of your phone.</strong><a class="narrow" :href="now.link" target="_blank" rel="noopener noreferrer">Open it in {{ text.title }}</a></p>
          <p>{{ text.where }}</p>
          <p class="wide"><a :href="now.link" target="_blank" rel="noopener noreferrer">Open it on this device</a></p>
        </div>
      </div>
      <p v-else>{{ text.where }}</p>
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
        <p class="small muted">The code works once and for a short time. For another one, turn this off and on.</p>
      </template>
      <p class="small muted">It turns on again when the sandbox starts, until you turn it off. While it is on, the sandbox does not stop when idle.</p>
    </template>
    <template v-else>
      <p role="status">{{ WAITS[step!] }}</p>
      <progress class="progress" :aria-label="`Turning on ${text.title}`" />
    </template>
    <p v-if="error" :id="`${id}-error`" class="field-error" role="alert">{{ error }}</p>
  </section>
</template>

<style scoped>
.app { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; padding: 12px; border: 1px solid var(--line); border-radius: var(--radius); overflow-wrap: anywhere; }
header, .answer { display: flex; align-items: center; gap: 12px; }
h3, p { margin: 0; }
.answer > .input-group { flex: 1; min-width: 0; }
.line { height: 18px; }
.steps { display: grid; gap: 4px; }
ol { margin: 0; padding-left: 20px; }
.scan { display: flex; align-items: center; gap: 16px; }
.scan > div { display: grid; gap: 8px; min-width: 0; }
.narrow { display: none; }
@media (max-width: 767px) { .wide { display: none; } .narrow { display: inline; } }
</style>
