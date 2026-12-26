<script setup>
import { computed, ref, watch } from 'vue'
import Icon from '@ui/Icon.vue'
import ListRow from '@ui/ListRow.vue'
import ListSection from '@ui/ListSection.vue'
import Spinner from '@ui/Spinner.vue'
import { toast } from '@ui/dialog.js'
import { t } from '@ui/i18n.js'
import { bytes, get, post } from './media.js'

const props = defineProps({ status: { type: Object, default: null } })
const emit = defineEmits(['updated'])

const code = ref('')
const approving = ref(false)
const creds = ref(null)
const advancedOpen = ref(false)
const server = `${location.origin}/media/jellyfin`

// Discover & TMDB settings (admin)
const tmdbKey = ref('')
const region = ref(props.status?.discover?.region || 'ES')
const defaultMode = ref(props.status?.discover?.default_mode || 'catalog')
const savingDiscover = ref(false)

watch(() => props.status?.discover, cfg => {
  if (!cfg) return
  region.value = cfg.region || 'ES'
  defaultMode.value = cfg.default_mode || 'catalog'
}, { immediate: true })

async function saveDiscover(clearKey = false) {
  savingDiscover.value = true
  try {
    const body = { region: region.value, default_mode: defaultMode.value }
    if (clearKey) body.tmdb_key = ''
    else if (tmdbKey.value.trim()) body.tmdb_key = tmdbKey.value.trim()
    await post('/discover/settings', body)
    tmdbKey.value = ''
    toast(t('Discover settings saved', 'Ajustes de Explorar guardados'))
    emit('updated')
  } catch (e) {
    toast(e.message, 'warning')
  } finally {
    savingDiscover.value = false
  }
}

// Quality new films are asked for in (admin)
const films = ref('4k')
const savingQuality = ref(false)

watch(() => props.status?.quality, cfg => {
  if (cfg && !savingQuality.value) films.value = cfg.films
}, { immediate: true })

async function saveQuality() {
  savingQuality.value = true
  try {
    await post('/quality', { films: films.value })
    toast(t('Quality saved', 'Calidad guardada'))
    emit('updated')
  } catch (e) {
    films.value = props.status?.quality?.films || '4k'
    toast(e.message, 'warning')
  } finally {
    savingQuality.value = false
  }
}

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
  try {
    creds.value = await get('/jellyfin/credentials')
  } catch (e) {
    toast(e.message, 'warning')
  }
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text)
    toast(t('Copied', 'Copiado'))
  } catch { /* clipboard denied */ }
}

const adminTools = computed(() => {
  if (!props.status?.admin || !props.status?.apps) return []
  const apps = props.status.apps
  const order = [
    {
      id: 'prowlarr',
      name: 'Prowlarr',
      sub: props.status.indexers === 0 ? t('No indexers yet', 'Sin indexadores aún') : t(`${props.status.indexers ?? '…'} indexers`, `${props.status.indexers ?? '…'} indexadores`),
    },
    { id: 'radarr', name: 'Radarr', sub: t('Films automation', 'Gestión de películas') },
    { id: 'sonarr', name: 'Sonarr', sub: t('Series automation', 'Gestión de series') },
    { id: 'qbittorrent', name: 'qBittorrent', sub: t('Torrent engine', 'Motor de descargas') },
    { id: 'jellyfin', name: 'Jellyfin Web', sub: t('Native server console', 'Consola nativa del servidor') },
  ]
  return order.filter(o => apps[o.id]?.path).map(o => ({ ...o, up: apps[o.id].up, path: apps[o.id].path }))
})

const disk = computed(() => props.status?.disk)
const usedPct = computed(() => (disk.value?.total ? Math.round(((disk.value.total - disk.value.free) / disk.value.total) * 100) : 0))
</script>

<template>
  <header class="view-head">
    <h1 class="large-title">{{ t('Devices & settings', 'Dispositivos y ajustes') }}</h1>
  </header>

  <div class="column">
    <ListSection
      :header="t('TVs and other devices', 'Teles y otros dispositivos')"
      :footer="t('In Jellyfin for TV, Swiftfin or another screen: point it at the server below, choose Quick Connect and type the code shown on screen.', 'En la app de Jellyfin de una tele, Swiftfin u otra pantalla: pon la dirección de abajo, elige Quick Connect y escribe aquí el código que aparece en la tele.')"
    >
      <div class="row no-icon qc">
        <input
          v-model="code"
          class="row-input"
          inputmode="numeric"
          maxlength="12"
          :placeholder="t('Quick Connect code', 'Código de Quick Connect')"
          @keydown.enter="approve"
        />
        <button type="button" class="btn btn-prominent small" :disabled="code.length < 4 || approving" @click="approve">
          <Spinner v-if="approving" :size="14" style="color: #fff" /> {{ t('Approve', 'Aprobar') }}
        </button>
      </div>
    </ListSection>

    <ListSection
      :header="t('External players', 'Reproductores externos')"
      :footer="t('Works at home and away via your TPCloud address. Tap any row to copy.', 'Funciona tanto en casa como fuera usando tu dirección de TPCloud. Pulsa cualquier fila para copiarla.')"
    >
      <ListRow :title="t('Server', 'Servidor')" :value="server" wrap-value clickable :chevron="false" @click="copy(server)" />
      <template v-if="creds">
        <ListRow :title="t('User', 'Usuario')" :value="creds.username" clickable :chevron="false" @click="copy(creds.username)" />
        <ListRow :title="t('Password', 'Contraseña')" :value="creds.password" wrap-value clickable :chevron="false" @click="copy(creds.password)" />
      </template>
      <ListRow v-else :title="t('Show my user and password', 'Ver mi usuario y contraseña')" accent clickable :chevron="false" @click="reveal" />
    </ListSection>

    <ListSection
      v-if="status?.admin"
      :header="t('Quality', 'Calidad')"
      :footer="t('For films you request from now on. With 4K, a film that only exists in 1080p is downloaded like that and replaced when it comes out in 4K. Series are always in 1080p.', 'Para las películas que pidas a partir de ahora. Con 4K, si una solo está en 1080p se descarga así y se sustituye cuando salga en 4K. Las series van siempre en 1080p.')"
    >
      <div class="row no-icon field-row">
        <label class="row-label" for="films-quality">{{ t('Films', 'Películas') }}</label>
        <select id="films-quality" v-model="films" class="row-select" :disabled="savingQuality" @change="saveQuality">
          <option value="4k">{{ t('4K when available', '4K si la hay') }}</option>
          <option value="1080p">1080p</option>
        </select>
      </div>
    </ListSection>

    <!-- Discover & TMDB optional configuration -->
    <ListSection
      v-if="status?.admin"
      :header="t('Explore & recommendations', 'Explorar y recomendaciones')"
      :footer="t('Optional free key from themoviedb.org (API Key or Read Access Token). Unlocks streaming platform availability (Netflix, Prime, Disney+…), series discovery and full genre filters.', 'Clave gratuita opcional de themoviedb.org (API Key o Token de lectura). Activa disponibilidad en plataformas (Netflix, Prime, Disney+…), exploración de series y filtros completos por género.')"
    >
      <div class="row no-icon field-row">
        <span class="row-label">{{ t('Default mode', 'Modo inicial') }}</span>
        <select v-model="defaultMode" class="row-select">
          <option value="catalog">{{ t('Full catalog', 'Catálogo completo') }}</option>
          <option value="indexers">{{ t('In my indexers', 'En mis indexadores') }}</option>
        </select>
      </div>
      <div class="row no-icon field-row">
        <span class="row-label">{{ t('Region', 'País') }}</span>
        <select v-model="region" class="row-select">
          <option value="ES">España (ES)</option>
          <option value="US">United States (US)</option>
          <option value="GB">United Kingdom (GB)</option>
          <option value="MX">México (MX)</option>
          <option value="AR">Argentina (AR)</option>
          <option value="FR">France (FR)</option>
          <option value="DE">Deutschland (DE)</option>
          <option value="IT">Italia (IT)</option>
        </select>
      </div>
      <div class="row no-icon field-row">
        <input
          v-model="tmdbKey"
          type="password"
          autocomplete="off"
          class="row-input"
          :placeholder="status?.discover?.has_tmdb ? t('TMDB key saved (paste to replace)', 'Clave TMDB guardada (pega para cambiar)') : t('TMDB API key or Bearer token (optional)', 'API Key o Token de TMDB (opcional)')"
          @keydown.enter="saveDiscover(false)"
        />
        <button type="button" class="btn btn-prominent small" :disabled="savingDiscover" @click="saveDiscover(false)">
          <Spinner v-if="savingDiscover" :size="14" style="color: #fff" /> {{ t('Save', 'Guardar') }}
        </button>
      </div>
      <ListRow
        v-if="status?.discover?.has_tmdb"
        :title="t('Remove TMDB key', 'Quitar clave de TMDB')"
        destructive
        clickable
        :chevron="false"
        @click="saveDiscover(true)"
      />
    </ListSection>

    <ListSection v-if="disk" :header="t('Storage', 'Almacenamiento')" class="mobile-only">
      <div class="row no-icon storage">
        <span class="track"><span :style="{ width: `${usedPct}%` }" /></span>
        <span class="footnote secondary">{{ t(`${bytes(disk.free)} free of ${bytes(disk.total)}`, `${bytes(disk.free)} libres de ${bytes(disk.total)}`) }}</span>
      </div>
    </ListSection>

    <!-- Native service UIs: hidden behind an explicit admin disclosure for exceptional tasks only. -->
    <ListSection
      v-if="adminTools.length"
      :footer="advancedOpen ? t('Exceptional maintenance only: adding indexers in Prowlarr, manual imports or server diagnostics. Admin access required.', 'Solo para mantenimiento puntual: añadir indexadores en Prowlarr, importaciones manuales o diagnóstico. Acceso restringido a administradores.') : ''"
    >
      <button type="button" class="row adv-toggle" @click="advancedOpen = !advancedOpen">
        <span class="row-icon plain adv-ico"><Icon name="lock" :size="19" /></span>
        <span class="row-body">
          <span class="row-title">{{ t('Advanced administration', 'Administración avanzada') }}</span>
          <span class="row-subtitle small">{{ t('Native service interfaces (restricted)', 'Interfaces nativas de servicios (acceso restringido)') }}</span>
        </span>
        <Icon name="chevron-right" :size="16" :weight="2.4" class="row-chevron adv-chev" :class="{ open: advancedOpen }" />
      </button>

      <template v-if="advancedOpen">
        <a
          v-for="tool in adminTools"
          :key="tool.id"
          :href="tool.path"
          target="_blank"
          rel="noopener"
          class="row no-icon tool-row"
        >
          <span class="dot" :class="{ off: !tool.up }" />
          <span class="row-body">
            <span class="row-title">{{ tool.name }}</span>
            <span class="row-subtitle small">{{ tool.sub }}</span>
          </span>
          <span v-if="!tool.up" class="footnote secondary">{{ t('Stopped', 'Parada') }}</span>
          <Icon name="arrow-out" :size="15" class="row-chevron" />
        </a>
      </template>
    </ListSection>
  </div>
</template>

<style scoped>
.view-head { margin-bottom: 22px; }
.column { max-width: 680px; }
.qc { gap: 12px; }
.qc .row-input { flex: 1; font-size: 17px; letter-spacing: 2px; }
.qc .row-input::placeholder { letter-spacing: 0; }
.qc .btn { gap: 6px; }

.field-row { justify-content: space-between; gap: 12px; }
.row-select {
  border: 0;
  background: transparent;
  color: var(--label-2);
  font-size: 16px;
  text-align: right;
  cursor: pointer;
}

.storage { flex-direction: column; align-items: stretch; gap: 8px; padding-top: 14px; padding-bottom: 14px; }
.track { display: block; height: 8px; border-radius: 4px; background: var(--fill-3); overflow: hidden; }
.track span { display: block; height: 100%; background: var(--accent); }
.mobile-only { display: none; }
@media (max-width: 767px) { .mobile-only { display: block; } }

.adv-ico { color: var(--label-2); }
.adv-chev { transition: transform 0.2s var(--ease); }
.adv-chev.open { transform: rotate(90deg); }

.tool-row { min-height: 48px; }
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
  background: var(--green);
}
.dot.off { background: var(--red); }
</style>
