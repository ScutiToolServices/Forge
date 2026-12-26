import { createApp } from 'vue'
import '@fontsource-variable/inter'
import './styles/index.css'
import { apiKey } from './api/api'
import { forgeApi } from './api/forge'
import App from './App.vue'
import { forgeAddress } from './lib/setup'
import { trackIntent } from './lib/intent'
import { createAppRouter, sessionEnded } from './router'
import { trackPlaceholders } from './ui/placeholders'
import { trackPressFocus } from './ui/press-focus'
import { trackTheme } from './ui/theme'

async function claimDevice(token: string, encoded: string) {
  history.replaceState(null, '', location.pathname)
  const target = decodeURIComponent(encoded)
  const link = target === 'bridge' ? `http://${forgeAddress(location).host}:29654/web/` : target
  if (target !== 'bridge' && !/^https:\/\/claude\.ai\/code(?:[/?#]|$)/.test(target)) {
    throw new Error('Invalid link')
  }
  let browser = ''
  try {
    const key = 'forge.device'
    browser = localStorage.getItem(key) || Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
    localStorage.setItem(key, browser)
  } catch {
    // Private browsing can disallow storage.
  }
  const result = await fetch('forge/device', {
    method: 'POST',
    credentials: 'omit',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token, browser }),
    redirect: 'error',
  })
  if (!result.ok) throw new Error('Expired link')
  location.replace(link)
}

const device = location.hash.match(/^#device=([\w-]{32})&(.*)$/)
if (device) {
  document.documentElement.classList.remove('hydrating')
  const root = document.getElementById('app')!
  root.textContent = 'Opening device…'
  void claimDevice(device[1], device[2]).catch(() => {
    root.textContent = 'This link was used or expired. Request another code in Forge.'
  })
} else {
  const api = forgeApi(() => sessionEnded(router))
  const router = createAppRouter(api)

  trackTheme()
  trackPressFocus()
  trackPlaceholders()
  trackIntent(router, api)
  createApp(App).provide(apiKey, api).use(router).mount('#app')
}
