import React, { useState, useEffect, useRef, useCallback } from 'react'
import Hls from 'hls.js'

// Server IP is injected by start.sh (VITE_SERVER_HOST); fallback to the page's host
const SERVER_HOST = import.meta.env.VITE_SERVER_HOST || window.location.hostname
// Local/LAN dev: VITE_SERVER_HOST + fixed port. Hosted behind a reverse proxy at
// a sub-path (e.g. /camera): set VITE_API_BASE=/camera at build time instead.
const RAW_BASE = import.meta.env.VITE_API_BASE || `http://${SERVER_HOST}:8001`
const API_BASE = RAW_BASE
const WS_BASE = /^https?:\/\//.test(RAW_BASE)
  ? RAW_BASE.replace(/^http/, 'ws')
  : `${window.location.protocol === 'https:' ? 'wss' : 'ws'}://${window.location.host}${RAW_BASE}`
const WS_URL = `${WS_BASE}/ws/detection`
// Stream URL is fetched from /api/stream/info (pre-authenticated with fixed view key)
// This keeps the key off the client source code.
const STREAM_INFO_URL = `${API_BASE}/api/stream/info`

// ── Helpers ──────────────────────────────────────────────────────────────────
function behaviorIcon(b) {
  const map = {
    weapon: '🔫', mask_backpack: '🎭', hands_up: '🙌',
    fear_crouch: '😱', threat_fight: '👊', person: '👤',
    gunshot: '💥', glass_break: '💢', screaming: '📣',
  }
  return map[b] || '⚠️'
}

// Must match BEHAVIOR_SCORES in backend/config.py
function getBehaviorScore(b) {
  const map = { weapon: 10, mask_backpack: 2, hands_up: 3, fear_crouch: 2, threat_fight: 3, gunshot: 3, glass_break: 1, screaming: 1 }
  return map[b] || 1
}

const BEHAVIOR_SHORT = {
  weapon: 'Vũ khí', mask_backpack: 'Balo/bịt mặt', hands_up: 'Giơ tay',
  fear_crouch: 'Sợ hãi/cúi rạp', threat_fight: 'Đe dọa/ẩu đả',
}

function formatTime(ts) {
  return new Date(ts * 1000).toLocaleTimeString('vi-VN')
}

function playAlertSound() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)()
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    osc.connect(gain); gain.connect(ctx.destination)
    osc.type = 'square'
    osc.frequency.setValueAtTime(880, ctx.currentTime)
    osc.frequency.setValueAtTime(440, ctx.currentTime + 0.2)
    gain.gain.setValueAtTime(0.3, ctx.currentTime)
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.5)
    osc.start(ctx.currentTime); osc.stop(ctx.currentTime + 0.5)
  } catch (_) { }
}

// ── Sub-components ────────────────────────────────────────────────────────────
function Header({ status, isSimulation, alertLevel, currentScore }) {
  const alertIcon = alertLevel === 'robbery' ? '🚨' : alertLevel === 'attention' ? '⚠️' : '✅'
  return (
    <header className="app-header">
      <div className="header-left">
        <div className="logo">
          <svg width="28" height="28" viewBox="0 0 28 28" fill="none">
            <circle cx="14" cy="14" r="13" stroke="#ef4444" strokeWidth="2" />
            <path d="M14 7v7l5 3" stroke="#ef4444" strokeWidth="2" strokeLinecap="round" />
            <circle cx="14" cy="14" r="3" fill="#ef4444" />
          </svg>
          <span className="logo-text">SOS<span className="logo-accent">Camera</span></span>
        </div>
        <div className="camera-info">
          <span className="camera-id mono">{status.camera?.id || 'CAM-001'}</span>
          <span className="separator">·</span>
          <span className="camera-name">{status.camera?.name || 'Camera Sảnh Chính'}</span>
          <span className="separator">·</span>
          <span className={`stream-status ${status.stream?.connected ? 'online' : 'offline'}`}>
            <span className="dot" />
            {status.stream?.connected ? `Live · ${status.stream?.fps || 0} FPS` : 'Offline'}
          </span>
        </div>
      </div>
      <div className="header-right">
        <div className={`ai-mode-badge${isSimulation ? ' simulation' : ''}`}>
          <svg width="12" height="12" viewBox="0 0 12 12" fill="currentColor"><circle cx="6" cy="6" r="5" /></svg>
          {isSimulation ? 'Simulation Mode' : 'YOLOX Active'}
        </div>
        <div className={`score-header-display level-bg-${alertLevel}`}>
          <span className="score-icon">{alertIcon}</span>
          <span className="score-value mono">{currentScore}</span>
          <span className="score-label">pts</span>
        </div>
      </div>
    </header>
  )
}

// ── HLS Video Player ────────────────────────────────────────────────────────
// Primary : HLS (H.264 + AAC) via hls.js + canvas overlay with YOLOX boxes from WS.
//           Boxes are synced to the video using #EXT-X-PROGRAM-DATE-TIME
//           (hls.playingDate) vs. the `frame_timestamp` of each WS analysis.
// Fallback: poll the server-side annotated JPEG snapshot while HLS is unavailable,
//           and switch back to HLS automatically once the playlist is ready.
const HLS_MAX_FATAL_RETRIES = 5
const SNAPSHOT_INTERVAL_MS = 400
const HLS_PROBE_INTERVAL_MS = 4000
const DETECTION_HISTORY_SEC = 30

function getIoU(b1, b2) {
  if (!b1 || !b2) return 0
  const xA = Math.max(b1[0], b2[0]), yA = Math.max(b1[1], b2[1])
  const xB = Math.min(b1[2], b2[2]), yB = Math.min(b1[3], b2[3])
  const interArea = Math.max(0, xB - xA) * Math.max(0, yB - yA)
  const area1 = (b1[2] - b1[0]) * (b1[3] - b1[1])
  const area2 = (b2[2] - b2[0]) * (b2[3] - b2[1])
  const union = area1 + area2 - interArea
  return union > 0 ? interArea / union : 0
}

function matchObject(newObj, trackedList) {
  let bestMatch = null
  let bestScore = -Infinity
  for (const t of trackedList) {
    if (newObj.label && t.label !== newObj.label) continue
    const iou = getIoU(newObj.bbox, t.targetBbox)
    const c1x = (newObj.bbox[0] + newObj.bbox[2]) / 2
    const c1y = (newObj.bbox[1] + newObj.bbox[3]) / 2
    const c2x = (t.targetBbox[0] + t.targetBbox[2]) / 2
    const c2y = (t.targetBbox[1] + t.targetBbox[3]) / 2
    const dist = Math.hypot(c1x - c2x, c1y - c2y)
    const score = iou * 1000 - dist
    if (score > bestScore) {
      bestScore = score
      const maxDim = Math.max(newObj.bbox[2] - newObj.bbox[0], newObj.bbox[3] - newObj.bbox[1])
      if (iou > 0 || dist < maxDim * 1.5) bestMatch = t
    }
  }
  return bestMatch
}

// Merge a new set of boxes into the tracked list (keeps IDs + smooth motion)
function trackObjects(items, trackedList, nextId) {
  return (items || []).filter(o => Array.isArray(o.bbox)).map(o => {
    const m = matchObject(o, trackedList)
    return {
      ...o,
      id: m ? m.id : (nextId ? nextId() : undefined),
      currentBbox: m ? [...m.currentBbox] : [...o.bbox],
      targetBbox: [...o.bbox],
      // ~25 animation frames between two detection updates
      velocity: m ? o.bbox.map((v, i) => (v - m.targetBbox[i]) / 25) : [0, 0, 0, 0],
    }
  })
}

function HlsPlayer({ hlsUrl, snapshotUrl, alertLevel, detections, persons, frameSize, frameTs, currentTime }) {
  const wrapperRef = useRef(null)
  const videoRef = useRef(null)
  const canvasRef = useRef(null)
  const hlsRef = useRef(null)
  const [mode, setMode] = useState('hls')  // 'hls' | 'snapshot'
  const [isFullscreen, setIsFullscreen] = useState(false)
  const [buffering, setBuffering] = useState(true)
  const [muted, setMuted] = useState(true)
  const [snapTick, setSnapTick] = useState(0)
  const [synced, setSynced] = useState(false)

  // ── HLS playback ─────────────────────────────────────────────────────────
  useEffect(() => {
    if (!hlsUrl || mode !== 'hls') return
    const video = videoRef.current
    if (!video) return

    let destroyed = false
    let fatalCount = 0
    let retryTimer = null
    let hls = null
    setBuffering(true)

    const tryPlay = () => video.play().catch(() => { })
    const fallback = () => { if (!destroyed) setMode('snapshot') }
    const onWaiting = () => setBuffering(true)
    const onPlaying = () => setBuffering(false)
    video.addEventListener('waiting', onWaiting)
    video.addEventListener('playing', onPlaying)

    if (Hls.isSupported()) {
      hls = new Hls({
        liveSyncDurationCount: 2,
        liveMaxLatencyDurationCount: 5,
        maxLiveSyncPlaybackRate: 1.5,
        backBufferLength: 10,
        manifestLoadingMaxRetry: 4,
        levelLoadingMaxRetry: 6,
        fragLoadingMaxRetry: 6,
        startFragPrefetch: true,
      })
      hlsRef.current = hls
      hls.on(Hls.Events.MANIFEST_PARSED, tryPlay)
      hls.on(Hls.Events.FRAG_BUFFERED, () => { fatalCount = 0 })
      hls.on(Hls.Events.ERROR, (_e, data) => {
        if (!data.fatal || destroyed) return
        fatalCount += 1
        console.warn('[HLS] fatal error', data.type, data.details, `(${fatalCount}/${HLS_MAX_FATAL_RETRIES})`)
        if (fatalCount > HLS_MAX_FATAL_RETRIES) { fallback(); return }
        if (data.type === Hls.ErrorTypes.MEDIA_ERROR) {
          hls.recoverMediaError()
          return
        }
        // Network error (e.g. 503 while FFmpeg is (re)starting) → retry with backoff
        clearTimeout(retryTimer)
        retryTimer = setTimeout(() => {
          if (destroyed) return
          if (String(data.details || '').startsWith('manifest')) hls.loadSource(hlsUrl)
          else hls.startLoad()
        }, Math.min(500 * fatalCount, 3000))
      })
      hls.loadSource(hlsUrl)
      hls.attachMedia(video)
    } else if (video.canPlayType('application/vnd.apple.mpegurl')) {
      // Safari native HLS
      video.src = hlsUrl
      video.addEventListener('loadedmetadata', tryPlay)
      video.addEventListener('error', fallback)
    } else {
      fallback()
    }

    return () => {
      destroyed = true
      clearTimeout(retryTimer)
      video.removeEventListener('waiting', onWaiting)
      video.removeEventListener('playing', onPlaying)
      video.removeEventListener('loadedmetadata', tryPlay)
      video.removeEventListener('error', fallback)
      if (hls) hls.destroy()
      hlsRef.current = null
      video.removeAttribute('src')
      video.load()
    }
  }, [hlsUrl, mode])

  // Keep <video>.muted in sync with the toggle (autoplay requires muted start)
  useEffect(() => {
    if (videoRef.current) videoRef.current.muted = muted
  }, [muted, mode])

  // ── Snapshot fallback: probe playlist and return to HLS when ready ──────
  useEffect(() => {
    if (mode !== 'snapshot' || !hlsUrl) return
    const id = setInterval(async () => {
      try {
        const res = await fetch(hlsUrl, { cache: 'no-store' })
        if (res.ok) setMode('hls')
      } catch (_) { }
    }, HLS_PROBE_INTERVAL_MS)
    return () => clearInterval(id)
  }, [mode, hlsUrl])

  const snapTimerRef = useRef(null)
  const scheduleSnap = useCallback((delay) => {
    clearTimeout(snapTimerRef.current)
    snapTimerRef.current = setTimeout(() => setSnapTick(t => t + 1), delay)
  }, [])
  useEffect(() => () => clearTimeout(snapTimerRef.current), [])

  // ── Detection history (for HLS ↔ WS time sync) ───────────────────────────
  const historyRef = useRef([])        // [{ ts, persons, detections }]
  const appliedEntryRef = useRef(null)
  const trackedPersonsRef = useRef([])
  const trackedDetectionsRef = useRef([])
  const personIdCounterRef = useRef(1)
  const frameSizeRef = useRef(frameSize)
  useEffect(() => { frameSizeRef.current = frameSize }, [frameSize])

  useEffect(() => {
    const ts = frameTs || Date.now() / 1000
    const hist = historyRef.current
    hist.push({ ts, persons: persons || [], detections: detections || [] })
    while (hist.length && hist[0].ts < ts - DETECTION_HISTORY_SEC) hist.shift()
  }, [persons, detections, frameTs])

  // Pick the analysis matching what the video is showing right now
  const pickEntry = () => {
    const hist = historyRef.current
    if (!hist.length) return null
    const playingDate = hlsRef.current?.playingDate
    const latest = hist[hist.length - 1]
    if (!playingDate) return latest
    const t = playingDate.getTime() / 1000
    // Clocks clearly not comparable (PDT missing/wrong) → just show latest
    if (Math.abs(latest.ts - t) > 60) return latest
    let chosen = null
    for (const e of hist) {
      if (e.ts <= t + 0.2) chosen = e
      else break
    }
    return chosen   // null → video is older than our history; keep current boxes
  }

  // ── Canvas overlay: draw + interpolate boxes ─────────────────────────────
  useEffect(() => {
    if (mode !== 'hls') return
    const canvas = canvasRef.current
    const video = videoRef.current
    if (!canvas || !video) return

    const ctx = canvas.getContext('2d')
    const lerp = (a, b, t) => a + (b - a) * t
    let raf
    let lastSynced = null

    function draw() {
      raf = requestAnimationFrame(draw)

      // Resize backing store only when needed (HiDPI aware)
      const dpr = window.devicePixelRatio || 1
      const cw = canvas.clientWidth, ch = canvas.clientHeight
      if (canvas.width !== Math.round(cw * dpr) || canvas.height !== Math.round(ch * dpr)) {
        canvas.width = Math.round(cw * dpr)
        canvas.height = Math.round(ch * dpr)
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, cw, ch)

      // Nothing to align with until the video has decoded a frame
      const fs = frameSizeRef.current || {}
      const vw = video.videoWidth || fs.w
      const vh = video.videoHeight || fs.h
      if (!vw || !vh || !cw || !ch) return

      // Apply the analysis that corresponds to the current video time
      const entry = pickEntry()
      if (entry && entry !== appliedEntryRef.current) {
        appliedEntryRef.current = entry
        trackedPersonsRef.current = trackObjects(
          entry.persons, trackedPersonsRef.current, () => personIdCounterRef.current++)
        trackedDetectionsRef.current = trackObjects(entry.detections, trackedDetectionsRef.current)
      }
      const isSynced = !!hlsRef.current?.playingDate
      if (isSynced !== lastSynced) { lastSynced = isSynced; setSynced(isSynced) }

      // object-fit: contain → displayed video rect inside the canvas
      const scale = Math.min(cw / vw, ch / vh)
      const dispW = vw * scale, dispH = vh * scale
      const ox = (cw - dispW) / 2, oy = (ch - dispH) / 2
      // AI coords are in the analysed frame's pixel space (frame_width × frame_height)
      const sx = dispW / (fs.w || vw)
      const sy = dispH / (fs.h || vh)
      const toRect = ([bx1, by1, bx2, by2]) => [bx1 * sx + ox, by1 * sy + oy, (bx2 - bx1) * sx, (by2 - by1) * sy]
      const step = (o) => {
        for (let i = 0; i < 4; i++) {
          o.targetBbox[i] += o.velocity[i]
          o.velocity[i] *= 0.92 // dampen velocity
          o.currentBbox[i] = lerp(o.currentBbox[i], o.targetBbox[i], 0.18)
        }
      }

      // Persons — actors (person with an attributed behavior) in red with their behaviors
      trackedPersonsRef.current.forEach(p => {
        step(p)
        const [x, y, w, h] = toRect(p.currentBbox)
        const isActor = p.behaviors?.length > 0
        const color = isActor ? 'rgba(220, 38, 38, 0.95)' : 'rgba(59, 130, 246, 0.75)'
        ctx.strokeStyle = color
        ctx.lineWidth = isActor ? 3 : 1.5
        ctx.strokeRect(x, y, w, h)
        const label = isActor
          ? `⚠ TÁC NHÂN ID ${p.id}: ${p.behaviors.map(b => `${BEHAVIOR_SHORT[b] || b} +${getBehaviorScore(b)}`).join(' | ')}`
          : `ID ${p.id}${p.conf ? ` · ${Math.round(p.conf * 100)}%` : ''}`
        ctx.font = isActor ? 'bold 12px sans-serif' : 'bold 10px monospace'
        const lh = isActor ? 18 : 14
        const tw = ctx.measureText(label).width
        ctx.fillStyle = color
        ctx.fillRect(x, Math.max(0, y - lh), tw + 8, lh)
        ctx.fillStyle = '#fff'
        ctx.fillText(label, x + 4, Math.max(0, y - lh) + lh - 4)
      })

      // Behaviour / weapon detections
      trackedDetectionsRef.current.forEach(det => {
        step(det)
        const [x, y, w, h] = toRect(det.currentBbox)
        const color = det.behavior === 'weapon' ? 'rgba(239, 68, 68, 0.9)' : 'rgba(245, 158, 11, 0.9)'
        ctx.strokeStyle = color
        ctx.lineWidth = 2
        ctx.strokeRect(x, y, w, h)
        const label = `${det.label} +${det.score ?? getBehaviorScore(det.behavior)} · ${Math.round((det.confidence || 0) * 100)}%`
        ctx.font = 'bold 12px sans-serif'
        const tw = ctx.measureText(label).width
        // Box equal to the actor's person box → put label below so it doesn't cover the actor tag
        const sameAsActor = det.person_bbox && det.bbox && det.person_bbox.every((v, i) => v === det.bbox[i])
        const ly = sameAsActor ? Math.min(ch - 18, y + h) : Math.max(0, y - 18)
        ctx.fillStyle = color
        ctx.fillRect(x, ly, tw + 8, 18)
        ctx.fillStyle = '#fff'
        ctx.fillText(label, x + 4, ly + 13)
      })
    }

    draw()
    return () => cancelAnimationFrame(raf)
  }, [mode])

  // ── Fullscreen ───────────────────────────────────────────────────────────
  useEffect(() => {
    const onFs = () => setIsFullscreen(!!document.fullscreenElement)
    document.addEventListener('fullscreenchange', onFs)
    return () => document.removeEventListener('fullscreenchange', onFs)
  }, [])

  function toggleFullscreen() {
    if (!document.fullscreenElement) wrapperRef.current?.requestFullscreen?.()
    else document.exitFullscreen()
  }

  const alertBorder = alertLevel === 'robbery' ? ' robbery-border' : alertLevel === 'attention' ? ' attention-border' : ''
  const snapSrc = snapshotUrl ? `${snapshotUrl}${snapshotUrl.includes('?') ? '&' : '?'}t=${snapTick}` : ''

  return (
    <div ref={wrapperRef} className={`video-wrapper video-wrapper-hls${alertBorder}`}>
      {mode === 'hls' ? (
        /* ─── HLS video + canvas overlay ───────────────────── */
        <div className="hls-player-container">
          <video
            ref={videoRef}
            id="camera-hls-video"
            className="video-feed"
            autoPlay
            playsInline
            muted
          />
          <canvas ref={canvasRef} className="detection-canvas" />
          {buffering && (
            <div className="buffering-overlay">
              <div className="buffering-spinner" />
              <span>{hlsUrl ? 'Đang tải luồng HLS…' : 'Đang lấy thông tin luồng…'}</span>
            </div>
          )}
        </div>
      ) : (
        /* ─── Snapshot fallback (server-annotated JPEG) ─────── */
        <div className="hls-player-container">
          {snapSrc && (
            <img
              id="camera-snapshot-feed"
              src={snapSrc}
              className="video-feed"
              style={{ position: 'absolute', inset: 0 }}
              onLoad={() => scheduleSnap(SNAPSHOT_INTERVAL_MS)}
              onError={() => scheduleSnap(2000)}
              alt="Camera snapshot stream"
            />
          )}
        </div>
      )}

      {/* ─── Top info bar ────────────────────────────────── */}
      <div className="video-overlay-top">
        <div className="overlay-badge mono">
          {mode === 'hls'
            ? <><span className="hls-badge">HLS</span>{synced ? 'SYNC' : 'LIVE'}</>
            : <><span className="hls-badge" style={{ background: '#f59e0b' }}>JPEG</span>FALLBACK</>}
        </div>
        <div className="overlay-time mono">{currentTime}</div>
      </div>

      {/* ─── Detection chips ─────────────────────────────── */}
      {detections.filter(d => d.bbox).length > 0 && (
        <div className="video-overlay-bottom">
          {detections.filter(d => d.bbox).map(det => (
            <div key={det.behavior} className={`detection-chip ${det.behavior === 'weapon' ? 'chip-danger' : 'chip-warning'}`}>
              {det.label}
              <span className="chip-conf mono">{Math.round(det.confidence * 100)}%</span>
            </div>
          ))}
        </div>
      )}

      {/* ─── Robbery overlay ─────────────────────────────── */}
      {alertLevel === 'robbery' && (
        <div className="robbery-video-overlay">
          <div className="robbery-video-text">⚠ CẢNH BÁO CƯỚP</div>
        </div>
      )}

      {/* ─── Controls bar ─────────────────────────────────── */}
      <div className="video-controls">
        {mode === 'hls' && (
          <button id="btn-toggle-mute" className="ctrl-btn" onClick={() => setMuted(m => !m)} title={muted ? 'Bật tiếng' : 'Tắt tiếng'}>
            {muted ? '🔇' : '🔊'}
          </button>
        )}
        <span className="ctrl-spacer" />
        <span className="ctrl-badge-hls" style={mode === 'hls' ? undefined : { background: 'rgba(245,158,11,0.85)' }}>
          {mode === 'hls' ? 'HLS · LIVE' : 'SNAPSHOT'}
        </span>
        <button id="btn-toggle-fullscreen" className="ctrl-btn" onClick={toggleFullscreen} title="Toàn màn hình">
          {isFullscreen ? '⊡' : '⛶'}
        </button>
      </div>
    </div>
  )
}

// ── VideoSection wrapper ───────────────────────────────────────────────────────
function VideoSection({ streamEpoch, hlsUrl, snapshotUrl, streamActive, alertLevel, detections, persons, frameSize, frameTs, currentScore, currentTime, onRetry }) {
  const scoreBarColor = currentScore >= 10
    ? 'linear-gradient(90deg,#ef4444,#dc2626)'
    : currentScore >= 5
      ? 'linear-gradient(90deg,#f59e0b,#d97706)'
      : 'linear-gradient(90deg,#10b981,#059669)'

  const alertLevelText = alertLevel === 'attention' ? '⚠ CẢNH BÁO' : null

  return (
    <section className="video-section">
      {streamActive ? (
        <HlsPlayer
          key={streamEpoch}
          hlsUrl={hlsUrl}
          snapshotUrl={snapshotUrl}
          alertLevel={alertLevel}
          detections={detections}
          persons={persons}
          frameSize={frameSize}
          frameTs={frameTs}
          currentTime={currentTime}
        />
      ) : (
        <div className="video-wrapper">
          <div className="no-stream">
            <div className="no-stream-icon">
              <svg width="64" height="64" viewBox="0 0 64 64" fill="none">
                <rect x="4" y="12" width="56" height="40" rx="4" stroke="#475569" strokeWidth="2" />
                <circle cx="32" cy="32" r="10" stroke="#475569" strokeWidth="2" />
                <circle cx="32" cy="32" r="4" fill="#475569" />
                <path d="M4 20 L60 44" stroke="#ef4444" strokeWidth="2" strokeLinecap="round" />
              </svg>
            </div>
            <p>Không kết nối được camera</p>
            <button className="btn btn-primary" onClick={onRetry} style={{ marginTop: 12 }}>Thử lại</button>
          </div>
        </div>
      )}

      {/* Score Gauge */}
      <div className="score-gauge-row">
        <div className="score-gauge-labels">
          <span className="text-sm text-muted">0</span>
          <span className={`text-sm text-${alertLevel === 'normal' ? 'muted' : alertLevel}`}>
            Score: <strong>{currentScore}</strong> / 15
          </span>
          <span className="text-sm text-muted">15</span>
        </div>
        <div className="score-bar-container">
          <div className="score-bar-fill" style={{ width: `${Math.min(100, (currentScore / 15) * 100)}%`, background: scoreBarColor }} />
        </div>
        <div className="score-thresholds">
          <div className="threshold-marker" style={{ left: '33.33%' }}>
            <div className="threshold-line" /><span>5</span>
          </div>
          <div className="threshold-marker" style={{ left: '66.66%' }}>
            <div className="threshold-line" /><span>10</span>
          </div>
        </div>
      </div>
    </section>
  )
}

function DetectionPanel({
  alertLevel, currentScore, imageScore, audioScore,
  behaviorBreakdown, audioDetections, activeAlerts,
  wsConnected, streamConnected,
  onAcknowledge, onTriggerPanicButton,
}) {
  const alertIcon = alertLevel === 'robbery' ? '🚨' : alertLevel === 'attention' ? '⚠️' : '✅'
  const alertLevelLabel = alertLevel === 'robbery' ? 'BÁO ĐỘNG CƯỚP' : alertLevel === 'attention' ? 'CẢNH BÁO CHÚ Ý' : 'Bình thường'

  return (
    <aside className="detection-panel">
      {/* Alert Level Card */}
      <div className={`alert-level-card level-${alertLevel}`}>
        <div className="alert-level-header">
          <span className="alert-level-icon">{alertIcon}</span>
          <div>
            <div className="alert-level-title">{alertLevelLabel}</div>
            <div className="alert-level-sub text-sm">Tổng điểm: <span className="mono">{currentScore}</span></div>
          </div>
        </div>
        <div className="score-breakdown">
          <div className="score-part"><span className="text-xs text-muted">Hình ảnh</span><span className="mono text-sm">{imageScore}</span></div>
          <div className="score-part-sep">+</div>
          <div className="score-part"><span className="text-xs text-muted">Âm thanh</span><span className="mono text-sm">{audioScore}</span></div>
          <div className="score-part-sep">=</div>
          <div className="score-part score-total"><span className="text-xs text-muted">Tổng</span><span className="mono text-sm">{currentScore}</span></div>
        </div>
      </div>

      {/* Detected Behaviors */}
      <div className="panel-section">
        <h3 className="panel-title">
          <svg width="14" height="14" viewBox="0 0 14 14" fill="currentColor"><path d="M7 1L8.5 5h4L9 7.5l1.5 4L7 9.5 3.5 11.5 5 7.5 1.5 5h4z" /></svg>
          Hành vi phát hiện
        </h3>
        {behaviorBreakdown.length > 0 ? (
          <div className="behaviors-list">
            {behaviorBreakdown.map(b => (
              <div key={b.behavior} className={`behavior-item${b.behavior === 'weapon' ? ' behavior-critical' : ''}`}>
                <div className="behavior-info">
                  <div className="behavior-icon">{behaviorIcon(b.behavior)}</div>
                  <div className="behavior-details">
                    <div className="behavior-label">{b.label}</div>
                    <div className="behavior-meta text-xs text-muted">
                      {b.source === 'image' ? '🎥 Hình ảnh' : '🔊 Âm thanh'} · Độ tin cậy: {Math.round(b.max_confidence * 100)}%
                    </div>
                  </div>
                </div>
                <div className={`behavior-score${b.auto_robbery ? ' score-critical' : ''}`}>+{b.score}</div>
              </div>
            ))}
          </div>
        ) : (
          <div className="empty-state">
            <span className="text-muted text-sm">Không phát hiện hành vi nghi ngờ</span>
          </div>
        )}
      </div>

      {/* Audio Detections */}
      {audioDetections.length > 0 && (
        <div className="panel-section">
          <h3 className="panel-title">🔊 Phát hiện âm thanh</h3>
          <div className="behaviors-list">
            {audioDetections.map(a => (
              <div key={a.behavior} className="behavior-item">
                <div className="behavior-info">
                  <div className="behavior-icon">{behaviorIcon(a.behavior)}</div>
                  <div className="behavior-details">
                    <div className="behavior-label">{a.label}</div>
                    <div className="behavior-meta text-xs text-muted">
                      dB: <span className="mono">{a.db_level?.toFixed(1)}</span> · {Math.round(a.confidence * 100)}%
                    </div>
                  </div>
                </div>
                <div className="behavior-score">+{getBehaviorScore(a.behavior)}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Active Alerts */}
      {activeAlerts.length > 0 && (
        <div className="panel-section">
          <h3 className="panel-title text-robbery">🚨 Cảnh báo đang hoạt động</h3>
          {activeAlerts.map(alert => (
            <div key={alert.alert_id} className="alert-item">
              <div className="alert-item-header">
                <span className={`badge badge-${alert.level}`}>{alert.level === 'robbery' ? '🚨 CƯỚP' : '⚠ Chú ý'}</span>
                <span className="text-xs text-muted mono">{formatTime(alert.timestamp)}</span>
              </div>
              <button className="btn btn-ghost text-xs" style={{ marginTop: 6, width: '100%' }} onClick={() => onAcknowledge(alert.alert_id)}>
                ✓ Đã xử lý
              </button>
            </div>
          ))}
        </div>
      )}

      <TestSetupPanel />

      {/* Quick Actions */}
      <div className="panel-section">
        <h3 className="panel-title">Thao tác nhanh</h3>
        <div className="actions-grid" style={{ gridTemplateColumns: '1fr' }}>
          <button className="btn btn-danger" style={{ padding: '12px', fontWeight: 'bold' }} onClick={onTriggerPanicButton}>🚨 BÁO ĐỘNG CƯỚP TỪ NÚT BẤM</button>
        </div>
      </div>

      {/* Connection Status */}
      <div className="connection-status">
        <div className={`conn-item${wsConnected ? ' active' : ''}`}>
          <span className="conn-dot" /><span className="text-xs">WebSocket {wsConnected ? 'Connected' : 'Disconnected'}</span>
        </div>
        <div className={`conn-item${streamConnected ? ' active' : ''}`}>
          <span className="conn-dot" /><span className="text-xs">RTSP {streamConnected ? 'Online' : 'Offline'}</span>
        </div>
      </div>
    </aside>
  )
}

function formatDuration(sec) {
  const s = Math.max(0, Math.floor(sec || 0))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

// ── Test setup: choose weapon model & video source ───────────────────────────
function TestSetupPanel() {
  const [models, setModels] = useState([])
  const [currentModel, setCurrentModel] = useState('')
  const [modelInfo, setModelInfo] = useState('')
  const [tiling, setTiling] = useState(false)
  const [videos, setVideos] = useState([])
  const [defaultSource, setDefaultSource] = useState('')
  const [currentSource, setCurrentSource] = useState('')
  const [rtspInput, setRtspInput] = useState('')
  const [busy, setBusy] = useState('')     // '' | 'model' | 'source' | 'upload'
  const [message, setMessage] = useState(null)  // { ok: bool, text: string }
  const fileRef = useRef(null)
  const [playback, setPlayback] = useState({ seekable: false, position: 0, duration: 0, rate: 1 })
  const [scrubPos, setScrubPos] = useState(null)   // slider value while dragging (null = follow playback)

  // Poll playback position (only meaningful for video-file sources)
  useEffect(() => {
    let alive = true
    async function poll() {
      try {
        const data = await fetch(`${API_BASE}/api/sources/playback`).then(r => r.json())
        if (alive) setPlayback(data)
      } catch (_) { }
    }
    poll()
    const id = setInterval(poll, 1000)
    return () => { alive = false; clearInterval(id) }
  }, [currentSource])

  const loadLists = useCallback(async () => {
    try {
      const [m, s] = await Promise.all([
        fetch(`${API_BASE}/api/models`).then(r => r.json()),
        fetch(`${API_BASE}/api/sources`).then(r => r.json()),
      ])
      setModels(m.models || [])
      setCurrentModel(m.current || '')
      setModelInfo(m.current_info || '')
      setTiling(!!m.tiling)
      setVideos(s.videos || [])
      setDefaultSource(s.default || '')
      setCurrentSource(s.current || '')
    } catch (_) { }
  }, [])

  useEffect(() => { loadLists() }, [loadLists])

  async function post(url, body, kind) {
    setBusy(kind)
    setMessage(null)
    try {
      const res = await fetch(url, body instanceof FormData
        ? { method: 'POST', body }
        : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`)
      return data
    } catch (e) {
      setMessage({ ok: false, text: e.message })
      return null
    } finally {
      setBusy('')
    }
  }

  async function selectModel(path) {
    if (!path || path === currentModel) return
    const data = await post(`${API_BASE}/api/models/select`, { path }, 'model')
    if (data) {
      setCurrentModel(data.current)
      setModelInfo(data.current_info)
      setMessage({ ok: true, text: 'Đã đổi model vũ khí' })
    }
  }

  async function selectSource(source) {
    if (!source || source === currentSource) return
    const data = await post(`${API_BASE}/api/sources/select`, { source }, 'source')
    if (data) {
      setCurrentSource(data.current)
      setMessage({ ok: true, text: 'Đã đổi nguồn video — đang tải lại stream…' })
    }
  }

  async function setSpeed(rate) {
    if (rate === playback.rate) return
    const data = await post(`${API_BASE}/api/sources/speed`, { rate }, 'seek')
    if (data) {
      setPlayback(p => ({ ...p, rate: data.rate, position: data.position }))
      setMessage({ ok: true, text: data.rate < 1 ? `Phát chậm ${data.rate}× — AI phân tích được nhiều khung hơn` : 'Phát tốc độ thường' })
    }
  }

  async function toggleTiling(enabled) {
    const data = await post(`${API_BASE}/api/models/tiling`, { enabled }, 'model')
    if (data) {
      setTiling(data.tiling)
      if (data.current_info) setModelInfo(data.current_info)
      setMessage({ ok: true, text: data.tiling ? 'Đã bật chia tile 2×2 (bắt vật nhỏ, chậm hơn ~3–4×)' : 'Đã tắt chia tile' })
    }
  }

  async function seekTo(position) {
    setScrubPos(null)
    const pos = Math.max(0, Math.min(position, playback.duration || position))
    const data = await post(`${API_BASE}/api/sources/seek`, { position: pos }, 'seek')
    if (data) {
      setPlayback(p => ({ ...p, position: data.position }))
      setMessage({ ok: true, text: `Đã tua tới ${formatDuration(data.position)} — đang tải lại stream…` })
    }
  }

  async function uploadVideo(e) {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    const form = new FormData()
    form.append('file', file)
    const data = await post(`${API_BASE}/api/sources/upload`, form, 'upload')
    if (data) {
      await loadLists()
      await selectSource(data.path)
    }
  }

  const sourceOptions = [
    { value: defaultSource, label: `Mặc định (.env): ${defaultSource.split('/').pop()}` },
    ...videos
      .filter(v => v.path !== defaultSource)
      .map(v => ({ value: v.path, label: `🎞 ${v.name} (${v.size_mb} MB)` })),
  ]
  if (currentSource && !sourceOptions.some(o => o.value === currentSource)) {
    sourceOptions.push({ value: currentSource, label: `📡 ${currentSource}` })
  }

  return (
    <div className="panel-section test-setup">
      <h3 className="panel-title">🧪 Chế độ test</h3>

      <label className="test-label text-xs text-muted">Model vũ khí</label>
      <select
        className="test-select"
        value={currentModel}
        disabled={!!busy}
        onChange={e => selectModel(e.target.value)}
      >
        {!currentModel && <option value="">— Không có (COCO fallback) —</option>}
        {models.map(m => (
          <option key={m.path} value={m.path}>{m.name} ({m.size_mb} MB)</option>
        ))}
      </select>
      <label className="test-check text-xs">
        <input type="checkbox" checked={tiling} disabled={!!busy} onChange={e => toggleTiling(e.target.checked)} />
        Chia tile 2×2 (bắt súng/dao nhỏ trên camera độ phân giải cao)
      </label>
      <div className="test-hint text-xs text-muted" title={modelInfo}>
        {busy === 'model' ? '⏳ Đang load model…' : modelInfo}
      </div>

      <label className="test-label text-xs text-muted">Nguồn video</label>
      <select
        className="test-select"
        value={currentSource}
        disabled={!!busy}
        onChange={e => selectSource(e.target.value)}
      >
        {sourceOptions.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>

      {playback.seekable && playback.duration > 0 && (
        <div className="test-seek">
          <input
            type="range"
            className="test-range"
            min={0}
            max={Math.floor(playback.duration)}
            step={1}
            value={scrubPos ?? Math.min(playback.position, playback.duration)}
            disabled={!!busy}
            onChange={e => setScrubPos(Number(e.target.value))}
            onPointerUp={e => seekTo(Number(e.target.value))}
            onKeyUp={e => /^(Arrow|Home|End|Page)/.test(e.key) && seekTo(Number(e.target.value))}
          />
          <div className="test-row test-seek-row">
            <button className="btn btn-ghost text-xs" disabled={!!busy} onClick={() => seekTo(playback.position - 10)}>⏪ 10s</button>
            <span className="mono text-xs text-muted">
              {busy === 'seek' ? '⏳ Đang tua…' : `${formatDuration(scrubPos ?? playback.position)} / ${formatDuration(playback.duration)}`}
            </span>
            <button className="btn btn-ghost text-xs" disabled={!!busy} onClick={() => seekTo(playback.position + 10)}>10s ⏩</button>
          </div>
          <div className="test-row test-speed">
            <span className="text-xs text-muted">Tốc độ</span>
            {[0.25, 0.5, 1].map(r => (
              <button
                key={r}
                className={`btn text-xs ${playback.rate === r ? 'btn-primary' : 'btn-ghost'}`}
                disabled={!!busy}
                onClick={() => setSpeed(r)}
              >
                {r}×
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="test-row">
        <input
          className="test-input"
          placeholder="rtsp://… (URL tuỳ chọn)"
          value={rtspInput}
          disabled={!!busy}
          onChange={e => setRtspInput(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && selectSource(rtspInput.trim())}
        />
        <button className="btn btn-ghost text-xs" disabled={!!busy || !rtspInput.trim()} onClick={() => selectSource(rtspInput.trim())}>
          Dùng
        </button>
      </div>

      <div className="test-row">
        <input ref={fileRef} type="file" accept="video/*,.mkv,.ts" hidden onChange={uploadVideo} />
        <button className="btn btn-ghost text-xs" style={{ flex: 1 }} disabled={!!busy} onClick={() => fileRef.current?.click()}>
          {busy === 'upload' ? '⏳ Đang upload…' : '📤 Upload video test'}
        </button>
        <button className="btn btn-ghost text-xs" disabled={!!busy} onClick={loadLists} title="Làm mới danh sách">↻</button>
      </div>

      {message && (
        <div className={`test-msg text-xs ${message.ok ? 'ok' : 'err'}`}>{message.text}</div>
      )}
    </div>
  )
}

function RobberyModal({ show, currentScore, behaviorBreakdown, onDismiss }) {
  if (!show) return null
  return (
    <div className="robbery-overlay" onClick={e => e.target === e.currentTarget && onDismiss()}>
      <div className="robbery-modal">
        <div className="robbery-modal-header">
          <div className="robbery-alarm-icon">🚨</div>
          <h2>BÁO ĐỘNG CƯỚP</h2>
          <p>Phát hiện hành vi cướp ngân hàng!</p>
        </div>
        <div className="robbery-modal-score">
          Điểm nguy cơ: <span className="mono">{currentScore}</span> / 15
        </div>
        <div className="robbery-modal-behaviors">
          {behaviorBreakdown.map(b => (
            <div key={b.behavior} className="robbery-behavior">
              {behaviorIcon(b.behavior)} {b.label} (+{b.score})
            </div>
          ))}
        </div>
        <div className="robbery-modal-actions">
          <button className="btn btn-danger" style={{ flex: 1 }} onClick={onDismiss}>
            Đã biết / Đang xử lý
          </button>
        </div>
      </div>
    </div>
  )
}

// ── Main App ──────────────────────────────────────────────────────────────────
export default function App() {
  const [streamActive, setStreamActive] = useState(true)
  const [streamEpoch, setStreamEpoch] = useState(0)   // bump → remount HLS player
  const [hlsUrl, setHlsUrl] = useState('') // HLS URL (primary)
  const [snapshotUrl, setSnapshotUrl] = useState('')   // annotated JPEG (fallback)
  const [wsConnected, setWsConnected] = useState(false)
  const [isSimulation, setIsSimulation] = useState(true)
  const [currentTime, setCurrentTime] = useState('')
  const [showRobberyAlert, setShowRobberyAlert] = useState(false)
  const [robberyDismissed, setRobberyDismissed] = useState(false)

  const [detections, setDetections] = useState([])
  const [audioDetections, setAudioDetections] = useState([])
  const [behaviorBreakdown, setBehaviorBreakdown] = useState([])
  const [persons, setPersons] = useState([])
  const [frameSize, setFrameSize] = useState({ w: 0, h: 0 })
  const [frameTs, setFrameTs] = useState(0)
  const [currentScore, setCurrentScore] = useState(0)
  const [imageScore, setImageScore] = useState(0)
  const [audioScore, setAudioScore] = useState(0)
  const [alertLevel, setAlertLevel] = useState('normal')
  const [activeAlerts, setActiveAlerts] = useState([])
  const [status, setStatus] = useState({ stream: { connected: false, fps: 0 }, camera: {} })
  const [config, setConfig] = useState({ rtsp_url: `rtsp://${SERVER_HOST}:8554/stream` })

  const wsRef = useRef(null)
  const robberyDismissedRef = useRef(false)

  // Keep ref in sync with state for ws handler closure
  useEffect(() => { robberyDismissedRef.current = robberyDismissed }, [robberyDismissed])

  const handleWSMessage = useCallback((data) => {
    if (data.type === 'connected') {
      setConfig(c => ({ ...c, rtsp_url: data.camera?.rtsp_url || c.rtsp_url }))
      setIsSimulation(!data.config)
      return
    }
    if (data.type === 'pong') return

    // Session cleared by Monitor (operator pressed "Đã xử lý")
    // → reset all UI scores and active alerts immediately
    // Test video / RTSP source switched → clear overlay and reload the HLS player
    if (data.type === 'source_changed') {
      setDetections([])
      setAudioDetections([])
      setBehaviorBreakdown([])
      setPersons([])
      setCurrentScore(0)
      setImageScore(0)
      setAudioScore(0)
      setAlertLevel('normal')
      setConfig(c => ({ ...c, rtsp_url: data.source }))
      setStreamEpoch(n => n + 1)
      return
    }

    if (data.type === 'session_cleared') {
      setDetections([])
      setAudioDetections([])
      setBehaviorBreakdown([])
      setPersons([])
      setCurrentScore(0)
      setImageScore(0)
      setAudioScore(0)
      setAlertLevel('normal')
      setActiveAlerts([])
      setShowRobberyAlert(false)
      setRobberyDismissed(false)
      return
    }

    if (data.type === 'analysis') {
      setDetections(data.detections || [])
      setAudioDetections(data.audio_detections || [])
      setBehaviorBreakdown(data.behaviors_breakdown || [])
      setPersons(data.persons || [])
      setFrameSize({ w: data.frame_width || 0, h: data.frame_height || 0 })
      setFrameTs(data.frame_timestamp || data.timestamp || Date.now() / 1000)
      setCurrentScore(data.score?.total || 0)
      setImageScore(data.score?.image || 0)
      setAudioScore(data.score?.audio || 0)
      setAlertLevel(data.score?.level || 'normal')
      if (data.stream) setStatus(s => ({ ...s, stream: data.stream }))
      if (data.camera) setStatus(s => ({ ...s, camera: data.camera }))

      if (data.alert?.level === 'robbery') {
        if (!robberyDismissedRef.current) {
          setShowRobberyAlert(true)
          playAlertSound()
        }
        setActiveAlerts(prev => {
          if (prev.find(a => a.alert_id === data.alert.id)) return prev
          return [{ alert_id: data.alert.id, level: data.alert.level, timestamp: Date.now() / 1000 }, ...prev]
        })
      }
      if (data.alert?.level === 'attention') {
        setActiveAlerts(prev => {
          if (prev.find(a => a.alert_id === data.alert.id)) return prev
          return [{ alert_id: data.alert.id, level: data.alert.level, timestamp: Date.now() / 1000 }, ...prev]
        })
      }
    }
  }, [])

  const connectWebSocket = useCallback(() => {
    if (wsRef.current) { wsRef.current.close(); wsRef.current = null }
    const ws = new WebSocket(WS_URL)
    wsRef.current = ws

    ws.onopen = () => {
      setWsConnected(true)
      const ping = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send('ping')
      }, 10000)
      ws._pingInterval = ping
    }
    ws.onmessage = e => handleWSMessage(JSON.parse(e.data))
    ws.onclose = () => {
      setWsConnected(false)
      clearInterval(ws._pingInterval)
      setTimeout(connectWebSocket, 3000)
    }
    ws.onerror = () => { }
  }, [handleWSMessage])

  useEffect(() => {
    // Clock (1s)
    const tick = () => setCurrentTime(new Date().toLocaleTimeString('vi-VN', { hour12: false }))
    tick()
    const clockId = setInterval(tick, 1000)

    // One-time fetches on mount — WS pushes stream/camera updates thereafter
    connectWebSocket()
    fetchInitialStatus()   // initial health check only
    fetchConfig()          // static config, never changes at runtime
    fetchStreamInfo()      // get pre-authenticated HLS URL

    return () => {
      clearInterval(clockId)
      wsRef.current?.close()
    }
  }, [connectWebSocket])

  async function fetchInitialStatus() {
    try {
      const res = await fetch(`${API_BASE}/api/health`)
      const data = await res.json()
      setIsSimulation(data.ai_mode === 'simulation')
      setStatus(s => ({ ...s, stream: { connected: data.stream_connected, fps: data.stream_fps } }))
    } catch (_) { }
  }

  async function fetchConfig() {
    try {
      const res = await fetch(`${API_BASE}/api/config`)
      const data = await res.json()
      setConfig(data.camera || {})
    } catch (_) { }
  }

  async function fetchStreamInfo() {
    try {
      const res = await fetch(STREAM_INFO_URL)
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const data = await res.json()
      if (data.hls_url) setHlsUrl(data.hls_url)
      if (data.snapshot_url) setSnapshotUrl(data.snapshot_url)
    } catch (_) {
      // Backend not up yet → retry
      setTimeout(fetchStreamInfo, 3000)
    }
  }

  function retryStream() {
    setStreamActive(true)
    fetchStreamInfo()
  }

  function dismissRobberyOverlay() {
    setShowRobberyAlert(false)
    setRobberyDismissed(true)
    setTimeout(() => setRobberyDismissed(false), 30000)
  }

  async function acknowledgeAlert(alertId) {
    try {
      await fetch(`${API_BASE}/api/alerts/${alertId}/acknowledge`, { method: 'POST' })
      setActiveAlerts(prev => prev.filter(a => a.alert_id !== alertId))
    } catch (_) { }
  }

  async function triggerPanicButton() {
    try {
      await fetch(`${API_BASE}/api/physical-button/trigger`, {
        method: 'POST',
        headers: {
          'X-Button-Token': 'sos-button-secret-2024'
        }
      })
    } catch (_) { }
  }

  const appClass = `app-layout level-bg-${alertLevel}`

  return (
    <div className={appClass}>
      <Header status={status} isSimulation={isSimulation} alertLevel={alertLevel} currentScore={currentScore} />
      <main className="app-main">
        <VideoSection
          streamEpoch={streamEpoch}
          hlsUrl={hlsUrl}
          snapshotUrl={snapshotUrl}
          streamActive={streamActive}
          alertLevel={alertLevel}
          detections={detections}
          persons={persons}
          frameSize={frameSize}
          frameTs={frameTs}
          currentScore={currentScore}
          currentTime={currentTime}
          onRetry={retryStream}
        />
        <DetectionPanel
          alertLevel={alertLevel}
          currentScore={currentScore}
          imageScore={imageScore}
          audioScore={audioScore}
          behaviorBreakdown={behaviorBreakdown}
          audioDetections={audioDetections}
          activeAlerts={activeAlerts}
          wsConnected={wsConnected}
          streamConnected={status.stream?.connected}
          onAcknowledge={acknowledgeAlert}
          onTriggerPanicButton={triggerPanicButton}
        />
      </main>
      <RobberyModal
        show={showRobberyAlert}
        currentScore={currentScore}
        behaviorBreakdown={behaviorBreakdown}
        onDismiss={dismissRobberyOverlay}
      />
    </div>
  )
}
