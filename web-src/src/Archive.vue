<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import Icon from '@ui/Icon.vue'
import Spinner from '@ui/Spinner.vue'
import { t } from '@ui/i18n.js'
import ArchiveCard from './ArchiveCard.vue'
import { get } from './media.js'

const props = defineProps({ refresh: { type: Number, default: 0 } })
const emit = defineEmits(['open', 'search'])

const items = ref(null)
const failed = ref('')
const show = ref('all')
const sort = ref('recent')

async function load() {
  try {
    items.value = (await get('/archive')).items
    failed.value = ''
  } catch (e) {
    failed.value = e.message
  }
}
onMounted(load)
watch(() => props.refresh, load)

const tests = {
  all: () => true,
  watched: i => i.status === 'watched',
  watching: i => i.status === 'watching' || i.position_min > 0,
  saved: i => i.status === 'saved',
  unrated: i => i.status === 'watched' && !i.my_rating,
}
const filters = computed(() => [
  { id: 'all', label: t('All', 'Todo') },
  { id: 'watched', label: t('Watched', 'Vistas') },
  { id: 'watching', label: t('Halfway', 'A medias') },
  { id: 'saved', label: t('Not watched', 'Sin ver') },
  { id: 'unrated', label: t('Not rated', 'Sin nota') },
].map(f => ({ ...f, count: (items.value || []).filter(tests[f.id]).length })).filter(f => f.id === 'all' || f.count))

const shown = computed(() => {
  const out = (items.value || []).filter(tests[show.value])
  if (sort.value === 'rating') out.sort((a, b) => (b.my_rating || 0) - (a.my_rating || 0))
  else if (sort.value === 'title') out.sort((a, b) => a.name.localeCompare(b.name))
  return out
})
watch(filters, list => { if (!list.some(f => f.id === show.value)) show.value = 'all' })
</script>

<template>
  <header class="head">
    <div>
      <h1 class="large-title">{{ t('Archive', 'Archivo') }}</h1>
      <p class="footnote secondary">{{ t('Everything you’ve seen, with your ratings, on the disk or not.', 'Todo lo que has visto, con tus notas, esté o no en el disco.') }}</p>
    </div>
    <div v-if="items?.length" class="pills">
      <button type="button" :class="{ on: sort === 'recent' }" @click="sort = 'recent'">{{ t('Recent', 'Recientes') }}</button>
      <button type="button" :class="{ on: sort === 'rating' }" @click="sort = 'rating'">{{ t('Best rated', 'Mejor nota') }}</button>
      <button type="button" :class="{ on: sort === 'title' }" @click="sort = 'title'">A–Z</button>
    </div>
  </header>

  <div v-if="filters.length > 1" class="chips">
    <button v-for="f in filters" :key="f.id" type="button" class="chip" :class="{ on: show === f.id }" @click="show = f.id">
      {{ f.label }} <span class="n">{{ f.count }}</span>
    </button>
  </div>

  <div v-if="!items && failed" class="empty">
    <Icon name="warning" :size="40" class="empty-icon" />
    <h3>{{ t('Couldn’t load the archive', 'No se pudo cargar el archivo') }}</h3>
    <p>{{ failed }}</p>
    <button type="button" class="btn btn-bordered small" @click="load">{{ t('Retry', 'Reintentar') }}</button>
  </div>
  <div v-else-if="!items" class="center"><Spinner :size="24" /></div>
  <div v-else-if="!items.length" class="empty">
    <Icon name="tray" :size="44" class="empty-icon" />
    <h3>{{ t('Nothing here yet', 'Aún no hay nada') }}</h3>
    <p>{{ t('What you watch is kept here by itself. You can also search for a film you’ve already seen and rate it.', 'Lo que veas se guarda aquí solo. También puedes buscar una película que ya hayas visto y ponerle nota.') }}</p>
    <button type="button" class="btn btn-prominent medium" @click="emit('search')">{{ t('Search', 'Buscar') }}</button>
  </div>
  <div v-else class="grid">
    <ArchiveCard v-for="i in shown" :key="i.archive_id" :item="i" @open="emit('open', $event)" />
  </div>
</template>

<style scoped>
.head { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 14px; margin-bottom: 18px; }
.head p { margin-top: 4px; }
.pills { display: inline-flex; padding: 2px; border-radius: 999px; background: var(--fill-3); }
.pills button { height: 30px; padding: 0 12px; border-radius: 999px; font-size: 13px; font-weight: 500; color: var(--label-2); }
.pills button.on { background: var(--cell); color: var(--label); box-shadow: 0 1px 4px rgba(0, 0, 0, 0.1); }
@media (prefers-color-scheme: dark) { .pills button.on { background: #636366; color: #fff; } }
.chips { display: flex; gap: 8px; overflow-x: auto; padding-bottom: 2px; margin-bottom: 20px; scrollbar-width: none; }
.chips::-webkit-scrollbar { display: none; }
.chip { flex: none; height: 32px; padding: 0 13px; border-radius: 999px; background: var(--fill-3); color: var(--label-2); font-size: 13.5px; font-weight: 500; }
.chip.on { background: var(--accent); color: #fff; font-weight: 600; }
.n { opacity: 0.65; font-variant-numeric: tabular-nums; margin-left: 2px; }
.center { display: grid; place-items: center; padding: 64px 0; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 24px 18px; }
@media (max-width: 767px) { .grid { grid-template-columns: repeat(auto-fill, minmax(112px, 1fr)); gap: 18px 12px; } }
</style>
