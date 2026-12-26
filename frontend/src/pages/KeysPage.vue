<script setup lang="ts">
import { ref } from 'vue'
import { useApi } from '../api/api'
import type { SshKey } from '../api/api'
import KeyCard from '../keys/KeyCard.vue'
import NewKeyDialog from '../keys/NewKeyDialog.vue'
import { change, useData } from '../lib/data'
import { useLastCount } from '../lib/last-size'
import { useOwners } from '../lib/owners'
import ConfirmDialog from '../ui/ConfirmDialog.vue'
import Icon from '../ui/Icon.vue'
import NameCard from '../ui/NameCard.vue'
import RetryButton from '../ui/RetryButton.vue'

const api = useApi()
const { data: keys, error, restart } = useData('keys')
const expected = useLastCount('keys', () => keys.value?.length)
const { ownerName } = useOwners()
const adding = ref(false)
const deleting = ref(false)
const target = ref<SshKey>()
function ask(key: SshKey) {
  target.value = key
  deleting.value = true
}
async function remove() {
  const { id } = target.value!
  await api.deleteKey(id)
  await change(api, 'keys', (all) => all.filter((key) => key.id !== id))
}
</script>

<template>
  <div class="page">
    <h2 class="sr-only">SSH keys</h2>
    <p class="muted">Connect with the sandbox name as the user name. A key opens every sandbox that its owner may use.</p>
    <p v-if="error" class="error" role="alert">{{ error }} <RetryButton :retry="restart" /></p>
    <div class="grid cards">
      <button class="new-tile" type="button" aria-haspopup="dialog" @click="adding = true">
        <span class="plus"><Icon name="plus" /></span><strong>New SSH key</strong><span class="small muted">One for each device.</span>
      </button>
      <KeyCard v-for="key in keys" :key="key.id" :ssh-key="key" :owner="ownerName(key.owner)" @remove="ask(key)" />
      <template v-if="!keys && !error"><NameCard v-for="n in expected" :key="n" loading name="" action="Delete" :facts="[['Owner', ''], ['Type', ''], ['Added', '']]" /><p class="sr-only" role="status">Loading SSH keys…</p></template>
    </div>
    <NewKeyDialog v-model:open="adding" />
    <ConfirmDialog v-model:open="deleting" title="Delete this SSH key?" action="Delete" :work="remove">“{{ target?.name }}” cannot connect any more after this.</ConfirmDialog>
  </div>
</template>

<style scoped>
.cards { grid-template-columns: repeat(auto-fill, minmax(min(100%, 320px), 1fr)); grid-auto-rows: minmax(152px, auto); }
</style>
