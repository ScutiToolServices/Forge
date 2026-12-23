import type { Api } from './api'

/** What `useData` can load. Pages that name the same data share it. */
export const QUERIES = {
  sandboxes: (api: Api) => api.listSandboxes(),
  keys: (api: Api) => api.listKeys(),
  tokens: (api: Api) => api.listTokens(),
  settings: (api: Api) => api.getSettings(),
  health: (api: Api) => api.getHealth(),
}
