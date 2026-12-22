<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import Icon from '@ui/Icon.vue'
import ListSection from '@ui/ListSection.vue'
import { t } from '@ui/i18n.js'
import { bytes, get } from './media.js'

const emit = defineEmits(['count'])
const list = ref(null)
let timer = null

async function load() {
  try {
    const res = await get('/downloads')
    list.value = res.downloads || []
    emit('count', list.value.length)
  } catch {
    list.value = list.value || []
  }
}
onMounted(() => { load(); timer = setInterval(load, 5000) })
onBeforeUnmount(() => clearInterval(timer))

const state = d => ({
  downloading: t('Downloading', 'Descargando'),
  importPending: t('Moving to the library', 'Pasándola a la biblioteca'),
  importing: t('Moving to the library', 'Pasándola a la biblioteca'),
  importBlocked: t('Import needs attention', 'Importación pendiente de revisar'),
  failedPending: t('Failed', 'Ha fallado'),
  queued: t('Waiting', 'En espera'),
  paused: t('Paused', 'En pausa'),
}[d.state] || d.state)
</script>

<template>
  <header class="view-head">
    <h1 class="large-title">{{ t('Downloads', 'Descargas') }}</h1>
  </header>

  <div v-if="list && !list.length" class="empty">
    <Icon name="download" :size="42" class="empty-icon" />
    <h3>{{ t('Nothing downloading', 'Nada descargándose') }}</h3>
    <p>{{ t('Titles you request appear here while they arrive.', 'Lo que pidas aparece aquí mientras llega.') }}</p>
  </div>

  <ListSection v-else-if="list" class="column">
    <div v-for="(d, i) in list" :key="i" class="row no-icon dl">
      <div class="dl-text">
        <span class="headline">{{ d.title }}</span>
        <span class="footnote secondary">
          <template v-if="d.kind === 'series' && d.detail">{{ d.detail }} · </template>{{ state(d) }}
        </span>
        <span class="track"><span :style="{ width: `${d.progress}%` }" /></span>
        <span class="caption secondary">
          {{ d.progress }} % · {{ bytes(d.size) }}<template v-if="d.eta"> · {{ t('left', 'quedan') }} {{ d.eta }}</template>
        </span>
        <span v-if="d.problem" class="caption problem">{{ d.problem }}</span>
      </div>
    </div>
  </ListSection>
</template>

<style scoped>
.view-head { margin-bottom: 22px; }
.column { max-width: 720px; }
.dl { padding-top: 12px; padding-bottom: 12px; }
.dl-text { display: flex; flex-direction: column; gap: 3px; width: 100%; min-width: 0; }
.dl-text .headline { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.track { display: block; height: 6px; margin: 6px 0 2px; border-radius: 3px; background: var(--fill-3); overflow: hidden; }
.track span { display: block; height: 100%; border-radius: 3px; background: var(--accent); transition: width 0.4s; }
.problem { color: var(--orange); }
</style>
