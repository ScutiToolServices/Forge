<script setup lang="ts">
import { useId } from 'vue'
import type { Sandbox } from '../api/api'
import AppDialog from '../ui/AppDialog.vue'
import PhoneAppList from './PhoneAppList.vue'

defineProps<{ sandbox: Sandbox }>()
const open = defineModel<boolean>('open', { required: true })
const id = useId()
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" data-size="medium">
    <h2 :id="`${id}-title`">Use {{ sandbox.name }} on all your devices</h2>
    <div class="dialog-body"><PhoneAppList v-if="open" :sandbox="sandbox" /></div>
    <div class="dialog-actions"><button class="primary" type="button" autofocus @click="open = false">Close</button></div>
  </AppDialog>
</template>
