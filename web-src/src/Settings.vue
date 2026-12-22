<script setup>
import { computed, ref } from 'vue'
import ListRow from '@ui/ListRow.vue'
import ListSection from '@ui/ListSection.vue'
import Spinner from '@ui/Spinner.vue'
import { toast } from '@ui/dialog.js'
import { t } from '@ui/i18n.js'
import { bytes, get, post } from './media.js'

const props = defineProps({ status: { type: Object, default: null } })
const code = ref('')
const approving = ref(false)
const creds = ref(null)
const server = `${location.origin}/media/jellyfin`

async function approve() {
  approving.value = true
  try {
    await post('/jellyfin/quickconnect', { code: code.value })
    toast(t('Approved: that device is signed in', 'Aprobado: ese dispositivo ya ha entrado'))
    code.value = ''
  } catch (e) {
    toast(e.message, 'warning')
  } finally {
    approving.value = false
  }
}
async function reveal() {
  try { creds.value = await get('/jellyfin/credentials') } catch (e) { toast(e.message, 'warning') }
}
async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast(t('Copied', 'Copiado')) } catch { /* not allowed */ }
}

const icons = { jellyfin: ['film', 'purple'], radarr: ['film', 'yellow'], sonarr: ['tray', 'blue'], prowlarr: ['magnifyingglass', 'orange'], qbittorrent: ['download', 'green'] }
const names = { jellyfin: 'Jellyfin', radarr: 'Radarr', sonarr: 'Sonarr', prowlarr: 'Prowlarr', qbittorrent: 'qBittorrent' }
const what = computed(() => ({
  jellyfin: t('Library and player', 'Biblioteca y reproductor'),
  radarr: t('Films', 'Películas'),
  sonarr: t('Series', 'Series'),
  prowlarr: props.status?.indexers === 0 ? t('No indexers yet', 'Aún sin indexadores') : t(`${props.status?.indexers ?? '…'} indexers`, `${props.status?.indexers ?? '…'} indexadores`),
  qbittorrent: t('Downloads', 'Descargas'),
}))
const disk = computed(() => props.status?.disk)
</script>

<template>
  <div class="column">
  <ListSection :header="t('Phones and TVs', 'Móviles y teles')" :footer="t('In Swiftfin, Jellyfin’s TV apps and others: choose Quick Connect and type here the code they show.', 'En Swiftfin, las apps de Jellyfin para la tele y otras: elige Quick Connect y escribe aquí el código que te enseñan.')">
    <div class="row no-icon qc">
      <input v-model="code" class="row-input" inputmode="numeric" maxlength="12" :placeholder="t('Quick Connect code', 'Código de Quick Connect')" @keydown.enter="approve" />
      <button class="btn btn-prominent small" :disabled="code.length < 4 || approving" @click="approve">
        <Spinner v-if="approving" :size="14" /> {{ t('Approve', 'Aprobar') }}
      </button>
    </div>
  </ListSection>

  <ListSection :header="t('Infuse and other players', 'Infuse y otros reproductores')" :footer="t('Video only plays at home or over Tailscale, never through the public address.', 'El vídeo solo se ve en casa o con Tailscale, nunca por la dirección pública.')">
    <ListRow :title="t('Server', 'Servidor')" :value="server" wrap-value clickable :chevron="false" @click="copy(server)" />
    <template v-if="creds">
      <ListRow :title="t('User', 'Usuario')" :value="creds.username" clickable :chevron="false" @click="copy(creds.username)" />
      <ListRow :title="t('Password', 'Contraseña')" :value="creds.password" wrap-value clickable :chevron="false" @click="copy(creds.password)" />
    </template>
    <ListRow v-else :title="t('Show my user and password', 'Ver mi usuario y contraseña')" accent clickable :chevron="false" @click="reveal" />
  </ListSection>

  <ListSection v-if="status?.admin" :header="t('Apps', 'Apps')" icons>
    <ListRow v-for="(a, id) in status.apps" :key="id" :title="names[id]" :subtitle="what[id]" :value="a.up ? '' : t('Stopped', 'Parada')" :href="a.path" :icon="icons[id][0]" :tint="icons[id][1]" />
  </ListSection>

  <ListSection v-if="disk" :header="t('Storage', 'Almacenamiento')">
    <div class="row no-icon storage">
      <span class="track"><span :style="{ width: `${100 - (100 * disk.free) / disk.total}%` }" /></span>
      <span class="footnote secondary">{{ t(`${bytes(disk.free)} free of ${bytes(disk.total)}`, `${bytes(disk.free)} libres de ${bytes(disk.total)}`) }}</span>
    </div>
  </ListSection>
  </div>
</template>

<style scoped>
.column { max-width: 720px; }
.qc .row-input::placeholder { letter-spacing: 0; }
.qc { gap: 12px; }
.qc .row-input { flex: 1; font-size: 17px; letter-spacing: 2px; }
.qc .btn { gap: 6px; }
.storage { flex-direction: column; align-items: stretch; gap: 8px; padding-top: 14px; padding-bottom: 14px; }
.track { display: block; height: 8px; border-radius: 4px; background: var(--fill-3); overflow: hidden; }
.track span { display: block; height: 100%; background: var(--accent); }
</style>
