<script setup>
import { computed, ref } from 'vue'
import { t } from '@ui/i18n.js'

// Five stars with halves for a 1-10 rating. Tapping the current rating takes it off.
const props = defineProps({
  value: { type: Number, default: null },
  size: { type: Number, default: 34 },
  readonly: { type: Boolean, default: false },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['rate'])

const hover = ref(null)
const shown = computed(() => hover.value ?? props.value ?? 0)
const fill = star => Math.max(0, Math.min(1, shown.value / 2 - (star - 1)))

function at(e, star) {
  const box = e.currentTarget.getBoundingClientRect()
  return star * 2 - (e.clientX - box.left < box.width / 2 ? 1 : 0)
}
function preview(e, star) {
  if (e.pointerType === 'mouse' && !props.busy) hover.value = at(e, star)
}
function pick(e, star) {
  if (props.busy) return
  const n = at(e, star)
  hover.value = null
  emit('rate', n === props.value ? null : n)
}
function onKey(e) {
  if (props.busy) return
  const now = props.value || 0
  const next = { ArrowRight: now + 1, ArrowUp: now + 1, ArrowLeft: now - 1, ArrowDown: now - 1, Home: 1, End: 10 }[e.key]
  if (next === undefined) return
  e.preventDefault()
  if (next !== now && next <= 10) emit('rate', next < 1 ? null : next)
}
</script>

<template>
  <div
    class="stars"
    :class="{ readonly, busy }"
    :role="readonly ? 'img' : 'slider'"
    :tabindex="readonly ? undefined : 0"
    :aria-label="readonly ? t(`Your rating: ${value} out of 10`, `Tu nota: ${value} de 10`) : t('Your rating', 'Tu nota')"
    :aria-valuemin="readonly ? undefined : 0"
    :aria-valuemax="readonly ? undefined : 10"
    :aria-valuenow="readonly ? undefined : value || 0"
    @pointerleave="hover = null"
    @keydown="!readonly && onKey($event)"
  >
    <span
      v-for="star in 5"
      :key="star"
      class="star"
      :style="{ width: `${size}px`, height: `${size}px` }"
      @pointermove="!readonly && preview($event, star)"
      @click.stop="!readonly && pick($event, star)"
    >
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.6l2.9 5.9 6.5.95-4.7 4.6 1.1 6.5L12 17.5l-5.8 3.05 1.1-6.5-4.7-4.6 6.5-.95z" /></svg>
      <span class="on" :style="{ width: `${fill(star) * 100}%` }">
        <svg viewBox="0 0 24 24" aria-hidden="true" :style="{ width: `${size}px`, height: `${size}px` }"><path d="M12 2.6l2.9 5.9 6.5.95-4.7 4.6 1.1 6.5L12 17.5l-5.8 3.05 1.1-6.5-4.7-4.6 6.5-.95z" /></svg>
      </span>
    </span>
  </div>
</template>

<style scoped>
.stars { display: inline-flex; border-radius: 8px; touch-action: manipulation; }
.stars:not(.readonly) { cursor: pointer; }
.stars.busy { opacity: 0.6; }
.star { position: relative; display: block; flex: none; color: var(--fill-2); }
.star svg { display: block; width: 100%; height: 100%; fill: currentColor; stroke: currentColor; stroke-width: 1.2; stroke-linejoin: round; }
.on { position: absolute; inset: 0 auto 0 0; overflow: hidden; color: var(--yellow); }
.on svg { max-width: none; }
</style>
