// What every view shares: the API under /media/api, and opening Jellyfin's own player signed in as
// this person (its web app keeps who's signed in in localStorage, on this same origin).
import { api } from '@ui/api.js'

export const BASE = '/media'
export const get = path => api(`${BASE}/api${path}`)
export const post = (path, body) => api(`${BASE}/api${path}`, { method: 'POST', body })

export async function openPlayer(itemId) {
  const s = await get('/jellyfin/session')
  const address = `${location.origin}${BASE}/jellyfin`
  const credentials = {
    Servers: [{
      Id: s.server_id,
      Name: 'TPCloud',
      ManualAddress: address,
      LocalAddress: address,
      LastConnectionMode: 2,
      DateLastAccessed: Date.now(),
      UserId: s.user_id,
      AccessToken: s.token,
      manualAddressOnly: true,
    }],
  }
  try {
    localStorage.setItem('jellyfin_credentials', JSON.stringify(credentials))
  } catch { /* private mode: Jellyfin asks to sign in instead */ }
  const hash = itemId ? `#/details?id=${itemId}&serverId=${s.server_id}` : '#/home'
  location.href = `${BASE}/jellyfin/web/${hash}`
}

export function bytes(n) {
  if (!n) return '0 GB'
  return n >= 1e12 ? `${(n / 1e12).toFixed(1)} TB` : `${Math.round(n / 1e9)} GB`
}
