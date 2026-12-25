<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import Icon from '@ui/Icon.vue'
import Segmented from '@ui/Segmented.vue'
import Spinner from '@ui/Spinner.vue'
import { toast } from '@ui/dialog.js'
import { locale, t } from '@ui/i18n.js'
import MediaIcon from './MediaIcon.vue'
import DiscoverSheet from './DiscoverSheet.vue'
import { get } from './media.js'

const props = defineProps({ status: { type: Object, default: null } })
const emit = defineEmits(['play', 'info', 'open-settings', 'requested', 'archived'])

const mode = ref(props.status?.discover?.default_mode || 'catalog') // catalog | indexers
const kind = ref('movie') // movie | series
const genre = ref('')
const minRating = ref(0)
const decade = ref('')
const page = ref(1)

const data = ref(null)
const items = ref([])
const loading = ref(false)
const loadingMore = ref(false)
const picking = ref(false)
const picked = ref(null)
const surpriseMode = ref(false)
let seq = 0

const isEs = computed(() => locale().startsWith('es'))

const modeOptions = computed(() => [
  { value: 'catalog', label: t('Full catalog', 'Catálogo completo') },
  { value: 'indexers', label: t('In my indexers', 'En mis indexadores') },
])

const decades = computed(() => [
  { value: '', label: t('Any era', 'Cualquier época') },
  { value: '2020', label: '2020s' },
  { value: '2010', label: '2010s' },
  { value: '2000', label: '2000s' },
  { value: '1990', label: '90s' },
  { value: 'classic', label: t('Classics', 'Clásicos') },
])

const isFiltered = computed(() => Boolean(genre.value || minRating.value > 0 || decade.value))

function buildQuery(p = 1) {
  const q = new URLSearchParams({
    mode: mode.value,
    kind: kind.value,
    page: String(p),
  })
  if (genre.value) q.set('genre', genre.value)
  if (minRating.value > 0) q.set('min_rating', String(minRating.value))
  if (decade.value) q.set('decade', decade.value)
  return q.toString()
}

async function load(append = false) {
  const mine = ++seq
  if (append) loadingMore.value = true
  else loading.value = true
  try {
    const res = await get(`/discover?${buildQuery(append ? page.value : 1)}`)
    if (mine !== seq) return
    data.value = res
    if (append) {
      const seen = new Set(items.value.map(x => `${x.kind}:${x.tmdb_id || x.tvdb_id || x.title}`))
      const extra = (res.items || []).filter(x => !seen.has(`${x.kind}:${x.tmdb_id || x.tvdb_id || x.title}`))
      items.value = [...items.value, ...extra]
    } else {
      page.value = 1
      items.value = res.items || []
    }
  } catch (e) {
    if (mine === seq) toast(e.message, 'warning')
  } finally {
    if (mine === seq) {
      loading.value = false
      loadingMore.value = false
    }
  }
}

async function loadMore() {
  if (loadingMore.value || !data.value?.has_more) return
  page.value++
  await load(true)
}

async function surprise() {
  if (picking.value) return
  picking.value = true
  try {
    const res = await get(`/discover/pick?${buildQuery(1)}`)
    if (!res?.item) {
      toast(t('No recommendations match these filters.', 'No hay recomendaciones con estos filtros.'), 'warning')
      return
    }
    surpriseMode.value = true
    picked.value = res.item
  } catch (e) {
    toast(e.message, 'warning')
  } finally {
    picking.value = false
  }
}

function openCard(item) {
  surpriseMode.value = false
  picked.value = item
}

function clearFilters() {
  genre.value = ''
  minRating.value = 0
  decade.value = ''
}

watch([mode, kind, genre, minRating, decade], () => {
  load(false)
})

watch(() => props.status?.discover?.default_mode, def => {
  if (def && !data.value) mode.value = def
})

onMounted(() => load(false))

const cardBadge = item => {
  if (item.state === 'available') return { text: t('In library', 'En biblioteca'), cls: 'available' }
  if (item.state === 'downloading') return { text: t('Downloading', 'Descargando'), cls: 'downloading' }
  if (item.state === 'requested') return { text: t('Requested', 'Pedida'), cls: 'requested' }
  if (item.indexer?.available) {
    const q = item.indexer.best_quality ? `${item.indexer.best_quality}` : t('Indexers', 'Indexadores')
    const s = item.indexer.max_seeders ? ` · ${item.indexer.max_seeders}` : ''
    return { text: `${q}${s}`, cls: 'indexer' }
  }
  return null
}
</script>

<template>
  <header class="disc-head">
    <div class="title-block">
      <h1 class="large-title">{{ t('Explore', 'Explorar') }}</h1>
      <p class="footnote secondary">
        {{ mode === 'indexers'
          ? t('Titles verified in your Prowlarr indexers, ready to download.', 'Títulos disponibles en tus indexadores de Prowlarr, listos para bajar.')
          : t('Recommendations of every kind, with indexer availability and streaming platforms.', 'Recomendaciones de todo tipo, con disponibilidad en tus indexadores y plataformas.') }}
      </p>
    </div>
    <button type="button" class="btn btn-glass small surprise-btn" :disabled="picking" @click="surprise">
      <Spinner v-if="picking" :size="15" />
      <MediaIcon v-else name="sparkles" :size="17" />
      {{ t('What to watch?', '¿Qué veo hoy?') }}
    </button>
  </header>

  <div class="toolbar">
    <div class="mode-seg">
      <Segmented v-model="mode" :options="modeOptions" />
    </div>

    <div class="pills-group">
      <div class="seg-mini">
        <button type="button" :class="{ on: kind === 'movie' }" @click="kind = 'movie'; genre = ''">{{ t('Films', 'Películas') }}</button>
        <button type="button" :class="{ on: kind === 'series' }" @click="kind = 'series'; genre = ''">{{ t('Series', 'Series') }}</button>
      </div>

      <div class="seg-mini">
        <button type="button" :class="{ on: minRating === 0 }" @click="minRating = 0">{{ t('Any ★', 'Todas') }}</button>
        <button type="button" :class="{ on: minRating === 7 }" @click="minRating = 7">7+ ★</button>
        <button type="button" :class="{ on: minRating === 8 }" @click="minRating = 8">8+ ★</button>
      </div>

      <select v-model="decade" class="era-select" :aria-label="t('Era', 'Época')">
        <option v-for="d in decades" :key="d.value" :value="d.value">{{ d.label }}</option>
      </select>

      <button v-if="isFiltered" type="button" class="clear-filters footnote" @click="clearFilters">
        {{ t('Clear', 'Limpiar') }}
      </button>
    </div>
  </div>

  <!-- Genre chips -->
  <div v-if="data?.genres?.length" class="genre-bar">
    <button type="button" class="chip" :class="{ on: !genre }" @click="genre = ''">
      {{ t('All genres', 'Todos los géneros') }}
    </button>
    <button
      v-for="g in data.genres"
      :key="g.id"
      type="button"
      class="chip"
      :class="{ on: genre === String(g.id) }"
      @click="genre = genre === String(g.id) ? '' : String(g.id)"
    >
      {{ isEs ? g.es : g.en }}
    </button>
  </div>

  <!-- Gentle TMDB setup banner when no key yet -->
  <div v-if="data && !data.has_tmdb" class="tmdb-tip footnote">
    <Icon name="info" :size="16" class="tip-ico" />
    <span>
      {{ t('Showing Radarr & Prowlarr recommendations. Add a free TMDB key in Settings to unlock streaming platforms (Netflix, Prime, Disney+…), series discovery and full genre browsing.', 'Mostrando recomendaciones de Radarr y Prowlarr. Añade una clave gratuita de TMDB en Ajustes para ver plataformas (Netflix, Prime, Disney+…), explorar series y el catálogo completo por géneros.') }}
    </span>
    <button type="button" class="tip-btn" @click="emit('open-settings')">{{ t('Add key', 'Añadir clave') }}</button>
  </div>

  <!-- Loading state -->
  <div v-if="loading && !data" class="center-spin"><Spinner :size="26" /></div>

  <!-- No indexers configured while in indexers mode -->
  <div v-else-if="mode === 'indexers' && data?.indexers_count === 0" class="empty">
    <Icon name="warning" :size="40" class="empty-icon" />
    <h3>{{ t('No indexers configured yet', 'Aún no hay indexadores configurados') }}</h3>
    <p>{{ t('Add your indexers in Settings → Advanced → Prowlarr, or switch to Full catalog to browse recommendations anyway.', 'Añade tus indexadores en Ajustes → Avanzado → Prowlarr, o cambia a Catálogo completo para explorar recomendaciones igualmente.') }}</p>
    <div class="empty-actions">
      <button type="button" class="btn btn-prominent small" @click="mode = 'catalog'">{{ t('Full catalog', 'Catálogo completo') }}</button>
      <button v-if="status?.admin" type="button" class="btn btn-bordered small" @click="emit('open-settings')">{{ t('Settings', 'Ajustes') }}</button>
    </div>
  </div>

  <!-- Filtered grid view -->
  <template v-else-if="isFiltered">
    <div v-if="loading" class="center-spin"><Spinner :size="24" /></div>
    <div v-else-if="!items.length" class="empty">
      <Icon name="magnifyingglass" :size="38" class="empty-icon" />
      <h3>{{ t('No titles match these filters', 'No hay títulos con estos filtros') }}</h3>
      <button type="button" class="btn btn-bordered small" @click="clearFilters">{{ t('Clear filters', 'Quitar filtros') }}</button>
    </div>
    <template v-else>
      <div class="grid">
        <div
          v-for="item in items"
          :key="`${item.kind}-${item.tmdb_id || item.tvdb_id || item.title}`"
          class="disc-card"
          role="button"
          tabindex="0"
          @click="openCard(item)"
          @keydown.enter.prevent="openCard(item)"
        >
          <div class="art">
            <img v-if="item.poster" :src="item.poster" :alt="item.title" loading="lazy" decoding="async" />
            <Icon v-else name="film" :size="30" class="none" />
            <span v-if="item.rating" class="rating-pill caption">★ {{ item.rating }}</span>
            <span v-if="cardBadge(item)" class="tag caption" :class="cardBadge(item).cls">{{ cardBadge(item).text }}</span>
          </div>
          <span class="subheadline name">{{ item.title }}</span>
          <span class="footnote secondary sub">{{ item.year || '' }}<template v-if="item.genres?.length"> · {{ item.genres[0] }}</template></span>
        </div>
      </div>

      <div v-if="data?.has_more" class="more-row">
        <button type="button" class="btn btn-glass medium" :disabled="loadingMore" @click="loadMore">
          <Spinner v-if="loadingMore" :size="16" /> {{ t('Load more', 'Cargar más') }}
        </button>
      </div>
    </template>
  </template>

  <!-- Curated Netflix-style shelves -->
  <template v-else-if="data">
    <div v-if="!data.shelves?.length" class="empty">
      <MediaIcon name="compass" :size="42" class="empty-icon" />
      <h3>{{ mode === 'indexers' ? t('No releases found in your indexers yet', 'Aún no hay resultados en tus indexadores') : t('Nothing to recommend yet', 'Aún no hay recomendaciones') }}</h3>
      <p v-if="!data.has_tmdb && kind === 'series'">
        {{ t('Add a free TMDB key in Settings to browse full series recommendations.', 'Añade una clave gratuita de TMDB en Ajustes para explorar recomendaciones de series.') }}
      </p>
      <button v-if="mode === 'indexers'" type="button" class="btn btn-bordered small" @click="mode = 'catalog'">
        {{ t('Switch to Full catalog', 'Ver Catálogo completo') }}
      </button>
    </div>

    <section v-for="shelf in data.shelves" :key="shelf.id" class="shelf-section">
      <div class="shelf-head">
        <h2 class="title-2">{{ isEs ? shelf.title_es : shelf.title_en }}</h2>
      </div>
      <div class="shelf">
        <div
          v-for="item in shelf.items"
          :key="`${shelf.id}-${item.tmdb_id || item.tvdb_id || item.title}`"
          class="disc-card compact"
          role="button"
          tabindex="0"
          @click="openCard(item)"
          @keydown.enter.prevent="openCard(item)"
        >
          <div class="art">
            <img v-if="item.poster" :src="item.poster" :alt="item.title" loading="lazy" decoding="async" />
            <Icon v-else name="film" :size="30" class="none" />
            <span v-if="item.rating" class="rating-pill caption">★ {{ item.rating }}</span>
            <span v-if="cardBadge(item)" class="tag caption" :class="cardBadge(item).cls">{{ cardBadge(item).text }}</span>
          </div>
          <span class="subheadline name">{{ item.title }}</span>
          <span class="footnote secondary sub">{{ item.year || '' }}<template v-if="item.genres?.length"> · {{ item.genres[0] }}</template></span>
        </div>
      </div>
    </section>
  </template>

  <DiscoverSheet
    :item="picked"
    :surprise-mode="surpriseMode"
    @close="picked = null"
    @play="emit('play', $event)"
    @info="emit('info', $event)"
    @requested="emit('requested', $event)"
    @archived="emit('archived')"
    @another="surprise"
    @open-settings="emit('open-settings')"
  />
</template>

<style scoped>
.disc-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  margin-bottom: 18px;
}
.title-block p { margin-top: 4px; max-width: 560px; }
.surprise-btn { gap: 7px; color: var(--accent); font-weight: 600; }

.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}
.mode-seg { width: min(360px, 100%); }
.pills-group { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }

.seg-mini {
  display: inline-flex;
  padding: 2px;
  border-radius: 999px;
  background: var(--fill-3);
}
.seg-mini button {
  height: 30px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 500;
  color: var(--label-2);
}
.seg-mini button.on {
  background: var(--cell);
  color: var(--label);
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.1);
}
@media (prefers-color-scheme: dark) {
  .seg-mini button.on { background: #636366; color: #fff; }
}

.era-select {
  height: 34px;
  padding: 0 12px;
  border: 0;
  border-radius: 999px;
  background: var(--fill-3);
  color: var(--label);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
}
.clear-filters { color: var(--accent); font-weight: 600; padding: 0 6px; }

.genre-bar {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  padding: 2px 0 14px;
  margin-bottom: 10px;
  scrollbar-width: none;
}
.genre-bar::-webkit-scrollbar { display: none; }
.chip {
  flex: none;
  height: 32px;
  padding: 0 13px;
  border-radius: 999px;
  background: var(--fill-3);
  color: var(--label-2);
  font-size: 13.5px;
  font-weight: 500;
  transition: background-color 0.15s, color 0.15s;
}
.chip:hover { background: var(--fill-2); color: var(--label); }
.chip.on { background: var(--accent); color: #fff; font-weight: 600; }

.tmdb-tip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 11px 14px;
  margin-bottom: 22px;
  border-radius: 14px;
  background: var(--cell);
  color: var(--label-2);
}
.tip-ico { color: var(--accent); flex-shrink: 0; }
.tmdb-tip span { flex: 1; min-width: 220px; line-height: 1.38; }
.tip-btn { color: var(--accent); font-weight: 600; white-space: nowrap; }

.center-spin { display: grid; place-items: center; padding: 64px 0; }
.empty-actions { display: flex; gap: 10px; margin-top: 10px; }

.shelf-section { margin-bottom: 30px; }
.shelf-head { margin: 0 2px 12px; }
.shelf {
  display: flex;
  gap: 16px;
  overflow-x: auto;
  padding: 4px 2px 10px;
  scroll-snap-type: x proximity;
  scrollbar-width: none;
}
.shelf::-webkit-scrollbar { display: none; }

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(156px, 1fr));
  gap: 22px 16px;
}

.disc-card {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
  cursor: pointer;
}
.disc-card.compact {
  flex: none;
  width: 158px;
  scroll-snap-align: start;
}
.art {
  position: relative;
  width: 100%;
  aspect-ratio: 2 / 3;
  border-radius: 14px;
  overflow: hidden;
  background: var(--fill-3);
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 0 0 0.5px rgba(0, 0, 0, 0.08), 0 4px 14px rgba(0, 0, 0, 0.08);
  transition: transform 0.22s var(--ease), box-shadow 0.22s var(--ease);
}
@media (prefers-color-scheme: dark) {
  .art { box-shadow: 0 0 0 0.5px rgba(255, 255, 255, 0.1), 0 6px 18px rgba(0, 0, 0, 0.42); }
}
@media (hover: hover) {
  .disc-card:hover .art { transform: translateY(-2px); box-shadow: 0 10px 24px rgba(0, 0, 0, 0.22); }
}
.disc-card:active .art { transform: scale(0.97); }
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
  max-width: calc(100% - 16px);
  padding: 3px 8px;
  border-radius: 999px;
  color: #fff;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  -webkit-backdrop-filter: blur(10px);
  backdrop-filter: blur(10px);
  background: rgba(0, 0, 0, 0.65);
}
.tag.available { background: color-mix(in srgb, var(--green) 90%, transparent); }
.tag.downloading { background: color-mix(in srgb, var(--blue) 90%, transparent); }
.tag.indexer { background: color-mix(in srgb, var(--teal) 88%, transparent); }

.name { color: var(--label); font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; padding: 0 2px; }
.sub { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; padding: 0 2px; }

.more-row { display: flex; justify-content: center; margin-top: 26px; }

@media (max-width: 767px) {
  .disc-card.compact { width: 122px; }
  .grid { grid-template-columns: repeat(auto-fill, minmax(108px, 1fr)); gap: 18px 12px; }
}
</style>
