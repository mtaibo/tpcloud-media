<script setup>
import { onMounted, ref, watch } from 'vue'
import Icon from '@ui/Icon.vue'
import Sheet from '@ui/Sheet.vue'
import Spinner from '@ui/Spinner.vue'
import { toast } from '@ui/dialog.js'
import { t } from '@ui/i18n.js'
import { get, post } from './media.js'

const props = defineProps({ status: { type: Object, default: null } })
const q = ref(sessionStorage.getItem('media-q') || '')
const results = ref([])
const searching = ref(false)
const picked = ref(null)
const open = ref(false)
const asking = ref(false)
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
watch(q, () => { clearTimeout(timer); timer = setTimeout(run, 400) })
onMounted(() => { field.value?.focus(); if (q.value) run() })

function show(r) { picked.value = r; open.value = true }

async function ask(r) {
  asking.value = true
  try {
    await post('/request', { kind: r.kind, id: r.id })
    r.state = 'requested'
    toast(t('Asked for: it starts as soon as it’s found', 'Pedida: empieza en cuanto se encuentre'))
    open.value = false
  } catch (e) {
    toast(e.message, 'warning')
  } finally {
    asking.value = false
  }
}

const label = r => ({
  available: t('In the library', 'En la biblioteca'),
  downloading: t('Downloading', 'Descargando'),
  requested: t('Asked for', 'Pedida'),
}[r.state] || '')
</script>

<template>
  <div class="search-bar">
    <Icon name="magnifyingglass" :size="18" class="glass-icon" />
    <input ref="field" v-model="q" type="search" :placeholder="t('Films and series', 'Películas y series')" autocomplete="off" enterkeyhint="search" @keydown.enter="run" />
    <Spinner v-if="searching" :size="16" />
  </div>

  <p v-if="status && status.admin && status.indexers === 0" class="footnote warning">
    <Icon name="warning" :size="15" /> {{ t('Prowlarr has no indexers yet: what you ask for won’t be found until you add some.', 'Prowlarr aún no tiene indexadores: lo que pidas no se encontrará hasta que añadas alguno.') }}
    <a href="/media/prowlarr/">{{ t('Open Prowlarr', 'Abrir Prowlarr') }}</a>
  </p>

  <div v-if="results.length" class="grid">
    <button v-for="r in results" :key="r.kind + r.id" class="result" @click="show(r)">
      <span class="art">
        <img v-if="r.poster" :src="r.poster" alt="" loading="lazy" />
        <Icon v-else name="film" :size="34" class="none" />
        <span v-if="r.state" class="tag caption" :class="r.state">{{ label(r) }}</span>
      </span>
      <span class="subheadline name">{{ r.title }}</span>
      <span class="footnote secondary">{{ r.year || '' }} · {{ r.kind === 'movie' ? t('Film', 'Película') : t('Series', 'Serie') }}</span>
    </button>
  </div>
  <div v-else-if="q.trim().length >= 2 && !searching" class="empty">
    <Icon name="magnifyingglass" :size="40" class="empty-icon" />
    <h3>{{ t('Nothing found', 'Nada encontrado') }}</h3>
  </div>

  <Sheet v-model:open="open" :title="picked?.title || ''">
    <div v-if="picked" class="detail">
      <img v-if="picked.poster" :src="picked.poster" alt="" class="detail-poster" />
      <div>
        <p class="footnote secondary">
          {{ picked.year || '' }} · {{ picked.kind === 'movie' ? t('Film', 'Película') : t('Series', 'Serie') }}
          <template v-if="picked.runtime"> · {{ picked.runtime }} min</template>
          <template v-if="picked.seasons"> · {{ picked.seasons }} {{ t('seasons', 'temporadas') }}</template>
        </p>
        <p class="callout overview">{{ picked.overview || t('No description.', 'Sin descripción.') }}</p>
        <button v-if="!picked.state" class="btn btn-prominent medium" :disabled="asking" @click="ask(picked)">
          <Spinner v-if="asking" :size="16" /> {{ t('Ask for it', 'Pedir') }}
        </button>
        <p v-else class="subheadline secondary">{{ label(picked) }}</p>
      </div>
    </div>
  </Sheet>
</template>

<style scoped>
.search-bar { display: flex; align-items: center; gap: 8px; height: 40px; padding: 0 12px; margin: 0 0 18px; max-width: 620px; border-radius: 12px; background: var(--fill-3); color: var(--label-2); }
.search-bar input { flex: 1; min-width: 0; border: 0; outline: 0; background: none; font-size: 17px; color: var(--label); }
.search-bar input::placeholder { color: var(--label-3); }
.search-bar input::-webkit-search-cancel-button { display: none; }
.warning { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: -6px 4px 18px; color: var(--orange); }
.warning a { color: var(--accent); }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 22px 16px; }
.result { display: flex; flex-direction: column; gap: 2px; text-align: left; background: none; border: 0; padding: 0; cursor: pointer; min-width: 0; transition: transform 0.2s; }
.result:active { transform: scale(0.97); }
.art { position: relative; display: flex; align-items: center; justify-content: center; aspect-ratio: 2 / 3; border-radius: 12px; overflow: hidden; background: var(--fill-3); margin-bottom: 6px; }
.art img { width: 100%; height: 100%; object-fit: cover; }
.none { color: var(--label-3); }
.tag { position: absolute; left: 8px; bottom: 8px; padding: 3px 8px; border-radius: 999px; color: #fff; font-weight: 600; backdrop-filter: blur(12px); background: rgba(0, 0, 0, 0.55); }
.tag.available { background: color-mix(in srgb, var(--green) 85%, transparent); }
.tag.downloading { background: color-mix(in srgb, var(--blue) 85%, transparent); }
.name { color: var(--label); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.detail { display: flex; gap: 18px; align-items: flex-start; }
.detail-poster { width: 130px; border-radius: 12px; flex: none; }
.overview { margin: 8px 0 16px; color: var(--label); }
.detail .btn { gap: 8px; }
@media (max-width: 767px) { .grid { grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)); gap: 18px 12px; } .detail { flex-direction: column; } }
</style>
