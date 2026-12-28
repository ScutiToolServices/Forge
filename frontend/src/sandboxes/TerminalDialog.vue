<script setup lang="ts">
import { defineAsyncComponent, useId } from 'vue'
import type { Sandbox } from '../api/api'
import AppDialog from '../ui/AppDialog.vue'

defineProps<{ sandbox: Sandbox }>()
const open = defineModel<boolean>('open', { required: true })
const id = useId()
// The terminal library is large, so it loads with the first terminal.
const TerminalPanel = defineAsyncComponent(() => import('./TerminalPanel.vue'))
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" data-size="xlarge">
    <h2 :id="`${id}-title`">Terminal of {{ sandbox.name }}</h2>
    <TerminalPanel v-if="open" :name="sandbox.name" />
    <div class="dialog-actions foot">
      <p class="small muted grow">Programs keep running when you close this.</p>
      <button class="secondary" type="button" @click="open = false">Close</button>
    </div>
  </AppDialog>
</template>

<style scoped>
.foot { align-items: center; margin-top: auto; padding-top: 12px; }
</style>
