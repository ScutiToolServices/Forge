<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Sandbox } from '../api/api'
import { errorText } from '../lib/format'
import { numberError } from '../lib/number'
import { forgeAddress, isLocal, tunnelCommand } from '../lib/setup'
import AppDialog from '../ui/AppDialog.vue'
import CodeBlock from '../ui/CodeBlock.vue'
import InputGroup from '../ui/InputGroup.vue'
import { press } from '../ui/usePress'

/** Makes a link to a web app inside the sandbox, then shows it. */
const props = defineProps<{ sandbox: Sandbox }>()
const open = defineModel<boolean>('open', { required: true })
const api = useApi()
const id = useId()
const port = ref('')
const url = ref('')
const error = ref('')
const busy = ref(false)
const submit = ref<HTMLButtonElement>()
const link = ref<HTMLAnchorElement>()
const address = forgeAddress(location)
/** A .localhost link leads another device to itself. */
const tunnel = computed(() => !isLocal(address) && new URL(url.value || 'http://x').hostname.endsWith('.localhost'))
watch(open, (now) => {
  if (now) port.value = url.value = error.value = ''
})

async function make() {
  if (busy.value) return
  error.value = numberError(port.value, 1, 65535)
  if (error.value) return
  busy.value = true
  const result = await press(submit.value!, async () => { url.value = await api.openPort(props.sandbox.name, Number(port.value)) }, { lazy: true, loading: 'Making', done: 'Made' })
  if (result && !result.ok) error.value = errorText(result.error)
  busy.value = false
  await nextTick()
  link.value?.focus()
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!busy">
    <template v-if="url && tunnel">
      <h2 :id="`${id}-title`">Port {{ port.trim() }} of {{ sandbox.name }}</h2>
      <p>Run this in a terminal of this device and leave it open. It uses your SSH key.</p>
      <CodeBlock :text="tunnelCommand(address, sandbox.name, Number(port))" label="Copy the command" tabindex="0" />
      <p>Then open the web app here. It works until you stop the command with Ctrl+C.</p>
      <p class="small muted">For links without a command, also on a phone, set “Domain for web app links” in Settings.</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" @click="open = false">Close</button>
        <a ref="link" class="primary" :href="`http://localhost:${Number(port)}/`" target="_blank" rel="noopener noreferrer">Open</a>
      </div>
    </template>
    <template v-else-if="url">
      <h2 :id="`${id}-title`">Port {{ port.trim() }} of {{ sandbox.name }}</h2>
      <p>The link works for one hour. Anyone who has it can open the web app.</p>
      <InputGroup v-model="url" class="mono link" action="copy" readonly aria-label="Link" />
      <div class="dialog-actions">
        <button class="secondary" type="button" @click="open = false">Close</button>
        <a ref="link" class="primary" :href="url" target="_blank" rel="noopener noreferrer">Open</a>
      </div>
    </template>
    <form v-else novalidate @submit.prevent="make">
      <h2 :id="`${id}-title`">Open a port</h2>
      <div class="field">
        <label :for="`${id}-port`">Port</label>
        <input :id="`${id}-port`" v-model="port" autofocus inputmode="numeric" autocomplete="off" placeholder="3000" :disabled="busy" :aria-invalid="!!error" :aria-describedby="`${id}-hint ${id}-error`">
        <p :id="`${id}-hint`" class="hint">The port that a web app listens on inside the sandbox.</p>
        <p :id="`${id}-error`" class="field-error" role="alert">{{ error }}</p>
      </div>
      <div class="dialog-actions">
        <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" :data-widest="'Making...\nFailed'">Make link</button>
      </div>
    </form>
  </AppDialog>
</template>

<style scoped>
.link { margin-block-start: 12px; }
</style>
