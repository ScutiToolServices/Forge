<script setup lang="ts">
import { computed, useId } from 'vue'
import type { Sandbox } from '../api/api'
import { connectSteps, forgeAddress } from '../lib/setup'
import AppDialog from '../ui/AppDialog.vue'
import SetupSteps from '../ui/SetupSteps.vue'

const props = defineProps<{ sandbox: Sandbox }>()
const open = defineModel<boolean>('open', { required: true })
const id = useId()
const steps = computed(() => connectSteps(forgeAddress(location), props.sandbox))
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" data-size="large">
    <h2 :id="`${id}-title`">Connect to {{ sandbox.name }}</h2>
    <div class="dialog-body"><SetupSteps :steps="steps" /></div>
    <div class="dialog-actions"><button class="primary" type="button" autofocus @click="open = false">Done</button></div>
  </AppDialog>
</template>
