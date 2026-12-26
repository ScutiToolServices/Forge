<script setup lang="ts">
import Icon from './Icon.vue'

/** One key or token: its name, two or more facts and a button that removes it. While loading, only the labels of its facts. */
defineProps<{ name: string; facts: [label: string, value: string][]; action: string; loading?: boolean }>()
const emit = defineEmits<{ remove: [] }>()
</script>

<template>
  <article class="card" :aria-hidden="loading || undefined">
    <header>
      <span class="initial" aria-hidden="true">{{ [...name][0]?.toUpperCase() }}</span>
      <h3 class="grow" :title="name"><span v-if="loading" class="skeleton-value wide" /><template v-else>{{ name }}</template></h3>
      <slot name="tools" />
      <button class="icon-button error" type="button" aria-haspopup="dialog" :aria-label="`${action} ${name}`" :title="action" :disabled="loading" @click="emit('remove')"><Icon name="trash" /></button>
    </header>
    <dl>
      <div v-for="[label, value] in facts" :key="label"><dt>{{ label }}</dt><dd><span v-if="loading" class="skeleton-value wide" /><template v-else>{{ value }}</template></dd></div>
    </dl>
  </article>
</template>

<style scoped>
.card { display: grid; gap: 16px; align-content: space-between; min-width: 0; padding: 16px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface); transition: border-color .15s; }
.card:hover { border-color: var(--edge); }
header { display: flex; align-items: center; gap: 12px; min-width: 0; }
.initial { display: grid; place-items: center; width: 40px; height: 40px; flex: none; border-radius: var(--radius); background: var(--hover); font-size: 17px; font-weight: 650; }
h3 { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 15px; }
dl { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 0; }
dt { color: var(--muted); font-size: 12px; }
dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
</style>
