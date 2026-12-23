import { ref } from 'vue'
import type { Api } from '../api/api'
import { ApiError } from '../api/http'
import { toast } from '../ui/toast'
import { refresh } from './data'

/** Outlives the page: a build goes on while another page is open. */
export const building = ref(false)
const POLL_MS = 3000

export async function buildImage(api: Api) {
  building.value = true
  try {
    await api.buildImage().catch((error) => followBuild(api, error))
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

/** ServiceHub's proxy gives up after 30 seconds, but the build goes on. */
async function followBuild(api: Api, error: unknown) {
  if (!(error instanceof ApiError && [502, 504].includes(error.status))) throw error
  let health
  do {
    await new Promise((done) => setTimeout(done, POLL_MS))
    health = await api.getHealth()
  } while (health.building)
  if (!health.image) throw new ApiError(error.message, 503)
}

function failure({ status, message }: ApiError) {
  if (status === 409) return 'The image is already being built.'
  // The shared route talks about a model here.
  if (status === 503) return 'The sandbox image could not be built. Check that Docker is running, then look in the service log.'
  return status === 0 ? `${message} The build may still be running.` : message
}
