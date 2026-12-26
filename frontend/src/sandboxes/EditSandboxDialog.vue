<script setup lang="ts">
import { computed, reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Sandbox } from '../api/api'
import { change } from '../lib/data'
import { errorText } from '../lib/format'
import { NETWORKS, NETWORK_HINT, networkOf, reachOf } from '../lib/network'
import type { NetworkChoice } from '../lib/network'
import { numberError } from '../lib/number'
import AppDialog from '../ui/AppDialog.vue'
import SelectMenu from '../ui/SelectMenu.vue'
import { press } from '../ui/usePress'

const props = defineProps<{ sandbox: Sandbox }>()
const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ saved: [] }>()
const api = useApi()
const id = useId()
const FIELDS = [
  { key: 'idle_minutes', label: 'Idle stop (minutes)', hint: '0 never stops it.', min: 0, max: 100_000, whole: true },
  { key: 'cpus', label: 'CPUs', hint: 'Changes at once.', min: .1, max: 256, whole: false },
  { key: 'memory_mb', label: 'Memory (MB)', hint: 'Changes at once.', min: 64, max: 1_048_576, whole: true },
  { key: 'pids', label: 'Processes', hint: 'The most that can run together.', min: 16, max: 1_000_000, whole: true },
] as const
type Key = (typeof FIELDS)[number]['key']
const saved = computed<Record<Key, number>>(() => ({ idle_minutes: props.sandbox.idle_minutes, ...props.sandbox.limits }))
const form = reactive<Record<Key, string>>({ idle_minutes: '', cpus: '', memory_mb: '', pids: '' })
const network = ref<NetworkChoice>('all')
const errors = reactive<Record<Key, string>>({ idle_minutes: '', cpus: '', memory_mb: '', pids: '' })
const serverError = ref('')
const busy = ref(false)
const submit = ref<HTMLButtonElement>()
const moves = computed(() => network.value !== networkOf(props.sandbox))
watch(open, (now) => {
  if (!now) return
  for (const { key } of FIELDS) {
    form[key] = String(saved.value[key])
    errors[key] = ''
  }
  network.value = networkOf(props.sandbox)
  serverError.value = ''
})

async function save() {
  if (busy.value) return
  for (const { key, min, max, whole } of FIELDS) errors[key] = numberError(form[key], min, max, whole)
  serverError.value = ''
  if (FIELDS.some(({ key }) => errors[key])) return
  busy.value = true
  const numbers = FIELDS.filter(({ key }) => Number(form[key]) !== saved.value[key]).map(({ key }) => [key, Number(form[key])])
  const result = await press(submit.value!, async () => {
    const now = await api.editSandbox(props.sandbox.name, { ...Object.fromEntries(numbers), ...(moves.value && reachOf(network.value)) })
    await change(api, 'sandboxes', (all) => all.map((one) => one.name === now.name ? now : one))
    emit('saved')
    open.value = false
  }, { lazy: true, loading: 'Saving', done: 'Saved' })
  if (result && !result.ok) serverError.value = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!busy" data-size="medium">
    <form novalidate @submit.prevent="save">
      <h2 :id="`${id}-title`">Edit {{ sandbox.name }}</h2>
      <div class="dialog-body">
        <div class="field-row">
          <div v-for="{ key, label, hint, whole } in FIELDS" :key="key" class="field">
            <label :for="`${id}-${key}`">{{ label }}</label>
            <input :id="`${id}-${key}`" v-model="form[key]" :autofocus="key === 'idle_minutes'" :inputmode="whole ? 'numeric' : 'decimal'" autocomplete="off" :disabled="busy" :aria-invalid="!!errors[key]" :aria-describedby="`${id}-${key}-hint ${id}-${key}-error`">
            <p :id="`${id}-${key}-hint`" class="hint">{{ hint }}</p>
            <p :id="`${id}-${key}-error`" class="field-error">{{ errors[key] }}</p>
          </div>
        </div>
        <div class="field">
          <span class="label">Network</span>
          <SelectMenu :value="network" label="Network" :options="NETWORKS" :disabled="busy" @update:value="network = $event as NetworkChoice" />
          <p class="hint">{{ NETWORK_HINT }}</p>
          <p class="hint" :class="{ changed: moves }">A change here rebuilds the sandbox: everything that runs in it stops. Files and sign-ins stay.</p>
        </div>
      </div>
      <p class="field-error" role="alert">{{ serverError }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" :data-widest="'Saving...\nFailed'">Save</button>
      </div>
    </form>
  </AppDialog>
</template>

<style scoped>
.field-row { row-gap: 4px; }
.changed { color: var(--text); font-weight: 600; }
.dialog-actions { margin-top: 8px; }
</style>
