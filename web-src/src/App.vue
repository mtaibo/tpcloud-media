<script setup>
import { computed, onMounted, ref } from 'vue'
import AlertHost from '@ui/AlertHost.vue'
import Segmented from '@ui/Segmented.vue'
import TabBar from '@ui/TabBar.vue'
import { api } from '@ui/api.js'
import { syncLang, t } from '@ui/i18n.js'
import Home from './Home.vue'
import Search from './Search.vue'
import Downloads from './Downloads.vue'
import Settings from './Settings.vue'
import { get } from './media.js'

const tabs = computed(() => [
  { id: 'home', value: 'home', label: t('Watch', 'Ver'), icon: 'film' },
  { id: 'search', value: 'search', label: t('Search', 'Buscar'), icon: 'magnifyingglass' },
  { id: 'downloads', value: 'downloads', label: t('Downloads', 'Descargas'), icon: 'download' },
  { id: 'settings', value: 'settings', label: t('Settings', 'Ajustes'), icon: 'gear' },
])
const initial = location.hash.slice(1)
const tab = ref(tabs.value.some(x => x.id === initial) ? initial : 'home')
const status = ref(null)
const phone = window.matchMedia('(max-width: 767px)')
const narrow = ref(phone.matches)
phone.addEventListener('change', e => { narrow.value = e.matches })

function go(id) {
  tab.value = id
  history.replaceState(null, '', `#${id}`)
  window.scrollTo({ top: 0 })
}

onMounted(async () => {
  api('/auth/passkey/me').then(syncLang).catch(() => {})
  status.value = await get('/status').catch(() => null)
})
</script>

<template>
  <main class="page media-page">
    <header class="page-header head">
      <a href="/" class="back footnote">{{ t('TPCloud', 'TPCloud') }}</a>
      <h1 class="large-title">Media</h1>
    </header>
    <div v-if="!narrow" class="tabs"><Segmented :model-value="tab" :options="tabs" @update:model-value="go" /></div>

    <Home v-if="tab === 'home'" :status="status" @search="go('search')" />
    <Search v-else-if="tab === 'search'" :status="status" />
    <Downloads v-else-if="tab === 'downloads'" />
    <Settings v-else :status="status" />
  </main>
  <TabBar v-if="narrow" :items="tabs" :active="tab" @select="go" />
  <AlertHost />
</template>

<style>
:root { --accent: var(--red); }
.media-page { max-width: calc(1180px + 2 * var(--gutter)); padding-bottom: calc(110px + env(safe-area-inset-bottom)); }
.head { padding-top: 22px; }
.head .back { color: var(--accent); }
.tabs { max-width: 520px; margin: 0 0 26px; }
.shelf-title { margin: 6px 4px 12px; }
</style>
