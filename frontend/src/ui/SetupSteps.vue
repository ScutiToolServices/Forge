<script setup lang="ts">
import { forgeAddress, isLocal } from '../lib/setup'
import type { SetupStep } from '../lib/setup'
import AlertBox from './AlertBox.vue'
import CodeBlock from './CodeBlock.vue'

/** Numbered things to do outside this page, each with the device it is done on. */
defineProps<{ steps: SetupStep[] }>()
const local = isLocal(forgeAddress(location))
</script>

<template>
  <div class="setup">
    <AlertBox v-if="local && steps.some(({ code }) => code?.includes('localhost') || code?.includes('127.0.0.1'))" tone="warning">This page is open as localhost. On another device, replace localhost with the name or IP address of the Forge server.</AlertBox>
    <ol>
      <li v-for="step in steps" :key="step.title">
        <h4>{{ step.title }}</h4>
        <p class="small muted">{{ step.where }}</p>
        <p>{{ step.text }}</p>
        <CodeBlock v-if="step.code" :text="step.code" :label="`Copy: ${step.title}`" tabindex="0" />
        <p v-if="step.note" class="small muted">{{ step.note }}</p>
      </li>
    </ol>
  </div>
</template>

<style scoped>
.setup { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; align-content: start; min-width: 0; }
ol { display: grid; grid-template-columns: minmax(0, 1fr); gap: 20px; margin: 0; padding: 0; list-style: none; counter-reset: step; }
li { display: grid; grid-template-columns: minmax(0, 1fr); gap: 6px; padding-inline-start: 36px; position: relative; counter-increment: step; overflow-wrap: anywhere; }
li::before { content: counter(step); position: absolute; inset: 0 auto auto 0; display: grid; place-items: center; width: 24px; height: 24px; border-radius: 50%; background: var(--hover); font-size: 12px; font-weight: 650; }
h4, p { margin: 0; }
h4 { font-size: 14px; line-height: 24px; }
</style>
