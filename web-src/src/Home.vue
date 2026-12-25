<script setup>
import { onMounted, ref, watch } from 'vue'
import Icon from '@ui/Icon.vue'
import { t } from '@ui/i18n.js'
import ArchiveCard from './ArchiveCard.vue'
import MediaIcon from './MediaIcon.vue'
import PosterCard from './PosterCard.vue'
import { get } from './media.js'

const props = defineProps({
  refresh: { type: Number, default: 0 },
})
const emit = defineEmits(['navigate', 'play', 'info', 'archive'])

const CACHE_KEY = 'tpcloud-media-home-v2'
const data = ref(null)
const failed = ref('')
const archive = ref([])

try {
  data.value = JSON.parse(localStorage.getItem(CACHE_KEY) || 'null')
} catch { /* nothing cached yet */ }

async function load() {
  get('/archive').then(r => { archive.value = r.items.slice(0, 20) }).catch(() => {})
  try {
    const fresh = await get('/home')
    data.value = fresh
    failed.value = ''
    try { localStorage.setItem(CACHE_KEY, JSON.stringify(fresh)) } catch { /* quota */ }
  } catch (e) {
    failed.value = e.message
  }
}

onMounted(load)
watch(() => props.refresh, load)

const empty = d => d && !archive.value.length && !d.resume.length && !d.movies.length && !d.series.length
</script>

<template>
  <header class="view-head">
    <div>
      <h1 class="large-title">{{ t('Home', 'Inicio') }}</h1>
    </div>
    <span v-if="data?.stale" class="badge orange">{{ t('Cached library', 'Caché local') }}</span>
  </header>

  <div v-if="!data && failed" class="empty">
    <Icon name="warning" :size="40" class="empty-icon" />
    <h3>{{ t('Media isn’t answering yet', 'Media aún no responde') }}</h3>
    <p>{{ t('It may still be starting. Try again in a moment.', 'Puede que aún esté arrancando. Vuelve a intentarlo en un momento.') }}</p>
    <button type="button" class="btn btn-bordered small retry" @click="load">{{ t('Retry', 'Reintentar') }}</button>
  </div>

  <div v-else-if="empty(data)" class="empty">
    <Icon name="film" :size="44" class="empty-icon" />
    <h3>{{ t('Nothing to watch yet', 'Aún no hay nada que ver') }}</h3>
    <p>{{ t('Look for a film or a series and ask for it.', 'Busca una película o una serie y pídela.') }}</p>
    <button type="button" class="btn btn-prominent medium" @click="emit('navigate', 'search')">
      {{ t('Search', 'Buscar') }}
    </button>
  </div>

  <template v-else-if="data">
    <section v-if="data.resume.length" class="shelf-section">
      <div class="shelf-head">
        <h2 class="title-2">{{ t('Continue watching', 'Seguir viendo') }}</h2>
      </div>
      <div class="shelf">
        <div
          v-for="i in data.resume"
          :key="i.id"
          class="wide-card"
          role="button"
          tabindex="0"
          @click="emit('play', i)"
          @keydown.enter.prevent="emit('play', i)"
        >
          <div class="wide-art">
            <img :src="i.backdrop" :alt="i.name" loading="lazy" decoding="async" @error="e => { if (e.target.src !== i.image) e.target.src = i.image }" />
            <span class="wide-scrim" aria-hidden="true">
              <span class="play-pill"><MediaIcon name="play" :size="18" /></span>
            </span>
            <span class="wide-grad" aria-hidden="true" />
            <span class="wide-bar"><span :style="{ width: `${Math.min(100, i.progress)}%` }" /></span>
          </div>
          <div class="wide-meta">
            <span class="subheadline name">{{ i.name }}</span>
            <span class="footnote secondary sub">
              <template v-if="i.episode">{{ i.episode }}</template>
              <template v-if="i.episode && i.remaining_min"> · </template>
              <template v-if="i.remaining_min">{{ t(`${i.remaining_min} min left`, `Quedan ${i.remaining_min} min`) }}</template>
            </span>
          </div>
        </div>
      </div>
    </section>

    <section v-if="data.movies.length" class="shelf-section">
      <div class="shelf-head">
        <h2 class="title-2">{{ t('Films', 'Películas') }}</h2>
        <button type="button" class="btn btn-plain see-all" @click="emit('navigate', 'movies')">
          {{ t('See all', 'Ver todo') }}
          <Icon name="chevron-right" :size="15" :weight="2.4" />
        </button>
      </div>
      <div class="shelf">
        <PosterCard
          v-for="m in data.movies"
          :key="m.id"
          :item="m"
          compact
          @play="emit('play', $event)"
          @info="emit('info', $event)"
        />
      </div>
    </section>

    <section v-if="data.series.length" class="shelf-section">
      <div class="shelf-head">
        <h2 class="title-2">{{ t('Series', 'Series') }}</h2>
        <button type="button" class="btn btn-plain see-all" @click="emit('navigate', 'series')">
          {{ t('See all', 'Ver todo') }}
          <Icon name="chevron-right" :size="15" :weight="2.4" />
        </button>
      </div>
      <div class="shelf">
        <PosterCard
          v-for="s in data.series"
          :key="s.id"
          :item="s"
          compact
          @play="emit('play', $event)"
          @info="emit('info', $event)"
        />
      </div>
    </section>

    <section v-if="archive.length" class="shelf-section">
      <div class="shelf-head">
        <h2 class="title-2">{{ t('Archive', 'Archivo') }}</h2>
        <button type="button" class="btn btn-plain see-all" @click="emit('navigate', 'archive')">
          {{ t('See all', 'Ver todo') }}
          <Icon name="chevron-right" :size="15" :weight="2.4" />
        </button>
      </div>
      <div class="shelf">
        <ArchiveCard v-for="a in archive" :key="a.archive_id" :item="a" compact @open="emit('archive', $event)" />
      </div>
    </section>
  </template>
</template>

<style scoped>
.view-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 24px;
}
.retry { margin-top: 10px; }
.shelf-section { margin-bottom: 32px; }
.shelf-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin: 0 2px 14px;
}
.see-all {
  min-height: 30px;
  font-size: 15px;
  font-weight: 500;
  gap: 2px;
  padding: 0 4px;
}

.shelf {
  display: flex;
  gap: 18px;
  overflow-x: auto;
  padding: 4px 2px 12px;
  scroll-snap-type: x proximity;
  scrollbar-width: none;
}
.shelf::-webkit-scrollbar { display: none; }

.wide-card {
  flex: none;
  width: 300px;
  display: flex;
  flex-direction: column;
  gap: 7px;
  cursor: pointer;
  scroll-snap-align: start;
}
.wide-art {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  border-radius: 14px;
  overflow: hidden;
  background: var(--fill-3);
  box-shadow: 0 0 0 0.5px rgba(0, 0, 0, 0.08), 0 4px 16px rgba(0, 0, 0, 0.1);
  transition: transform 0.25s var(--ease), box-shadow 0.25s var(--ease);
}
@media (prefers-color-scheme: dark) {
  .wide-art {
    box-shadow: 0 0 0 0.5px rgba(255, 255, 255, 0.1), 0 6px 20px rgba(0, 0, 0, 0.45);
  }
}
@media (hover: hover) {
  .wide-card:hover .wide-art {
    transform: translateY(-2px);
    box-shadow: 0 0 0 0.5px rgba(255, 255, 255, 0.16), 0 12px 28px rgba(0, 0, 0, 0.24);
  }
}
.wide-card:active .wide-art { transform: scale(0.98); }
.wide-art img { width: 100%; height: 100%; object-fit: cover; display: block; }
.wide-grad {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 44px;
  background: linear-gradient(to top, rgba(0, 0, 0, 0.55), transparent);
  pointer-events: none;
}
.wide-scrim {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background: rgba(0, 0, 0, 0.24);
  opacity: 0;
  transition: opacity 0.18s ease;
}
@media (hover: hover) {
  .wide-card:hover .wide-scrim { opacity: 1; }
}
.play-pill {
  width: 44px;
  height: 44px;
  display: grid;
  place-items: center;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.9);
  color: #000;
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.32);
}
.wide-bar {
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 10px;
  height: 4px;
  border-radius: 2px;
  background: rgba(255, 255, 255, 0.32);
  overflow: hidden;
}
.wide-bar span {
  display: block;
  height: 100%;
  background: #fff;
  border-radius: 2px;
}
.wide-meta { display: flex; flex-direction: column; gap: 1px; padding: 0 2px; }
.name { color: var(--label); font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sub { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

@media (max-width: 767px) {
  .shelf { gap: 14px; }
  .wide-card { width: 256px; }
}
</style>
