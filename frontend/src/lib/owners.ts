import { computed } from 'vue'
import { useData } from './data'

/** Sandboxes and SSH keys belong to "admin" or to a token; people know a token by its name. */
export function useOwners() {
  const { data: tokens } = useData('tokens')
  const options = computed(() => [
    { value: 'admin', label: 'Admin' },
    ...(tokens.value ?? []).map(({ id, name }) => ({ value: id, label: name, group: 'tokens' })),
  ])
  function ownerName(id: string) {
    const known = options.value.find(({ value }) => value === id)
    return known?.label ?? (tokens.value ? `Revoked token ${id}` : id)
  }
  return { options, ownerName }
}
