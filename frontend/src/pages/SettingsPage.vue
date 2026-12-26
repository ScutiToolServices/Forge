<script setup lang="ts">
import { computed, reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Setting } from '../api/api'
import { change, useData } from '../lib/data'
import { errorText } from '../lib/format'
import { building, buildImage } from '../lib/image'
import { useLastHeight } from '../lib/last-size'
import { numberError } from '../lib/number'
import { usePoll } from '../lib/usePoll'
import RetryButton from '../ui/RetryButton.vue'
import SelectMenu from '../ui/SelectMenu.vue'
import CodeBlock from '../ui/CodeBlock.vue'
import { theme } from '../ui/theme'
import type { Theme } from '../ui/theme'
import { press } from '../ui/usePress'

const THEMES = [{ value: 'system', label: 'System' }, { value: 'light', label: 'Light' }, { value: 'dark', label: 'Dark' }]
const POLL_MS = 10_000
const LOG_MS = 4000
const EXAMPLES: Record<string, string> = { mount_roots: 'D:/Projects', link_domain: '192-168-1-5.sslip.io' }

const parsed = (kind: Setting['kind'], text: string) => kind === 'text' ? text : kind === 'bool' ? text === 'true' : Number(text)

const api = useApi()
const id = useId()
const { data: settings, error, restart } = useData('settings')
const { element: fields, room: fieldsRoom } = useLastHeight('settings', () => !!settings.value, { phone: 1538, wide: 1034 })
const { data: health, error: healthError, restart: check } = useData('health', POLL_MS)

const form = reactive<Record<string, string>>({})
const errors = reactive<Record<string, string>>({})
const saveError = ref('')
const saveButton = ref<HTMLButtonElement>()
const locked = (key: string) => key.startsWith('backup_') && form.backups !== 'true'
let loaded = ''
// New data never replaces what the user is typing.
watch(settings, (saved) => {
  if (!saved || (loaded && JSON.stringify(form) !== loaded)) return
  for (const { key, value } of saved) form[key] = String(value)
  loaded = JSON.stringify(form)
}, { immediate: true })

async function save() {
  const fields = settings.value ?? []
  for (const { key, kind, minimum, maximum } of fields) {
    errors[key] = kind === 'text' || kind === 'bool' ? '' : numberError(form[key], minimum ?? 0, maximum ?? Number.MAX_SAFE_INTEGER, kind === 'int')
  }
  saveError.value = ''
  if (fields.some(({ key }) => errors[key])) return
  const changed = fields.filter(({ key, value }) => form[key] !== String(value))
  const result = await press(saveButton.value!, async () => {
    const sent = JSON.stringify(form)
    const now = await api.saveSettings(Object.fromEntries(changed.map(({ key, kind }) => [key, parsed(kind, form[key])])))
    loaded = sent
    await change(api, 'settings', () => now)
  }, { lazy: true, loading: 'Saving', done: 'Saved' })
  if (result && !result.ok) saveError.value = errorText(result.error)
}

const { data: log, restart: readLog } = usePoll(() => api.getBuildLog(), LOG_MS)
const { element: about, room: aboutRoom } = useLastHeight('image', () => log.value !== undefined)
watch(building, () => { void readLog() })

const docker = computed(() => !health.value ? { tone: '', text: healthError.value ? 'Unknown' : 'Checking' }
  : health.value.docker ? { tone: 'positive', text: 'Connected' } : { tone: 'error', text: 'Not reachable' })
const image = computed(() => building.value ? { tone: '', text: 'Building' }
  : !health.value?.docker ? { tone: '', text: health.value || healthError.value ? 'Unknown' : 'Checking' }
  : health.value.image ? { tone: 'positive', text: 'Ready' } : { tone: 'error', text: 'Not built' })
const buildButton = ref<HTMLButtonElement>()
const build = () => press(buildButton.value!, () => buildImage(api), { lazy: true, loading: 'Building', done: 'Built' })
</script>

<template>
  <div class="page">
    <h2 class="sr-only">Settings</h2>
    <p v-if="error" class="error" role="alert">{{ settings ? 'Refresh failed, showing older settings.' : '' }} {{ error }} <RetryButton :retry="restart" /></p>
    <p v-else-if="healthError" class="error" role="alert">{{ healthError }} <RetryButton :retry="check" /></p>
    <div class="grid wide">
      <div v-if="settings || !error" ref="fields" class="fields" :style="fieldsRoom">
      <form v-if="settings" class="panel" novalidate @submit.prevent="save">
        <h3>Sandboxes</h3>
        <div class="field-row">
          <div v-for="{ key, label, kind, help, default: preset } in settings" :key="key" class="field" :class="{ whole: kind === 'text' || kind === 'bool' }">
            <label v-if="kind === 'bool'" class="switch"><span>{{ label }}<span class="hint">{{ help }}</span></span><input v-model="form[key]" type="checkbox" role="switch" true-value="true" false-value="false"></label>
            <template v-else>
              <label :for="`${id}-${key}`">{{ label }}</label>
              <textarea v-if="key === 'mount_roots'" :id="`${id}-${key}`" v-model="form[key]" class="mono" rows="3" spellcheck="false" autocapitalize="off" :placeholder="EXAMPLES[key]" :aria-describedby="`${id}-${key}-hint`" />
              <input v-else :id="`${id}-${key}`" v-model="form[key]" :inputmode="kind === 'text' ? 'text' : kind === 'int' ? 'numeric' : 'decimal'" autocomplete="off" autocapitalize="off" spellcheck="false" :placeholder="EXAMPLES[key] ?? String(preset)" :disabled="locked(key)" :aria-invalid="!!errors[key]" :aria-describedby="`${id}-${key}-hint ${id}-${key}-error`">
              <p v-if="help" :id="`${id}-${key}-hint`" class="hint">{{ help }}</p>
              <p v-if="kind !== 'text'" :id="`${id}-${key}-error`" class="field-error">{{ errors[key] }}</p>
            </template>
          </div>
        </div>
        <div class="row">
          <p class="field-error grow" role="alert">{{ saveError }}</p>
          <button ref="saveButton" class="primary" type="submit" :data-widest="'Saving...\nFailed'">Save</button>
        </div>
      </form>
      <div v-else class="skeleton"><p class="sr-only" role="status">Loading settings…</p></div>
      </div>
      <div class="side">
        <section ref="about" class="panel image" :style="aboutRoom">
          <h3>Sandbox image</h3>
          <dl>
            <div><dt>Docker</dt><dd class="state" :class="docker.tone" role="status">{{ docker.text }}</dd></div>
            <div><dt>Image</dt><dd class="state" :class="image.tone" role="status">{{ image.text }}</dd></div>
          </dl>
          <p class="hint">Every sandbox starts from this image. Building it takes some minutes; you can use other pages meanwhile.</p>
          <p class="hint">Existing sandboxes keep their old image until you press Rebuild in them.</p>
          <details v-if="log" class="collapse">
            <summary>Build log</summary>
            <CodeBlock :text="log" label="Copy the build log" tabindex="0" />
          </details>
          <div class="row foot">
            <progress v-if="building" class="progress" aria-label="Building the sandbox image" />
            <span class="grow" />
            <button ref="buildButton" class="secondary" type="button" :data-widest="'Building...\nFailed'" :disabled="building || !health?.docker" @click="build">Build</button>
          </div>
        </section>
        <section class="panel">
          <h3>Appearance</h3>
          <div class="field">
            <span class="label">Theme</span>
            <SelectMenu :value="theme" label="Theme" :options="THEMES" @update:value="theme = $event as Theme" />
            <p class="hint">Changes at once, only in this browser. System follows your device.</p>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.fields { display: grid; grid-template-columns: minmax(0, 1fr); }
.side { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; }
.whole { grid-column: 1 / -1; }
dl { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 0; }
dt { color: var(--muted); font-size: 12px; }
dd { margin: 0; font-weight: 600; }
.image { display: flex; flex-direction: column; }
.foot { position: relative; margin-block-start: auto; padding-block-start: 12px; border-block-start: 1px solid var(--line); }
/* On the line, so it moves nothing. */
.progress { position: absolute; inset: -3px 0 auto; }
.collapse :deep(pre) { max-height: 320px; overflow: auto; scrollbar-gutter: stable; }
</style>
