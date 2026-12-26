<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Sandbox } from '../api/api'
import { change } from '../lib/data'
import { errorText } from '../lib/format'
import { useOwners } from '../lib/owners'
import AppDialog from '../ui/AppDialog.vue'
import { press } from '../ui/usePress'

const props = defineProps<{ sandbox: Sandbox }>()
const open = defineModel<boolean>('open', { required: true })
const api = useApi()
const { options, ownerName } = useOwners()
const id = useId()
const chosen = ref<string[]>([])
const error = ref('')
const busy = ref(false)
const submit = ref<HTMLButtonElement>()
/** With the revoked tokens that are still on the list, so they can go. */
const tokens = computed(() => [...new Set([...options.value.map(({ value }) => value), ...props.sandbox.grants])]
  .filter((one) => one !== 'admin' && one !== props.sandbox.owner))
watch(open, (now) => {
  if (!now) return
  chosen.value = [...props.sandbox.grants]
  error.value = ''
})

async function save() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  const result = await press(submit.value!, async () => {
    const { name, grants } = await api.shareSandbox(props.sandbox.name, chosen.value)
    await change(api, 'sandboxes', (all) => all.map((one) => one.name === name ? { ...one, grants } : one))
    open.value = false
  }, { lazy: true, loading: 'Saving', done: 'Saved' })
  if (result && !result.ok) error.value = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!busy" data-size="medium">
    <form novalidate @submit.prevent="save">
      <h2 :id="`${id}-title`">Share {{ sandbox.name }}</h2>
      <div class="dialog-body">
        <p class="muted">These tokens and their SSH keys can use this sandbox and change its files. Only its owner, {{ ownerName(sandbox.owner) }}, and Admin can delete it.</p>
        <label v-for="token in tokens" :key="token" class="switch"><span>{{ ownerName(token) }}</span><input v-model="chosen" type="checkbox" role="switch" :value="token" :disabled="busy"></label>
        <p v-if="!tokens.length">There is no other token yet. Create one on the Tokens page.</p>
      </div>
      <p class="field-error" role="alert">{{ error }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" autofocus :disabled="!tokens.length" :data-widest="'Saving...\nFailed'">Save</button>
      </div>
    </form>
  </AppDialog>
</template>

<style scoped>
.dialog-actions { margin-top: 8px; }
</style>
