import { ref } from 'vue'
import type { Api } from '../api/api'
import { ApiError } from '../api/http'
import { toast } from '../ui/toast'
import { refresh } from './data'

/** Outlives the page: a build goes on while another page is open. */
export const building = ref(false)

export async function buildImage(api: Api) {
  building.value = true
  try {
    await api.buildImage()
    toast('The sandbox image is ready.', 'positive')
  } catch (error) {
    // Anything else is a request that signing out stopped.
    if (error instanceof ApiError) toast(failure(error), 'error')
    throw error
  } finally {
    building.value = false
    refresh(api, 'health').catch(() => {}) // the page shows its own load error
  }
}

function failure({ status, message }: ApiError) {
  if (status === 409) return 'The image is already being built.'
  // The shared route talks about a model here.
  if (status === 503) return 'The sandbox image could not be built. Check that Docker is running, then look in the service log.'
  return status === 0 ? `${message} The build may still be running.` : message
}
