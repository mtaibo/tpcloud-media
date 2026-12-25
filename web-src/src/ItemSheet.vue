<script setup>
import { computed, ref, watch } from 'vue'
import Icon from '@ui/Icon.vue'
import Sheet from '@ui/Sheet.vue'
import Spinner from '@ui/Spinner.vue'
import { confirmDestructive, toast } from '@ui/dialog.js'
import { t } from '@ui/i18n.js'
import MediaIcon from './MediaIcon.vue'
import RateBlock from './RateBlock.vue'
import { del, formatSize, get, post } from './media.js'

const props = defineProps({
  item: { type: Object, default: null },
  admin: { type: Boolean, default: false },
  finished: { type: Boolean, default: false }, // just watched to the end
})
const emit = defineEmits(['close', 'play', 'changed'])

const open = computed({
  get: () => Boolean(props.item),
  set: v => { if (!v) emit('close') },
})

const detail = ref(null)
const loading = ref(false)
const seasonNum = ref(null)
const busyPlayed = ref(false)
const busyDelete = ref(false)

watch(() => props.item, async item => {
  detail.value = null
  seasonNum.value = null
  if (!item) return
  loading.value = true
  try {
    const d = await get(`/item/${item.id}`)
    detail.value = d
    if (d.seasons?.length) {
      seasonNum.value = d.next_up?.season_num ?? d.seasons[0].number
    }
  } catch (e) {
    toast(e.message, 'warning')
  } finally {
    loading.value = false
  }
})

const fileMetaPills = computed(() => {
  const d = detail.value
  if (!d) return []
  const pills = []
  if (d.size_bytes) pills.push(formatSize(d.size_bytes))
  if (d.kind === 'series') {
    if (d.seasons?.length) {
      pills.push(d.seasons.length === 1 ? t('1 season', '1 temporada') : t(`${d.seasons.length} seasons`, `${d.seasons.length} temporadas`))
    }
    if (d.episode_count) {
      pills.push(d.episode_count === 1 ? t('1 episode', '1 episodio') : t(`${d.episode_count} episodes`, `${d.episode_count} episodios`))
    }
  } else {
    if (d.video?.height) {
      const res = d.video.height >= 2000 ? '4K' : `${d.video.height}p`
      const range = d.video.range && /DOVI/i.test(d.video.range) ? 'Dolby Vision' : d.video.range
      pills.push(range ? `${res} ${range}` : res)
    }
    if (d.video?.codec) pills.push(d.video.codec.toUpperCase())
    if (d.container) pills.push(d.container)
    if (d.bitrate) pills.push(`${(d.bitrate / 1e6).toFixed(1)} Mbps`)
  }
  return pills
})

const currentSeason = computed(() => (
  detail.value?.seasons?.find(s => s.number === seasonNum.value) || detail.value?.seasons?.[0] || null
))

const primaryTarget = computed(() => {
  if (!detail.value) return props.item
  if (detail.value.kind === 'series') return detail.value.next_up || null
  return detail.value
})

const primaryLabel = computed(() => {
  const target = primaryTarget.value
  if (!target) return t('Play', 'Reproducir')
  if (detail.value?.kind === 'series') {
    const code = target.season_num != null && target.episode_num != null ? ` T${target.season_num}·E${target.episode_num}` : ''
    return target.progress > 0 && !target.played
      ? t(`Continue${code}`, `Continuar${code}`)
      : t(`Play${code}`, `Reproducir${code}`)
  }
  return target.progress > 0 && !target.played
    ? t('Continue watching', 'Continuar viendo')
    : t('Play', 'Reproducir')
})

async function togglePlayed() {
  if (!detail.value || busyPlayed.value) return
  busyPlayed.value = true
  try {
    const next = !detail.value.played
    await post(`/item/${detail.value.id}/played`, { played: next })
    detail.value.played = next
    if (next) detail.value.progress = 0
    emit('changed')
    toast(next ? t('Marked as watched', 'Marcada como vista') : t('Marked as unwatched', 'Marcada como no vista'))
  } catch (e) {
    toast(e.message, 'warning')
  } finally {
    busyPlayed.value = false
  }
}

async function removeItem() {
  if (!detail.value || busyDelete.value) return
  const name = detail.value.name || ''
  const isSeries = detail.value.kind === 'series'
  const ok = await confirmDestructive(
    t(`Uninstall “${name}”?`, `¿Desinstalar «${name}»?`),
    isSeries
      ? t('Every episode and its downloads are deleted from the disk for everyone. Your rating and what you’ve watched stay in the archive.', 'Se borran del disco todos los episodios y sus descargas, para todos. Tu nota y lo que has visto se quedan en el archivo.')
      : t('The film and its download are deleted from the disk for everyone. Your rating and where you stopped stay in the archive.', 'Se borran del disco la película y su descarga, para todos. Tu nota y el punto en que la dejaste se quedan en el archivo.'),
    t('Uninstall', 'Desinstalar'),
  )
  if (!ok) return
  busyDelete.value = true
  try {
    const r = await del(`/item/${detail.value.id}`)
    const freed = formatSize(r.freed_bytes) || '0 GB'
    if (r.kept_bytes) toast(t(`Uninstalled, but ${formatSize(r.kept_bytes)} are still used by another download`, `Desinstalada, pero ${formatSize(r.kept_bytes)} siguen ocupados por otra descarga`), 'warning')
    else toast(t(`In the archive. ${freed} freed`, `Guardada en el archivo. ${freed} liberados`))
    emit('changed')
    emit('close')
  } catch (e) {
    toast(e.message === 'playing_now' ? t('Someone is watching it right now', 'Alguien la está viendo ahora mismo') : e.message, 'warning')
  } finally {
    busyDelete.value = false
  }
}
</script>

<template>
  <Sheet v-model:open="open" :title="detail?.name || item?.name || ''">
    <div v-if="loading && !detail" class="center-spin"><Spinner :size="24" /></div>

    <div v-else-if="detail" class="wrap">
      <div class="hero">
        <img
          :src="detail.backdrop || detail.image"
          :alt="detail.name"
          class="hero-img"
          @error="e => { if (e.target.src !== detail.image) e.target.src = detail.image }"
        />
        <div class="hero-scrim" />
        <div class="hero-meta">
          <h2 class="title-2 hero-title">{{ detail.name }}</h2>
          <p class="footnote hero-sub">
            <template v-if="detail.year">{{ detail.year }}</template>
            <template v-if="detail.runtime_min"> · {{ detail.runtime_min }} min</template>
            <template v-if="detail.rating"> · ★ {{ detail.rating }}</template>
            <template v-if="detail.video?.height"> · {{ detail.video.height >= 2000 ? '4K' : `${detail.video.height}p` }}</template>
            <template v-if="detail.size_bytes"> · {{ formatSize(detail.size_bytes) }}</template>
          </p>
        </div>
      </div>

      <div class="actions">
        <button
          v-if="primaryTarget"
          type="button"
          class="btn btn-prominent medium play-main"
          @click="emit('play', primaryTarget)"
        >
          <MediaIcon name="play" :size="17" /> {{ primaryLabel }}
        </button>
        <button
          v-if="primaryTarget && primaryTarget.progress > 0 && !primaryTarget.played"
          type="button"
          class="btn btn-bordered medium"
          @click="emit('play', primaryTarget, { restart: true })"
        >
          {{ t('From start', 'Desde el inicio') }}
        </button>
        <button
          v-if="detail.kind === 'movie'"
          type="button"
          class="btn btn-bordered medium icon-pill"
          :title="detail.played ? t('Mark unwatched', 'Marcar como no vista') : t('Mark watched', 'Marcar como vista')"
          :disabled="busyPlayed || busyDelete"
          @click="togglePlayed"
        >
          <Icon :name="detail.played ? 'check-circle' : 'eye'" :size="18" />
        </button>
        <button
          v-if="admin"
          type="button"
          class="btn btn-bordered medium delete-btn"
          :disabled="busyDelete"
          @click="removeItem"
        >
          <Spinner v-if="busyDelete" :size="16" />
          <Icon v-else name="trash" :size="18" />
          {{ t('Uninstall', 'Desinstalar') }}
        </button>
      </div>

      <RateBlock
        class="mine"
        :target="{ item_id: detail.id }"
        :value="detail.my_rating"
        :title="finished ? t('What did you think of it?', '¿Qué te ha parecido?') : ''"
        @rated="r => { detail.my_rating = r.my_rating; if (r.my_rating && finished) detail.played = true; emit('changed') }"
      />

      <p v-if="detail.overview" class="callout overview">{{ detail.overview }}</p>

      <div v-if="fileMetaPills.length" class="file-pills">
        <span v-for="pill in fileMetaPills" :key="pill" class="file-pill caption">{{ pill }}</span>
      </div>

      <p v-if="detail.genres?.length" class="footnote secondary extra">
        {{ detail.genres.join(' · ') }}
      </p>
      <p v-if="detail.cast?.length" class="footnote secondary extra">
        {{ detail.cast.join(', ') }}
      </p>

      <div v-if="detail.seasons?.length" class="episodes-wrap">
        <div v-if="detail.seasons.length > 1" class="seasons">
          <button
            v-for="s in detail.seasons"
            :key="s.number"
            type="button"
            class="season-pill"
            :class="{ on: currentSeason?.number === s.number }"
            @click="seasonNum = s.number"
          >
            {{ s.name }}
          </button>
        </div>

        <div v-if="currentSeason" class="ep-list">
          <button
            v-for="ep in currentSeason.episodes"
            :key="ep.id"
            type="button"
            class="ep-row"
            @click="emit('play', ep)"
          >
            <div class="ep-thumb">
              <img :src="ep.backdrop" :alt="ep.title" loading="lazy" @error="e => { if (e.target.src !== detail.image) e.target.src = detail.image }" />
              <span class="ep-play"><MediaIcon name="play" :size="14" /></span>
              <span v-if="ep.progress > 0 && !ep.played" class="ep-bar"><span :style="{ width: `${Math.min(100, ep.progress)}%` }" /></span>
            </div>
            <div class="ep-body">
              <div class="ep-top">
                <span class="subheadline ep-title">
                  <span v-if="ep.episode_num != null" class="secondary">{{ ep.episode_num }}. </span>{{ ep.title }}
                </span>
                <Icon v-if="ep.played" name="check-circle" :size="15" class="ep-done" />
              </div>
              <span v-if="ep.runtime_min || ep.size_bytes" class="caption secondary">
                <template v-if="ep.runtime_min">{{ ep.runtime_min }} min</template>
                <template v-if="ep.runtime_min && ep.size_bytes"> · </template>
                <template v-if="ep.size_bytes">{{ formatSize(ep.size_bytes) }}</template>
              </span>
              <span v-if="ep.overview" class="caption secondary ep-desc">{{ ep.overview }}</span>
            </div>
          </button>
        </div>
      </div>
    </div>
  </Sheet>
</template>

<style scoped>
.center-spin { display: grid; place-items: center; padding: 56px 0; }
.wrap { display: flex; flex-direction: column; gap: 14px; }

.hero {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  border-radius: 18px;
  overflow: hidden;
  background: var(--fill-3);
}
.hero-img { width: 100%; height: 100%; object-fit: cover; display: block; }
.hero-scrim {
  position: absolute;
  inset: 0;
  background: linear-gradient(to top, rgba(0, 0, 0, 0.82) 0%, rgba(0, 0, 0, 0.22) 55%, transparent 100%);
}
.hero-meta { position: absolute; left: 16px; right: 16px; bottom: 14px; color: #fff; }
.hero-title { color: #fff; }
.hero-sub { color: rgba(255, 255, 255, 0.8); margin-top: 2px; }

.actions { display: flex; flex-wrap: wrap; gap: 10px; }
.play-main { flex: 1; min-width: 160px; }
.icon-pill { padding: 0 14px; }
.delete-btn { color: var(--red); }
.delete-btn:hover { background: color-mix(in srgb, var(--red) 12%, transparent); }


.mine { padding: 12px 16px; border-radius: 18px; background: var(--cell); }
.overview { color: var(--label); line-height: 1.4; }
.file-pills { display: flex; flex-wrap: wrap; gap: 6px; }
.file-pill {
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--fill-3);
  color: var(--label-2);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.extra { margin-top: -6px; }

.episodes-wrap { display: flex; flex-direction: column; gap: 12px; margin-top: 4px; }
.seasons { display: flex; gap: 8px; overflow-x: auto; scrollbar-width: none; padding-bottom: 2px; }
.seasons::-webkit-scrollbar { display: none; }
.season-pill {
  flex: none;
  height: 32px;
  padding: 0 14px;
  border-radius: 999px;
  background: var(--fill-3);
  color: var(--label-2);
  font-size: 13.5px;
  font-weight: 600;
}
.season-pill.on { background: var(--accent); color: #fff; }

.ep-list { display: flex; flex-direction: column; gap: 8px; }
.ep-row {
  display: flex;
  gap: 12px;
  align-items: flex-start;
  padding: 8px;
  border-radius: 14px;
  background: var(--cell);
  text-align: left;
  transition: background-color 0.15s;
}
.ep-row:hover { background: var(--fill-4); }
.ep-thumb {
  position: relative;
  width: 116px;
  flex-shrink: 0;
  aspect-ratio: 16 / 9;
  border-radius: 9px;
  overflow: hidden;
  background: var(--fill-3);
}
.ep-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
.ep-play {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background: rgba(0, 0, 0, 0.26);
  color: #fff;
  opacity: 0;
  transition: opacity 0.16s;
}
.ep-row:hover .ep-play { opacity: 1; }
.ep-bar { position: absolute; left: 5px; right: 5px; bottom: 5px; height: 3px; border-radius: 2px; background: rgba(255, 255, 255, 0.35); overflow: hidden; }
.ep-bar span { display: block; height: 100%; background: var(--accent); }
.ep-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.ep-top { display: flex; align-items: center; gap: 6px; }
.ep-title { flex: 1; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ep-done { color: var(--green); flex-shrink: 0; }
.ep-desc {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
</style>
