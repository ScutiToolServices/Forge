/** Everything that names the app. `key` prefixes what it saves in the browser. */
export const APP = { name: 'Forge', key: 'forge' }

export const HOME = '/sandboxes'

/** Sidebar on wide screens, bottom bar on phones. Icons are the `i-<name>` symbols in index.html. */
export const NAV = [
  { to: '/sandboxes', label: 'Sandboxes', icon: 'box' },
  { to: '/keys', label: 'SSH keys', icon: 'terminal' },
  { to: '/tokens', label: 'Tokens', icon: 'keys' },
  { to: '/settings', label: 'Settings', icon: 'gear' },
]
