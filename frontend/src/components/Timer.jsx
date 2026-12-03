import { useState, useEffect, useRef } from 'react'

const STORAGE_KEY = 'ent_timer_'

function loadLocalTimer(sessionId, initial) {
  try {
    const saved = localStorage.getItem(STORAGE_KEY + sessionId)
    if (saved) {
      const { expiresAt } = JSON.parse(saved)
      const remaining = Math.max(0, Math.floor((expiresAt - Date.now()) / 1000))
      return remaining > 0 ? remaining : 0
    }
  } catch { }
  return initial
}

function saveLocalTimer(sessionId, expiresAt) {
  try {
    localStorage.setItem(STORAGE_KEY + sessionId, JSON.stringify({ expiresAt }))
  } catch { }
}

function computeRemaining({ seconds, expiresAt, serverNow, sessionId }) {
  if (expiresAt) {
    const expMs = Date.parse(expiresAt)
    if (!Number.isNaN(expMs)) {
      const srvMs = serverNow ? Date.parse(serverNow) : NaN
      const offset = Number.isNaN(srvMs) ? 0 : (srvMs - Date.now())
      return {
        remaining: Math.max(0, Math.floor((expMs - (Date.now() + offset)) / 1000)),
        targetMs: expMs - offset,
      }
    }
  }
  const initial = Math.max(0, Number(seconds) || 0)
  const localRem = sessionId ? loadLocalTimer(sessionId, initial) : initial
  return {
    remaining: localRem,
    targetMs: Date.now() + localRem * 1000,
  }
}

export default function Timer({
  seconds,
  expiresAt,
  serverNow,
  onTimeout,
  onWarning,
  warningSeconds = 300,
  isActive,
  sessionId,
}) {
  const [timeLeft, setTimeLeft] = useState(
    () => computeRemaining({ seconds, expiresAt, serverNow, sessionId }).remaining
  )
  const timedOutRef = useRef(false)
  const warnedRef = useRef(false)
  const onTimeoutRef = useRef(onTimeout)
  const onWarningRef = useRef(onWarning)
  onTimeoutRef.current = onTimeout
  onWarningRef.current = onWarning

  useEffect(() => {
    timedOutRef.current = false
    warnedRef.current = false
  }, [sessionId])

  useEffect(() => {
    if (!sessionId || !isActive) return
    const { remaining, targetMs } = computeRemaining({ seconds, expiresAt, serverNow, sessionId })
    setTimeLeft(remaining)
    if (!expiresAt) {
      saveLocalTimer(sessionId, targetMs)
    }
    if (remaining <= 0) {
      if (!timedOutRef.current) {
        timedOutRef.current = true
        onTimeoutRef.current?.()
      }
      return
    }
    if (remaining <= warningSeconds && !warnedRef.current) {
      warnedRef.current = true
      onWarningRef.current?.(remaining)
    }

    const interval = setInterval(() => {
      const next = Math.max(0, Math.floor((targetMs - Date.now()) / 1000))
      setTimeLeft(next)
      if (next > 0 && next <= warningSeconds && !warnedRef.current) {
        warnedRef.current = true
        onWarningRef.current?.(next)
      }
      if (next <= 0) {
        clearInterval(interval)
        if (!timedOutRef.current) {
          timedOutRef.current = true
          onTimeoutRef.current?.()
        }
      }
    }, 1000)

    return () => clearInterval(interval)
  }, [isActive, sessionId, expiresAt, serverNow, seconds, warningSeconds])

  const hours = Math.floor(timeLeft / 3600)
  const minutes = Math.floor((timeLeft % 3600) / 60)
  const secs = timeLeft % 60
  const isDanger = timeLeft < 300
  const isWarning = timeLeft < 600 && !isDanger

  return (
    <div className={`timer ${isDanger ? 'danger' : ''} ${isWarning ? 'warning' : ''}`}>
      {String(hours).padStart(2, '0')}:{String(minutes).padStart(2, '0')}:{String(secs).padStart(2, '0')}
    </div>
  )
}
