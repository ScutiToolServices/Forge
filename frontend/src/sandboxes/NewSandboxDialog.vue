<script setup lang="ts">
import { computed, reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Sandbox } from '../api/api'
import { refresh, useData } from '../lib/data'
import { errorText } from '../lib/format'
import { useOwners } from '../lib/owners'
import AppDialog from '../ui/AppDialog.vue'
import SelectMenu from '../ui/SelectMenu.vue'
import { press } from '../ui/usePress'

const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ created: [sandbox: Sandbox] }>()
const api = useApi()
const { options } = useOwners()
const { data: settings } = useData('settings')
const mounts = computed(() => !!settings.value?.find(({ key }) => key === 'mount_roots')?.value)
const id = useId()
const form = reactive({ name: '', owner: 'admin', mount: '', network: true })
const errors = reactive({ name: '', server: '' })
const busy = ref(false)
const submit = ref<HTMLButtonElement>()
watch(open, (now) => {
  if (!now) return
  Object.assign(form, { name: '', owner: 'admin', mount: '', network: true })
  Object.assign(errors, { name: '', server: '' })
})

async function create() {
  if (busy.value) return
  const name = form.name.trim()
  errors.name = /^[a-z][a-z0-9-]{1,30}$/.test(name) ? '' : 'Use 2 to 31 small letters, digits or dashes, with a letter first.'
  errors.server = ''
  if (errors.name) return
  busy.value = true
  const result = await press(submit.value!, async () => {
    const made = await api.createSandbox({ name, owner: form.owner, network: form.network, mount: form.mount.trim() || undefined })
    await refresh(api, 'sandboxes').catch(() => {}) // it is made; the page shows its own load error
    emit('created', made)
    open.value = false
  }, { lazy: true, loading: 'Creating', done: 'Created' })
  if (result && !result.ok) errors.server = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!busy">
    <form novalidate @submit.prevent="create">
      <h2 :id="`${id}-title`">New sandbox</h2>
      <div class="field">
        <label :for="`${id}-name`">Name</label>
        <input :id="`${id}-name`" v-model="form.name" autofocus autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="31" placeholder="my-project" :disabled="busy" :aria-invalid="!!errors.name" :aria-describedby="`${id}-name-hint ${id}-name-error`">
        <p :id="`${id}-name-hint`" class="hint">Also the user name for SSH.</p>
        <p :id="`${id}-name-error`" class="field-error">{{ errors.name }}</p>
      </div>
      <div class="field owner">
        <span class="label">Owner</span>
        <SelectMenu :value="form.owner" label="Owner" :options="options" :disabled="busy" @update:value="form.owner = $event" />
        <p class="hint">You can always use it. A token can use only its own sandboxes.</p>
      </div>
      <div class="field owner">
        <label :for="`${id}-mount`">Folder on this PC (optional)</label>
        <input :id="`${id}-mount`" v-model="form.mount" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="D:/Projects/my-project" :disabled="busy || !mounts" :aria-describedby="`${id}-mount-hint`">
        <p :id="`${id}-mount-hint`" class="hint">{{ mounts ? 'Its code can change the files in this folder. Leave it empty to use its own storage.' : 'Add an allowed mount folder in Settings to use this.' }}</p>
      </div>
      <label class="switch"><span>Network<span class="hint">Its code can reach the internet and your local network.</span></span><input v-model="form.network" type="checkbox" role="switch" :disabled="busy"></label>
      <p class="field-error" role="alert">{{ errors.server }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" :data-widest="'Creating...\nFailed'">Create</button>
      </div>
    </form>
  </AppDialog>
</template>

<style scoped>
.owner { margin-block-end: 16px; }
</style>
