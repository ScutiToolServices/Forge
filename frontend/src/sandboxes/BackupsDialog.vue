<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Backup, Sandbox } from '../api/api'
import { errorText, size, when } from '../lib/format'
import { useLastCount } from '../lib/last-size'
import AlertBox from '../ui/AlertBox.vue'
import AppDialog from '../ui/AppDialog.vue'
import ConfirmDialog from '../ui/ConfirmDialog.vue'
import Icon from '../ui/Icon.vue'
import RetryButton from '../ui/RetryButton.vue'
import { press } from '../ui/usePress'

const props = defineProps<{ sandbox: Sandbox; enabled: boolean; folder: string; hours: number }>()
const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ started: [] }>()
const api = useApi()
const id = useId()
const backups = ref<Backup[]>()
const expected = useLastCount(`backups.${props.sandbox.name}`, () => backups.value?.length)
const loadError = ref('')
const error = ref('')
const busy = ref(false)
const button = ref<HTMLButtonElement>()
const chosen = ref<Backup>()
const restoring = ref(false)
const plan = computed(() => props.hours ? `One is made every ${props.hours === 1 ? 'hour' : `${props.hours.toLocaleString()} hours`}.` : 'They are made only when you press Back up now.')

/** The name of a backup is its time in UTC. */
function made({ file }: Backup) {
  const [, year, month, day, hour, minute, second] = /^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)/.exec(file)!.map(Number)
  return when(Date.UTC(year, month - 1, day, hour, minute, second) / 1000)
}
async function load() {
  loadError.value = ''
  try {
    backups.value = await api.listBackups(props.sandbox.name)
    return true
  } catch (caught) {
    loadError.value = errorText(caught)
    return false
  }
}
watch(open, (now) => {
  if (!now) return
  backups.value = undefined
  error.value = ''
  if (props.enabled) void load()
})

async function backUp() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  const result = await press(button.value!, async () => {
    await api.backUp(props.sandbox.name)
    emit('started')
    open.value = false
  }, { lazy: true, loading: 'Starting', done: 'Started' })
  if (result && !result.ok) error.value = errorText(result.error)
  busy.value = false
}
function ask(backup: Backup) {
  chosen.value = backup
  restoring.value = true
}
async function restore() {
  await api.restore(props.sandbox.name, chosen.value!.file)
  emit('started')
  open.value = false
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!busy" data-size="medium">
    <h2 :id="`${id}-title`">Backups of {{ sandbox.name }}</h2>
    <div class="dialog-body">
      <AlertBox v-if="!enabled" tone="warning">Backups are off. <RouterLink to="/settings">Turn them on in Settings</RouterLink>.</AlertBox>
      <template v-else>
        <p class="muted">Each holds the workspace and the home folder, with its sign-ins and secrets. They are in {{ folder }} on the server. {{ plan }}</p>
        <p v-if="loadError" class="error" role="alert">{{ loadError }} <RetryButton :retry="load" /></p>
        <ul v-else-if="backups?.length" class="list-group">
          <li v-for="backup in backups" :key="backup.file">
            <span class="grow about"><strong>{{ made(backup) }}</strong><span class="small muted">{{ size(backup.size / 1048576) }}</span></span>
            <div><button class="icon-button" type="button" aria-haspopup="dialog" :aria-label="`Restore ${made(backup)}`" title="Restore" :disabled="busy" @click="ask(backup)"><Icon name="retry" /></button></div>
          </li>
        </ul>
        <p v-else-if="backups">No backups yet.</p>
        <template v-else>
          <ul class="list-group" aria-hidden="true">
            <li v-for="n in expected" :key="n">
              <span class="grow about"><strong><span class="skeleton-value wide" /></strong><span class="small muted"><span class="skeleton-value" /></span></span>
              <div><button class="icon-button" type="button" disabled><Icon name="retry" /></button></div>
            </li>
          </ul>
          <p class="sr-only" role="status">Loading backups…</p>
        </template>
      </template>
    </div>
    <p class="field-error" role="alert">{{ error }}</p>
    <div class="dialog-actions">
      <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Close</button>
      <button ref="button" class="primary" type="button" autofocus :disabled="!enabled" :data-widest="'Starting...\nFailed'" @click="backUp">Back up now</button>
    </div>
  </AppDialog>
  <ConfirmDialog v-model:open="restoring" title="Restore this backup?" action="Restore" :work="restore">
    Files in “{{ sandbox.name }}” get the content they had on {{ chosen && made(chosen) }}. Files made after it stay. The sandbox stops meanwhile, and Forge backs up its present state first.
  </ConfirmDialog>
</template>

<style scoped>
.about { display: grid; gap: 2px; min-width: 0; }
.dialog-actions { margin-top: 8px; }
</style>
