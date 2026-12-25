<script setup>
import { ref, watch } from 'vue'
import { toast } from '@ui/dialog.js'
import { t } from '@ui/i18n.js'
import StarRating from './StarRating.vue'
import { post } from './media.js'

// The stars of one title and saving them. `target` says which: {item_id}, {archive_id} or
// {kind, tmdb_id, tvdb_id} for something that was never in the library.
const props = defineProps({
  target: { type: Object, required: true },
  value: { type: Number, default: null },
  title: { type: String, default: '' },
})
const emit = defineEmits(['rated'])

const mine = ref(props.value)
const busy = ref(false)
watch(() => props.value, v => { mine.value = v })

async function rate(n) {
  const before = mine.value
  mine.value = n
  busy.value = true
  try {
    emit('rated', await post('/rate', { ...props.target, rating: n }))
  } catch (e) {
    mine.value = before
    toast(e.message, 'warning')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="rate">
    <span class="footnote secondary label">{{ title || t('Your rating', 'Tu nota') }}</span>
    <div class="line">
      <StarRating :value="mine" :busy="busy" @rate="rate" />
      <span v-if="mine" class="num">{{ mine }}<small>/10</small></span>
    </div>
  </div>
</template>

<style scoped>
.rate { display: flex; flex-direction: column; gap: 6px; }
.label { font-weight: 600; }
.line { display: flex; align-items: center; gap: 12px; min-height: 34px; }
.num { font-size: 20px; font-weight: 700; font-variant-numeric: tabular-nums; }
.num small { font-size: 13px; font-weight: 500; color: var(--label-2); }
</style>
