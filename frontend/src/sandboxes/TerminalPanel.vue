<script setup lang="ts">
import { ref } from 'vue'
import { useTerminal } from './useTerminal'

const props = defineProps<{ name: string }>()
const host = ref<HTMLElement>()
const { state, message, connect, type } = useTerminal(props.name, host)
/** Keys that a touch keyboard does not have. */
const KEYS = [['Esc', '\x1b'], ['Tab', '\t'], ['Ctrl+C', '\x03'], ['↑', '\x1b[A'], ['↓', '\x1b[B'], ['←', '\x1b[D'], ['→', '\x1b[C']] as const
</script>

<template>
  <div class="panel" data-theme="dark">
    <div ref="host" class="mono screen" />
    <div v-if="state !== 'open'" class="cover">
      <p v-if="state === 'connecting'" class="row" role="status"><span class="spinner" />Opening the terminal…</p>
      <template v-else>
        <p role="alert">{{ message }}</p>
        <button class="primary" type="button" @click="connect">Open again</button>
      </template>
    </div>
  </div>
  <div class="keys">
    <!-- Kept from taking the focus, so the touch keyboard stays. -->
    <button v-for="[label, text] in KEYS" :key="label" class="secondary" type="button" :disabled="state !== 'open'" @pointerdown.prevent @click="type(text)">{{ label }}</button>
  </div>
</template>

<style scoped>
.panel { position: relative; flex: 1; min-height: 0; padding: 8px; border: 1px solid var(--edge); border-radius: var(--radius); background: var(--bg); overflow: hidden; }
.screen { width: 100%; height: 100%; color: var(--text); background: var(--bg); }
.cover { position: absolute; inset: 0; z-index: 10; display: grid; place-content: center; justify-items: center; gap: 12px; padding: 16px; background: color-mix(in srgb, var(--bg) 85%, transparent); text-align: center; }
.keys { display: none; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 4px; margin-top: 8px; }
.keys button { min-height: 44px; padding-inline: 0; }
@media (pointer: coarse) { .keys { display: grid; } }
</style>
