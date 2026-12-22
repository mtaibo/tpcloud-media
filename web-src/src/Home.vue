<script setup>
import { onMounted, ref } from 'vue'
import Icon from '@ui/Icon.vue'
import { t } from '@ui/i18n.js'
import { get, openPlayer } from './media.js'

defineProps({ status: { type: Object, default: null } })
defineEmits(['search'])
const data = ref(null)
const failed = ref('')
const opening = ref('')

// What was there last time shows at once; the fresh answer replaces it.
try { data.value = JSON.parse(sessionStorage.getItem('media-home') || 'null') } catch { /* nothing kept */ }

onMounted(async () => {
  try {
    data.value = await get('/home')
    sessionStorage.setItem('media-home', JSON.stringify(data.value))
  } catch (e) {
    failed.value = e.message
  }
})

async function play(item) {
  opening.value = item.id
  try { await openPlayer(item.id) } finally { opening.value = '' }
}
const empty = d => d && !d.resume.length && !d.movies.length && !d.series.length
</script>

<template>
  <div v-if="!data && failed" class="empty">
    <Icon name="warning" :size="40" class="empty-icon" />
    <h3>{{ t('Jellyfin isn’t answering', 'Jellyfin no responde') }}</h3>
    <p>{{ t('It may still be starting. Try again in a minute.', 'Puede que aún esté arrancando. Vuelve a intentarlo en un minuto.') }}</p>
  </div>

  <div v-else-if="empty(data)" class="empty">
    <Icon name="film" :size="44" class="empty-icon" />
    <h3>{{ t('Nothing to watch yet', 'Aún no hay nada que ver') }}</h3>
    <p>{{ t('Look for a film or a series and ask for it.', 'Busca una película o una serie y pídela.') }}</p>
    <button class="btn btn-prominent medium" @click="$emit('search')">{{ t('Search', 'Buscar') }}</button>
  </div>

  <template v-else-if="data">
    <section v-if="data.resume.length" class="section">
      <h2 class="title-2 shelf-title">{{ t('Continue watching', 'Seguir viendo') }}</h2>
      <div class="shelf">
        <button v-for="i in data.resume" :key="i.id" class="wide-card" :class="{ busy: opening === i.id }" @click="play(i)">
          <span class="art wide"><img :src="i.backdrop" alt="" loading="lazy" @error="e => (e.target.src = i.image)" />
            <span class="bar"><span :style="{ width: `${i.progress}%` }" /></span></span>
          <span class="subheadline name">{{ i.name }}</span>
          <span v-if="i.episode" class="footnote secondary">{{ i.episode }}</span>
        </button>
      </div>
    </section>

    <section v-for="shelf in [['movies', t('Films', 'Películas')], ['series', t('Series', 'Series')]]" v-show="data[shelf[0]].length" :key="shelf[0]" class="section">
      <h2 class="title-2 shelf-title">{{ shelf[1] }}</h2>
      <div class="shelf">
        <button v-for="i in data[shelf[0]]" :key="i.id" class="poster-card" :class="{ busy: opening === i.id }" @click="play(i)">
          <span class="art"><img :src="i.image" alt="" loading="lazy" /></span>
          <span class="subheadline name">{{ i.name }}</span>
          <span class="footnote secondary">{{ i.year }}</span>
        </button>
      </div>
    </section>

    <button class="btn btn-glass medium all" @click="openPlayer()"><Icon name="arrow-out" :size="18" /> {{ t('Open the whole library in Jellyfin', 'Abrir toda la biblioteca en Jellyfin') }}</button>
  </template>
</template>

<style scoped>
.shelf { display: flex; gap: 16px; overflow-x: auto; padding: 0 4px 10px; scroll-snap-type: x proximity; scrollbar-width: none; }
.shelf::-webkit-scrollbar { display: none; }
.poster-card, .wide-card { flex: none; display: flex; flex-direction: column; gap: 2px; text-align: left; background: none; border: 0; padding: 0; cursor: pointer; scroll-snap-align: start; transition: transform 0.2s var(--ease, ease); }
.poster-card { width: 150px; }
.wide-card { width: 280px; }
.poster-card:active, .wide-card:active { transform: scale(0.97); }
.busy { opacity: 0.6; }
.art { position: relative; display: block; aspect-ratio: 2 / 3; border-radius: 12px; overflow: hidden; background: var(--fill-3); margin-bottom: 6px; }
.art.wide { aspect-ratio: 16 / 9; }
.art img { width: 100%; height: 100%; object-fit: cover; display: block; }
.name { color: var(--label); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.bar { position: absolute; left: 10px; right: 10px; bottom: 10px; height: 4px; border-radius: 2px; background: rgba(255, 255, 255, 0.35); overflow: hidden; }
.bar span { display: block; height: 100%; background: #fff; }
.all { margin: 4px 4px 0; gap: 8px; }
@media (max-width: 767px) { .poster-card { width: 118px; } .wide-card { width: 240px; } }
</style>
