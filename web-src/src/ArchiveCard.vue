<script setup>
import { ref } from 'vue'
import Icon from '@ui/Icon.vue'
import { t } from '@ui/i18n.js'
import StarRating from './StarRating.vue'

defineProps({
  item: { type: Object, required: true },
  compact: { type: Boolean, default: false },
})
const emit = defineEmits(['open'])
const broken = ref(false)
</script>

<template>
  <button type="button" class="arc-card" :class="{ compact }" @click="emit('open', item)">
    <span class="art">
      <img v-if="!broken" :src="item.image" :alt="item.name" loading="lazy" decoding="async" @error="broken = true" />
      <span v-else class="fallback"><Icon name="film" :size="28" /></span>
      <span v-if="item.installed" class="tag caption"><Icon name="check-circle" :size="13" /> {{ t('On disk', 'En disco') }}</span>
      <span v-if="item.progress > 0" class="bar"><span :style="{ width: `${Math.min(100, item.progress)}%` }" /></span>
    </span>
    <span class="subheadline name">{{ item.name }}</span>
    <StarRating v-if="item.my_rating" readonly :value="item.my_rating" :size="15" />
    <span v-else class="footnote secondary">
      {{ item.status === 'saved' ? t('Not watched', 'Sin ver') : item.status === 'watching' ? t('Halfway', 'A medias') : t('Not rated', 'Sin nota') }}
    </span>
  </button>
</template>

<style scoped>
.arc-card { display: flex; flex-direction: column; align-items: flex-start; gap: 5px; min-width: 0; width: 100%; text-align: left; }
.arc-card.compact { flex: none; width: 162px; scroll-snap-align: start; }
.art {
  position: relative;
  width: 100%;
  aspect-ratio: 2 / 3;
  margin-bottom: 2px;
  border-radius: 14px;
  overflow: hidden;
  background: var(--fill-3);
  box-shadow: 0 0 0 0.5px rgba(0, 0, 0, 0.08), 0 4px 14px rgba(0, 0, 0, 0.08);
  transition: transform 0.22s var(--ease);
}
.arc-card:active .art { transform: scale(0.97); }
.art img { width: 100%; height: 100%; object-fit: cover; display: block; }
.fallback { position: absolute; inset: 0; display: grid; place-items: center; color: var(--label-3); }
.tag {
  position: absolute;
  left: 8px;
  bottom: 10px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  border-radius: 999px;
  color: #fff;
  font-weight: 600;
  background: rgba(16, 16, 20, 0.66);
  -webkit-backdrop-filter: blur(10px);
  backdrop-filter: blur(10px);
}
.bar { position: absolute; left: 8px; right: 8px; bottom: 5px; height: 3px; border-radius: 2px; background: rgba(255, 255, 255, 0.35); overflow: hidden; }
.bar span { display: block; height: 100%; background: var(--accent); }
.name { width: 100%; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
@media (max-width: 767px) { .arc-card.compact { width: 124px; } }
</style>
