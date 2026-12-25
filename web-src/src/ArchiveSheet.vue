<script setup>
import { computed, ref, watch } from 'vue'
import Icon from '@ui/Icon.vue'
import Sheet from '@ui/Sheet.vue'
import Spinner from '@ui/Spinner.vue'
import { confirmDestructive, toast } from '@ui/dialog.js'
import { locale, t } from '@ui/i18n.js'
import RateBlock from './RateBlock.vue'
import { del, get, post } from './media.js'

// A title that's in the archive but not on the disk.
const props = defineProps({ item: { type: Object, default: null } })
const emit = defineEmits(['close', 'changed', 'requested'])

const open = computed({
  get: () => Boolean(props.item),
  set: v => { if (!v) emit('close') },
})
const detail = ref(null)
const asking = ref(false)

watch(() => props.item, async item => {
  detail.value = item
  if (!item) return
  try {
    const fresh = await get(`/archive/${item.archive_id}`)
    if (props.item === item) detail.value = fresh
  } catch (e) {
    toast(e.message, 'warning')
  }
})

const day = ts => new Date(ts * 1000).toLocaleDateString(locale(), { day: 'numeric', month: 'long', year: 'numeric' })

const facts = computed(() => {
  const d = detail.value
  const out = []
  if (d.watched_at) out.push({ icon: 'check-circle', text: t(`Watched on ${day(d.watched_at)}`, `Vista el ${day(d.watched_at)}`) })
  if (d.position_min) out.push({ icon: 'clock', text: t(`You stopped at minute ${d.position_min} of ${d.runtime_min}`, `Te quedaste en el minuto ${d.position_min} de ${d.runtime_min}`) })
  if (d.episodes_watched) out.push({ icon: 'list', text: d.episodes_watched === 1 ? t('1 episode watched', '1 episodio visto') : t(`${d.episodes_watched} episodes watched`, `${d.episodes_watched} episodios vistos`) })
  out.push({ icon: 'tray', text: t('Kept in the archive, not on the disk', 'Guardada en el archivo, no ocupa disco') })
  return out
})

async function download() {
  const d = detail.value
  asking.value = true
  try {
    await post('/request', {
      kind: d.kind,
      id: (d.kind === 'movie' ? d.tmdb_id : d.tvdb_id) || 0,
      tmdb_id: d.tmdb_id,
      title: d.original_title || d.name,
      year: d.year,
    })
    detail.value = { ...d, state: 'requested' }
    toast(t('Requested: it starts as soon as it’s found', 'Pedida: empieza en cuanto se encuentre'))
    emit('requested')
  } catch (e) {
    toast(e.message, 'warning')
  } finally {
    asking.value = false
  }
}

async function forget() {
  const ok = await confirmDestructive(
    t(`Remove “${detail.value.name}” from the archive?`, `¿Quitar «${detail.value.name}» del archivo?`),
    t('Its rating and history will be lost.', 'Se perderán su nota y su historial.'),
    t('Remove', 'Quitar'),
  )
  if (!ok) return
  try {
    await del(`/archive/${detail.value.archive_id}`)
    emit('changed')
    emit('close')
  } catch (e) {
    toast(e.message, 'warning')
  }
}

function rated(rec) {
  detail.value = { ...rec, state: detail.value.state }
  emit('changed')
}
</script>

<template>
  <Sheet v-model:open="open" :title="detail?.name || ''">
    <div v-if="detail" class="wrap">
      <div class="top">
        <img :src="detail.image" :alt="detail.name" class="poster" @error="e => { e.target.style.visibility = 'hidden' }" />
        <div class="meta">
          <h2 class="title-3">{{ detail.name }}</h2>
          <p class="footnote secondary">
            <template v-if="detail.year">{{ detail.year }} · </template>{{ detail.kind === 'movie' ? t('Film', 'Película') : t('Series', 'Serie') }}
            <template v-if="detail.runtime_min"> · {{ detail.runtime_min }} min</template>
            <template v-if="detail.rating"> · ★ {{ detail.rating }}</template>
          </p>
          <RateBlock class="mine" :target="{ archive_id: detail.archive_id }" :value="detail.my_rating" @rated="rated" />
        </div>
      </div>

      <ul class="facts">
        <li v-for="f in facts" :key="f.icon" class="subheadline"><Icon :name="f.icon" :size="17" class="secondary" /> {{ f.text }}</li>
      </ul>

      <div class="actions">
        <span v-if="detail.state === 'downloading'" class="badge blue">{{ t('Downloading', 'Descargando') }}</span>
        <span v-else-if="detail.state === 'requested'" class="badge blue">{{ t('Requested', 'Pedida') }}</span>
        <button v-else type="button" class="btn btn-prominent medium" :disabled="asking" @click="download">
          <Spinner v-if="asking" :size="16" style="color: #fff" /><Icon v-else name="download" :size="17" />
          {{ t('Download again', 'Volver a descargar') }}
        </button>
        <button type="button" class="btn btn-plain medium forget" @click="forget">{{ t('Remove from archive', 'Quitar del archivo') }}</button>
      </div>

      <p v-if="detail.overview" class="callout overview">{{ detail.overview }}</p>
      <p v-if="detail.genres?.length" class="footnote secondary">{{ detail.genres.join(' · ') }}</p>
    </div>
  </Sheet>
</template>

<style scoped>
.wrap { display: flex; flex-direction: column; gap: 16px; }
.top { display: flex; gap: 16px; align-items: flex-start; }
.poster { width: 118px; flex-shrink: 0; aspect-ratio: 2 / 3; object-fit: cover; border-radius: 12px; background: var(--fill-3); }
.meta { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
.mine { margin-top: 8px; }
.facts { list-style: none; margin: 0; padding: 12px 16px; border-radius: 18px; background: var(--cell); display: flex; flex-direction: column; gap: 10px; }
.facts li { display: flex; align-items: center; gap: 10px; }
.actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.forget { color: var(--red); }
.overview { line-height: 1.42; }
</style>
