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
import TerminalDialog from './TerminalDialog.vue'
import { STATES } from './states'
import { useSandboxNow } from './useSandboxNow'

const props = defineProps<{ sandbox: Sandbox; /** `sandbox` only stands in for the real one. */ loading?: boolean }>()
const api = useApi()
const router = useRouter()
const { ownerName } = useOwners()
const turning = ref(false)
const deleting = ref(false)
const sharing = ref(false)
const opening = ref(false)
const connecting = ref(false)
const typing = ref(false)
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
const locked = computed(() => props.loading || (working.value?.stops ?? false))
const state = computed(() => STATES[props.sandbox.state])
const facts = computed(() => {
  const { owner, idle_minutes: idle, created } = props.sandbox
  return [
    ['Owner', ownerName(owner)],
    ['Network', networkLabel(props.sandbox)],
    ['Stops when idle', idle ? `After ${idle.toLocaleString()} ${idle === 1 ? 'minute' : 'minutes'}` : 'Never'],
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
      <span v-if="loading" class="state"><span class="skeleton-value" /><span class="sr-only" role="status">Loading the sandbox…</span></span>
      <span v-else class="state" :class="state.tone" role="status">{{ state.label }}</span>
    </div>
    <button class="icon-button" type="button" aria-label="Start" title="Start" :disabled="sandbox.state !== 'stopped' || locked" @click="turn($event, 'start')"><Icon name="play" /></button>
    <button class="icon-button" type="button" aria-label="Restart" title="Restart" :disabled="sandbox.state !== 'running' || locked" @click="turn($event, 'restart')"><Icon name="retry" /></button>
    <button class="icon-button" type="button" aria-label="Stop" title="Stop" :disabled="sandbox.state !== 'running' || locked" @click="turn($event, 'stop')"><Icon name="stop" /></button>
    <button class="icon-button error" type="button" aria-haspopup="dialog" aria-label="Delete sandbox" title="Delete sandbox" :disabled="loading || turning || !!working" @click="deleting = true"><Icon name="trash" /></button>
  </header>
  <div v-if="working || work?.error" class="work">
    <template v-if="working">
      <span role="status">{{ working.doing }}…{{ working.stops ? ' The sandbox stays closed until it is done.' : '' }}</span>
      <progress class="progress" :aria-label="working.doing" />
    </template>
    <AlertBox v-else-if="work" tone="error" :title="`The last ${work.action} did not work`">{{ work.error }}</AlertBox>
  </div>
  <div class="split-body body" :inert="loading">
    <AlertBox v-if="sandbox.state === 'missing' && !locked" tone="error">Its container is gone from Docker. Press Rebuild to make it again with the files that are left.</AlertBox>
    <SandboxUseList :sandbox="sandbox" :now="now" :error="nowError" />
    <h4>Sandbox details</h4>
    <dl>
      <div v-for="[label, value] in facts" :key="label"><dt>{{ label }}</dt><dd><span v-if="loading" class="skeleton-value wide" /><template v-else>{{ value }}</template></dd></div>
    </dl>
    <h4>Access and files</h4>
    <ul class="list-group">
      <li>
        <button class="action" type="button" aria-haspopup="dialog" :disabled="locked || sandbox.state === 'missing'" @click="typing = true">
          <span class="grow about"><strong>Terminal</strong><span class="small muted">Run commands here, on any device</span></span>
          <span class="icon-button"><Icon name="terminal" /></span>
        </button>
      </li>
      <li>
        <button class="action" type="button" aria-haspopup="dialog" @click="connecting = true">
          <span class="grow about"><strong>Connect</strong><span class="small muted">SSH, Claude Desktop and Codex</span></span>
          <span class="icon-button"><Icon name="keys" /></span>
        </button>
      </li>
      <li>
        <button class="action" type="button" aria-haspopup="dialog" :disabled="locked" @click="phoning = true">
          <span class="grow about"><strong>All devices</strong><span class="small muted">Claude and Codex chats across devices</span></span>
          <span class="icon-button"><Icon name="phone" /></span>
        </button>
      </li>
      <li>
        <button class="action" type="button" aria-haspopup="dialog" @click="opening = true">
          <span class="grow about"><strong>Web app</strong><span class="small muted">Open a sandbox port in your browser</span></span>
          <span class="icon-button"><Icon name="external" /></span>
        </button>
      </li>
      <li>
        <span class="grow about"><button class="row-open" type="button" aria-label="Files, upload a ZIP file" aria-haspopup="dialog" @click="files(true)">Files</button><span class="small muted"><span v-if="loading" class="skeleton-value wide" /><template v-else>{{ sandbox.mount ? `${sandbox.mount} → /workspace` : '/workspace in its own storage' }}</template></span></span>
        <div class="tools">
          <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="Upload a ZIP file" title="Upload a ZIP file" @click="files(true)"><Icon name="upload" /></button>
          <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="Download as ZIP" title="Download as ZIP" @click="files(false)"><Icon name="download" /></button>
        </div>
      </li>
      <li>
        <button class="action" type="button" aria-haspopup="dialog" @click="sharing = true">
          <span class="grow about"><strong>Shared with</strong><span class="small muted"><span v-if="loading" class="skeleton-value" /><template v-else>{{ sandbox.grants.map(ownerName).join(', ') || 'Nobody' }}</template></span></span>
          <span class="icon-button"><Icon name="share" /></span>
        </button>
      </li>
    </ul>
    <h4>Settings and maintenance</h4>
    <ul class="list-group">
      <li>
        <button class="action" type="button" aria-haspopup="dialog" :disabled="!!working" @click="editing = true">
          <span class="grow about"><strong>Limits and network</strong><span class="small muted">CPU, memory, processes, idle timeout and network</span></span>
          <span class="icon-button"><Icon name="edit" /></span>
        </button>
      </li>
      <li>
        <button class="action" type="button" aria-haspopup="dialog" :disabled="!!working" @click="keeping = true">
          <span class="grow about"><strong>Backups</strong><span class="small muted"><span v-if="loading" class="skeleton-value wide" /><template v-else>{{ work?.running && work.action === 'backup' ? 'Backing up…' : sandbox.backed_up ? `Last backup ${relative(sandbox.backed_up)}` : 'None yet' }}</template></span></span>
          <span class="icon-button"><Icon name="archive" /></span>
        </button>
      </li>
      <li>
        <button class="action" type="button" aria-haspopup="dialog" :disabled="!!working" @click="rebuilding = true">
          <span class="grow about"><strong>Rebuild</strong><span class="small" :class="now?.outdated && !working ? 'newer' : 'muted'">{{ work?.running && work.action === 'rebuild' ? 'Rebuilding…' : now?.outdated ? 'A rebuild brings this sandbox up to date' : 'Current image, same files and sign-ins' }}</span></span>
          <span class="icon-button"><Icon name="refresh" /></span>
        </button>
      </li>
    </ul>
  </div>
  <TerminalDialog v-model:open="typing" :sandbox="sandbox" />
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
.body { container-type: inline-size; display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; align-content: start; }
h4 { margin: 12px 0 6px; font-size: 14px; font-weight: 650; }
dl { display: grid; grid-template-columns: .65fr 1.7fr 1fr 1.5fr; gap: 12px 16px; margin: 0; }
.body[inert] .list-group { opacity: .5; }
.body[inert] .list-group :disabled { opacity: 1; }
.list-group { border: 0; background: var(--panel); }
.list-group > li:has(.row-open), .list-group > li > .action { padding: 7px 12px; }
.list-group > li:has(.row-open) { position: relative; }
li:has(.row-open:hover) { background: var(--hover); }
li:has(.row-open:active) { background: var(--pressed-bg); }
.tools { position: relative; display: flex; gap: 2px; }
.about { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 2.6fr); align-items: center; gap: 8px; min-width: 0; overflow-wrap: anywhere; }
@container (max-width: 580px) {
  dl { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .about { grid-template-columns: minmax(0, 1fr); gap: 2px; }
}
@container (max-width: 420px) {
  dl { grid-template-columns: minmax(0, 1fr); }
  dl div { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.8fr); align-items: baseline; gap: 8px; }
  dd { text-align: end; }
}
@media (max-width: 359px) {
  .split-head { flex-wrap: wrap; gap: 0; }
  .title { flex-basis: calc(100% - 48px); }
}
@media (max-width: 767px) {
  .list-group { background: transparent; }
  .list-group > li:has(.row-open), .list-group > li > .action { padding-inline: 0; }
}
.work { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; flex: none; padding: 12px 16px; border-block-end: 1px solid var(--line); background: var(--surface); }
/* There the whole panel scrolls. */
@media (max-height: 480px) { .work { position: sticky; top: 0; z-index: 1; } }
.newer { color: var(--accent); }
dt { color: var(--muted); font-size: 12px; }
dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
</style>
