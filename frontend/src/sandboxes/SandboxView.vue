<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useApi } from '../api/api'
import type { Sandbox } from '../api/api'
import { ApiError } from '../api/http'
import { change, refresh, useData } from '../lib/data'
import { networkLabel } from '../lib/network'
import { relative, when } from '../lib/format'
import { useOwners } from '../lib/owners'
import AlertBox from '../ui/AlertBox.vue'
import ConfirmDialog from '../ui/ConfirmDialog.vue'
import Icon from '../ui/Icon.vue'
import { toast } from '../ui/toast'
import { press } from '../ui/usePress'
import BackupsDialog from './BackupsDialog.vue'
import ConnectDialog from './ConnectDialog.vue'
import EditSandboxDialog from './EditSandboxDialog.vue'
import FilesDialog from './FilesDialog.vue'
import PhoneDialog from './PhoneDialog.vue'
import PortDialog from './PortDialog.vue'
import SandboxUseList from './SandboxUseList.vue'
import ShareDialog from './ShareDialog.vue'
import { STATES } from './states'
import { useSandboxNow } from './useSandboxNow'

const props = defineProps<{ sandbox: Sandbox }>()
const api = useApi()
const router = useRouter()
const { ownerName } = useOwners()
const turning = ref(false)
const deleting = ref(false)
const sharing = ref(false)
const opening = ref(false)
const connecting = ref(false)
const phoning = ref(false)
const moving = ref(false)
const upload = ref(false)
const editing = ref(false)
const rebuilding = ref(false)
const keeping = ref(false)
// The page makes a new view for each sandbox.
const { now, error: nowError, restart: look, work, working } = useSandboxNow(props.sandbox.name)
const { data: settings } = useData('settings')
const setting = (key: string) => settings.value?.find((one) => one.key === key)
const locked = computed(() => working.value?.stops ?? false)
const state = computed(() => STATES[props.sandbox.state])
const facts = computed(() => {
  const { owner, limits, idle_minutes: idle, created } = props.sandbox
  return [
    ['Owner', ownerName(owner)],
    ['Network', networkLabel(props.sandbox)],
    ['Stops when idle', idle ? `After ${idle.toLocaleString()} ${idle === 1 ? 'minute' : 'minutes'}` : 'Never'],
    ['CPUs', limits.cpus.toLocaleString()],
    ['Memory', `${limits.memory_mb.toLocaleString()} MB`],
    ['Processes', `At most ${limits.pids.toLocaleString()}`],
    ['Created', when(created)],
  ]
})

const TURNS = {
  start: { call: api.startSandbox, tip: 'Started', state: 'running' },
  restart: { call: api.restartSandbox, tip: 'Restarted', state: 'running' },
  stop: { call: api.stopSandbox, tip: 'Stopped', state: 'stopped' },
} as const
async function turn(event: MouseEvent, action: keyof typeof TURNS) {
  if (turning.value) return
  turning.value = true
  const { name } = props.sandbox
  const { call, tip, state: next } = TURNS[action]
  const result = await press(event.currentTarget as HTMLElement, async () => {
    await call(name)
    await change(api, 'sandboxes', (all) => all.map((one) => one.name === name ? { ...one, state: next } : one))
  }, { lazy: true, tip, failTip: 'Failed' })
  turning.value = false
  // Any other error is a request that signing out stopped.
  if (result?.error instanceof ApiError) {
    toast(`${name}: ${result.error.message}`, 'error')
    refresh(api, 'sandboxes').catch(() => {}) // a failed restart can leave it stopped
  }
}
function files(up: boolean) {
  upload.value = up
  moving.value = true
}
async function rebuild() {
  await api.rebuildSandbox(props.sandbox.name)
  await look()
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
    <div class="title grow">
      <h3 class="name" :title="sandbox.name">{{ sandbox.name }}</h3>
      <span class="state" :class="state.tone" role="status">{{ state.label }}</span>
    </div>
    <button class="icon-button" type="button" aria-label="Start" title="Start" :disabled="sandbox.state !== 'stopped' || locked" @click="turn($event, 'start')"><Icon name="play" /></button>
    <button class="icon-button" type="button" aria-label="Restart" title="Restart" :disabled="sandbox.state !== 'running' || locked" @click="turn($event, 'restart')"><Icon name="retry" /></button>
    <button class="icon-button" type="button" aria-label="Stop" title="Stop" :disabled="sandbox.state !== 'running' || locked" @click="turn($event, 'stop')"><Icon name="stop" /></button>
    <button class="icon-button error" type="button" aria-haspopup="dialog" aria-label="Delete sandbox" title="Delete sandbox" :disabled="turning || !!working" @click="deleting = true"><Icon name="trash" /></button>
  </header>
  <div v-if="working || work?.error" class="work">
    <template v-if="working">
      <span role="status">{{ working.doing }}…{{ working.stops ? ' The sandbox stays closed until it is done.' : '' }}</span>
      <progress class="progress" :aria-label="working.doing" />
    </template>
    <AlertBox v-else-if="work" tone="error" :title="`The last ${work.action} did not work`">{{ work.error }}</AlertBox>
  </div>
  <div class="split-body body">
    <AlertBox v-if="sandbox.state === 'missing' && !locked" tone="error">Its container is gone from Docker. Press Rebuild to make it again with the files that are left.</AlertBox>
    <dl>
      <div v-for="[label, value] in facts" :key="label"><dt>{{ label }}</dt><dd>{{ value }}</dd></div>
    </dl>
    <SandboxUseList :sandbox="sandbox" :now="now" :error="nowError" />
    <ul class="list-group">
      <li>
        <span class="grow about"><strong>Limits and network</strong><span class="small muted">Change the idle stop, CPUs, memory, processes and network</span></span>
        <div class="tools">
          <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="Edit limits and network" title="Edit" :disabled="!!working" @click="editing = true"><Icon name="edit" /></button>
        </div>
      </li>
      <li>
        <span class="grow about"><strong>Connect</strong><span class="small muted">Steps for SSH, the Claude desktop app and Codex on another device</span></span>
        <div class="tools">
          <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="How to connect" title="How to connect" @click="connecting = true"><Icon name="terminal" /></button>
        </div>
      </li>
      <li>
        <span class="grow about"><strong>All devices</strong><span class="small muted">The same Claude and Codex chats on your phone and every computer</span></span>
        <div class="tools">
          <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="Use on all your devices" title="Use on all your devices" :disabled="locked" @click="phoning = true"><Icon name="phone" /></button>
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
      <li>
        <span class="grow about"><strong>Backups</strong><span class="small muted">{{ work?.running && work.action === 'backup' ? 'Backing up…' : sandbox.backed_up ? `Last one ${relative(sandbox.backed_up)}` : 'None yet' }}</span></span>
        <div class="tools">
          <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="Backups" title="Backups" :disabled="!!working" @click="keeping = true"><Icon name="archive" /></button>
        </div>
      </li>
      <li>
        <span class="grow about"><strong>Rebuild</strong><span class="small" :class="now?.outdated && !working ? 'newer' : 'muted'">{{ work?.running && work.action === 'rebuild' ? 'Rebuilding…' : now?.outdated ? 'A rebuild brings this sandbox up to date' : 'Make it again from the current image, with its files and sign-ins' }}</span></span>
        <div class="tools">
          <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="Rebuild" title="Rebuild" :disabled="!!working" @click="rebuilding = true"><Icon name="refresh" /></button>
        </div>
      </li>
    </ul>
  </div>
  <ConnectDialog v-model:open="connecting" :sandbox="sandbox" />
  <PhoneDialog v-model:open="phoning" :sandbox="sandbox" />
  <FilesDialog v-model:open="moving" :sandbox="sandbox" :upload="upload" />
  <ShareDialog v-model:open="sharing" :sandbox="sandbox" />
  <PortDialog v-model:open="opening" :sandbox="sandbox" />
  <EditSandboxDialog v-model:open="editing" :sandbox="sandbox" @saved="look" />
  <BackupsDialog v-model:open="keeping" :sandbox="sandbox" :enabled="setting('backups')?.value === true" :folder="String(setting('backup_folder')?.value || setting('backup_folder')?.default)" :hours="Number(setting('backup_hours')?.value)" @started="look" />
  <ConfirmDialog v-model:open="rebuilding" title="Rebuild this sandbox?" action="Rebuild" safe :work="rebuild">
    Everything that runs in “{{ sandbox.name }}” stops, and programs installed outside the workspace and the home folder go. Files in both, sign-ins and settings stay.
  </ConfirmDialog>
  <ConfirmDialog v-model:open="deleting" title="Delete this sandbox?" action="Delete" :work="remove">
    “{{ sandbox.name }}” {{ sandbox.mount ? 'and its home folder with the sign-ins are removed. The mounted folder stays.' : 'and all its files are removed.' }} This cannot be undone.
  </ConfirmDialog>
</template>

<style scoped>
.title { display: flex; align-items: center; gap: 16px; min-width: 0; }
@media (max-width: 767px) { .title { display: grid; gap: 2px; } }
.name { min-width: 0; margin: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.body { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; align-content: start; }
dl { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 200px), 1fr)); gap: 16px 24px; margin: 0; }
.tools { display: flex; gap: 2px; }
.about { display: grid; gap: 2px; min-width: 0; overflow-wrap: anywhere; }
.work { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; flex: none; padding: 12px 16px; border-block-end: 1px solid var(--line); background: var(--surface); }
/* There the whole panel scrolls. */
@media (max-height: 480px) { .work { position: sticky; top: 0; z-index: 1; } }
.newer { color: var(--accent); }
dt { color: var(--muted); font-size: 12px; }
dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
</style>
