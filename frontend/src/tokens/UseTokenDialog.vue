<script setup lang="ts">
import { useId } from 'vue'
import { forgeAddress, tokenSteps } from '../lib/setup'
import AppDialog from '../ui/AppDialog.vue'
import SetupSteps from '../ui/SetupSteps.vue'

defineProps<{ name: string }>()
const open = defineModel<boolean>('open', { required: true })
const id = useId()
const steps = tokenSteps(forgeAddress(location))
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" data-size="large">
    <h2 :id="`${id}-title`">Use the token {{ name }}</h2>
    <div class="dialog-body">
      <p>Write the token you saved in place of <code>&lt;token&gt;</code>. Forge cannot show it again. If it is lost, revoke it and create a new one.</p>
      <SetupSteps :steps="steps" />
    </div>
    <div class="dialog-actions"><button class="primary" type="button" autofocus @click="open = false">Done</button></div>
  </AppDialog>
</template>
