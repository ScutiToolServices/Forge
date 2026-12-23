<script setup lang="ts">
import { reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Sandbox } from '../api/api'
import { refresh } from '../lib/data'
import { errorText } from '../lib/format'
import { saveFile } from '../lib/save-file'
import AppDialog from '../ui/AppDialog.vue'
import FileAttach from '../ui/FileAttach.vue'
import { toast } from '../ui/toast'
import { press } from '../ui/usePress'

/** The server's limit, packed and unpacked. */
const MAX_MB = 200
const props = defineProps<{ sandbox: Sandbox; upload: boolean }>()
const open = defineModel<boolean>('open', { required: true })
const api = useApi()
const id = useId()
const form = reactive({ files: [] as File[], folder: '' })
const errors = reactive({ files: '', server: '' })
const busy = ref(false)
const submit = ref<HTMLButtonElement>()
watch(open, (now) => {
  if (!now) return
  Object.assign(form, { files: [], folder: '' })
  Object.assign(errors, { files: '', server: '' })
})
watch(() => form.files, () => { errors.files = '' })

async function move() {
  if (busy.value) return
  errors.files = props.upload && !form.files.length ? 'Choose a ZIP file.' : ''
  errors.server = ''
  if (errors.files) return
  busy.value = true
  const { name } = props.sandbox
  const folder = form.folder.trim() || '.'
  const result = await press(submit.value!, async () => {
    if (props.upload) {
      const count = await api.uploadZip(name, folder, form.files[0])
      toast(`${count.toLocaleString()} ${count === 1 ? 'file' : 'files'} written to ${name}.`, 'positive')
    } else saveFile(await api.downloadZip(name, folder), `${name}.zip`)
    refresh(api, 'sandboxes').catch(() => {}) // it may have started; the page shows its own load error
    open.value = false
  }, { lazy: true, loading: props.upload ? 'Uploading' : 'Packing', done: 'Done' })
  if (result && !result.ok) errors.server = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!busy">
    <form novalidate @submit.prevent="move">
      <h2 :id="`${id}-title`">{{ upload ? 'Upload a ZIP file' : 'Download as ZIP' }}</h2>
      <div v-if="upload" class="field">
        <FileAttach v-model="form.files" label="Choose a ZIP file" accept=".zip" :max="1" :max-size="MAX_MB" />
        <p class="hint">It is unpacked and replaces files with the same name. Secret files such as <code>.env</code>, <code>node_modules</code> and <code>.venv</code> are left out.</p>
        <p class="field-error" role="alert">{{ errors.files }}</p>
      </div>
      <div class="field">
        <label :for="`${id}-folder`">Folder in the workspace (optional)</label>
        <input :id="`${id}-folder`" v-model="form.folder" :autofocus="!upload" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="The whole workspace" :disabled="busy" :aria-describedby="`${id}-folder-hint`">
        <p :id="`${id}-folder-hint`" class="hint">At most {{ MAX_MB }} MB. A stopped sandbox starts first.</p>
      </div>
      <p class="field-error" role="alert">{{ errors.server }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" :data-widest="'Uploading...\nPacking...\nFailed'">{{ upload ? 'Upload' : 'Download' }}</button>
      </div>
    </form>
  </AppDialog>
</template>
