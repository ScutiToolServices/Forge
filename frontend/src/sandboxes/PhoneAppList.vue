<script setup lang="ts">
import { useApi } from '../api/api'
import type { Sandbox } from '../api/api'
import { forgeAddress } from '../lib/setup'
import { usePoll } from '../lib/usePoll'
import AlertBox from '../ui/AlertBox.vue'
import QrCode from '../ui/QrCode.vue'
import RetryButton from '../ui/RetryButton.vue'
import PhoneAppCard from './PhoneAppCard.vue'

const props = defineProps<{ sandbox: Sandbox }>()
const api = useApi()
const { data: phone, error, restart } = usePoll(() => api.getPhone(props.sandbox.name), 3000)
const bridge = `http://${forgeAddress(location).host}:29654`
</script>

<template>
  <div class="apps">
    <AlertBox v-if="!sandbox.network" tone="warning">This sandbox has no network, so Claude and Codex cannot connect. Change it under Limits and network.</AlertBox>
    <template v-else>
      <AlertBox v-if="sandbox.grants.length" tone="warning">Others can use this sandbox, and with it the accounts you sign in to here.</AlertBox>
      <p v-if="error" class="error" role="alert">{{ error }} <RetryButton :retry="restart" /></p>
      <PhoneAppCard v-for="app in (['claude', 'codex'] as const)" :key="app" :sandbox="sandbox.name" :app="app" :now="phone?.[app]" @changed="restart" />
    </template>
    <section class="bridge" aria-labelledby="phone-bridge">
      <header>
        <h3 id="phone-bridge" class="grow">ClaudeBridge</h3>
        <a class="secondary" :href="bridge" target="_blank" rel="noopener noreferrer">Open</a>
      </header>
      <div class="scan">
        <QrCode :text="bridge" label="QR code that opens ClaudeBridge" />
        <div>
          <p><strong class="wide">Scan this with the camera of your phone.</strong> It opens {{ bridge }}, at home or over your VPN. Then choose {{ sandbox.name }} with the folder button.</p>
          <p class="small muted">Needs the server version of ClaudeBridge on this server. If {{ sandbox.name }} is not in its list, add it there once under SSH connections.</p>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.apps { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
.bridge { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; padding: 12px; border: 1px solid var(--line); border-radius: var(--radius); overflow-wrap: anywhere; }
.scan { display: flex; align-items: center; gap: 16px; }
.scan > div { display: grid; gap: 8px; min-width: 0; }
@media (max-width: 767px) { .wide { display: none; } }
header { display: flex; align-items: center; gap: 12px; }
h3, p { margin: 0; }
</style>
