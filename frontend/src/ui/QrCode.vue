<script setup lang="ts">
import { computed } from 'vue'
import { encode } from 'uqr'

/** A link as a code for the camera of a phone. Hidden on a phone, where the link itself is enough. */
const props = defineProps<{ text: string; label: string }>()
const code = computed(() => encode(props.text, { border: 4 }))
const path = computed(() => code.value.data.flatMap((row, y) => row.map((dark, x) => dark ? `M${x} ${y}h1v1h-1z` : '')).join(''))
</script>

<template>
  <svg class="qr" role="img" :aria-label="label" :viewBox="`0 0 ${code.size} ${code.size}`" shape-rendering="crispEdges"><path :d="path" /></svg>
</template>

<style scoped>
/* Cameras need dark on light, also in dark mode. */
.qr { flex: none; width: 168px; height: 168px; border-radius: var(--radius); background: #fff; fill: #111; }
@media (max-width: 767px) { .qr { display: none; } }
</style>
