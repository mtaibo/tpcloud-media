<script setup>
import { ref, watch } from 'vue'
import Icon from '@ui/Icon.vue'
import { t } from '@ui/i18n.js'
import MediaIcon from './MediaIcon.vue'

const props = defineProps({
  item: { type: Object, required: true },
  compact: { type: Boolean, default: false },
})
const emit = defineEmits(['play', 'info'])

const loaded = ref(false)
const broken = ref(false)

watch(() => props.item.image, () => {
  loaded.value = false
  broken.value = false
})

function onCardClick() {
  // Movies play immediately on 1 click; series open their clean season/episode sheet.
  if (props.item.kind === 'series' && props.item.type === 'Series') {
    emit('info', props.item)
  } else {
    emit('play', props.item)
  }
}
</script>

<template>
  <div class="poster-card" :class="{ compact }">
    <div
      class="art"
      role="button"
      tabindex="0"
      :aria-label="item.name"
      @click="onCardClick"
      @keydown.enter.prevent="onCardClick"
      @keydown.space.prevent="onCardClick"
    >
      <img
        v-if="item.image && !broken"
        :src="item.image"
        :alt="item.name"
        loading="lazy"
        decoding="async"
        :class="{ ready: loaded }"
        @load="loaded = true"
        @error="broken = true"
      />
      <div v-if="!item.image || broken" class="fallback">
        <Icon :name="item.kind === 'series' ? 'pages' : 'film'" :size="28" class="fallback-icon" />
        <span class="caption fallback-title">{{ item.name }}</span>
      </div>

      <span class="scrim" aria-hidden="true">
        <span class="play-badge">
          <MediaIcon :name="item.kind === 'series' && item.type === 'Series' ? 'tv' : 'play'" :size="20" />
        </span>
      </span>

      <button
        v-if="item.kind === 'movie'"
        type="button"
        class="more-btn"
        :title="t('Details', 'Detalles')"
        :aria-label="t('Details', 'Detalles')"
        @click.stop="emit('info', item)"
      >
        <Icon name="ellipsis" :size="15" />
      </button>

      <span v-if="item.played" class="watched-dot" :title="t('Watched', 'Vista')">
        <Icon name="checkmark" :size="11" :weight="3" />
      </span>
      <span v-else-if="item.unplayed_count > 0 && item.kind === 'series'" class="count-pill">
        {{ item.unplayed_count }}
      </span>

      <span v-if="item.progress > 0 && !item.played" class="progress-bar">
        <span :style="{ width: `${Math.min(100, item.progress)}%` }" />
      </span>
    </div>

    <div class="meta" @click="onCardClick">
      <span class="subheadline name">{{ item.name }}</span>
      <span class="footnote secondary sub">
        <template v-if="item.year">{{ item.year }}</template>
        <template v-if="item.year && item.runtime_min"> · </template>
        <template v-if="item.runtime_min">{{ item.runtime_min }} min</template>
      </span>
    </div>
  </div>
</template>

<style scoped>
.poster-card {
  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
  width: 100%;
}
.poster-card.compact {
  flex: none;
  width: 162px;
  scroll-snap-align: start;
}
.art {
  position: relative;
  width: 100%;
  aspect-ratio: 2 / 3;
  border-radius: 14px;
  overflow: hidden;
  background: var(--fill-3);
  cursor: pointer;
  box-shadow: 0 0 0 0.5px rgba(0, 0, 0, 0.08), 0 4px 16px rgba(0, 0, 0, 0.08);
  transition: transform 0.25s var(--ease), box-shadow 0.25s var(--ease);
}
@media (prefers-color-scheme: dark) {
  .art {
    box-shadow: 0 0 0 0.5px rgba(255, 255, 255, 0.1), 0 6px 20px rgba(0, 0, 0, 0.45);
  }
}
@media (hover: hover) {
  .art:hover {
    transform: translateY(-2px);
    box-shadow: 0 0 0 0.5px rgba(255, 255, 255, 0.16), 0 12px 28px rgba(0, 0, 0, 0.22);
  }
}
.art:active { transform: scale(0.97); }
.art img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  opacity: 0;
  transition: opacity 0.28s ease;
}
.art img.ready { opacity: 1; }

.fallback {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 14px;
  text-align: center;
  background: linear-gradient(160deg, var(--fill-3), var(--fill-2));
}
.fallback-icon { color: var(--label-3); }
.fallback-title {
  color: var(--label-2);
  font-weight: 600;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.scrim {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background: rgba(0, 0, 0, 0.28);
  opacity: 0;
  transition: opacity 0.18s ease;
  pointer-events: none;
}
@media (hover: hover) {
  .art:hover .scrim,
  .art:focus-visible .scrim { opacity: 1; }
}
.play-badge {
  width: 48px;
  height: 48px;
  display: grid;
  place-items: center;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.88);
  color: #000;
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.32);
  transform: scale(0.92);
  transition: transform 0.22s var(--spring);
}
@media (hover: hover) {
  .art:hover .play-badge { transform: scale(1); }
}

.more-btn {
  position: absolute;
  top: 8px;
  right: 8px;
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border-radius: 50%;
  background: rgba(24, 24, 28, 0.72);
  color: #fff;
  -webkit-backdrop-filter: blur(12px);
  backdrop-filter: blur(12px);
  opacity: 0;
  transition: opacity 0.16s ease, background-color 0.16s ease, transform 0.16s ease;
}
.more-btn:hover { background: rgba(24, 24, 28, 0.92); transform: scale(1.06); }
@media (hover: hover) {
  .art:hover .more-btn,
  .art:focus-within .more-btn { opacity: 1; }
}
@media (hover: none) {
  .more-btn { opacity: 0.9; }
}

.watched-dot {
  position: absolute;
  top: 8px;
  left: 8px;
  width: 20px;
  height: 20px;
  display: grid;
  place-items: center;
  border-radius: 50%;
  background: color-mix(in srgb, var(--green) 90%, transparent);
  color: #fff;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.3);
}
.count-pill {
  position: absolute;
  top: 8px;
  left: 8px;
  min-width: 22px;
  height: 20px;
  padding: 0 6px;
  display: grid;
  place-items: center;
  border-radius: 999px;
  background: rgba(20, 20, 24, 0.76);
  color: #fff;
  font-size: 11px;
  font-weight: 700;
  -webkit-backdrop-filter: blur(10px);
  backdrop-filter: blur(10px);
}

.progress-bar {
  position: absolute;
  left: 8px;
  right: 8px;
  bottom: 8px;
  height: 4px;
  border-radius: 2px;
  background: rgba(255, 255, 255, 0.3);
  overflow: hidden;
}
.progress-bar span {
  display: block;
  height: 100%;
  background: var(--accent);
  border-radius: 2px;
}

.meta {
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding: 0 2px;
  cursor: pointer;
}
.name {
  color: var(--label);
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sub {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

@media (max-width: 767px) {
  .poster-card.compact { width: 122px; }
}
</style>
