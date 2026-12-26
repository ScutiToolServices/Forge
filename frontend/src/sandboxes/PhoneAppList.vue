<script setup lang="ts">
import { useApi } from '../api/api'
import type { Sandbox } from '../api/api'
import { usePoll } from '../lib/usePoll'
import AlertBox from '../ui/AlertBox.vue'
import RetryButton from '../ui/RetryButton.vue'
import PhoneAppCard from './PhoneAppCard.vue'

const props = defineProps<{ sandbox: Sandbox }>()
const api = useApi()
const { data: phone, error, restart } = usePoll(() => api.getPhone(props.sandbox.name), 3000)
</script>

<template>
  <div class="apps">
    <AlertBox v-if="!sandbox.network" tone="warning">This sandbox has no network, so Claude and Codex cannot connect. Change it under Limits and network.</AlertBox>
    <template v-else>
      <AlertBox v-if="sandbox.grants.length" tone="warning">Others can use this sandbox, and with it the accounts you sign in to here.</AlertBox>
      <p v-if="error" class="error" role="alert">{{ error }} <RetryButton :retry="restart" /></p>
      <PhoneAppCard v-for="app in (['claude', 'codex'] as const)" :key="app" :sandbox="sandbox.name" :app="app" :now="phone?.[app]" @changed="restart" />
    </template>
    <PhoneAppCard :sandbox="sandbox.name" app="bridge" :now="phone?.bridge" @changed="restart" />
  </div>
</template>

<style scoped>
.apps { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
</style>
