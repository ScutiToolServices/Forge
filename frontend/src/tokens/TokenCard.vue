<script setup lang="ts">
import { computed } from 'vue'
import type { Token } from '../api/api'
import { relative, when } from '../lib/format'
import NameCard from '../ui/NameCard.vue'

const props = defineProps<{ token: Token }>()
const emit = defineEmits<{ revoke: [] }>()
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
  <NameCard :name="token.name" action="Revoke" :facts="facts" @remove="emit('revoke')" />
</template>
