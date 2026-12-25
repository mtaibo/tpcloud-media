// Shared API client, per-browser Jellyfin session cache, and browser codec/DeviceProfile detection
// for the integrated player (works across Firefox, Safari, Chrome on both local and public URLs).
import { api } from '@ui/api.js'

export const BASE = '/media'
export const get = path => api(`${BASE}/api${path}`)
export const post = (path, body) => api(`${BASE}/api${path}`, { method: 'POST', body })
export const del = path => api(`${BASE}/api${path}`, { method: 'DELETE' })

const DEVICE_KEY = 'tpcloud-media-device-id'
let sessionCache = null

export function deviceId() {
  try {
    let id = localStorage.getItem(DEVICE_KEY)
    if (!id) {
      const bytes = new Uint8Array(12)
      crypto.getRandomValues(bytes)
      id = Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('')
      localStorage.setItem(DEVICE_KEY, id)
    }
    return id
  } catch {
    return 'web-ephemeral'
  }
}

export async function getJellyfinSession(force = false) {
  if (!force && sessionCache && Date.now() - sessionCache.at < 10 * 60 * 1000) {
    return sessionCache.data
  }
  const data = await get(`/jellyfin/session?device=${encodeURIComponent(deviceId())}`)
  sessionCache = { data, at: Date.now() }
  return data
}

export function jfAuthHeader(session) {
  return `MediaBrowser Client="TPMedia", Device="Web", DeviceId="${session.device_id}", Version="2.0", Token="${session.token}"`
}

export async function jfFetch(session, path, { method = 'GET', body, keepalive = false, signal } = {}) {
  const headers = { Authorization: jfAuthHeader(session) }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const res = await fetch(`${BASE}/jellyfin${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    keepalive,
    signal,
  })
  if (!res.ok) {
    const err = new Error(`Jellyfin HTTP ${res.status}`)
    err.status = res.status
    throw err
  }
  const ct = res.headers.get('content-type') || ''
  return ct.includes('json') ? res.json() : null
}

// Safari plays HLS natively (and iOS Safari has no MSE for hls.js); Firefox/Chrome use hls.js.
export function preferNativeHls(video) {
  const ua = navigator.userAgent
  const isSafari = /Safari/.test(ua) && !/Chrome|Chromium|Firefox|Edg/.test(ua)
  return isSafari && Boolean(video?.canPlayType('application/vnd.apple.mpegurl'))
}

export function detectHevcSupport(video) {
  const v = video || document.createElement('video')
  const probes = [
    'video/mp4; codecs="hvc1.2.4.L150.B0"',
    'video/mp4; codecs="hvc1.2.4.L153.B0"',
    'video/mp4; codecs="hev1.2.4.L150.B0"',
    'video/mp4; codecs="hvc1.2.4.L153"',
    'video/mp4; codecs="hvc1.1.6.L120.B0"',
    'video/mp4; codecs="hvc1.1.L120"',
    'video/mp4; codecs="hev1.1.L120"',
  ]
  if (preferNativeHls(v)) {
    return probes.some(p => Boolean(v.canPlayType(p).replace(/no/, '')))
  }
  const mse = typeof MediaSource !== 'undefined' && typeof MediaSource.isTypeSupported === 'function'
  if (mse) {
    // Windows Firefox reports inaccurate HEVC support in MSE/MediaCapabilities (hls.js #7046).
    if (/\(Windows.+Firefox\//i.test(navigator.userAgent)) return false
    return probes.some(p => MediaSource.isTypeSupported(p))
  }
  return probes.some(p => Boolean(v.canPlayType(p).replace(/no/, '')))
}

export function buildDeviceProfile(video, maxBitrate = 140_000_000, { forceH264 = false } = {}) {
  const v = video || document.createElement('video')
  const ua = navigator.userAgent
  const isFirefox = /Firefox\//.test(ua)
  const isSafari = preferNativeHls(v)
  const canHevc = !forceH264 && detectHevcSupport(v)

  const mp4Video = ['h264']
  if (canHevc) mp4Video.unshift('hevc')
  if (v.canPlayType('video/mp4; codecs="av01.0.08M.08"').replace(/no/, '')) mp4Video.push('av1')
  if (v.canPlayType('video/mp4; codecs="vp09.00.41.08"').replace(/no/, '')) mp4Video.push('vp9')

  const mp4Audio = ['aac', 'mp3', 'opus', 'flac']
  if (!isFirefox && v.canPlayType('audio/mp4; codecs="ac-3"').replace(/no/, '')) mp4Audio.push('ac3')
  if (!isFirefox && v.canPlayType('audio/mp4; codecs="ec-3"').replace(/no/, '')) mp4Audio.push('eac3')

  // Allow HEVC in fMP4 HLS whenever the browser supports hardware HEVC decoding so Jellyfin
  // remuxes 4K HDR with `-c:v copy` (~55-75x real-time on Pi 5) instead of CPU transcoding (<0.8x).
  const hlsVideo = canHevc ? 'hevc,h264' : 'h264'

  // Only cap transcode resolution when explicitly lowering quality or when HEVC isn't available.
  // Never put Width/Height caps on `h264` in Auto mode: doing so makes Jellyfin's SDR H.264
  // fallback variant 1080p while the HEVC remux variant is 2160p, which causes hls.js
  // selectInitialLevel (`minHeight > Math.max(1080, minHeight)`) to reject the 4K HEVC remux.
  const transcodeConditions = []
  if (maxBitrate < 140_000_000 || !canHevc) {
    const capW = maxBitrate <= 2_500_000 ? '854' : maxBitrate <= 5_000_000 ? '1280' : '1920'
    const capH = maxBitrate <= 2_500_000 ? '480' : maxBitrate <= 5_000_000 ? '720' : '1080'
    transcodeConditions.push(
      { Condition: 'LessThanEqual', Property: 'Width', Value: capW, IsRequired: false },
      { Condition: 'LessThanEqual', Property: 'Height', Value: capH, IsRequired: false },
    )
  }

  // Match Jellyfin 12.4 web's canonical CodecProfiles so DynamicHlsController allows `-c:v copy`.
  const codecProfiles = [
    {
      Type: 'Video',
      Codec: 'h264',
      Conditions: [
        { Condition: 'EqualsAny', Property: 'VideoProfile', Value: 'high|main|baseline|constrained baseline', IsRequired: false },
        { Condition: 'EqualsAny', Property: 'VideoRangeType', Value: 'SDR', IsRequired: false },
        { Condition: 'LessThanEqual', Property: 'VideoLevel', Value: '52', IsRequired: false },
        { Condition: 'NotEquals', Property: 'IsInterlaced', Value: 'true', IsRequired: false },
      ],
    },
  ]

  if (canHevc) {
    // Blu-ray's dual-layer Dolby Vision (profile 7, «WithEL») isn't listed: no browser decodes it, and
    // listing it makes Jellyfin send it labelled as Dolby Vision. Left out, Jellyfin takes the Dolby
    // Vision layer off while remuxing and the browser gets plain HDR10.
    const hevcConditions = [
      { Condition: 'EqualsAny', Property: 'VideoProfile', Value: 'main|main 10', IsRequired: false },
      { Condition: 'EqualsAny', Property: 'VideoRangeType', Value: 'SDR|HDR10|HDR10Plus|HLG|DOVI|DOVIWithHDR10|DOVIWithHLG|DOVIWithSDR|DOVIWithHDR10Plus', IsRequired: false },
      { Condition: 'LessThanEqual', Property: 'VideoLevel', Value: '186', IsRequired: false },
      { Condition: 'NotEquals', Property: 'IsInterlaced', Value: 'true', IsRequired: false },
    ]
    if (isSafari) {
      hevcConditions.push(
        { Condition: 'EqualsAny', Property: 'VideoCodecTag', Value: 'hvc1|dvh1', IsRequired: true },
        { Condition: 'LessThanEqual', Property: 'VideoFramerate', Value: '60', IsRequired: true },
      )
    }
    codecProfiles.push({ Type: 'Video', Codec: 'hevc', Conditions: hevcConditions })
  }

  const hlsTranscodeProfile = {
    Container: 'mp4',
    Type: 'Video',
    VideoCodec: hlsVideo,
    AudioCodec: 'aac',
    Context: 'Streaming',
    Protocol: 'hls',
    MaxAudioChannels: '2',
    MinSegments: isSafari ? '2' : '1',
    BreakOnNonKeyFrames: true,
  }
  if (transcodeConditions.length) hlsTranscodeProfile.Conditions = transcodeConditions

  return {
    Name: 'TPMedia Web',
    MaxStreamingBitrate: maxBitrate,
    MaxStaticBitrate: 100_000_000,
    MusicStreamingTranscodingBitrate: 384000,
    DirectPlayProfiles: [
      {
        Container: 'mp4,m4v',
        Type: 'Video',
        VideoCodec: mp4Video.join(','),
        AudioCodec: mp4Audio.join(','),
      },
      {
        Container: 'webm',
        Type: 'Video',
        VideoCodec: 'vp8,vp9,av1',
        AudioCodec: 'opus,vorbis',
      },
      // Required by Jellyfin's StreamBuilder to permit video stream copy into fMP4 HLS segments.
      {
        Container: 'hls',
        Type: 'Video',
        VideoCodec: hlsVideo,
        AudioCodec: 'aac',
      },
    ],
    TranscodingProfiles: [hlsTranscodeProfile],
    ContainerProfiles: [],
    CodecProfiles: codecProfiles,
    SubtitleProfiles: [
      // `<track>` only reads WebVTT. Listing srt/ass here makes Jellyfin deliver them unconverted.
      { Format: 'vtt', Method: 'External' },
      { Format: 'pgssub', Method: 'Encode' },
      { Format: 'dvdsub', Method: 'Encode' },
      { Format: 'dvbsub', Method: 'Encode' },
    ],
  }
}

export function bytes(n) {
  if (!n) return '0 GB'
  return n >= 1e12 ? `${(n / 1e12).toFixed(1)} TB` : `${Math.round(n / 1e9)} GB`
}

export function formatSize(n) {
  if (!n || n <= 0) return ''
  if (n >= 1e12) return `${(n / 1e12).toFixed(2)} TB`
  if (n >= 1e9) return `${(n / 1e9).toFixed(n >= 10e9 ? 1 : 2)} GB`
  if (n >= 1e6) return `${Math.round(n / 1e6)} MB`
  return `${Math.max(1, Math.round(n / 1e3))} KB`
}

export function formatTime(sec) {
  if (!Number.isFinite(sec) || sec < 0) return '0:00'
  const total = Math.floor(sec)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const pad = n => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`
}
