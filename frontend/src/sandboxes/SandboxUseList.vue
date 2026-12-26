<script setup lang="ts">
import { computed } from 'vue'
import type { Sandbox, SandboxNow } from '../api/api'
import { size } from '../lib/format'

/** What the sandbox uses now. Empty places keep their room while the first answer is on its way. */
const props = defineProps<{ sandbox: Sandbox; now?: SandboxNow; error: string }>()
const LOW_DISK = .1
const low = computed(() => {
  const disk = props.now?.disk
  return !!disk && disk.free_mb < disk.total_mb * LOW_DISK
})
const facts = computed(() => {
  const { usage, disk } = props.now ?? {}
  const { limits } = props.sandbox
  const amount = (mb: number | null | undefined) => mb == null ? 'Unknown' : size(mb)
  return [
    ['CPU', usage && `${(usage.cpu_percent / 100).toLocaleString(undefined, { maximumFractionDigits: 2 })} of ${limits.cpus.toLocaleString()}`],
    ['Memory', usage && `${size(usage.memory_mb)} of ${size(limits.memory_mb)}`],
    ['Processes', usage && `${usage.processes.toLocaleString()} of ${limits.pids.toLocaleString()}`],
    ['Running jobs', disk && disk.jobs.toLocaleString()],
    ['Workspace', disk && amount(disk.workspace_mb)],
    ['Home folder', disk && amount(disk.home_mb)],
    ['Free on the server', disk && `${size(disk.free_mb)} of ${size(disk.total_mb)}`],
  ].map(([label, value]) => ({ label, value }))
})
</script>

<template>
  <section class="use" aria-label="Use now">
    <h4>Use now</h4>
    <p v-if="sandbox.state !== 'running'" class="small muted">Start the sandbox to see what it uses.</p>
    <p v-else-if="error && !now" class="small error" role="alert">{{ error }}</p>
    <p v-else-if="now && !now.usage && !now.disk" class="small muted">Nothing to show at this moment.</p>
    <dl v-else>
      <div v-for="{ label, value } in facts" :key="label!">
        <dt>{{ label }}</dt>
        <dd v-if="value" :class="{ low: low && label === 'Free on the server' }">{{ value }}</dd>
        <dd v-else-if="!now"><span class="skeleton-value wide" /></dd>
        <dd v-else>Unknown</dd>
      </div>
    </dl>
    <p v-if="low" class="small low" role="status">The disk of the server is almost full.</p>
  </section>
</template>

<style scoped>
.use { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
h4, p { margin: 0; }
dl { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 160px), 1fr)); gap: 12px 24px; margin: 0; }
dt { color: var(--muted); font-size: 12px; }
dd { margin: 0; font-weight: 600; font-variant-numeric: tabular-nums; }
.low { color: var(--error); }
</style>
