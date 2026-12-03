import { riskRange, riskWord, type RiskLevel } from '../../lib/risk'

/** The three risk colours with their thresholds, so nobody has to guess what amber means. */
export function RiskLegend({ extra }: { extra?: boolean }) {
  const levels: RiskLevel[] = ['ok', 'watch', 'late']
  return (
    <ul className="legend" aria-label="Colour key">
      {levels.map(l => <li key={l} title={riskRange[l]}><i className={`lamp lamp-${l}`} />{riskWord[l]}</li>)}
      {extra && <><li title="The car is being worked on now"><i className="legend-hatch" />In the bay</li><li><i className="legend-now" />Now</li></>}
    </ul>
  )
}
