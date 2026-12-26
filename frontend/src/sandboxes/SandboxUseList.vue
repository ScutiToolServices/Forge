<script setup lang="ts">
import { computed } from 'vue'
import type { Sandbox, SandboxNow } from '../api/api'
import { size } from '../lib/format'
import { useLastHeight } from '../lib/last-size'

/** What the sandbox uses now. Empty places keep their room while the first answer is on its way. */
const props = defineProps<{ sandbox: Sandbox; now?: SandboxNow; error: string }>()
const { element, room } = useLastHeight(`use.${props.sandbox.name}`, () => !!props.now || !!props.error || props.sandbox.state !== 'running')
const LOW_DISK = .1
const low = computed(() => {
  const disk = props.now?.disk
  return !!disk && disk.free_mb < disk.total_mb * LOW_DISK
})
const resources = computed(() => {
  const { usage } = props.now ?? {}
  const { limits } = props.sandbox
  return [
    {
      label: 'CPU',
      value: usage && `${(usage.cpu_percent / 100).toLocaleString(undefined, { maximumFractionDigits: 2 })} of ${limits.cpus.toLocaleString()}`,
      used: usage && usage.cpu_percent / 100,
      max: limits.cpus,
    },
    {
      label: 'Memory',
      value: usage && `${size(usage.memory_mb)} of ${size(limits.memory_mb)}`,
      used: usage && usage.memory_mb,
      max: limits.memory_mb,
    },
    {
      label: 'Processes',
      value: usage && `${usage.processes.toLocaleString()} of ${limits.pids.toLocaleString()}`,
      used: usage && usage.processes,
      max: limits.pids,
    },
  ]
})
const storage = computed(() => {
  const disk = props.now?.disk
  const amount = (mb: number | null | undefined) => mb == null ? 'Unknown' : size(mb)
  return [
    ['Workspace', disk && amount(disk.workspace_mb)],
    ['Home folder', disk && amount(disk.home_mb)],
    ['Free on the server', disk && `${size(disk.free_mb)} of ${size(disk.total_mb)}`],
  ].map(([label, value]) => ({ label, value }))
})
</script>

<template>
  <section ref="element" class="use" :style="room" aria-label="Resource usage">
    <h4>
      Resource usage
      <span v-if="sandbox.state === 'running' && now?.disk">{{ now.disk.jobs.toLocaleString() }} running {{ now.disk.jobs === 1 ? 'job' : 'jobs' }}</span>
    </h4>
    <p v-if="sandbox.state !== 'running'" class="small muted">Start the sandbox to see what it uses.</p>
    <p v-else-if="error && !now" class="small error" role="alert">{{ error }}</p>
    <p v-else-if="now && !now.usage && !now.disk" class="small muted">Nothing to show at this moment.</p>
    <template v-else>
      <dl class="metrics">
        <div v-for="metric in resources" :key="metric.label">
          <dt>{{ metric.label }}</dt>
          <dd v-if="metric.value">{{ metric.value }}</dd>
          <dd v-else-if="now">Unknown</dd>
          <dd v-else><span class="skeleton-value wide" /></dd>
          <span v-if="!now" class="progress" aria-hidden="true" />
          <progress v-else-if="metric.used != null" class="progress" :aria-label="metric.label" :value="metric.used" :max="metric.max" />
        </div>
      </dl>
      <dl class="storage">
        <div v-for="{ label, value } in storage" :key="label!">
          <dt>{{ label }}</dt>
          <dd v-if="value" :class="{ low: low && label === 'Free on the server' }">{{ value }}</dd>
          <dd v-else-if="!now"><span class="skeleton-value wide" /></dd>
          <dd v-else>Unknown</dd>
        </div>
      </dl>
    </template>
    <p v-if="low" class="small low" role="status">The disk of the server is almost full.</p>
  </section>
</template>

<style scoped>
.use { display: grid; align-content: start; grid-template-columns: minmax(0, 1fr); gap: 14px; }
h4, p { margin: 0; }
h4 { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; font-size: 14px; font-weight: 650; }
h4 span { color: var(--positive); font-size: 12px; font-weight: 500; }
dl { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px 16px; margin: 0; }
.storage { padding-block: 12px; border-block: 1px solid var(--line); }
.metrics dd { font-size: 16px; letter-spacing: -.02em; }
.progress { display: block; height: 5px; margin-top: 7px; background: var(--free); --progress-fill: var(--accent); --progress-grow: 100%; animation: none; }
@container (max-width: 580px) {
  .metrics dd { font-size: 14px; }
}
@container (max-width: 420px) {
  dl { grid-template-columns: minmax(0, 1fr); }
  dl div { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: baseline; gap: 0 8px; }
  dd { text-align: end; }
  .progress { grid-column: 1 / -1; }
}
dt { color: var(--muted); font-size: 12px; }
dd { margin: 0; font-weight: 600; font-variant-numeric: tabular-nums; }
.low { color: var(--error); }
</style>
