// Shared API client, per-browser Jellyfin session cache, and browser codec/DeviceProfile detection
// for the integrated player (works across Firefox, Safari, Chrome on both local and public URLs).
import { api } from '@ui/api.js'

export const BASE = '/media'
export const get = path => api(`${BASE}/api${path}`)
export const post = (path, body) => api(`${BASE}/api${path}`, { method: 'POST', body })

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
  return `MediaBrowser Client="TPCloud Media", Device="Web", DeviceId="${session.device_id}", Version="2.0", Token="${session.token}"`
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
  // Match Jellyfin 12.4 web's own HEVC probes (canPlayType returns "maybe" or "probably") plus MSE.
  const canPlay = [
    'video/mp4; codecs="hvc1.1.L120"',
    'video/mp4; codecs="hev1.1.L120"',
    'video/mp4; codecs="hvc1.1.0.L120"',
    'video/mp4; codecs="hev1.1.0.L120"',
    'video/mp4; codecs="hvc1.2.4.L153"',
    'video/mp4; codecs="hvc1.1.6.L93.B0"',
  ]
  const mse = typeof MediaSource !== 'undefined' && typeof MediaSource.isTypeSupported === 'function'
  return canPlay.some(p => Boolean(v.canPlayType(p).replace(/no/, '')) || (mse && MediaSource.isTypeSupported(p)))
}

export function buildDeviceProfile(video, maxBitrate = 140_000_000, { forceH264 = false } = {}) {
  const v = video || document.createElement('video')
  const ua = navigator.userAgent
  const isFirefox = /Firefox\//.test(ua)
  const canHevc = !forceH264 && detectHevcSupport(v)

  const mp4Video = ['h264']
  if (canHevc) mp4Video.unshift('hevc')
  if (v.canPlayType('video/mp4; codecs="av01.0.08M.08"').replace(/no/, '')) mp4Video.push('av1')
  if (v.canPlayType('video/mp4; codecs="vp09.00.41.08"').replace(/no/, '')) mp4Video.push('vp9')

  const mp4Audio = ['aac', 'mp3', 'opus', 'flac']
  if (!isFirefox && v.canPlayType('audio/mp4; codecs="ac-3"').replace(/no/, '')) mp4Audio.push('ac3')
  if (!isFirefox && v.canPlayType('audio/mp4; codecs="ec-3"').replace(/no/, '')) mp4Audio.push('eac3')

  // Allow HEVC in fMP4 HLS whenever the browser supports hardware HEVC decoding so Jellyfin
  // remuxes 4K HDR with `-c:v copy` (~19x real-time on Pi 5) instead of CPU transcoding (<0.7x).
  const hlsVideo = canHevc ? 'hevc,h264' : 'h264'

  const maxTranscodeW = maxBitrate <= 5_000_000 ? '1280' : '1920'
  const maxTranscodeH = maxBitrate <= 5_000_000 ? '720' : '1080'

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
        { Condition: 'LessThanEqual', Property: 'Width', Value: maxTranscodeW, IsRequired: false },
        { Condition: 'LessThanEqual', Property: 'Height', Value: maxTranscodeH, IsRequired: false },
      ],
    },
  ]

  if (canHevc) {
    codecProfiles.push({
      Type: 'Video',
      Codec: 'hevc',
      Conditions: [
        { Condition: 'EqualsAny', Property: 'VideoProfile', Value: 'main|main 10', IsRequired: false },
        { Condition: 'EqualsAny', Property: 'VideoRangeType', Value: 'SDR|HDR10|HDR10Plus|HLG|DOVI|DOVIWithHDR10|DOVIWithHLG|DOVIWithSDR|DOVIWithHDR10Plus|DOVIWithEL|DOVIWithELHDR10Plus|DOVIInvalid', IsRequired: false },
        { Condition: 'LessThanEqual', Property: 'VideoLevel', Value: '186', IsRequired: false },
        { Condition: 'NotEquals', Property: 'IsInterlaced', Value: 'true', IsRequired: false },
      ],
    })
  }

  return {
    Name: 'TPCloud Media Web',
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
    TranscodingProfiles: [
      {
        Container: 'mp4',
        Type: 'Video',
        VideoCodec: hlsVideo,
        AudioCodec: 'aac',
        Context: 'Streaming',
        Protocol: 'hls',
        MaxAudioChannels: '2',
        MinSegments: '1',
        BreakOnNonKeyFrames: true,
      },
    ],
    ContainerProfiles: [],
    CodecProfiles: codecProfiles,
    SubtitleProfiles: [
      { Format: 'vtt', Method: 'External' },
      { Format: 'srt', Method: 'External' },
      { Format: 'subrip', Method: 'External' },
      { Format: 'ass', Method: 'External' },
      { Format: 'ssa', Method: 'External' },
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

export function formatTime(sec) {
  if (!Number.isFinite(sec) || sec < 0) return '0:00'
  const total = Math.floor(sec)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const pad = n => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`
}
