<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import Icon from '@ui/Icon.vue'
import { t } from '@ui/i18n.js'
import PosterCard from './PosterCard.vue'
import { get } from './media.js'

const props = defineProps({
  kind: { type: String, required: true }, // movie | series
  refresh: { type: Number, default: 0 },
})
const emit = defineEmits(['search', 'play', 'info'])

const items = ref(null)
const query = ref('')
const sort = ref('recent') // recent | title | year
const failed = ref('')

const cacheKey = () => `tpcloud-media-lib-${props.kind}-v2`

function readCache() {
  try {
    items.value = JSON.parse(localStorage.getItem(cacheKey()) || 'null')
  } catch {
    items.value = null
  }
}

async function load() {
  try {
    const res = await get(`/library?kind=${props.kind}`)
    items.value = res.items || []
    failed.value = ''
    try { localStorage.setItem(cacheKey(), JSON.stringify(items.value)) } catch { /* quota */ }
  } catch (e) {
    failed.value = e.message
  }
}

onMounted(() => { readCache(); load() })
watch(() => props.refresh, load)

const filtered = computed(() => {
  const list = items.value || []
  const q = query.value.trim().toLowerCase()
  const out = q ? list.filter(i => (i.name || '').toLowerCase().includes(q) || String(i.year || '').includes(q)) : [...list]
  if (sort.value === 'title') out.sort((a, b) => (a.name || '').localeCompare(b.name || ''))
  else if (sort.value === 'year') out.sort((a, b) => (b.year || 0) - (a.year || 0))
  return out
})

const title = computed(() => (props.kind === 'movie' ? t('Films', 'Películas') : t('Series', 'Series')))
</script>

<template>
  <header class="lib-head">
    <div class="title-row">
      <h1 class="large-title">{{ title }}</h1>
      <span v-if="items?.length" class="count subheadline secondary">{{ items.length }}</span>
    </div>

    <div v-if="items?.length" class="controls">
      <div class="filter-box">
        <Icon name="magnifyingglass" :size="15" class="secondary" />
        <input v-model="query" type="search" :placeholder="t('Filter', 'Filtrar')" autocomplete="off" />
      </div>
      <div class="sort-pills">
        <button type="button" :class="{ on: sort === 'recent' }" @click="sort = 'recent'">{{ t('Recent', 'Recientes') }}</button>
        <button type="button" :class="{ on: sort === 'title' }" @click="sort = 'title'">A–Z</button>
        <button type="button" :class="{ on: sort === 'year' }" @click="sort = 'year'">{{ t('Year', 'Año') }}</button>
      </div>
    </div>
  </header>

  <div v-if="!items && failed" class="empty">
    <Icon name="warning" :size="40" class="empty-icon" />
    <h3>{{ t('Couldn’t load the library', 'No se pudo cargar la biblioteca') }}</h3>
    <p>{{ failed }}</p>
  </div>

  <div v-else-if="items && !items.length" class="empty">
    <Icon name="film" :size="44" class="empty-icon" />
    <h3>{{ props.kind === 'movie' ? t('No films yet', 'Aún no hay películas') : t('No series yet', 'Aún no hay series') }}</h3>
    <p>{{ t('Search for something you want to watch and ask for it.', 'Busca algo que quieras ver y pídelo.') }}</p>
    <button type="button" class="btn btn-prominent medium" @click="emit('search')">{{ t('Search', 'Buscar') }}</button>
  </div>

  <div v-else-if="items && !filtered.length" class="empty">
    <Icon name="magnifyingglass" :size="38" class="empty-icon" />
    <h3>{{ t('No matches', 'Sin coincidencias') }}</h3>
  </div>

  <div v-else-if="items" class="grid">
    <PosterCard
      v-for="item in filtered"
      :key="item.id"
      :item="item"
      @play="emit('play', $event)"
      @info="emit('info', $event)"
    />
  </div>
</template>

<style scoped>
.lib-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  margin-bottom: 24px;
}
.title-row { display: flex; align-items: baseline; gap: 10px; }
.count { font-weight: 500; font-variant-numeric: tabular-nums; }
.controls { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.filter-box {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 34px;
  padding: 0 11px;
  width: 200px;
  border-radius: 10px;
  background: var(--fill-3);
}
.filter-box input {
  flex: 1;
  min-width: 0;
  border: 0;
  outline: 0;
  background: none;
  font-size: 14px;
  color: var(--label);
}
.filter-box input::placeholder { color: var(--label-3); }
.filter-box input::-webkit-search-cancel-button { display: none; }

.sort-pills {
  display: inline-flex;
  padding: 2px;
  border-radius: 999px;
  background: var(--fill-3);
}
.sort-pills button {
  height: 30px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 500;
  color: var(--label-2);
  transition: background-color 0.16s, color 0.16s;
}
.sort-pills button.on {
  background: var(--cell);
  color: var(--label);
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.1);
}
@media (prefers-color-scheme: dark) {
  .sort-pills button.on { background: #636366; color: #fff; }
}

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
  gap: 24px 18px;
}
@media (max-width: 767px) {
  .filter-box { width: 100%; }
  .controls { width: 100%; }
  .grid { grid-template-columns: repeat(auto-fill, minmax(112px, 1fr)); gap: 18px 12px; }
}
</style>
