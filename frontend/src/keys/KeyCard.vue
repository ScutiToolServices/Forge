<script setup lang="ts">
import type { SshKey } from '../api/api'
import { when } from '../lib/format'
import NameCard from '../ui/NameCard.vue'

defineProps<{ sshKey: SshKey; owner: string }>()
const emit = defineEmits<{ remove: [] }>()
</script>

<template>
  <NameCard :name="sshKey.name" action="Delete" :facts="[['Owner', owner], ['Type', sshKey.public_key.split(' ')[0]], ['Added', when(sshKey.created)]]" @remove="emit('remove')" />
</template>
