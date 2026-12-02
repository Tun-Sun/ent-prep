import { useEffect, useRef, useState } from 'react'
import { Download, Share2, X } from 'lucide-react'

function roundRectPath(ctx, x, y, w, h, r) {
  const rad = Math.min(r, w / 2, h / 2)
  ctx.beginPath()
  ctx.moveTo(x + rad, y)
  ctx.arcTo(x + w, y, x + w, y + h, rad)
  ctx.arcTo(x + w, y + h, x, y + h, rad)
  ctx.arcTo(x, y + h, x, y, rad)
  ctx.arcTo(x, y, x + w, y, rad)
  ctx.closePath()
}

function wrapLines(ctx, text, maxWidth, maxLines = 2) {
  const words = String(text || '').split(/\s+/).filter(Boolean)
  const lines = []
  let line = ''
  for (const w of words) {
    const test = line ? `${line} ${w}` : w
    if (ctx.measureText(test).width <= maxWidth) {
      line = test
    } else {
      if (line) lines.push(line)
      line = w
      if (lines.length >= maxLines) break
    }
  }
  if (line && lines.length < maxLines) lines.push(line)
  if (lines.length === maxLines && words.join(' ') !== lines.join(' ')) {
    let last = lines[maxLines - 1]
    while (last.length > 3 && ctx.measureText(`${last}…`).width > maxWidth) {
      last = last.slice(0, -1)
    }
    lines[maxLines - 1] = `${last}…`
  }
  return lines
}

function drawShareCard(canvas, result, scorePercent, dateText, logoImg = null) {
  const W = 1080
  const H = 1920
  canvas.width = W
  canvas.height = H
  const ctx = canvas.getContext('2d')
  if (!ctx) return

  const analytics = result.analytics || {}
  const scaled = analytics.scaled_score
  const comp = analytics.comparison || {}
  const sections = result.sections || []
  const ringColor = scorePercent >= 70 ? '#10B981' : scorePercent >= 40 ? '#F59E0B' : '#EF4444'
  const reportYear = result.completed_at
    ? new Date(result.completed_at).getFullYear()
    : new Date().getFullYear()
  const studentDisplay = result.student_name || result.student_username || ''
  const hasWeighted = Boolean(
    result.total_points > 0 && Math.abs(result.total_points - result.total_questions) > 0.01
  )
  const fmtPts = (v) => String(Math.round((Number(v) || 0) * 10) / 10)

  // Background gradient — corporate navy
  const bg = ctx.createLinearGradient(0, 0, W, H)
  bg.addColorStop(0, '#0B1528')
  bg.addColorStop(0.5, '#1B2A4A')
  bg.addColorStop(1, '#243B82')
  ctx.fillStyle = bg
  ctx.fillRect(0, 0, W, H)

  // Decorative glow circles
  const g1 = ctx.createRadialGradient(880, 260, 40, 880, 260, 460)
  g1.addColorStop(0, 'rgba(212, 164, 55, 0.20)')
  g1.addColorStop(1, 'rgba(212, 164, 55, 0)')
  ctx.fillStyle = g1
  ctx.fillRect(0, 0, W, H)

  const g2 = ctx.createRadialGradient(200, 1520, 40, 200, 1520, 520)
  g2.addColorStop(0, 'rgba(59, 130, 246, 0.22)')
  g2.addColorStop(1, 'rgba(59, 130, 246, 0)')
  ctx.fillStyle = g2
  ctx.fillRect(0, 0, W, H)

  // Corporate letterhead top bar
  if (logoImg && logoImg.complete && logoImg.naturalWidth > 0) {
    const drawH = 56
    const drawW = Math.round(drawH * (logoImg.naturalWidth / logoImg.naturalHeight))
    const pillW = drawW + 44
    const pillH = 84
    ctx.fillStyle = '#FFFFFF'
    roundRectPath(ctx, 84, 76, pillW, pillH, 18)
    ctx.fill()
    ctx.strokeStyle = 'rgba(212, 164, 55, 0.65)'
    ctx.lineWidth = 2
    ctx.stroke()
    ctx.drawImage(logoImg, 84 + 22, 76 + (pillH - drawH) / 2, drawW, drawH)
  } else {
    ctx.fillStyle = '#D4A437'
    roundRectPath(ctx, 84, 90, 238, 56, 28)
    ctx.fill()
    ctx.fillStyle = '#0F172A'
    ctx.font = '800 28px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.fillText('INTELLECT', 203, 119)
  }

  ctx.textAlign = 'right'
  ctx.textBaseline = 'middle'
  ctx.fillStyle = '#FFFFFF'
  ctx.font = '700 26px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
  ctx.fillText('Отчёт о результатах', W - 84, 104)
  ctx.fillStyle = 'rgba(255,255,255,0.68)'
  ctx.font = '500 24px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
  ctx.fillText(dateText || 'ent.pmci.kz', W - 84, 136)

  // Corporate gold hairline
  ctx.strokeStyle = '#D4A437'
  ctx.lineWidth = 3
  ctx.beginPath()
  ctx.moveTo(84, 184)
  ctx.lineTo(W - 84, 184)
  ctx.stroke()

  // Subject title & student name
  ctx.textAlign = 'left'
  ctx.textBaseline = 'top'
  ctx.fillStyle = '#FFFFFF'
  ctx.font = '800 50px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
  const titleLines = wrapLines(ctx, result.subject_name || 'Результат теста', W - 168, 2)
  titleLines.forEach((ln, i) => ctx.fillText(ln, 84, 214 + i * 62))
  if (studentDisplay) {
    ctx.fillStyle = 'rgba(255, 255, 255, 0.78)'
    ctx.font = '600 28px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
    ctx.fillText(studentDisplay, 84, 214 + titleLines.length * 62 + 10)
  }

  // Main card panel
  const panelTop = 412
  const panelH = sections.length > 0 ? 1210 : 920
  ctx.fillStyle = 'rgba(255, 255, 255, 0.08)'
  roundRectPath(ctx, 72, panelTop, W - 144, panelH, 48)
  ctx.fill()
  ctx.strokeStyle = 'rgba(255, 255, 255, 0.16)'
  ctx.lineWidth = 2
  ctx.stroke()

  // Center progress ring
  const cx = W / 2
  const cy = panelTop + 245
  const radius = 166
  ctx.lineWidth = 26
  ctx.lineCap = 'round'

  ctx.strokeStyle = 'rgba(255, 255, 255, 0.12)'
  ctx.beginPath()
  ctx.arc(cx, cy, radius, 0, Math.PI * 2)
  ctx.stroke()

  ctx.strokeStyle = ringColor
  ctx.beginPath()
  ctx.arc(cx, cy, radius, -Math.PI / 2, -Math.PI / 2 + (Math.PI * 2 * Math.min(scorePercent, 100)) / 100)
  ctx.stroke()

  // Percentage inside ring
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.fillStyle = '#FFFFFF'
  ctx.font = '900 108px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
  ctx.fillText(`${scorePercent}%`, cx, cy - 12)
  ctx.fillStyle = 'rgba(255, 255, 255, 0.75)'
  ctx.font = '600 32px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
  ctx.fillText(
    hasWeighted
      ? `${fmtPts(result.earned_points)} из ${fmtPts(result.total_points)} баллов`
      : `${result.correct_answers} из ${result.total_questions} верно`,
    cx,
    cy + 72,
  )

  // Scaled score or badges row
  let cursorY = cy + radius + 50
  if (scaled) {
    const scaleText = scaled.kind === 'ent'
      ? `Балл ЕНТ: ${scaled.score} / 140`
      : scaled.kind === 'ent_trial'
        ? `Баллы пробника: ${scaled.score} / ${scaled.max}`
        : `Оценка NUET: ${scaled.score} / ${scaled.max}`
    ctx.fillStyle = 'rgba(212, 164, 55, 0.18)'
    roundRectPath(ctx, 160, cursorY, W - 320, 88, 24)
    ctx.fill()
    ctx.strokeStyle = 'rgba(212, 164, 55, 0.55)'
    ctx.lineWidth = 2
    ctx.stroke()

    ctx.fillStyle = '#F6C326'
    ctx.font = '800 40px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
    ctx.fillText(scaleText, cx, cursorY + 45)
    cursorY += 114
  }

  // Highlights pills (delta / streak)
  const pills = []
  if (comp.delta_percent != null) {
    const sign = comp.delta_percent > 0 ? '+' : ''
    pills.push(`${comp.delta_percent >= 0 ? '📈' : '📊'} ${sign}${comp.delta_percent}% к ${comp.prev_label || 'прошлому'}`)
  }
  if (comp.is_personal_best) pills.push('🏆 Личный рекорд')
  if (analytics.max_correct_streak >= 5) pills.push(`🔥 Серия ${analytics.max_correct_streak}`)

  if (pills.length > 0) {
    ctx.font = '700 30px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
    const text = pills.slice(0, 2).join('   ·   ')
    ctx.fillStyle = 'rgba(255, 255, 255, 0.9)'
    ctx.fillText(text, cx, cursorY + 26)
    cursorY += 74
  }

  // Section breakdown bars (up to 5)
  if (sections.length > 0) {
    ctx.strokeStyle = 'rgba(255,255,255,0.12)'
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.moveTo(124, cursorY + 10)
    ctx.lineTo(W - 124, cursorY + 10)
    ctx.stroke()
    cursorY += 44

    const visible = sections.slice(0, 5)
    visible.forEach((s) => {
      const pct = s.points_max > 0 ? Math.round((s.points_earned / s.points_max) * 100) : 0
      const barCol = pct >= 70 ? '#10B981' : pct >= 40 ? '#F59E0B' : '#EF4444'
      const label = s.label || s.section_display || s.subject_name

      ctx.textAlign = 'left'
      ctx.textBaseline = 'top'
      ctx.fillStyle = '#FFFFFF'
      ctx.font = '600 31px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
      const shortLbl = label.length > 32 ? `${label.slice(0, 31)}…` : label
      ctx.fillText(shortLbl, 124, cursorY)

      ctx.textAlign = 'right'
      ctx.fillStyle = barCol
      ctx.font = '800 32px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
      ctx.fillText(`${pct}%`, W - 124, cursorY)

      const barY = cursorY + 46
      const barW = W - 248
      ctx.fillStyle = 'rgba(255, 255, 255, 0.12)'
      roundRectPath(ctx, 124, barY, barW, 18, 9)
      ctx.fill()

      const fillW = Math.max(18, (barW * Math.min(pct, 100)) / 100)
      ctx.fillStyle = barCol
      roundRectPath(ctx, 124, barY, fillW, 18, 9)
      ctx.fill()

      cursorY += 90
    })
  }

  // Corporate footer
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.fillStyle = 'rgba(255, 255, 255, 0.9)'
  ctx.font = '700 34px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
  ctx.fillText('ent.pmci.kz', cx, 1740)
  ctx.fillStyle = 'rgba(255, 255, 255, 0.6)'
  ctx.font = '500 26px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
  ctx.fillText(`© ${reportYear} INTELLECT · Физико-математический центр`, cx, 1792)
}

export default function ShareResultCard({ open, onClose, result, scorePercent, dateText }) {
  const canvasRef = useRef(null)
  const [canNativeShare, setCanNativeShare] = useState(false)
  const [sharing, setSharing] = useState(false)

  useEffect(() => {
    if (!open || !canvasRef.current || !result) return
    let active = true
    const canvas = canvasRef.current
    drawShareCard(canvas, result, scorePercent, dateText, null)

    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => {
      if (active && canvasRef.current) {
        drawShareCard(canvasRef.current, result, scorePercent, dateText, img)
      }
    }
    img.src = '/assets/logo.png'

    try {
      setCanNativeShare(typeof navigator !== 'undefined' && typeof navigator.share === 'function' && typeof navigator.canShare === 'function')
    } catch {
      setCanNativeShare(false)
    }
    return () => {
      active = false
    }
  }, [open, result, scorePercent, dateText])

  if (!open) return null

  const getPngBlob = () => new Promise((resolve) => {
    canvasRef.current?.toBlob((blob) => resolve(blob), 'image/png')
  })

  const handleDownload = async () => {
    const blob = await getPngBlob()
    if (!blob) return
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `intellect-result-${result.id || 'test'}.png`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }

  const handleShare = async () => {
    if (!canNativeShare || sharing) return
    setSharing(true)
    try {
      const blob = await getPngBlob()
      if (!blob) return
      const file = new File([blob], `intellect-result-${result.id || 'test'}.png`, { type: 'image/png' })
      if (navigator.canShare({ files: [file] })) {
        await navigator.share({
          title: `Мой результат — ${scorePercent}%`,
          text: `${result.subject_name}: ${scorePercent}% (${result.correct_answers}/${result.total_questions}) на ent.pmci.kz`,
          files: [file],
        })
      } else {
        await handleDownload()
      }
    } catch {
      // User cancelled share
    } finally {
      setSharing(false)
    }
  }

  return (
    <div className="modal-overlay rv-no-print" onClick={onClose}>
      <div className="modal rv-share-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div>
            <h3 style={{ fontSize: 18, fontWeight: 800, margin: 0 }}>Карточка для Stories и Telegram</h3>
            <p style={{ fontSize: 12, color: 'var(--text-secondary)', margin: '2px 0 0' }}>
              Вертикальный формат 1080×1920 — готов к публикации
            </p>
          </div>
          <button type="button" className="btn btn-sm btn-outline" onClick={onClose} style={{ padding: '6px 10px' }}>
            <X size={16} />
          </button>
        </div>

        <div className="rv-share-preview">
          <canvas ref={canvasRef} className="rv-share-canvas" />
        </div>

        <div className="rv-share-actions">
          <button type="button" className="btn btn-primary" onClick={handleDownload}>
            <Download size={16} /> Скачать PNG
          </button>
          {canNativeShare && (
            <button type="button" className="btn btn-outline" onClick={handleShare} disabled={sharing}>
              <Share2 size={16} /> {sharing ? 'Открываем…' : 'Поделиться'}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
