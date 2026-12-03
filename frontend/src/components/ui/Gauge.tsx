import { useEffect, useState, type CSSProperties } from 'react'

const CX = 60, CY = 56, R = 46
const SWEEP = 120 // degrees either side of straight up
const at = (deg: number, r: number) => {
  const a = (deg * Math.PI) / 180
  return `${(CX + r * Math.sin(a)).toFixed(2)} ${(CY - r * Math.cos(a)).toFixed(2)}`
}
const ARC = `M${at(-SWEEP, R)} A${R} ${R} 0 1 1 ${at(SWEEP, R)}`
const TICKS = Array.from({ length: 9 }, (_, i) => -SWEEP + i * (2 * SWEEP / 8))

// The needles sweep once per visit, the way a car's dials do when the ignition turns.
let ignitedOnce = false

/** A dashboard dial. The number in the middle is the reading; the arc and needle show it on the scale `min`–`max`. */
export function Gauge({ fraction, reading, min, max, tone = 'accent' }: {
  fraction: number; reading: string; min: string; max: string; tone?: 'ok' | 'watch' | 'late' | 'accent'
}) {
  const [ignite] = useState(() => !ignitedOnce)
  useEffect(() => { ignitedOnce = true }, [])
  const f = Math.max(0, Math.min(1, Number.isFinite(fraction) ? fraction : 0))
  const style = { '--to': `${-SWEEP + f * 2 * SWEEP}deg` } as CSSProperties
  return (
    <span className={`gauge gauge-${tone}${ignite ? ' gauge-ignite' : ''}`} style={style}>
      <svg viewBox="0 0 120 88" aria-hidden="true">
        <path d={ARC} className="gauge-track" />
        {TICKS.map(t => <path key={t} d={`M${at(t, 36)} L${at(t, 39.5)}`} className="gauge-tick" />)}
        <path d={ARC} className="gauge-fill" pathLength={100} style={{ strokeDasharray: `${(f * 100).toFixed(2)} 100` }} />
        <line x1={CX} y1={CY - 31} x2={CX} y2={CY - 53} className="gauge-needle" />
      </svg>
      <span className="gauge-reading">{reading}</span>
      <span className="gauge-scale" aria-hidden="true"><i>{min}</i><i>{max}</i></span>
    </span>
  )
}
