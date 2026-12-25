<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Token } from '../api/api'
import { relative, when } from '../lib/format'
import Icon from '../ui/Icon.vue'
import NameCard from '../ui/NameCard.vue'
import UseTokenDialog from './UseTokenDialog.vue'

const props = defineProps<{ token: Token }>()
const emit = defineEmits<{ revoke: [] }>()
const explaining = ref(false)
const facts = computed<[string, string][]>(() => {
  const { created, last_used: used, rate, expires } = props.token
  const over = !!expires && expires <= Date.now() / 1000
  return [
    ['Created', when(created)],
    ['Last used', used ? relative(used) : 'Never'],
    [over ? 'Expired' : 'Expires', expires ? relative(expires) : 'Never'],
    ['Calls per minute', rate ? `At most ${rate.toLocaleString()}` : 'No limit'],
  ]
})
</script>

<template>
  <NameCard :name="token.name" action="Revoke" :facts="facts" @remove="emit('revoke')">
    <template #tools><button class="icon-button" type="button" aria-haspopup="dialog" :aria-label="`How to use ${token.name}`" title="How to use it" @click="explaining = true"><Icon name="terminal" /></button></template>
  </NameCard>
  <UseTokenDialog v-model:open="explaining" :name="token.name" />
</template>
