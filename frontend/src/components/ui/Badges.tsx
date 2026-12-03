import { pct } from '../../lib/format'
import { riskLevel, riskWord, stageWord, type Stage } from '../../lib/risk'

/** Risk of running late. On-track cars get plain text, so only the ones that need a look stand out. */
export function RiskBadge({ p, done }: { p: number; done?: boolean }) {
  if (done) return <span className="risk-quiet">Finished</span>
  const level = riskLevel(p)
  if (level === 'ok') return <span className="risk-quiet">{riskWord.ok}</span>
  return <span className={`badge badge-${level}`} title={riskWord[level]}>{pct(p)} chance late</span>
}

export function StageBadge({ stage }: { stage: Stage }) {
  return <span className={`stage stage-${stage}`}>{stageWord[stage]}</span>
}

/** A repair-order number. */
export function Plate({ ro }: { ro: string }) {
  return <span className="ro" title={`Repair order ${ro}`}>{ro}</span>
}
