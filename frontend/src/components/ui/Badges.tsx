import { pct } from '../../lib/format'
import { riskLevel, riskWord, stageWord, type Stage } from '../../lib/risk'

/** A dashboard tell-tale: green, amber or red with the chance of being late. */
export function RiskBadge({ p, done }: { p: number; done?: boolean }) {
  if (done) return <span className="badge badge-done">Finished</span>
  const level = riskLevel(p)
  return <span className={`badge badge-${level}`}><i className="lamp" aria-hidden="true" />{level === 'ok' ? riskWord.ok : `${pct(p)} ${riskWord[level].toLowerCase()}`}</span>
}

export function StageBadge({ stage }: { stage: Stage }) {
  return <span className={`stage stage-${stage}`}>{stageWord[stage]}</span>
}

/** A repair-order number drawn as a number plate. */
export function Plate({ ro }: { ro: string }) {
  return <span className="plate" title={`Repair order ${ro}`}><i aria-hidden="true" />{ro.replace('-', ' ')}</span>
}
