<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { APP } from '../app.config'
import { useData } from '../lib/data'
import { useOwners } from '../lib/owners'
import NewSandboxDialog from '../sandboxes/NewSandboxDialog.vue'
import SandboxView from '../sandboxes/SandboxView.vue'
import { STATES } from '../sandboxes/states'
import AlertBox from '../ui/AlertBox.vue'
import Icon from '../ui/Icon.vue'
import RetryButton from '../ui/RetryButton.vue'
import { press } from '../ui/usePress'

// A sandbox also stops by itself or through an agent.
const POLL_MS = 10_000
const route = useRoute()
const router = useRouter()
const { data: sandboxes, error, restart } = useData('sandboxes', POLL_MS)
const { data: health } = useData('health', POLL_MS)
const { ownerName } = useOwners()
const name = computed(() => String(route.params.name ?? ''))
const selected = computed(() => sandboxes.value?.find((one) => one.name === name.value))
const running = computed(() => sandboxes.value?.filter(({ state }) => state === 'running').length ?? 0)
const adding = ref(false)
const LIST_KEY = `${APP.key}.sandbox-list`
const collapsed = ref(localStorage.getItem(LIST_KEY) === 'collapsed')
const warned = computed(() => !!error.value || (!!health.value && !(health.value.docker && health.value.image)))

function toggle() {
  collapsed.value = !collapsed.value
  localStorage.setItem(LIST_KEY, collapsed.value ? 'collapsed' : 'expanded')
}

const reload = (event: MouseEvent) => press(event.currentTarget as HTMLElement, async () => {
  if (!await restart()) throw new Error('The list was not refreshed.')
}, { lazy: true, tip: 'Refreshed' })
</script>

<template>
  <div class="page split" :class="{ open: name, collapsed }">
    <h2 class="sr-only">Sandboxes</h2>
    <section class="panel split-list" aria-label="Sandboxes">
      <header class="split-head">
        <button class="icon-button list-toggle" type="button" :aria-label="collapsed ? 'Expand the list' : 'Collapse the list'" :title="collapsed ? 'Expand the list' : 'Collapse the list'" :aria-expanded="!collapsed" @click="toggle"><Icon name="sidebar" /></button>
        <h3 class="grow">Sandboxes</h3>
        <button class="icon-button" type="button" aria-label="Refresh" title="Refresh" @click="reload"><Icon name="refresh" /></button>
        <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="New sandbox" title="New sandbox" @click="adding = true"><Icon name="plus" /></button>
      </header>
      <div class="split-body list-body">
        <button v-if="warned" class="icon-button error list-warning" type="button" aria-label="Show the warning" title="Show the warning" @click="toggle"><Icon name="warning" /></button>
        <p v-if="error" class="error notice" role="alert">{{ error }} <RetryButton :retry="restart" /></p>
        <AlertBox v-else-if="health && !health.docker" class="notice" tone="warning">Docker is not reachable. Start Docker to use sandboxes.</AlertBox>
        <AlertBox v-else-if="health && !health.image" class="notice" tone="warning">The sandbox image is not built yet. <RouterLink to="/settings">Build it in Settings</RouterLink>.</AlertBox>
        <ul v-if="sandboxes?.length">
          <li v-for="one in sandboxes" :key="one.name">
            <RouterLink :to="`/sandboxes/${one.name}`" :aria-current="one.name === name ? 'page' : undefined" :aria-label="collapsed ? `${one.name}, ${STATES[one.state].label}` : undefined" :title="collapsed ? `${one.name}: ${STATES[one.state].label}` : undefined">
              <span class="short state" :class="STATES[one.state].tone" aria-hidden="true"><strong>{{ one.name.slice(0, 2) }}</strong></span>
              <span class="row spread"><strong>{{ one.name }}</strong><span class="state" :class="STATES[one.state].tone">{{ STATES[one.state].label }}</span></span>
              <span class="small muted">{{ ownerName(one.owner) }}</span>
            </RouterLink>
          </li>
        </ul>
        <div v-else-if="sandboxes" class="split-empty">
          <p>No sandboxes yet.</p>
          <button class="primary" type="button" aria-haspopup="dialog" @click="adding = true">New sandbox</button>
        </div>
        <div v-else-if="!error" class="loading"><div v-for="n in 6" :key="n" class="skeleton" /><p class="sr-only" role="status">Loading sandboxes…</p></div>
      </div>
    </section>
    <section class="panel split-detail" aria-label="Sandbox">
      <SandboxView v-if="selected" :key="name" :sandbox="selected" />
      <template v-else-if="name">
        <header class="split-head">
          <RouterLink class="icon-button split-back" to="/sandboxes" aria-label="Back to the list" title="Back to the list"><Icon name="chevron" /></RouterLink>
          <h3>{{ name }}</h3>
        </header>
        <p v-if="sandboxes" class="split-empty">This sandbox does not exist any more.</p>
        <p v-else-if="error" class="split-empty error">{{ error }}</p>
        <div v-else class="split-body loading"><div v-for="n in 5" :key="n" class="skeleton" /></div>
      </template>
      <div v-else class="split-empty"><Icon name="box" /><p>Choose a sandbox to see its details.</p><p v-if="sandboxes" class="small number">{{ running }} of {{ sandboxes.length }} running</p></div>
    </section>
    <NewSandboxDialog v-model:open="adding" @created="router.push(`/sandboxes/${$event.name}`)" />
  </div>
</template>

<style scoped>
.list-body { display: flex; flex-direction: column; }
.list-body > ul, .loading, .notice { margin-block-start: 12px; }
.loading { display: grid; gap: 8px; align-content: start; }
.skeleton { height: 62px; background: var(--hover); }
.list-toggle { margin-inline-start: -8px; }
.short, .list-warning { display: none; }
/* Narrower, the list and the sandbox are never side by side. */
@media (max-width: 899px) { .list-toggle { display: none; } }
@media (min-width: 900px) {
  .page.collapsed { grid-template-columns: 64px minmax(0, 1fr); }
  .collapsed .split-list .split-head { justify-content: center; padding-inline: 8px; }
  .collapsed .list-toggle { margin: 0; }
  .collapsed .split-list .split-head > :not(.list-toggle), .collapsed .split-list li > a > :not(.short), .collapsed .notice, .collapsed .split-list .split-empty { display: none; }
  .collapsed .split-list .split-body { padding-inline: 8px 0; }
  .collapsed .split-list li > a { justify-items: center; padding: 10px 0; }
  .collapsed .short { display: inline-flex; }
  .collapsed .short strong { color: var(--text); }
  .collapsed .list-warning { display: inline-grid; align-self: center; margin-block-start: 8px; flex: none; }
}
</style>
