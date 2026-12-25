<script setup lang="ts">
import { computed, reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import { refresh } from '../lib/data'
import { errorText } from '../lib/format'
import { numberError } from '../lib/number'
import { forgeAddress, tokenSteps } from '../lib/setup'
import AppDialog from '../ui/AppDialog.vue'
import InputGroup from '../ui/InputGroup.vue'
import SetupSteps from '../ui/SetupSteps.vue'
import { press } from '../ui/usePress'

/** Makes a token, then shows it once. */
const open = defineModel<boolean>('open', { required: true })
const api = useApi()
const id = useId()
const form = reactive({ name: '', rate: '', days: '' })
const errors = reactive({ name: '', rate: '', days: '', server: '' })
const busy = ref(false)
const secret = ref('')
const steps = computed(() => tokenSteps(forgeAddress(location), secret.value))
const submit = ref<HTMLButtonElement>()
const done = ref<HTMLButtonElement>()
watch(open, (now) => {
  secret.value = ''
  if (!now) return
  Object.assign(form, { name: '', rate: '', days: '' })
  Object.assign(errors, { name: '', rate: '', days: '', server: '' })
})
// autofocus only acts when the dialog opens.
watch(secret, () => done.value?.focus(), { flush: 'post' })

async function create() {
  if (busy.value) return
  errors.name = form.name.trim() ? '' : 'Enter a name.'
  errors.server = ''
  errors.rate = form.rate.trim() ? numberError(form.rate, 1, 100_000) : ''
  errors.days = form.days.trim() ? numberError(form.days, 1, 3650) : ''
  if (errors.name || errors.rate || errors.days) return
  busy.value = true
  const result = await press(submit.value!, async () => {
    secret.value = (await api.createToken({
      name: form.name.trim(),
      ...(form.rate.trim() && { rate: Number(form.rate) }),
      ...(form.days.trim() && { expires_days: Number(form.days) }),
    })).token
    refresh(api, 'tokens').catch(() => {}) // it is made; the page shows its own load error
  }, { lazy: true, loading: 'Creating', done: 'Created' })
  if (result && !result.ok) errors.server = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <!-- A press outside must not lose the token: nobody can show it again. -->
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!secret && !busy" data-size="large">
    <template v-if="secret">
      <h2 :id="`${id}-title`">Copy the new token</h2>
      <div class="guide-fields">
      <p>It shows only now. Keep it in a safe place, such as a password manager.</p>
      <InputGroup v-model="secret" class="mono" action="copy" readonly aria-label="New token" />
      </div>
      <div class="dialog-body">
      <h3>Set up the agent</h3>
      <p class="muted">Do these on the device where the agent or program runs. The token is already in the commands. Do the steps for the agent you use.</p>
      <SetupSteps :steps="steps" />
      </div>
      <div class="dialog-actions"><button ref="done" class="primary" type="button" @click="open = false">Done</button></div>
    </template>
    <form v-else novalidate @submit.prevent="create">
      <h2 :id="`${id}-title`">New token</h2>
      <div class="dialog-body with-guide">
      <div class="guide-fields">
      <div class="field">
        <label :for="`${id}-name`">Name</label>
        <input :id="`${id}-name`" v-model="form.name" autofocus autocomplete="off" maxlength="64" placeholder="claude-code" :aria-invalid="!!errors.name" :aria-describedby="`${id}-name-error`">
        <p :id="`${id}-name-error`" class="field-error">{{ errors.name }}</p>
      </div>
      <div class="field-row">
        <div class="field">
          <label :for="`${id}-rate`">Calls per minute (optional)</label>
          <input :id="`${id}-rate`" v-model="form.rate" inputmode="numeric" autocomplete="off" placeholder="No limit" :aria-invalid="!!errors.rate" :aria-describedby="`${id}-rate-error`">
          <p :id="`${id}-rate-error`" class="field-error">{{ errors.rate }}</p>
        </div>
        <div class="field">
          <label :for="`${id}-days`">Days until it expires (optional)</label>
          <input :id="`${id}-days`" v-model="form.days" inputmode="numeric" autocomplete="off" placeholder="Never" :aria-invalid="!!errors.days" :aria-describedby="`${id}-days-error`">
          <p :id="`${id}-days-error`" class="field-error">{{ errors.days }}</p>
        </div>
      </div>
      </div>
      <section class="guide" aria-label="What comes next">
        <h3>What you need on the other device</h3>
        <ul>
          <li>Claude Code, Codex, opencode or another program that can use an MCP server or HTTP.</li>
          <li>A network connection to this server.</li>
          <li>A safe place for the token. It shows only once.</li>
        </ul>
        <p class="muted">After you press Create token, Forge shows the commands for that device with the token in them.</p>
      </section>
      </div>
      <p class="field-error" role="alert">{{ errors.server }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" :data-widest="'Creating...\nFailed'">Create token</button>
      </div>
    </form>
  </AppDialog>
</template>
