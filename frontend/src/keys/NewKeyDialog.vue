<script setup lang="ts">
import { reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import { refresh } from '../lib/data'
import { errorText } from '../lib/format'
import { useOwners } from '../lib/owners'
import { forgeAddress, keySteps } from '../lib/setup'
import AppDialog from '../ui/AppDialog.vue'
import SelectMenu from '../ui/SelectMenu.vue'
import SetupSteps from '../ui/SetupSteps.vue'
import { press } from '../ui/usePress'

const open = defineModel<boolean>('open', { required: true })
const api = useApi()
const { options } = useOwners()
const steps = keySteps(forgeAddress(location))
const id = useId()
const form = reactive({ name: '', public_key: '', owner: 'admin' })
const errors = reactive({ name: '', key: '', server: '' })
const busy = ref(false)
const submit = ref<HTMLButtonElement>()
watch(open, (now) => {
  if (!now) return
  Object.assign(form, { name: '', public_key: '', owner: 'admin' })
  Object.assign(errors, { name: '', key: '', server: '' })
})

function keyError(text: string) {
  if (text.includes('PRIVATE KEY')) return 'This is a private key. Paste the public one, from the file that ends in .pub.'
  return /^\S+ \S+[^\r\n]*$/.test(text) ? '' : 'Paste the whole line from the .pub file.'
}
async function add() {
  if (busy.value) return
  const fields = { ...form, name: form.name.trim(), public_key: form.public_key.trim() }
  errors.name = fields.name ? '' : 'Enter a name.'
  errors.key = keyError(fields.public_key)
  errors.server = ''
  if (errors.name || errors.key) return
  busy.value = true
  const result = await press(submit.value!, async () => {
    await api.addKey(fields)
    await refresh(api, 'keys').catch(() => {}) // it is saved; the page shows its own load error
    open.value = false
  }, { lazy: true, loading: 'Adding', done: 'Added' })
  if (result && !result.ok) errors.server = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!busy" data-size="large">
    <form novalidate @submit.prevent="add">
      <h2 :id="`${id}-title`">New SSH key</h2>
      <div class="dialog-body with-guide">
      <div class="guide-fields">
      <div class="field">
        <label :for="`${id}-name`">Name</label>
        <input :id="`${id}-name`" v-model="form.name" autofocus autocomplete="off" maxlength="128" placeholder="laptop" :disabled="busy" :aria-invalid="!!errors.name" :aria-describedby="`${id}-name-error`">
        <p :id="`${id}-name-error`" class="field-error">{{ errors.name }}</p>
      </div>
      <div class="field">
        <label :for="`${id}-key`">Public key</label>
        <textarea :id="`${id}-key`" v-model="form.public_key" class="mono" rows="4" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="ssh-ed25519 AAAA..." :disabled="busy" :aria-invalid="!!errors.key" :aria-describedby="`${id}-key-error`" />
        <p :id="`${id}-key-error`" class="field-error">{{ errors.key }}</p>
      </div>
      <div class="field">
        <span class="label">Owner</span>
        <SelectMenu :value="form.owner" label="Owner" :options="options" :disabled="busy" @update:value="form.owner = $event" />
        <p class="hint">Admin opens every sandbox. A token opens only those that the token may use.</p>
      </div>
      </div>
      <section class="guide" aria-label="Setup on the other device">
        <h3>On the device that will connect</h3>
        <SetupSteps :steps="steps" />
      </section>
      </div>
      <p class="field-error" role="alert">{{ errors.server }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" :data-widest="'Adding...\nFailed'">Add key</button>
      </div>
    </form>
  </AppDialog>
</template>
