<script setup>
import { computed, onMounted, ref } from 'vue'
import AlertHost from '@ui/AlertHost.vue'
import AppSidebar from '@ui/AppSidebar.vue'
import Icon from '@ui/Icon.vue'
import Spinner from '@ui/Spinner.vue'
import TabBar from '@ui/TabBar.vue'
import { api, signOut } from '@ui/api.js'
import { syncLang, t } from '@ui/i18n.js'
import MediaIcon from './MediaIcon.vue'
import Archive from './Archive.vue'
import ArchiveSheet from './ArchiveSheet.vue'
import Home from './Home.vue'
import Library from './Library.vue'
import Discover from './Discover.vue'
import Search from './Search.vue'
import Downloads from './Downloads.vue'
import Settings from './Settings.vue'
import ItemSheet from './ItemSheet.vue'
import Player from './Player.vue'
import { bytes, get } from './media.js'

const VALID_TABS = new Set(['home', 'movies', 'series', 'archive', 'discover', 'search', 'downloads', 'settings'])
const initial = location.hash.slice(1)
const tab = ref(VALID_TABS.has(initial) ? initial : 'home')

const user = ref(null)
const status = ref(null)
const ready = ref(false)
const refreshKey = ref(0)

// Detail sheet (series episodes or movie info) and fullscreen integrated player.
const sheetItem = ref(null)
const justFinished = ref(false)
const archivedItem = ref(null) // one that's only in the archive
const playerState = ref(null) // { item, restart }

const librarySections = computed(() => [
  { id: 'home', label: t('Home', 'Inicio'), icon: 'house', kind: 'ui' },
  { id: 'movies', label: t('Films', 'Películas'), icon: 'film', kind: 'ui' },
  { id: 'series', label: t('Series', 'Series'), icon: 'tv', kind: 'media' },
  { id: 'archive', label: t('Archive', 'Archivo'), icon: 'tray', kind: 'ui' },
])

const discoverSections = computed(() => [
  { id: 'discover', label: t('Explore', 'Explorar'), icon: 'compass', kind: 'media' },
  { id: 'search', label: t('Search', 'Buscar'), icon: 'magnifyingglass', kind: 'ui' },
  { id: 'downloads', label: t('Downloads', 'Descargas'), icon: 'download', kind: 'ui', badge: status.value?.downloads_count || 0 },
])

const mobileTabs = computed(() => [
  { id: 'home', label: t('Home', 'Inicio'), icon: 'house' },
  { id: 'discover', label: t('Explore', 'Explorar'), icon: 'flame' },
  { id: 'search', label: t('Search', 'Buscar'), icon: 'magnifyingglass' },
  { id: 'downloads', label: t('Downloads', 'Descargas'), icon: 'download', dot: (status.value?.downloads_count || 0) > 0 },
  { id: 'settings', label: t('Settings', 'Ajustes'), icon: 'gear' },
])

const mobileActive = computed(() => (['movies', 'series', 'archive'].includes(tab.value) ? 'home' : tab.value))

const usedPct = computed(() => {
  const d = status.value?.disk
  if (!d || !d.total) return 0
  return Math.round(((d.total - d.free) / d.total) * 100)
})

function go(id) {
  if (!VALID_TABS.has(id)) return
  tab.value = id
  history.replaceState(null, '', `#${id}`)
  const main = document.querySelector('.media-main')
  if (main) main.scrollTo({ top: 0 })
}

function playItem(item, { restart = false } = {}) {
  sheetItem.value = null
  playerState.value = { item, restart }
}

function openInfo(item) {
  justFinished.value = false
  sheetItem.value = item
}

function openArchived(item) {
  if (item.installed) openInfo(item)
  else archivedItem.value = item
}

function onPlayerClose(stoppedPromise, finished) {
  const watched = playerState.value?.item
  playerState.value = null
  const refresh = () => {
    if (finished && watched?.kind === 'movie') {
      justFinished.value = true
      sheetItem.value = watched
    }
    refreshKey.value++
    refreshStatus()
  }
  if (stoppedPromise && typeof stoppedPromise.finally === 'function') {
    Promise.race([stoppedPromise, new Promise(r => setTimeout(r, 1500))]).finally(refresh)
  } else {
    refresh()
  }
}

function onLibraryChanged() {
  refreshKey.value++
  refreshStatus()
}

async function refreshStatus() {
  status.value = await get('/status').catch(() => status.value)
}

onMounted(async () => {
  try {
    user.value = await api('/auth/passkey/me')
    syncLang(user.value)
  } catch {
    return
  }
  ready.value = true
  refreshStatus()
})
</script>

<template>
  <div v-if="ready" class="shell">
    <AppSidebar
      title="TPMedia"
      brand-icon="film"
      brand-gradient="linear-gradient(180deg, #ff6961, #ff3b30)"
      :user="user"
      :on-sign-out="signOut"
    >
      <div class="sb-group"><span>{{ t('Library', 'Biblioteca') }}</span></div>
      <button
        v-for="s in librarySections"
        :key="s.id"
        type="button"
        class="sb-item"
        :class="{ active: tab === s.id }"
        @click="go(s.id)"
      >
        <Icon v-if="s.kind === 'ui'" :name="s.icon" :size="18" :weight="1.9" class="sb-icon" />
        <MediaIcon v-else :name="s.icon" :size="18" :weight="1.9" class="sb-icon" />
        <span class="sb-label">{{ s.label }}</span>
      </button>

      <div class="sb-group"><span>{{ t('Discover', 'Descubrir') }}</span></div>
      <button
        v-for="s in discoverSections"
        :key="s.id"
        type="button"
        class="sb-item"
        :class="{ active: tab === s.id }"
        @click="go(s.id)"
      >
        <Icon v-if="s.kind === 'ui'" :name="s.icon" :size="18" :weight="1.9" class="sb-icon" />
        <MediaIcon v-else :name="s.icon" :size="18" :weight="1.9" class="sb-icon" />
        <span class="sb-label">{{ s.label }}</span>
        <span v-if="s.badge" class="sb-badge">{{ s.badge }}</span>
      </button>

      <div class="sb-group"><span>{{ t('Settings', 'Ajustes') }}</span></div>
      <button
        type="button"
        class="sb-item"
        :class="{ active: tab === 'settings' }"
        @click="go('settings')"
      >
        <Icon name="gear" :size="18" :weight="1.9" class="sb-icon" />
        <span class="sb-label">{{ t('Devices & settings', 'Dispositivos y ajustes') }}</span>
      </button>

      <template #footer>
        <div v-if="status?.disk" class="sb-storage">
          <div class="sb-meter"><i :style="{ width: `${usedPct}%` }" :class="{ full: usedPct > 90 }" /></div>
          <p>{{ t(`${bytes(status.disk.free)} available of ${bytes(status.disk.total)}`, `${bytes(status.disk.free)} libres de ${bytes(status.disk.total)}`) }}</p>
        </div>
      </template>
    </AppSidebar>

    <main class="media-main">
      <div class="media-content">
        <Home
          v-if="tab === 'home'"
          :refresh="refreshKey"
          @navigate="go"
          @play="playItem"
          @info="openInfo"
          @archive="openArchived"
        />
        <Archive
          v-else-if="tab === 'archive'"
          :refresh="refreshKey"
          @open="openArchived"
          @search="go('search')"
        />
        <Library
          v-else-if="tab === 'movies' || tab === 'series'"
          :key="tab"
          :kind="tab === 'movies' ? 'movie' : 'series'"
          :refresh="refreshKey"
          @search="go('search')"
          @play="playItem"
          @info="openInfo"
        />
        <Discover
          v-else-if="tab === 'discover'"
          :status="status"
          @play="playItem"
          @info="openInfo"
          @open-settings="go('settings')"
          @requested="refreshStatus"
          @archived="refreshKey++"
        />
        <Search
          v-else-if="tab === 'search'"
          :status="status"
          @play="playItem"
          @info="openInfo"
          @open-settings="go('settings')"
          @requested="refreshStatus"
          @archived="refreshKey++"
        />
        <Downloads
          v-else-if="tab === 'downloads'"
          @count="n => { if (status) status.downloads_count = n }"
        />
        <Settings
          v-else
          :status="status"
          @updated="refreshStatus"
        />
      </div>
    </main>

    <TabBar :items="mobileTabs" :active="mobileActive" @select="go" />
  </div>
  <div v-else class="splash"><Spinner :size="26" /></div>

  <ItemSheet
    :item="sheetItem"
    :admin="Boolean(status?.admin)"
    :finished="justFinished"
    @close="sheetItem = null"
    @play="playItem"
    @changed="onLibraryChanged"
  />

  <ArchiveSheet
    :item="archivedItem"
    @close="archivedItem = null"
    @changed="onLibraryChanged"
    @requested="refreshStatus"
  />

  <Player
    v-if="playerState"
    :item="playerState.item"
    :restart="playerState.restart"
    @close="onPlayerClose"
    @play="playItem"
  />

  <AlertHost />
</template>

<style>
:root { --accent: var(--red); }
html, body, #app { height: 100%; }
html, body { overflow: hidden; overscroll-behavior: none; background: var(--bg); }
</style>

<style scoped>
.shell {
  display: flex;
  height: 100dvh;
  overflow: hidden;
  background: var(--bg);
}
.media-main {
  flex: 1;
  min-width: 0;
  height: 100dvh;
  overflow-y: auto;
  overscroll-behavior: none;
}
.media-content {
  width: 100%;
  max-width: 1240px;
  margin: 0 auto;
  padding: calc(28px + env(safe-area-inset-top)) 28px calc(48px + env(safe-area-inset-bottom));
}
.splash {
  height: 100dvh;
  display: grid;
  place-items: center;
}
@media (max-width: 767px) {
  .media-content {
    padding: calc(18px + env(safe-area-inset-top)) var(--gutter) calc(110px + env(safe-area-inset-bottom));
  }
}
</style>
