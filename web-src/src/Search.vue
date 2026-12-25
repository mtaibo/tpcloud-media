<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import Icon from '@ui/Icon.vue'
import Spinner from '@ui/Spinner.vue'
import { toast } from '@ui/dialog.js'
import { t } from '@ui/i18n.js'
import DiscoverSheet from './DiscoverSheet.vue'
import { get } from './media.js'

defineProps({ status: { type: Object, default: null } })
const emit = defineEmits(['play', 'info', 'open-settings', 'requested', 'archived'])

const q = ref(sessionStorage.getItem('media-q') || '')
const kindFilter = ref('all') // all | movie | series
const results = ref([])
const searching = ref(false)
const picked = ref(null)
const field = ref(null)
let timer = null
let seq = 0

async function run() {
  const term = q.value.trim()
  sessionStorage.setItem('media-q', term)
  if (term.length < 2) { results.value = []; return }
  const mine = ++seq
  searching.value = true
  try {
    const r = await get(`/search?q=${encodeURIComponent(term)}`)
    if (mine === seq) results.value = r.results
  } catch (e) {
    if (mine === seq) toast(e.message, 'warning')
  } finally {
    if (mine === seq) searching.value = false
  }
}
watch(q, () => { clearTimeout(timer); timer = setTimeout(run, 380) })
onMounted(() => { field.value?.focus(); if (q.value) run() })

const shown = computed(() => (
  kindFilter.value === 'all' ? results.value : results.value.filter(r => r.kind === kindFilter.value)
))

const label = r => ({
  available: t('In library', 'En tu biblioteca'),
  downloading: t('Downloading', 'Descargando'),
  requested: t('Requested', 'Pedida'),
}[r.state] || '')
</script>

<template>
  <header class="view-head">
    <h1 class="large-title">{{ t('Search', 'Buscar') }}</h1>
  </header>

  <div class="search-row">
    <div class="search-bar">
      <Icon name="magnifyingglass" :size="18" class="glass-icon" />
      <input
        ref="field"
        v-model="q"
        type="search"
        :placeholder="t('Films and series to watch or request', 'Películas y series para ver o pedir')"
        autocomplete="off"
        enterkeyhint="search"
        @keydown.enter="run"
      />
      <Spinner v-if="searching" :size="16" />
      <button v-else-if="q" type="button" class="clear-btn" :aria-label="t('Clear', 'Limpiar')" @click="q = ''">
        <Icon name="xmark" :size="13" :weight="2.6" />
      </button>
    </div>

    <div v-if="results.length" class="filter-pills">
      <button type="button" :class="{ on: kindFilter === 'all' }" @click="kindFilter = 'all'">{{ t('All', 'Todo') }}</button>
      <button type="button" :class="{ on: kindFilter === 'movie' }" @click="kindFilter = 'movie'">{{ t('Films', 'Películas') }}</button>
      <button type="button" :class="{ on: kindFilter === 'series' }" @click="kindFilter = 'series'">{{ t('Series', 'Series') }}</button>
    </div>
  </div>

  <p v-if="status && status.admin && status.indexers === 0" class="footnote warning">
    <Icon name="warning" :size="15" />
    <span>{{ t('No indexers configured yet: requested titles won’t download until you add one in Settings → Advanced.', 'Aún no hay indexadores configurados: lo que pidas no se descargará hasta añadir alguno en Ajustes → Avanzado.') }}</span>
    <button type="button" class="link-btn" @click="emit('open-settings')">{{ t('Go to Settings', 'Ir a Ajustes') }}</button>
  </p>

  <div v-if="shown.length" class="grid">
    <div
      v-for="r in shown"
      :key="r.kind + r.id"
      class="result"
      role="button"
      tabindex="0"
      @click="picked = r"
      @keydown.enter.prevent="picked = r"
    >
      <div class="art">
        <img v-if="r.poster" :src="r.poster" :alt="r.title" loading="lazy" decoding="async" />
        <Icon v-else name="film" :size="32" class="none" />
        <span v-if="r.rating" class="rating-pill caption">★ {{ r.rating }}</span>
        <span v-if="r.state" class="tag caption" :class="r.state">{{ label(r) }}</span>
      </div>
      <span class="subheadline name">{{ r.title }}</span>
      <span class="footnote secondary">
        <template v-if="r.year">{{ r.year }} · </template>{{ r.kind === 'movie' ? t('Film', 'Película') : t('Series', 'Serie') }}
      </span>
    </div>
  </div>

  <div v-else-if="q.trim().length >= 2 && !searching" class="empty">
    <Icon name="magnifyingglass" :size="40" class="empty-icon" />
    <h3>{{ t('Nothing found', 'Nada encontrado') }}</h3>
  </div>

  <div v-else-if="!q.trim()" class="empty">
    <Icon name="magnifyingglass" :size="42" class="empty-icon" />
    <h3>{{ t('Find something to watch', 'Busca algo para ver') }}</h3>
    <p>{{ t('Search any film or series, see if it’s on your indexers or streaming platforms, and request it in one tap.', 'Busca cualquier película o serie, comprueba si está en tus indexadores o plataformas y pídela en un clic.') }}</p>
  </div>

  <DiscoverSheet
    :item="picked"
    @close="picked = null"
    @play="emit('play', $event)"
    @info="emit('info', $event)"
    @requested="emit('requested', $event)"
    @archived="emit('archived')"
    @open-settings="emit('open-settings')"
  />
</template>

<style scoped>
.view-head { margin-bottom: 18px; }
.search-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-bottom: 20px;
}
.search-bar {
  flex: 1;
  min-width: 240px;
  max-width: 560px;
  display: flex;
  align-items: center;
  gap: 8px;
  height: 42px;
  padding: 0 12px;
  border-radius: 12px;
  background: var(--fill-3);
  color: var(--label-2);
}
.search-bar input { flex: 1; min-width: 0; border: 0; outline: 0; background: none; font-size: 16px; color: var(--label); }
.search-bar input::placeholder { color: var(--label-3); }
.search-bar input::-webkit-search-cancel-button { display: none; }
.clear-btn {
  width: 20px;
  height: 20px;
  display: grid;
  place-items: center;
  border-radius: 50%;
  background: var(--fill);
  color: var(--label-2);
}

.filter-pills {
  display: inline-flex;
  padding: 2px;
  border-radius: 999px;
  background: var(--fill-3);
}
.filter-pills button {
  height: 32px;
  padding: 0 13px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 500;
  color: var(--label-2);
}
.filter-pills button.on {
  background: var(--cell);
  color: var(--label);
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.1);
}
@media (prefers-color-scheme: dark) {
  .filter-pills button.on { background: #636366; color: #fff; }
}

.warning {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin: -4px 2px 18px;
  padding: 10px 14px;
  border-radius: 14px;
  background: color-mix(in srgb, var(--orange) 14%, var(--cell));
  color: var(--orange);
}
.link-btn { color: var(--accent); font-weight: 600; }

.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(156px, 1fr)); gap: 22px 16px; }
.result { display: flex; flex-direction: column; gap: 3px; cursor: pointer; min-width: 0; }
.art {
  position: relative;
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  aspect-ratio: 2 / 3;
  border-radius: 14px;
  overflow: hidden;
  background: var(--fill-3);
  margin-bottom: 4px;
  box-shadow: 0 0 0 0.5px rgba(0, 0, 0, 0.08), 0 4px 14px rgba(0, 0, 0, 0.08);
  transition: transform 0.22s var(--ease);
}
.result:hover .art { transform: translateY(-2px); }
.result:active .art { transform: scale(0.97); }
.art img { width: 100%; height: 100%; object-fit: cover; display: block; }
.none { color: var(--label-3); }
.rating-pill {
  position: absolute;
  top: 8px;
  right: 8px;
  padding: 2px 7px;
  border-radius: 999px;
  background: rgba(16, 16, 20, 0.72);
  color: #ffd60a;
  font-weight: 700;
  -webkit-backdrop-filter: blur(10px);
  backdrop-filter: blur(10px);
}
.tag {
  position: absolute;
  left: 8px;
  bottom: 8px;
  padding: 3px 9px;
  border-radius: 999px;
  color: #fff;
  font-weight: 600;
  -webkit-backdrop-filter: blur(12px);
  backdrop-filter: blur(12px);
  background: rgba(0, 0, 0, 0.62);
}
.tag.available { background: color-mix(in srgb, var(--green) 88%, transparent); }
.tag.downloading { background: color-mix(in srgb, var(--blue) 88%, transparent); }
.name { color: var(--label); font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

@media (max-width: 767px) {
  .grid { grid-template-columns: repeat(auto-fill, minmax(108px, 1fr)); gap: 18px 12px; }
}
</style>
