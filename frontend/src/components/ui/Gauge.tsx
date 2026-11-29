import { riskLevel } from '../../lib/risk'

const C = 130, R = 104
const SWEEP = 270, START = 135 // degrees, clockwise from the +x axis; the gap sits at the bottom
const rad = (d: number) => (d * Math.PI) / 180
const at = (deg: number, r: number) => [C + r * Math.cos(rad(deg)), C + r * Math.sin(rad(deg))] as const
const arc = (r: number, from: number, to: number) => {
  const [x0, y0] = at(from, r), [x1, y1] = at(to, r)
  return `M${x0} ${y0} A${r} ${r} 0 ${to - from > 180 ? 1 : 0} 1 ${x1} ${y1}`
}
const LEN = (Math.PI * 2 * R * SWEEP) / 360

/** A radial instrument, like a rev counter. `value` runs 0 to 1. The arc glows in the risk colour. */
export function Gauge({ value, caption }: { value: number; caption: string }) {
  const v = Math.max(0, Math.min(1, value))
  const level = riskLevel(1 - v) // a low on-time chance is the risky end of the dial
  const [nx, ny] = at(START, R - 30)
  return (
    <figure className={`gauge gauge-${level}`}>
      <svg viewBox="0 0 260 236" role="img" aria-label={`${Math.round(v * 100)} percent ${caption}`}>
        <defs>
          <filter id="gauge-glow" x="-30%" y="-30%" width="160%" height="160%">
            <feGaussianBlur stdDeviation="5" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
          </filter>
        </defs>
        <circle cx={C} cy={C} r={R + 16} className="gauge-bezel" />
        <path d={arc(R, START, START + SWEEP)} className="gauge-track" />
        <path d={arc(R, START, START + SWEEP)} className="gauge-value" filter="url(#gauge-glow)" style={{ strokeDasharray: `${v * LEN} ${LEN}` }} />
        {Array.from({ length: 41 }, (_, i) => {
          const major = i % 10 === 0, d = START + (i / 40) * SWEEP
          const [x0, y0] = at(d, R - 14), [x1, y1] = at(d, R - (major ? 26 : 19))
          return <line key={i} x1={x0} y1={y0} x2={x1} y2={y1} className={major ? 'gauge-tick major' : 'gauge-tick'} />
        })}
        {[0, 25, 50, 75, 100].map(n => { const [x, y] = at(START + (n / 100) * SWEEP, R - 40); return <text key={n} x={x} y={y + 4} className="gauge-num">{n}</text> })}
        <g className="gauge-needle" style={{ transform: `rotate(${v * SWEEP}deg)`, transformOrigin: `${C}px ${C}px` }}>
          <line x1={C} y1={C} x2={nx} y2={ny} />
        </g>
        <circle cx={C} cy={C} r="7" className="gauge-hub" />
        <text x={C} y={C + 74} className="gauge-big">{Math.round(v * 100)}<tspan className="gauge-pct">%</tspan></text>
      </svg>
      <figcaption>{caption}</figcaption>
    </figure>
  )
}
