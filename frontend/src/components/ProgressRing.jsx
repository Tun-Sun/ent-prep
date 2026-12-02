import { useState, useEffect } from 'react'

export default function ProgressRing({
  percent,
  progress,
  size = 72,
  strokeWidth = 5,
  color,
  trackColor,
  animate = true,
  children,
}) {
  const raw = percent ?? progress ?? 0
  const target = Math.max(0, Math.min(100, Number(raw) || 0))
  const [displayed, setDisplayed] = useState(animate ? 0 : target)

  useEffect(() => {
    if (!animate) {
      setDisplayed(target)
      return
    }
    let raf1 = 0
    let raf2 = 0
    raf1 = requestAnimationFrame(() => {
      raf2 = requestAnimationFrame(() => setDisplayed(target))
    })
    return () => {
      cancelAnimationFrame(raf1)
      cancelAnimationFrame(raf2)
    }
  }, [target, animate])

  const r = (size - strokeWidth) / 2
  const circ = 2 * Math.PI * r
  const offset = circ - (displayed / 100) * circ

  return (
    <div className="d-ring" style={{ width: size, height: size }}>
      <svg width={size} height={size}>
        <circle
          className="d-ring-bg"
          cx={size / 2}
          cy={size / 2}
          r={r}
          strokeWidth={strokeWidth}
          style={trackColor ? { stroke: trackColor } : undefined}
        />
        <circle
          className="d-ring-fill"
          cx={size / 2}
          cy={size / 2}
          r={r}
          strokeWidth={strokeWidth}
          strokeDasharray={circ}
          strokeDashoffset={offset}
          style={{
            ...(color ? { stroke: color } : {}),
            transition: animate ? 'stroke-dashoffset 1s cubic-bezier(0.22, 1, 0.36, 1)' : 'none',
          }}
        />
      </svg>
      <div className="d-ring-text">
        {children}
      </div>
    </div>
  )
}
