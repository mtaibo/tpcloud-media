<script setup>
// Media-specific icons drawn on the exact same 24 pt grid and round-cap weight as @ui/Icon.vue.
const paths = {
  play: '<path d="M7.5 5.6v12.8c0 1 1.1 1.6 1.9 1.1l10.2-6.4a1.3 1.3 0 0 0 0-2.2L9.4 4.5c-.8-.5-1.9.1-1.9 1.1Z" fill="currentColor" stroke="none"/>',
  pause: '<rect x="6" y="4.5" width="4.2" height="15" rx="1.4" fill="currentColor" stroke="none"/><rect x="13.8" y="4.5" width="4.2" height="15" rx="1.4" fill="currentColor" stroke="none"/>',
  tv: '<rect x="3" y="5" width="18" height="12.5" rx="2.5"/><path d="M8.5 20.5h7M12 17.5v3"/>',
  rewind10: '<path d="M6.5 8.5A7.5 7.5 0 1 1 5 13"/><path d="M6.5 4.5v4h4"/><path d="M10.2 15v-4.2l-1.2.8M14.3 10.8c1 0 1.6.9 1.6 2.1s-.6 2.1-1.6 2.1-1.6-.9-1.6-2.1.6-2.1 1.6-2.1Z"/>',
  forward10: '<path d="M17.5 8.5A7.5 7.5 0 1 0 19 13"/><path d="M17.5 4.5v4h-4"/><path d="M10.2 15v-4.2l-1.2.8M14.3 10.8c1 0 1.6.9 1.6 2.1s-.6 2.1-1.6 2.1-1.6-.9-1.6-2.1.6-2.1 1.6-2.1Z"/>',
  volume: '<path d="M4.5 9.5h3.8L13 5.5v13l-4.7-4H4.5a1 1 0 0 1-1-1v-3a1 1 0 0 1 1-1Z"/><path d="M16.5 9a4.2 4.2 0 0 1 0 6M19 6.5a7.8 7.8 0 0 1 0 11"/>',
  'volume-mute': '<path d="M4.5 9.5h3.8L13 5.5v13l-4.7-4H4.5a1 1 0 0 1-1-1v-3a1 1 0 0 1 1-1Z"/><path d="m16.5 9.5 4.5 5M21 9.5l-4.5 5"/>',
  subtitles: '<rect x="3" y="5.5" width="18" height="13" rx="2.5"/><path d="M7 13h4M13.5 13H17M7 15.8h6.5M15.5 15.8H17"/>',
  audio: '<path d="M4 12v0M8 8.5v7M12 5.5v13M16 9v6M20 11v2"/>',
  next: '<path d="M5.5 6.2v11.6c0 .9 1 1.4 1.8.9l8.5-5.8a1.1 1.1 0 0 0 0-1.8L7.3 5.3c-.8-.5-1.8 0-1.8.9Z" fill="currentColor" stroke="none"/><rect x="17.2" y="5.5" width="2.3" height="13" rx="1" fill="currentColor" stroke="none"/>',
  pip: '<rect x="3" y="5" width="18" height="14" rx="2.5"/><rect x="11.5" y="11" width="7" height="5.5" rx="1.2" fill="currentColor" stroke="none"/>',
  quality: '<path d="M4 7h16M4 12h16M4 17h16"/><circle cx="8" cy="7" r="2" fill="var(--cell, #1c1c1e)"/><circle cx="15" cy="12" r="2" fill="var(--cell, #1c1c1e)"/><circle cx="10" cy="17" r="2" fill="var(--cell, #1c1c1e)"/>',
  compass: '<circle cx="12" cy="12" r="8.5"/><path d="m15.6 8.4-2.1 5.1-5.1 2.1 2.1-5.1 5.1-2.1Z"/>',
  sparkles: '<path d="M12 3.5 13.8 8.8 19 10.5 13.8 12.2 12 17.5 10.2 12.2 5 10.5 10.2 8.8 12 3.5Z"/><path d="M18.5 16l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8.8-2Z"/>',
}

defineProps({
  name: { type: String, required: true },
  size: { type: [Number, String], default: 20 },
  weight: { type: [Number, String], default: 1.9 },
})
</script>

<template>
  <svg
    class="icon"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="weight"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    v-html="paths[name] || ''"
  />
</template>
