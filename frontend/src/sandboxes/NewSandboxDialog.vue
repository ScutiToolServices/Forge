<script setup lang="ts">
import { computed, reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Sandbox } from '../api/api'
import { refresh, useData } from '../lib/data'
import { errorText } from '../lib/format'
import { useOwners } from '../lib/owners'
import { NETWORKS, NETWORK_HINT, reachOf } from '../lib/network'
import type { NetworkChoice } from '../lib/network'
import { connectSteps, folderSteps, forgeAddress } from '../lib/setup'
import AppDialog from '../ui/AppDialog.vue'
import SelectMenu from '../ui/SelectMenu.vue'
import SetupSteps from '../ui/SetupSteps.vue'
import { press } from '../ui/usePress'

const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ created: [sandbox: Sandbox] }>()
const api = useApi()
const { options } = useOwners()
const { data: settings } = useData('settings')
const mounts = computed(() => String(settings.value?.find(({ key }) => key === 'mount_roots')?.value ?? '').split(/\r?\n/).map((line) => line.trim()).filter(Boolean))
const example = computed(() => `${(mounts.value[0] ?? '/DATA/ForgeWorkspaces').replace(/[\\/]+$/, '')}/${form.name.trim() || 'my-project'}`)
const suggested = computed(() => mounts.value.length && form.name.trim() ? example.value : '')
const id = useId()
const form = reactive({ name: '', owner: 'admin', mount: '', network: 'all' as NetworkChoice })
const errors = reactive({ name: '', server: '' })
const busy = ref(false)
const submit = ref<HTMLButtonElement>()
const done = ref<HTMLButtonElement>()
const made = ref<Sandbox>()
const folder = computed(() => folderSteps(form.mount.trim() || example.value))
const connect = computed(() => made.value ? connectSteps(forgeAddress(location), made.value) : [])
watch(open, (now) => {
  if (!now) return
  made.value = undefined
  Object.assign(form, { name: '', owner: 'admin', mount: '', network: 'all' })
  Object.assign(errors, { name: '', server: '' })
})

// Follows the name until the user edits the folder.
watch(suggested, (now, before) => { if (form.mount === before) form.mount = now })

// autofocus only acts when the dialog opens.
watch(made, () => done.value?.focus(), { flush: 'post' })

async function create() {
  if (busy.value) return
  const name = form.name.trim()
  errors.name = /^[a-z][a-z0-9-]{1,30}$/.test(name) ? '' : 'Use 2 to 31 small letters, digits or dashes, with a letter first.'
  errors.server = ''
  if (errors.name) return
  busy.value = true
  const result = await press(submit.value!, async () => {
    const sandbox = await api.createSandbox({ name, owner: form.owner, ...reachOf(form.network), mount: form.mount.trim() || undefined })
    await refresh(api, 'sandboxes').catch(() => {}) // it is made; the page shows its own load error
    emit('created', sandbox)
    made.value = sandbox
  }, { lazy: true, loading: 'Creating', done: 'Created' })
  if (result && !result.ok) errors.server = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!busy" data-size="large">
    <template v-if="made">
      <h2 :id="`${id}-title`">{{ made.name }} is ready. Connect to it</h2>
      <div class="dialog-body"><SetupSteps :steps="connect" /></div>
      <div class="dialog-actions"><button ref="done" class="primary" type="button" @click="open = false">Done</button></div>
    </template>
    <form v-else novalidate @submit.prevent="create">
      <h2 :id="`${id}-title`">New sandbox</h2>
      <div class="dialog-body with-guide">
      <div class="guide-fields">
      <div class="field">
        <label :for="`${id}-name`">Name</label>
        <input :id="`${id}-name`" v-model="form.name" autofocus autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="31" placeholder="my-project" :disabled="busy" :aria-invalid="!!errors.name" :aria-describedby="`${id}-name-hint ${id}-name-error`">
        <p :id="`${id}-name-hint`" class="hint">Also the user name for SSH.</p>
        <p :id="`${id}-name-error`" class="field-error">{{ errors.name }}</p>
      </div>
      <div class="field">
        <span class="label">Owner</span>
        <SelectMenu :value="form.owner" label="Owner" :options="options" :disabled="busy" @update:value="form.owner = $event" />
        <p class="hint">You can always use it. A token can use only its own sandboxes.</p>
      </div>
      <div class="field">
        <label :for="`${id}-mount`">Folder on the Forge server (optional)</label>
        <input :id="`${id}-mount`" v-model="form.mount" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="Forge’s own storage" :disabled="busy || !mounts.length" :aria-describedby="`${id}-mount-hint`">
        <p :id="`${id}-mount-hint`" class="hint">{{ mounts.length ? `A folder in ${mounts.join(' or ')}. Forge makes it if it is missing. Clear this to use Forge’s own storage.` : 'Add an allowed mount folder in Settings to use this.' }}</p>
      </div>
      <div class="field">
        <span class="label">Network</span>
        <SelectMenu :value="form.network" label="Network" :options="NETWORKS" :disabled="busy" @update:value="form.network = $event as NetworkChoice" />
        <p class="hint">{{ NETWORK_HINT }}</p>
      </div>
      </div>
      <section class="guide" aria-label="Setup on the server">
        <h3>To keep the files in a folder on the server</h3>
        <p class="muted">Without a folder the files stay in Forge’s own storage, and deleting the sandbox deletes them.</p>
        <SetupSteps :steps="folder" />
        <h3>To connect from another device</h3>
        <p class="muted">The steps for SSH, the Claude desktop app and Codex come after you press Create. You find them again under Connect in the sandbox.</p>
      </section>
      </div>
      <p class="field-error" role="alert">{{ errors.server }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" :data-widest="'Creating...\nFailed'">Create</button>
      </div>
    </form>
  </AppDialog>
</template>
