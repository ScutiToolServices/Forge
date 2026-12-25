<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useApi } from '../api/api'
import type { Sandbox } from '../api/api'
import { ApiError } from '../api/http'
import { change } from '../lib/data'
import { when } from '../lib/format'
import { useOwners } from '../lib/owners'
import AlertBox from '../ui/AlertBox.vue'
import ConfirmDialog from '../ui/ConfirmDialog.vue'
import Icon from '../ui/Icon.vue'
import { toast } from '../ui/toast'
import { press } from '../ui/usePress'
import ConnectDialog from './ConnectDialog.vue'
import FilesDialog from './FilesDialog.vue'
import PortDialog from './PortDialog.vue'
import ShareDialog from './ShareDialog.vue'
import { STATES } from './states'

const props = defineProps<{ sandbox: Sandbox }>()
const api = useApi()
const router = useRouter()
const { ownerName } = useOwners()
const working = ref(false)
const deleting = ref(false)
const sharing = ref(false)
const opening = ref(false)
const connecting = ref(false)
const moving = ref(false)
const upload = ref(false)
const state = computed(() => STATES[props.sandbox.state])
const facts = computed(() => {
  const { owner, network, limits, idle_minutes: idle, created } = props.sandbox
  return [
    ['Owner', ownerName(owner)],
    ['Network', network ? 'On' : 'Off'],
    ['Stops when idle', idle ? `After ${idle.toLocaleString()} ${idle === 1 ? 'minute' : 'minutes'}` : 'Never'],
    ['CPUs', limits.cpus.toLocaleString()],
    ['Memory', `${limits.memory_mb.toLocaleString()} MB`],
    ['Processes', `At most ${limits.pids.toLocaleString()}`],
    ['Created', when(created)],
  ]
})

async function turn(event: MouseEvent, next: 'running' | 'stopped') {
  if (working.value) return
  working.value = true
  const { name } = props.sandbox
  const on = next === 'running'
  const result = await press(event.currentTarget as HTMLElement, async () => {
    await (on ? api.startSandbox(name) : api.stopSandbox(name))
    await change(api, 'sandboxes', (all) => all.map((one) => one.name === name ? { ...one, state: next } : one))
  }, { lazy: true, tip: on ? 'Started' : 'Stopped', failTip: 'Failed' })
  working.value = false
  // Any other error is a request that signing out stopped.
  if (result?.error instanceof ApiError) toast(`${name}: ${result.error.message}`, 'error')
}
function files(up: boolean) {
  upload.value = up
  moving.value = true
}
async function remove() {
  const { name } = props.sandbox
  await api.deleteSandbox(name)
  await router.replace('/sandboxes')
  await change(api, 'sandboxes', (all) => all.filter((one) => one.name !== name))
}
</script>

<template>
  <header class="split-head">
    <RouterLink class="icon-button split-back" to="/sandboxes" aria-label="Back to the list" title="Back to the list"><Icon name="chevron" /></RouterLink>
    <h3 class="name" :title="sandbox.name">{{ sandbox.name }}</h3>
    <span class="state grow" :class="state.tone" role="status">{{ state.label }}</span>
    <button class="icon-button" type="button" aria-label="Start" title="Start" :disabled="sandbox.state === 'running'" @click="turn($event, 'running')"><Icon name="play" /></button>
    <button class="icon-button" type="button" aria-label="Stop" title="Stop" :disabled="sandbox.state !== 'running'" @click="turn($event, 'stopped')"><Icon name="stop" /></button>
    <button class="icon-button error" type="button" aria-haspopup="dialog" aria-label="Delete sandbox" title="Delete sandbox" :disabled="working" @click="deleting = true"><Icon name="trash" /></button>
  </header>
  <div class="split-body body">
    <AlertBox v-if="sandbox.state === 'missing'" tone="error">Its container is gone from Docker. Delete the sandbox and create it again.</AlertBox>
    <dl>
      <div v-for="[label, value] in facts" :key="label"><dt>{{ label }}</dt><dd>{{ value }}</dd></div>
    </dl>
    <ul class="list-group">
      <li>
        <span class="grow about"><strong>Connect</strong><span class="small muted">Steps for SSH, the Claude desktop app and Codex on another device</span></span>
        <div class="tools">
          <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="How to connect" title="How to connect" @click="connecting = true"><Icon name="terminal" /></button>
        </div>
      </li>
      <li>
        <span class="grow about"><strong>Files</strong><span class="small muted">{{ sandbox.mount ? `${sandbox.mount} on the server` : 'In its own storage' }}, /workspace in the sandbox</span></span>
        <div class="tools">
          <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="Upload a ZIP file" title="Upload a ZIP file" @click="files(true)"><Icon name="upload" /></button>
          <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="Download as ZIP" title="Download as ZIP" @click="files(false)"><Icon name="download" /></button>
        </div>
      </li>
      <li>
        <span class="grow about"><strong>Shared with</strong><span class="small muted">{{ sandbox.grants.map(ownerName).join(', ') || 'Nobody' }}</span></span>
        <div class="tools">
          <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="Share" title="Share" @click="sharing = true"><Icon name="share" /></button>
        </div>
      </li>
      <li>
        <span class="grow about"><strong>Web app</strong><span class="small muted">Open a port of the sandbox in the browser</span></span>
        <div class="tools">
          <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="Open a port" title="Open a port" @click="opening = true"><Icon name="external" /></button>
        </div>
      </li>
    </ul>
  </div>
  <ConnectDialog v-model:open="connecting" :sandbox="sandbox" />
  <FilesDialog v-model:open="moving" :sandbox="sandbox" :upload="upload" />
  <ShareDialog v-model:open="sharing" :sandbox="sandbox" />
  <PortDialog v-model:open="opening" :sandbox="sandbox" />
  <ConfirmDialog v-model:open="deleting" title="Delete this sandbox?" action="Delete" :work="remove">
    “{{ sandbox.name }}” {{ sandbox.mount ? 'is removed. The mounted folder stays.' : 'and all its files are removed.' }} This cannot be undone.
  </ConfirmDialog>
</template>

<style scoped>
.name { min-width: 0; margin-inline-end: 8px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.body { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; align-content: start; }
dl { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 200px), 1fr)); gap: 16px 24px; margin: 0; }
.tools { display: flex; gap: 2px; }
.about { display: grid; gap: 2px; min-width: 0; overflow-wrap: anywhere; }
dt { color: var(--muted); font-size: 12px; }
dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
</style>
