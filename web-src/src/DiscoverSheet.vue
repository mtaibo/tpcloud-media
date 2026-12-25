<script setup>
import { computed, ref, watch } from 'vue'
import Icon from '@ui/Icon.vue'
import Sheet from '@ui/Sheet.vue'
import Spinner from '@ui/Spinner.vue'
import { toast } from '@ui/dialog.js'
import { t } from '@ui/i18n.js'
import MediaIcon from './MediaIcon.vue'
import RateBlock from './RateBlock.vue'
import { get, post } from './media.js'

const props = defineProps({
  item: { type: Object, default: null },
  surpriseMode: { type: Boolean, default: false },
})
const emit = defineEmits(['close', 'play', 'info', 'requested', 'another', 'open-settings', 'archived'])

const open = computed({
  get: () => Boolean(props.item),
  set: v => { if (!v) emit('close') },
})

const checking = ref(false)
const indexer = ref(null)
const providers = ref(null)
const asking = ref(false)

async function loadAvailability(it, force = false) {
  if (!it) return
  indexer.value = it.indexer || null
  providers.value = it.providers || null
  checking.value = true
  try {
    const q = new URLSearchParams({
      kind: it.kind || 'movie',
      title: it.original_title || it.title || '',
    })
    if (it.tmdb_id || (it.kind === 'movie' && it.id)) q.set('tmdb', String(it.tmdb_id || it.id))
    if (it.tvdb_id || (it.kind === 'series' && it.id && !it.tmdb_id)) q.set('tvdb', String(it.tvdb_id || it.id))
    if (it.imdb_id) q.set('imdb', String(it.imdb_id))
    if (it.year) q.set('year', String(it.year))
    if (force) q.set('force', '1')
    const res = await get(`/discover/availability?${q.toString()}`)
    indexer.value = res.indexer
    providers.value = res.providers
    it.indexer = res.indexer
    it.providers = res.providers
  } catch {
    /* keep existing state */
  } finally {
    checking.value = false
  }
}

watch(() => props.item, it => {
  if (it) loadAvailability(it)
}, { immediate: true })

async function ask() {
  const r = props.item
  if (!r || asking.value) return
  asking.value = true
  try {
    await post('/request', {
      kind: r.kind,
      id: r.kind === 'movie' ? (r.tmdb_id || r.id || 0) : (r.tvdb_id || (r.tmdb_id ? 0 : r.id) || 0),
      tmdb_id: r.tmdb_id || null,
      title: r.original_title || r.title || '',
      year: r.year || null,
    })
    r.state = 'requested'
    toast(t('Requested: it starts as soon as it’s found', 'Pedida: empieza en cuanto se encuentre'))
    emit('requested', r)
  } catch (e) {
    toast(e.message, 'warning')
  } finally {
    asking.value = false
  }
}

function playNow() {
  const r = props.item
  if (!r?.jellyfin_id) return
  emit('close')
  const target = {
    id: r.jellyfin_id,
    name: r.title,
    year: r.year,
    kind: r.kind,
    type: r.kind === 'series' ? 'Series' : 'Movie',
    image: r.poster,
  }
  if (r.kind === 'series') emit('info', target)
  else emit('play', target)
}

const rateTarget = computed(() => {
  const r = props.item
  if (r.jellyfin_id) return { item_id: r.jellyfin_id }
  return {
    kind: r.kind,
    tmdb_id: r.tmdb_id || (r.kind === 'movie' ? r.id : null) || null,
    tvdb_id: r.tvdb_id || (r.kind === 'series' && !r.tmdb_id ? r.id : null) || null,
  }
})

const stateLabel = computed(() => ({
  available: t('In your library', 'En tu biblioteca'),
  downloading: t('Downloading now', 'Descargándose ahora'),
  requested: t('Requested', 'Pedida'),
}[props.item?.state] || ''))
</script>

<template>
  <Sheet v-model:open="open" :title="item?.title || ''">
    <div v-if="item" class="wrap">
      <div class="top">
        <img v-if="item.poster" :src="item.poster" :alt="item.title" class="poster" />
        <div v-else class="poster empty-art"><Icon name="film" :size="30" class="secondary" /></div>
        <div class="meta">
          <h2 class="title-3">{{ item.title }}</h2>
          <p class="footnote secondary facts">
            <template v-if="item.year">{{ item.year }}</template>
            <template v-if="item.year"> · </template>{{ item.kind === 'movie' ? t('Film', 'Película') : t('Series', 'Serie') }}
            <template v-if="item.runtime"> · {{ item.runtime }} min</template>
            <template v-if="item.seasons"> · {{ item.seasons }} {{ t('seasons', 'temporadas') }}</template>
            <template v-if="item.rating"> · ★ {{ item.rating }}</template>
          </p>
          <div v-if="item.genres?.length" class="genre-row">
            <span v-for="g in item.genres" :key="g" class="g-pill caption">{{ g }}</span>
          </div>
          <div class="cta-row">
            <button
              v-if="item.state === 'available' && item.jellyfin_id"
              type="button"
              class="btn btn-prominent medium"
              @click="playNow"
            >
              <MediaIcon name="play" :size="16" /> {{ item.kind === 'series' ? t('Episodes', 'Ver episodios') : t('Play now', 'Reproducir') }}
            </button>
            <button
              v-else-if="!item.state"
              type="button"
              class="btn btn-prominent medium"
              :disabled="asking"
              @click="ask"
            >
              <Spinner v-if="asking" :size="16" style="color: #fff" />
              <Icon v-else name="download" :size="16" />
              {{ t('Request', 'Pedir') }}
            </button>
            <span v-else class="badge" :class="item.state === 'available' ? 'green' : 'blue'">{{ stateLabel }}</span>

            <button v-if="surpriseMode" type="button" class="btn btn-bordered medium" @click="emit('another')">
              <MediaIcon name="sparkles" :size="16" /> {{ t('Another', 'Otra') }}
            </button>
          </div>
        </div>
      </div>

      <RateBlock
        class="mine"
        :key="`${item.kind}-${item.tmdb_id || item.tvdb_id || item.id}`"
        :target="rateTarget"
        :value="item.my_rating"
        :title="item.my_rating ? '' : t('Seen it? Rate it and it goes to your archive', '¿Ya la has visto? Ponle nota y va a tu archivo')"
        @rated="r => { item.my_rating = r.my_rating; emit('archived') }"
      />

      <p v-if="item.overview" class="callout overview">{{ item.overview }}</p>

      <!-- Availability block: Prowlarr indexers + Streaming platforms -->
      <div class="avail-card">
        <div class="avail-row">
          <div class="avail-left">
            <span class="avail-label footnote secondary">{{ t('Your indexers (Prowlarr)', 'Tus indexadores (Prowlarr)') }}</span>
            <div v-if="checking && !indexer" class="avail-val footnote secondary">
              <Spinner :size="13" /> {{ t('Checking availability…', 'Comprobando disponibilidad…') }}
            </div>
            <div v-else-if="indexer?.no_indexers" class="avail-val footnote warn">
              {{ t('No indexers configured in Prowlarr', 'No hay indexadores configurados en Prowlarr') }}
            </div>
            <div v-else-if="indexer?.available" class="avail-val ok">
              <Icon name="check-circle" :size="16" />
              <span>
                {{ t('Available to download', 'Disponible en tus indexadores') }}
                <template v-if="indexer.best_quality"> · {{ indexer.best_quality }}</template>
                <template v-if="indexer.max_seeders"> · {{ indexer.max_seeders }} seeds</template>
                <template v-if="indexer.count"> ({{ indexer.count }})</template>
              </span>
            </div>
            <div v-else-if="indexer?.checked" class="avail-val footnote secondary">
              {{ t('No releases found right now in your indexers', 'Sin resultados ahora mismo en tus indexadores') }}
            </div>
            <div v-else class="avail-val footnote secondary">
              {{ t('Couldn’t check indexers right now', 'No se pudieron consultar los indexadores') }}
            </div>
          </div>
          <button
            type="button"
            class="recheck-btn"
            :title="t('Check again', 'Volver a comprobar')"
            :disabled="checking"
            @click="loadAvailability(item, true)"
          >
            <Spinner v-if="checking" :size="14" />
            <Icon v-else name="refresh" :size="15" />
          </button>
        </div>

        <div class="avail-sep" />

        <div class="avail-row col">
          <span class="avail-label footnote secondary">
            {{ t(`Streaming platforms (${providers?.region || 'ES'})`, `Plataformas en streaming (${providers?.region || 'ES'})`) }}
          </span>
          <div v-if="checking && !providers" class="avail-val footnote secondary">
            <Spinner :size="13" /> {{ t('Loading platforms…', 'Consultando plataformas…') }}
          </div>
          <template v-else-if="providers && !providers.configured">
            <p class="footnote secondary">
              {{ t('Add a free TMDB key in Settings to see which streaming platform has each title.', 'Añade una clave gratuita de TMDB en Ajustes para ver en qué plataforma está cada título.') }}
              <button type="button" class="inline-link" @click="emit('close'); emit('open-settings')">{{ t('Configure', 'Configurar') }}</button>
            </p>
          </template>
          <template v-else-if="providers">
            <div v-if="providers.flatrate?.length" class="providers">
              <span v-for="p in providers.flatrate" :key="p.name" class="prov-pill">
                <img v-if="p.logo" :src="p.logo" :alt="p.name" />
                <span>{{ p.name }}</span>
              </span>
            </div>
            <p v-else-if="providers.rent?.length || providers.buy?.length" class="footnote secondary">
              {{ t('Not in flat-rate subscriptions. Rent/buy:', 'No incluida en suscripción. Alquiler/compra:') }}
              {{ [...(providers.rent || []), ...(providers.buy || [])].slice(0, 4).map(p => p.name).join(', ') }}
            </p>
            <p v-else class="footnote secondary">
              {{ t('Not listed on streaming platforms in this region.', 'No figura en plataformas de streaming en esta región.') }}
            </p>
          </template>
        </div>
      </div>
    </div>
  </Sheet>
</template>

<style scoped>
.wrap { display: flex; flex-direction: column; gap: 16px; }
.top { display: flex; gap: 16px; align-items: flex-start; }
.poster {
  width: 118px;
  flex-shrink: 0;
  aspect-ratio: 2 / 3;
  object-fit: cover;
  border-radius: 12px;
  background: var(--fill-3);
}
.poster.empty-art { display: grid; place-items: center; }
.meta { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
.facts { line-height: 1.35; }
.genre-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 2px; }
.g-pill {
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--fill-3);
  color: var(--label-2);
  font-weight: 500;
}
.cta-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 6px; }
.overview { color: var(--label); line-height: 1.42; }

.mine { padding: 12px 16px; border-radius: 18px; background: var(--cell); }

.avail-card {
  border-radius: 18px;
  background: var(--cell);
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.avail-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.avail-row.col { flex-direction: column; gap: 7px; }
.avail-left { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 4px; }
.avail-label { font-weight: 600; }
.avail-val { display: flex; align-items: center; gap: 6px; font-size: 14px; line-height: 1.35; }
.avail-val.ok { color: var(--green); font-weight: 600; }
.avail-val.warn { color: var(--orange); }
.avail-sep { height: 0.5px; background: var(--separator); }

.recheck-btn {
  width: 30px;
  height: 30px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  border-radius: 50%;
  background: var(--fill-3);
  color: var(--label-2);
}
.recheck-btn:hover { background: var(--fill-2); color: var(--label); }

.providers { display: flex; flex-wrap: wrap; gap: 8px; }
.prov-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px 4px 5px;
  border-radius: 999px;
  background: var(--fill-3);
  font-size: 13px;
  font-weight: 500;
}
.prov-pill img { width: 20px; height: 20px; border-radius: 5px; object-fit: cover; }
.inline-link { color: var(--accent); font-weight: 600; margin-left: 4px; }

@media (max-width: 480px) {
  .top { flex-direction: column; }
  .poster { width: 108px; }
}
</style>
