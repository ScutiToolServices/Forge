<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { Sandbox } from '../api/api'
import { APP } from '../app.config'
import { useData } from '../lib/data'
import { lastSize, saveSize, useLastCount } from '../lib/last-size'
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
const expected = useLastCount('sandboxes', () => sandboxes.value?.length)
/** Stands in for the open sandbox until the list is here, so its view already has its shape. */
const waiting = computed<Sandbox | undefined>(() => !name.value || sandboxes.value || error.value ? undefined : {
  name: name.value, owner: '', created: 0, network: true, lan: true, limits: { cpus: 0, memory_mb: 0, pids: 0 }, idle_minutes: 0, mount: null, grants: [], backed_up: 0,
  state: lastSize(`running.${name.value}`, 1) ? 'running' : 'stopped',
})
watch(() => selected.value?.state, (state) => { if (state) saveSize(`running.${name.value}`, Number(state === 'running')) }, { immediate: true })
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
  <div class="page split" :class="{ open: name, narrow: collapsed }">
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
        <template v-else-if="!error">
          <ul class="waiting" aria-hidden="true">
            <li v-for="n in expected" :key="n">
              <a>
                <span class="short state"><strong><span class="skeleton-value" /></strong></span>
                <span class="row spread"><strong><span class="skeleton-value wide" /></strong><span class="state"><span class="skeleton-value" /></span></span>
                <span class="small muted"><span class="skeleton-value" /></span>
              </a>
            </li>
          </ul>
          <p class="sr-only" role="status">Loading sandboxes…</p>
        </template>
      </div>
    </section>
    <section class="panel split-detail" aria-label="Sandbox">
      <SandboxView v-if="selected ?? waiting" :key="name" :sandbox="(selected ?? waiting)!" :loading="!selected" />
      <template v-else-if="name">
        <header class="split-head">
          <RouterLink class="icon-button split-back" to="/sandboxes" aria-label="Back to the list" title="Back to the list"><Icon name="chevron" /></RouterLink>
          <h3>{{ name }}</h3>
        </header>
        <p v-if="sandboxes" class="split-empty">This sandbox does not exist any more.</p>
        <p v-else class="split-empty error">{{ error }}</p>
      </template>
      <div v-else class="split-empty"><Icon name="box" /><p>Choose a sandbox to see its details.</p><p v-if="sandboxes" class="small number">{{ running }} of {{ sandboxes.length }} running</p></div>
    </section>
    <NewSandboxDialog v-model:open="adding" @created="router.push(`/sandboxes/${$event.name}`)" />
  </div>
</template>

<style scoped>
.list-body { display: flex; flex-direction: column; }
.list-body > ul, .notice { margin-block-start: 12px; }
.waiting { pointer-events: none; }
.list-toggle { margin-inline-start: -8px; }
.short, .list-warning { display: none; }
/* Narrower, the list and the sandbox are never side by side. */
@media (max-width: 899px) { .list-toggle { display: none; } }
@media (min-width: 900px) {
  .page.narrow { grid-template-columns: 64px minmax(0, 1fr); }
  .narrow .split-list .split-head { justify-content: center; padding-inline: 8px; }
  .narrow .list-toggle { margin: 0; }
  .narrow .split-list .split-head > :not(.list-toggle), .narrow .split-list li > a > :not(.short), .narrow .notice, .narrow .split-list .split-empty { display: none; }
  .narrow .split-list .split-body { padding-inline: 8px 0; }
  .narrow .split-list li > a { justify-items: center; padding: 10px 0; }
  .narrow .short { display: inline-flex; }
  .narrow .short strong { color: var(--text); }
  .narrow .list-warning { display: inline-grid; align-self: center; margin-block-start: 8px; flex: none; }
}
</style>
