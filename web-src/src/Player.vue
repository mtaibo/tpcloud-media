<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Icon from '@ui/Icon.vue'
import Spinner from '@ui/Spinner.vue'
import { t } from '@ui/i18n.js'
import MediaIcon from './MediaIcon.vue'
import { BASE, buildDeviceProfile, formatTime, get, getJellyfinSession, jfFetch, preferNativeHls } from './media.js'

const props = defineProps({
  item: { type: Object, required: true },
  restart: { type: Boolean, default: false },
})
const emit = defineEmits(['close', 'play'])

const container = ref(null)
const video = ref(null)

const loading = ref(true)
const loadingText = ref('')
const buffering = ref(false)
const error = ref('')
const playing = ref(false)
const currentTime = ref(0)
const duration = ref(0)
const buffered = ref(0)
const volume = ref(1)
const muted = ref(false)
const isFullscreen = ref(false)
const hudVisible = ref(true)
const openMenu = ref('') // '' | 'audio' | 'subs' | 'quality'
const streamMode = ref('') // Directo | HLS
const flashText = ref('')

// Streams & options
const audioTracks = ref([])
const subtitleTracks = ref([])
const activeAudio = ref(null)
const activeSub = ref(-1) // -1 = off
const activeBitrate = ref(140_000_000)
const nextEpisode = ref(null)

const QUALITY_OPTIONS = [
  { label: 'Auto (Original)', bitrate: 140_000_000 },
  { label: '1080p · 12 Mbps', bitrate: 12_000_000 },
  { label: '720p · 5 Mbps', bitrate: 5_000_000 },
  { label: '480p · 2 Mbps', bitrate: 2_000_000 },
]

// Active Jellyfin playback session state
let jfSession = null
let mediaSourceId = ''
let playSessionId = ''
let defaultAudioIndex = null
let forceH264Fallback = false
let hls = null
let loadAbort = null
let loadSeq = 0
let progressTimer = null
let hudTimer = null
let flashTimer = null
let pendingStart = 0
let reportedStart = false
let stopped = false

function jfUrl(path) {
  if (!path) return ''
  if (path.startsWith('http://') || path.startsWith('https://')) return path
  if (path.startsWith(`${BASE}/jellyfin/`)) return path
  return `${BASE}/jellyfin${path.startsWith('/') ? '' : '/'}${path}`
}

const titleText = computed(() => props.item.name || '')
const subtitleText = computed(() => {
  if (props.item.episode) return props.item.episode
  return props.item.year ? String(props.item.year) : ''
})
const progressPct = computed(() => (duration.value > 0 ? Math.min(100, (currentTime.value / duration.value) * 100) : 0))
const bufferedPct = computed(() => (duration.value > 0 ? Math.min(100, (buffered.value / duration.value) * 100) : 0))
const canPip = computed(() => typeof document !== 'undefined' && 'pictureInPictureEnabled' in document && document.pictureInPictureEnabled)

function showHud(keepOpen = false) {
  hudVisible.value = true
  clearTimeout(hudTimer)
  if (!keepOpen && playing.value && !openMenu.value) {
    hudTimer = setTimeout(() => { hudVisible.value = false }, 3000)
  }
}

function flash(text) {
  flashText.value = text
  clearTimeout(flashTimer)
  flashTimer = setTimeout(() => { flashText.value = '' }, 750)
}

function destroyStream() {
  if (hls) {
    hls.stopLoad()
    hls.detachMedia()
    hls.destroy()
    hls = null
  }
  const v = video.value
  if (v) {
    v.pause()
    v.removeAttribute('src')
    for (const tr of Array.from(v.querySelectorAll('track'))) tr.remove()
  }
}

async function stopEncoding(session, sessionId) {
  if (!session || !sessionId) return
  try {
    await jfFetch(
      session,
      `/Videos/ActiveEncodings?deviceId=${encodeURIComponent(session.device_id)}&playSessionId=${encodeURIComponent(sessionId)}`,
      { method: 'DELETE', keepalive: true },
    )
  } catch { /* already ended */ }
}

function currentTicks() {
  const sec = Number.isFinite(video.value?.currentTime) && video.value.currentTime > 0
    ? video.value.currentTime
    : (currentTime.value || 0)
  return Math.max(0, Math.floor(sec * 10_000_000))
}

async function reportState(endpoint, paused = false, keepalive = false, override = null) {
  const sess = override?.sess || jfSession
  const msid = override?.msid || mediaSourceId
  const psid = override?.psid || playSessionId
  if (!sess || !msid || !psid) return
  const ticks = override?.ticks ?? currentTicks()
  const payload = {
    ItemId: props.item.id,
    MediaSourceId: msid,
    PlaySessionId: psid,
    PositionTicks: ticks,
    IsPaused: paused,
    IsMuted: muted.value,
    VolumeLevel: Math.round(volume.value * 100),
    AudioStreamIndex: activeAudio.value,
    SubtitleStreamIndex: activeSub.value >= 0 ? activeSub.value : null,
    PlayMethod: streamMode.value === 'Directo' ? 'DirectPlay' : 'Transcode',
    CanSeek: true,
  }
  if (override?.eventName) payload.EventName = override.eventName
  try {
    await jfFetch(sess, endpoint, { method: 'POST', keepalive, body: payload })
  } catch { /* non-fatal */ }
}

function attachSubtitles(streams, sourceId, token) {
  const v = video.value
  if (!v) return
  for (const tr of Array.from(v.querySelectorAll('track'))) tr.remove()
  for (const s of streams) {
    if (!s.url) continue
    const track = document.createElement('track')
    track.kind = 'subtitles'
    track.label = s.label
    track.srclang = s.lang || 'und'
    track.src = s.url
    track.dataset.index = String(s.index)
    v.appendChild(track)
  }
  applySubtitleSelection()
}

// Every title starts in English with English subtitles: the film's own sound, never a narration for
// blind people or a commentary, and only text subtitles, which leave the video as it is.
const NOT_THE_FILM = /descri|narrat|comment|visual/i
const isEnglish = s => ['eng', 'en'].includes(s.lang.toLowerCase())

function englishAudio(tracks) {
  const film = tracks.filter(a => a.spoken)
  const english = film.filter(isEnglish)
  return (english.find(a => a.isDefault) || english[0] || film.find(a => a.isDefault) || film[0])?.index ?? null
}

function englishText(tracks) {
  const text = tracks.filter(s => !s.burnIn && !s.forced && isEnglish(s))
  return (text.find(s => !s.sdh) || text[0])?.index ?? -1
}

function applySubtitleSelection() {
  const v = video.value
  if (!v) return
  const tracks = v.textTracks
  const trackEls = Array.from(v.querySelectorAll('track'))
  for (let i = 0; i < tracks.length; i++) {
    const idx = Number(trackEls[i]?.dataset.index ?? -99)
    tracks[i].mode = idx === activeSub.value ? 'showing' : 'hidden'
  }
}

async function startPlayback({ startSeconds = null, audioIndex = null, subIndex = null, bitrate = activeBitrate.value, retried = false } = {}) {
  const mine = ++loadSeq
  loadAbort?.abort()
  loadAbort = new AbortController()
  const { signal } = loadAbort

  loading.value = true
  buffering.value = false
  loadingText.value = t('Connecting…', 'Conectando…')
  error.value = ''
  const prevPlaySession = playSessionId
  const prevSession = jfSession
  playSessionId = ''
  destroyStream()
  if (prevPlaySession) stopEncoding(prevSession, prevPlaySession)

  try {
    jfSession = await getJellyfinSession(retried)
    if (stopped || mine !== loadSeq) return
    const v = video.value
    if (!v) return
    const profile = buildDeviceProfile(v, bitrate, { forceH264: forceH264Fallback })

    const chosenSubObj = subtitleTracks.value.find(s => s.index === subIndex)
    const forceTranscode = bitrate < 140_000_000
      || (audioIndex !== null && defaultAudioIndex !== null && audioIndex !== defaultAudioIndex)
      || Boolean(chosenSubObj?.burnIn)
      || forceH264Fallback

    const body = {
      UserId: jfSession.user_id,
      IsPlayback: true,
      AutoOpenLiveStream: true,
      MaxStreamingBitrate: bitrate,
      EnableDirectPlay: !forceTranscode,
      EnableDirectStream: !forceTranscode,
      AllowVideoStreamCopy: !forceH264Fallback && bitrate >= 140_000_000 && !chosenSubObj?.burnIn,
      AllowAudioStreamCopy: true,
      DeviceProfile: profile,
    }
    if (mediaSourceId) body.MediaSourceId = mediaSourceId // without it Jellyfin ignores the tracks asked for
    if (audioIndex !== null) body.AudioStreamIndex = audioIndex
    // Only request server-side subtitle burn-in for image-based subtitles; text subs load as VTT.
    if (subIndex !== null && subIndex >= 0 && chosenSubObj?.burnIn) {
      body.SubtitleStreamIndex = subIndex
    }

    const [info, freshItem] = await Promise.all([
      jfFetch(jfSession, `/Items/${props.item.id}/PlaybackInfo?UserId=${jfSession.user_id}`, {
        method: 'POST',
        body,
        signal,
      }),
      startSeconds === null && !props.restart
        ? jfFetch(jfSession, `/Users/${jfSession.user_id}/Items/${props.item.id}`, { signal }).catch(() => null)
        : Promise.resolve(null),
    ])
    if (stopped || mine !== loadSeq) return

    const source = info?.MediaSources?.[0]
    if (!source) throw new Error(t('No playable stream was found for this item.', 'No se encontró ningún vídeo reproducible para este elemento.'))

    mediaSourceId = source.Id
    playSessionId = info.PlaySessionId || ''
    if (source.RunTimeTicks) duration.value = source.RunTimeTicks / 10_000_000

    const streams = source.MediaStreams || []
    audioTracks.value = streams
      .filter(s => s.Type === 'Audio')
      .map(s => ({
        index: s.Index,
        label: s.DisplayTitle || s.Language || `Audio ${s.Index}`,
        lang: s.Language || '',
        isDefault: Boolean(s.IsDefault),
        spoken: !NOT_THE_FILM.test(`${s.Title || ''} ${s.DisplayTitle || ''}`),
      }))
    const subs = streams
      .filter(s => s.Type === 'Subtitle')
      .map(s => {
        const burnIn = s.DeliveryMethod === 'Encode' || ['pgssub', 'dvdsub', 'dvbsub'].includes((s.Codec || '').toLowerCase())
        const url = !burnIn
          ? (s.DeliveryUrl ? jfUrl(s.DeliveryUrl) : `${BASE}/jellyfin/Videos/${props.item.id}/${source.Id}/Subtitles/${s.Index}/0/Stream.vtt?api_key=${encodeURIComponent(jfSession.token)}`)
          : null
        return {
          index: s.Index,
          label: s.DisplayTitle || s.Language || `Sub ${s.Index}`,
          lang: s.Language || '',
          forced: Boolean(s.IsForced) || /forced/i.test(s.Title || ''),
          sdh: Boolean(s.IsHearingImpaired),
          burnIn,
          url,
        }
      })
    // Subtitles that are images have to be painted into the video, a full re-encode: they aren't
    // offered when the same language is there as text.
    subtitleTracks.value = subs.filter(s => !s.burnIn || !subs.some(o => !o.burnIn && !o.forced && o.lang === s.lang))

    if (defaultAudioIndex === null) {
      // What the file plays by itself, untouched.
      defaultAudioIndex = audioTracks.value.find(a => a.isDefault)?.index ?? audioTracks.value[0]?.index ?? null
    }
    if (audioIndex === null && activeAudio.value === null) {
      const wanted = englishAudio(audioTracks.value) ?? defaultAudioIndex
      const given = source.SupportsDirectPlay ? defaultAudioIndex : (source.DefaultAudioStreamIndex ?? defaultAudioIndex)
      if (subIndex === null) activeSub.value = englishText(subtitleTracks.value)
      if (wanted !== null && wanted !== given) {
        return startPlayback({ startSeconds, audioIndex: wanted, subIndex: activeSub.value, bitrate, retried })
      }
      activeAudio.value = wanted
    }
    if (audioIndex !== null) activeAudio.value = audioIndex
    if (subIndex !== null) {
      activeSub.value = subIndex
    }

    const freshTicks = freshItem?.UserData?.PlaybackPositionTicks
    const resumeTicks = props.restart ? 0 : (freshTicks ?? props.item.position_ticks ?? 0)
    pendingStart = startSeconds !== null ? startSeconds : (resumeTicks > 30_000_000 ? resumeTicks / 10_000_000 : 0)

    const needsBurnIn = activeSub.value >= 0 && subtitleTracks.value.find(s => s.index === activeSub.value)?.burnIn
    const containerOk = ['mp4', 'm4v', 'webm'].includes((source.Container || '').toLowerCase())
    const useDirect = !forceTranscode && Boolean(source.SupportsDirectPlay) && containerOk && !needsBurnIn

    await nextTick()
    if (stopped || mine !== loadSeq) return

    const safePlay = () => {
      v.play().catch(() => {
        // Browser autoplay policy blocked unmuted playback: show controls immediately instead of spinning forever.
        loading.value = false
        buffering.value = false
        playing.value = false
        showHud(true)
      })
    }

    if (useDirect) {
      streamMode.value = 'Directo'
      loadingText.value = t('Starting direct stream…', 'Iniciando reproducción directa…')
      const directUrl = `${BASE}/jellyfin/Videos/${props.item.id}/stream.${source.Container}?Static=true&mediaSourceId=${encodeURIComponent(source.Id)}&api_key=${encodeURIComponent(jfSession.token)}`
      v.src = directUrl
      attachSubtitles(subtitleTracks.value, source.Id, jfSession.token)
      v.addEventListener('loadedmetadata', () => {
        if (stopped || mine !== loadSeq) return
        if (pendingStart > 1 && pendingStart < (v.duration || Infinity) - 5) {
          v.currentTime = pendingStart
        }
        safePlay()
      }, { once: true })
    } else if (source.TranscodingUrl) {
      const parsedHls = new URL(jfUrl(source.TranscodingUrl), location.origin)
      const reasons = (parsedHls.searchParams.get('TranscodeReasons') || '').split(',').filter(Boolean)
      const remuxOnly = reasons.length > 0 && reasons.every(r => ['ContainerNotSupported', 'AudioCodecNotSupported', 'AudioChannelsNotSupported', 'AudioBitrateNotSupported', 'VideoCodecTagNotSupported'].includes(r))
      streamMode.value = remuxOnly ? 'Remux' : 'Transcode'
      loadingText.value = remuxOnly
        ? t('Opening video…', 'Abriendo vídeo…')
        : t('Adapting video for this browser…', 'Adaptando vídeo para este navegador…')
      // Jellyfin's CanStreamCopyVideo refuses `-c:v copy` whenever `VideoBitrate` is in the HLS URL
      // and the source video stream has no per-stream BitRate (standard on Blu-ray .m2ts files).
      const videoStream = streams.find(s => s.Type === 'Video')
      const missingStreamBitrate = !(videoStream?.BitRate > 0) || ['m2ts', 'ts', 'mpegts'].includes((source.Container || '').toLowerCase())
      if (bitrate >= 140_000_000 && !forceH264Fallback && missingStreamBitrate) {
        parsedHls.searchParams.delete('VideoBitrate')
      }
      const hlsUrl = parsedHls.pathname + parsedHls.search
      if (preferNativeHls(v)) {
        v.src = hlsUrl
        attachSubtitles(subtitleTracks.value, source.Id, jfSession.token)
        v.addEventListener('loadedmetadata', () => {
          if (stopped || mine !== loadSeq) return
          if (pendingStart > 1) v.currentTime = pendingStart
          safePlay()
        }, { once: true })
      } else {
        const { default: Hls } = await import('hls.js')
        if (stopped || mine !== loadSeq) return
        if (!Hls.isSupported()) {
          throw new Error(t('This browser doesn’t support HLS video playback.', 'Este navegador no soporta reproducción de vídeo HLS.'))
        }
        // Keep MSE SourceBuffer well below browser quota (~150 MB) on high-bitrate 4K Blu-ray remuxes,
        // and pass `videoPreference: { preferHDR: true }` (matching Jellyfin Web) so hls.js picks the
        // HDR HEVC remux variant instead of Jellyfin's SDR H.264 `AllowVideoStreamCopy=false` fallback.
        const highBitrate = bitrate >= 25_000_000
        hls = new Hls({
          enableWorker: false,
          autoStartLoad: false,
          lowLatencyMode: false,
          videoPreference: { preferHDR: true },
          manifestLoadingTimeOut: 20_000,
          levelLoadingTimeOut: 20_000,
          fragLoadingTimeOut: 45_000,
          maxBufferLength: highBitrate ? 6 : 20,
          maxMaxBufferLength: highBitrate ? 12 : 30,
          backBufferLength: highBitrate ? 10 : 15,
          xhrSetup: xhr => {
            xhr.setRequestHeader('Authorization', `MediaBrowser Client="TPMedia", Device="Web", DeviceId="${jfSession.device_id}", Version="2.0", Token="${jfSession.token}"`)
          },
        })
        hls.on(Hls.Events.MANIFEST_PARSED, () => {
          if (stopped || mine !== loadSeq) return
          hls.startLoad(pendingStart > 1 ? pendingStart : -1)
          attachSubtitles(subtitleTracks.value, source.Id, jfSession.token)
          safePlay()
        })
        hls.on(Hls.Events.LEVEL_LOADING, (_, data) => {
          if (stopped || mine !== loadSeq) return
          const url = data?.url || ''
          if (/AllowVideoStreamCopy=false/i.test(url)) {
            streamMode.value = 'Transcode'
          } else if (remuxOnly) {
            streamMode.value = 'Remux'
          }
        })
        hls.on(Hls.Events.ERROR, (_, data) => {
          if (stopped || mine !== loadSeq || !data.fatal) return
          // If the browser reported HEVC support but fails to decode it, fall back to H.264 1080p once.
          if (data.type === Hls.ErrorTypes.MEDIA_ERROR && !reportedStart && !forceH264Fallback) {
            forceH264Fallback = true
            startPlayback({ startSeconds: pendingStart, audioIndex: activeAudio.value, subIndex: activeSub.value, bitrate: Math.min(activeBitrate.value, 12_000_000) })
            return
          }
          if (data.type === Hls.ErrorTypes.NETWORK_ERROR) {
            hls.startLoad()
          } else if (data.type === Hls.ErrorTypes.MEDIA_ERROR) {
            hls.recoverMediaError()
          } else {
            loading.value = false
            buffering.value = false
            error.value = t('Playback failed. Try lowering the quality or retrying.', 'No se pudo reproducir el vídeo. Prueba a bajar la calidad o reintentar.')
          }
        })
        hls.loadSource(hlsUrl)
        hls.attachMedia(v)
      }
    } else {
      throw new Error(t('Jellyfin didn’t return a playable stream.', 'Jellyfin no devolvió un stream reproducible.'))
    }

    reportedStart = false
    clearInterval(progressTimer)
    progressTimer = setInterval(() => {
      if (reportedStart && !stopped) reportState('/Sessions/Playing/Progress', !playing.value, false, { eventName: 'timeupdate' })
    }, 5_000)
  } catch (e) {
    if (stopped || mine !== loadSeq || e?.name === 'AbortError') return
    if (e?.status === 401 && !retried) {
      return startPlayback({ startSeconds, audioIndex, subIndex, bitrate, retried: true })
    }
    loading.value = false
    buffering.value = false
    error.value = e?.message || t('Couldn’t start playback.', 'No se pudo iniciar la reproducción.')
  }
}

async function loadNextEpisode() {
  nextEpisode.value = null
  if (!props.item.series_id) return
  try {
    const series = await get(`/item/${props.item.series_id}`)
    const all = (series.seasons || []).flatMap(s => s.episodes || [])
    const idx = all.findIndex(e => e.id === props.item.id)
    if (idx >= 0 && idx + 1 < all.length) nextEpisode.value = all[idx + 1]
  } catch { /* optional */ }
}

function togglePlay() {
  const v = video.value
  if (!v) return
  if (v.paused) {
    v.play().catch(() => {})
    flash('▶')
  } else {
    v.pause()
    flash('❚❚')
  }
  showHud()
}

function seekBy(delta) {
  const v = video.value
  if (!v) return
  const target = Math.max(0, Math.min(duration.value || v.duration || 0, v.currentTime + delta))
  v.currentTime = target
  currentTime.value = target
  flash(delta > 0 ? `+${delta}s` : `${delta}s`)
  showHud()
}

function onScrub(e) {
  const rect = e.currentTarget.getBoundingClientRect()
  const pct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
  const total = duration.value || video.value?.duration || 0
  if (video.value && total > 0) {
    video.value.currentTime = pct * total
    currentTime.value = pct * total
  }
  showHud()
}

function toggleMute() {
  const v = video.value
  if (!v) return
  v.muted = !v.muted
  muted.value = v.muted
  showHud()
}

function onVolume(e) {
  const v = video.value
  if (!v) return
  const val = Number(e.target.value)
  v.volume = val
  v.muted = val === 0
  volume.value = val
  muted.value = v.muted
  showHud()
}

async function toggleFullscreen() {
  const el = container.value
  if (!el) return
  try {
    if (!document.fullscreenElement) {
      if (el.requestFullscreen) await el.requestFullscreen()
      else if (video.value?.webkitEnterFullscreen) video.value.webkitEnterFullscreen()
    } else {
      await document.exitFullscreen()
    }
  } catch { /* denied */ }
  showHud()
}

async function togglePip() {
  try {
    if (document.pictureInPictureElement) await document.exitPictureInPicture()
    else if (video.value?.requestPictureInPicture) await video.value.requestPictureInPicture()
  } catch { /* unsupported */ }
}

function selectAudio(idx) {
  openMenu.value = ''
  if (idx === activeAudio.value) return
  const pos = video.value?.currentTime || currentTime.value || 0
  activeAudio.value = idx
  startPlayback({ startSeconds: pos, audioIndex: idx, subIndex: activeSub.value, bitrate: activeBitrate.value })
}

function selectSub(idx) {
  openMenu.value = ''
  const prevObj = subtitleTracks.value.find(s => s.index === activeSub.value)
  const nextObj = subtitleTracks.value.find(s => s.index === idx)
  activeSub.value = idx
  // Image-based subtitles require server burn-in; text VTT switches instantaneously.
  if (prevObj?.burnIn || nextObj?.burnIn) {
    const pos = video.value?.currentTime || currentTime.value || 0
    startPlayback({ startSeconds: pos, audioIndex: activeAudio.value, subIndex: idx, bitrate: activeBitrate.value })
  } else {
    applySubtitleSelection()
  }
}

function selectQuality(bitrate) {
  openMenu.value = ''
  if (bitrate === activeBitrate.value) return
  activeBitrate.value = bitrate
  const pos = video.value?.currentTime || currentTime.value || 0
  startPlayback({ startSeconds: pos, audioIndex: activeAudio.value, subIndex: activeSub.value, bitrate })
}

function closePlayer() {
  if (stopped) return
  stopped = true
  loadAbort?.abort()
  clearInterval(progressTimer)
  clearTimeout(hudTimer)
  // Snapshot exact playback position BEFORE destroyStream() clears <video> src.
  const snap = { sess: jfSession, msid: mediaSourceId, psid: playSessionId, ticks: currentTicks() }
  const wasStarted = reportedStart
  const finished = duration.value > 0 && currentTime.value / duration.value >= 0.9
  playSessionId = ''
  destroyStream()
  if (document.fullscreenElement) {
    document.exitFullscreen().catch(() => {})
  }
  // Ensure Jellyfin has a registered Playing session before Stopped, and pass the promise so
  // App.vue refreshes Home/Library right after Jellyfin persists the saved resume position.
  const done = (async () => {
    if (snap.sess && snap.msid && snap.psid && snap.ticks > 0) {
      if (!wasStarted) await reportState('/Sessions/Playing', false, true, snap)
      await reportState('/Sessions/Playing/Stopped', true, true, snap)
    }
    await stopEncoding(snap.sess, snap.psid)
  })()
  emit('close', done, finished)
}

function playNext() {
  if (!nextEpisode.value) return
  const next = nextEpisode.value
  const snap = { sess: jfSession, msid: mediaSourceId, psid: playSessionId, ticks: currentTicks() }
  playSessionId = ''
  reportState('/Sessions/Playing/Stopped', true, true, snap)
  stopEncoding(snap.sess, snap.psid)
  emit('play', next)
}

function onVideoPlay() {
  playing.value = true
  loading.value = false
  buffering.value = false
  if (!reportedStart) {
    reportedStart = true
    reportState('/Sessions/Playing', false)
  } else {
    reportState('/Sessions/Playing/Progress', false, false, { eventName: 'unpause' })
  }
  showHud()
}

function onVideoPause() {
  playing.value = false
  if (reportedStart) reportState('/Sessions/Playing/Progress', true, false, { eventName: 'pause' })
  showHud(true)
}

function onVideoSeeked() {
  buffering.value = false
  if (video.value && Number.isFinite(video.value.currentTime)) {
    currentTime.value = video.value.currentTime
  }
  if (reportedStart) {
    reportState('/Sessions/Playing/Progress', !playing.value, false, { eventName: 'timeupdate' })
  }
}

function onTimeUpdate() {
  const v = video.value
  if (!v) return
  if (Number.isFinite(v.currentTime) && (v.currentTime > 0 || !stopped)) {
    currentTime.value = v.currentTime
  }
  if (Number.isFinite(v.duration) && v.duration > 0) duration.value = v.duration
  if (v.buffered.length) buffered.value = v.buffered.end(v.buffered.length - 1)
}

function onEnded() {
  playing.value = false
  const snap = { sess: jfSession, msid: mediaSourceId, psid: playSessionId, ticks: Math.floor((duration.value || currentTime.value || 0) * 10_000_000) }
  reportState('/Sessions/Playing/Stopped', true, true, snap)
  if (nextEpisode.value) playNext()
  else showHud(true)
}

function onKey(e) {
  if (e.target.tagName === 'INPUT') return
  if (e.key === 'Escape') {
    if (openMenu.value) { openMenu.value = ''; return }
    if (!document.fullscreenElement) closePlayer()
    return
  }
  if (e.key === ' ' || e.key.toLowerCase() === 'k') { e.preventDefault(); togglePlay() }
  else if (e.key === 'ArrowRight') { e.preventDefault(); seekBy(10) }
  else if (e.key === 'ArrowLeft') { e.preventDefault(); seekBy(-10) }
  else if (e.key === 'ArrowUp') { e.preventDefault(); onVolume({ target: { value: Math.min(1, volume.value + 0.1) } }) }
  else if (e.key === 'ArrowDown') { e.preventDefault(); onVolume({ target: { value: Math.max(0, volume.value - 0.1) } }) }
  else if (e.key.toLowerCase() === 'm') { toggleMute() }
  else if (e.key.toLowerCase() === 'f') { toggleFullscreen() }
}

function onFullscreenChange() {
  isFullscreen.value = Boolean(document.fullscreenElement)
}

function onPageHide() {
  if (!stopped && playSessionId) {
    const snap = { sess: jfSession, msid: mediaSourceId, psid: playSessionId, ticks: currentTicks() }
    reportState('/Sessions/Playing/Stopped', true, true, snap)
    stopEncoding(snap.sess, snap.psid)
  }
}

watch(() => props.item.id, () => {
  stopped = false
  activeAudio.value = null
  defaultAudioIndex = null
  mediaSourceId = ''
  forceH264Fallback = false
  activeSub.value = -1
  openMenu.value = ''
  startPlayback()
  loadNextEpisode()
})

onMounted(() => {
  document.addEventListener('keydown', onKey)
  document.addEventListener('fullscreenchange', onFullscreenChange)
  window.addEventListener('pagehide', onPageHide)
  startPlayback()
  loadNextEpisode()
})

onBeforeUnmount(() => {
  stopped = true
  loadAbort?.abort()
  document.removeEventListener('keydown', onKey)
  document.removeEventListener('fullscreenchange', onFullscreenChange)
  window.removeEventListener('pagehide', onPageHide)
  clearInterval(progressTimer)
  clearTimeout(hudTimer)
  clearTimeout(flashTimer)
  if (playSessionId) {
    const snap = { sess: jfSession, msid: mediaSourceId, psid: playSessionId, ticks: currentTicks() }
    playSessionId = ''
    reportState('/Sessions/Playing/Stopped', true, true, snap)
    stopEncoding(snap.sess, snap.psid)
  }
  destroyStream()
})
</script>

<template>
  <Teleport to="body">
    <div
      ref="container"
      class="player-root"
      :class="{ idle: !hudVisible && playing && !openMenu }"
      @mousemove="showHud()"
      @touchstart.passive="showHud()"
      @click="openMenu = ''"
    >
      <video
        ref="video"
        class="player-video"
        playsinline
        preload="auto"
        @click.stop="openMenu ? (openMenu = '') : togglePlay()"
        @dblclick.stop="toggleFullscreen"
        @play="onVideoPlay"
        @pause="onVideoPause"
        @timeupdate="onTimeUpdate"
        @waiting="buffering = true"
        @playing="buffering = false; loading = false"
        @canplay="loading = false; buffering = false"
        @loadeddata="loading = false"
        @seeked="onVideoSeeked"
        @ended="onEnded"
      />

      <div v-if="(loading || buffering) && !error" class="center-state">
        <Spinner :size="34" style="color: #fff" />
        <span v-if="loading && loadingText" class="loading-caption footnote">{{ loadingText }}</span>
      </div>

      <Transition name="fade">
        <div v-if="flashText" class="flash-pill">{{ flashText }}</div>
      </Transition>

      <div v-if="error" class="error-box" @click.stop>
        <Icon name="warning" :size="38" class="err-ico" />
        <p class="headline">{{ error }}</p>
        <div class="err-actions">
          <button type="button" class="btn btn-prominent small" @click="startPlayback({ startSeconds: currentTime })">
            {{ t('Retry', 'Reintentar') }}
          </button>
          <button type="button" class="btn btn-glass small" @click="closePlayer">
            {{ t('Close', 'Cerrar') }}
          </button>
        </div>
      </div>

      <!-- Top HUD -->
      <header class="hud-top" :class="{ hidden: !hudVisible && playing && !loading && !openMenu }" @click.stop>
        <button type="button" class="hud-circle" :aria-label="t('Close', 'Cerrar')" @click="closePlayer">
          <Icon name="xmark" :size="20" :weight="2.3" />
        </button>
        <div class="hud-title">
          <span class="headline">{{ titleText }}</span>
          <span v-if="subtitleText" class="footnote">{{ subtitleText }}</span>
        </div>
        <span v-if="streamMode" class="mode-pill caption">{{ streamMode }}</span>
      </header>

      <!-- Bottom HUD -->
      <footer class="hud-bottom" :class="{ hidden: !hudVisible && playing && !openMenu }" @click.stop>
        <div class="scrubber" @click="onScrub">
          <div class="scrub-track">
            <span class="scrub-buf" :style="{ width: `${bufferedPct}%` }" />
            <span class="scrub-fill" :style="{ width: `${progressPct}%` }" />
            <span class="scrub-knob" :style="{ left: `${progressPct}%` }" />
          </div>
        </div>

        <div class="bar-row">
          <div class="bar-left">
            <button type="button" class="ctrl-btn" :aria-label="playing ? t('Pause', 'Pausa') : t('Play', 'Reproducir')" @click="togglePlay">
              <MediaIcon :name="playing ? 'pause' : 'play'" :size="22" />
            </button>
            <button type="button" class="ctrl-btn" :title="t('Back 10 s', 'Retroceder 10 s')" @click="seekBy(-10)">
              <MediaIcon name="rewind10" :size="20" />
            </button>
            <button type="button" class="ctrl-btn" :title="t('Forward 10 s', 'Avanzar 10 s')" @click="seekBy(10)">
              <MediaIcon name="forward10" :size="20" />
            </button>

            <div class="vol-wrap">
              <button type="button" class="ctrl-btn" :aria-label="muted ? t('Unmute', 'Activar sonido') : t('Mute', 'Silenciar')" @click="toggleMute">
                <MediaIcon :name="muted || volume === 0 ? 'volume-mute' : 'volume'" :size="20" />
              </button>
              <input class="vol-slider" type="range" min="0" max="1" step="0.05" :value="muted ? 0 : volume" @input="onVolume" />
            </div>

            <span class="time-label footnote">{{ formatTime(currentTime) }} / {{ formatTime(duration) }}</span>
          </div>

          <div class="bar-right">
            <button v-if="nextEpisode" type="button" class="ctrl-btn labelled" @click="playNext">
              <MediaIcon name="next" :size="18" />
              <span class="caption">{{ t('Next', 'Siguiente') }}</span>
            </button>

            <div v-if="audioTracks.length > 1" class="menu-anchor">
              <button type="button" class="ctrl-btn" :class="{ active: openMenu === 'audio' }" :title="t('Audio', 'Audio')" @click="openMenu = openMenu === 'audio' ? '' : 'audio'; showHud(true)">
                <MediaIcon name="audio" :size="20" />
              </button>
              <div v-if="openMenu === 'audio'" class="popover">
                <div class="pop-head">{{ t('Audio', 'Audio') }}</div>
                <button
                  v-for="a in audioTracks"
                  :key="a.index"
                  type="button"
                  class="pop-item"
                  :class="{ on: activeAudio === a.index }"
                  @click="selectAudio(a.index)"
                >
                  <span>{{ a.label }}</span>
                  <Icon v-if="activeAudio === a.index" name="checkmark" :size="15" :weight="2.5" />
                </button>
              </div>
            </div>

            <div v-if="subtitleTracks.length" class="menu-anchor">
              <button type="button" class="ctrl-btn" :class="{ active: openMenu === 'subs' || activeSub >= 0 }" :title="t('Subtitles', 'Subtítulos')" @click="openMenu = openMenu === 'subs' ? '' : 'subs'; showHud(true)">
                <MediaIcon name="subtitles" :size="20" />
              </button>
              <div v-if="openMenu === 'subs'" class="popover">
                <div class="pop-head">{{ t('Subtitles', 'Subtítulos') }}</div>
                <button type="button" class="pop-item" :class="{ on: activeSub === -1 }" @click="selectSub(-1)">
                  <span>{{ t('Off', 'Desactivados') }}</span>
                  <Icon v-if="activeSub === -1" name="checkmark" :size="15" :weight="2.5" />
                </button>
                <button
                  v-for="s in subtitleTracks"
                  :key="s.index"
                  type="button"
                  class="pop-item"
                  :class="{ on: activeSub === s.index }"
                  @click="selectSub(s.index)"
                >
                  <span>{{ s.label }}</span>
                  <Icon v-if="activeSub === s.index" name="checkmark" :size="15" :weight="2.5" />
                </button>
              </div>
            </div>

            <div class="menu-anchor">
              <button type="button" class="ctrl-btn" :class="{ active: openMenu === 'quality' }" :title="t('Quality', 'Calidad')" @click="openMenu = openMenu === 'quality' ? '' : 'quality'; showHud(true)">
                <MediaIcon name="quality" :size="19" />
              </button>
              <div v-if="openMenu === 'quality'" class="popover">
                <div class="pop-head">{{ t('Quality', 'Calidad') }}</div>
                <button
                  v-for="q in QUALITY_OPTIONS"
                  :key="q.bitrate"
                  type="button"
                  class="pop-item"
                  :class="{ on: activeBitrate === q.bitrate }"
                  @click="selectQuality(q.bitrate)"
                >
                  <span>{{ q.label }}</span>
                  <Icon v-if="activeBitrate === q.bitrate" name="checkmark" :size="15" :weight="2.5" />
                </button>
              </div>
            </div>

            <button v-if="canPip" type="button" class="ctrl-btn" :title="t('Picture in Picture', 'Imagen en imagen')" @click="togglePip">
              <MediaIcon name="pip" :size="19" />
            </button>

            <button type="button" class="ctrl-btn" :aria-label="t('Fullscreen', 'Pantalla completa')" @click="toggleFullscreen">
              <Icon :name="isFullscreen ? 'fullscreen-exit' : 'fullscreen'" :size="19" />
            </button>
          </div>
        </div>
      </footer>
    </div>
  </Teleport>
</template>

<style scoped>
.player-root {
  position: fixed;
  inset: 0;
  z-index: 400;
  background: #000;
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  user-select: none;
}
.player-root.idle { cursor: none; }
.player-video {
  width: 100%;
  height: 100%;
  object-fit: contain;
  background: #000;
}

.center-state {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  pointer-events: none;
}
.loading-caption {
  padding: 5px 12px;
  border-radius: 999px;
  background: rgba(20, 20, 24, 0.7);
  color: rgba(255, 255, 255, 0.88);
  -webkit-backdrop-filter: blur(14px);
  backdrop-filter: blur(14px);
}

.flash-pill {
  position: absolute;
  padding: 12px 22px;
  border-radius: 999px;
  background: rgba(20, 20, 24, 0.72);
  -webkit-backdrop-filter: blur(18px);
  backdrop-filter: blur(18px);
  font-size: 20px;
  font-weight: 700;
  pointer-events: none;
}

.error-box {
  position: absolute;
  max-width: 400px;
  padding: 24px;
  border-radius: 24px;
  background: rgba(28, 28, 30, 0.9);
  -webkit-backdrop-filter: blur(24px);
  backdrop-filter: blur(24px);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  text-align: center;
}
.err-ico { color: var(--orange); }
.err-actions { display: flex; gap: 10px; margin-top: 4px; }

.hud-top,
.hud-bottom {
  position: absolute;
  left: 0;
  right: 0;
  transition: opacity 0.25s ease;
}
.hud-top.hidden,
.hud-bottom.hidden {
  opacity: 0;
  pointer-events: none;
}

.hud-top {
  top: 0;
  display: flex;
  align-items: center;
  gap: 14px;
  padding: calc(18px + env(safe-area-inset-top)) 22px 32px;
  background: linear-gradient(to bottom, rgba(0, 0, 0, 0.75), transparent);
}
.hud-circle {
  width: 40px;
  height: 40px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.16);
  color: #fff;
  -webkit-backdrop-filter: blur(16px);
  backdrop-filter: blur(16px);
  transition: background-color 0.15s, transform 0.15s;
}
.hud-circle:hover { background: rgba(255, 255, 255, 0.28); }
.hud-circle:active { transform: scale(0.93); }
.hud-title {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.hud-title .headline { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.hud-title .footnote { color: rgba(255, 255, 255, 0.72); }
.mode-pill {
  padding: 4px 10px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.14);
  color: rgba(255, 255, 255, 0.85);
  font-weight: 600;
}

.hud-bottom {
  bottom: 0;
  padding: 36px 22px calc(18px + env(safe-area-inset-bottom));
  background: linear-gradient(to top, rgba(0, 0, 0, 0.82), transparent);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.scrubber {
  padding: 8px 0;
  cursor: pointer;
}
.scrub-track {
  position: relative;
  height: 5px;
  border-radius: 3px;
  background: rgba(255, 255, 255, 0.25);
  transition: height 0.15s;
}
.scrubber:hover .scrub-track { height: 7px; }
.scrub-buf {
  position: absolute;
  inset: 0 auto 0 0;
  border-radius: 3px;
  background: rgba(255, 255, 255, 0.36);
}
.scrub-fill {
  position: absolute;
  inset: 0 auto 0 0;
  border-radius: 3px;
  background: var(--accent);
}
.scrub-knob {
  position: absolute;
  top: 50%;
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: #fff;
  transform: translate(-50%, -50%) scale(0);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.45);
  transition: transform 0.15s;
}
.scrubber:hover .scrub-knob { transform: translate(-50%, -50%) scale(1); }

.bar-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.bar-left,
.bar-right {
  display: flex;
  align-items: center;
  gap: 6px;
}

.ctrl-btn {
  height: 38px;
  min-width: 38px;
  padding: 0 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border-radius: 999px;
  color: #fff;
  transition: background-color 0.15s, color 0.15s;
}
.ctrl-btn:hover { background: rgba(255, 255, 255, 0.16); }
.ctrl-btn.active { color: var(--accent); background: rgba(255, 255, 255, 0.14); }
.ctrl-btn.labelled { padding: 0 12px; background: rgba(255, 255, 255, 0.16); font-weight: 600; }

.vol-wrap { display: flex; align-items: center; gap: 4px; }
.vol-slider {
  width: 72px;
  accent-color: #fff;
  cursor: pointer;
}
.time-label {
  margin-left: 6px;
  color: rgba(255, 255, 255, 0.85);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.menu-anchor { position: relative; }
.popover {
  position: absolute;
  right: 0;
  bottom: 48px;
  min-width: 210px;
  max-height: 280px;
  overflow-y: auto;
  padding: 6px;
  border-radius: 16px;
  background: rgba(34, 34, 38, 0.92);
  -webkit-backdrop-filter: blur(26px) saturate(180%);
  backdrop-filter: blur(26px) saturate(180%);
  box-shadow: 0 12px 36px rgba(0, 0, 0, 0.55), 0 0 0 0.5px rgba(255, 255, 255, 0.14);
}
.pop-head {
  padding: 6px 10px 4px;
  font-size: 11px;
  font-weight: 700;
  color: rgba(255, 255, 255, 0.55);
}
.pop-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  min-height: 34px;
  padding: 6px 10px;
  border-radius: 9px;
  color: #fff;
  font-size: 14px;
  text-align: left;
}
.pop-item:hover { background: rgba(255, 255, 255, 0.12); }
.pop-item.on { color: var(--accent); font-weight: 600; }

@media (max-width: 767px) {
  .vol-wrap { display: none; }
  .hud-top { padding: calc(12px + env(safe-area-inset-top)) 14px 24px; }
  .hud-bottom { padding: 28px 14px calc(14px + env(safe-area-inset-bottom)); }
}
</style>
