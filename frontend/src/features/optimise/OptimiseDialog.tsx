import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { Dialog } from '../../components/ui/Overlay'
import { useLoadedLane } from '../../state/LaneContext'
import type { PlanPreview } from '../../types'

const ROWS: [keyof PlanPreview['before'], string, (v: number) => string, 'lower' | 'higher'][] = [
  ['expected_late', 'Expected late pickups', v => v.toFixed(1), 'lower'],
  ['p_all_on_time', 'Chance every car is on time', v => `${Math.round(v * 100)}%`, 'higher'],
  ['blocked_hours', 'Bay hours lost to parts', v => v.toFixed(1), 'lower'],
]

/** Run the optimiser on a copy of today, show what it would change, and apply only on approval. */
export function OptimiseDialog() {
  const { close, run, busy } = useLoadedLane()
  const [plan, setPlan] = useState<PlanPreview | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  useEffect(() => { api.previewPlan().then(setPlan).catch(e => setFailed(e.message)) }, [])
  const helps = plan && (plan.after.expected_late < plan.before.expected_late - 0.05 || plan.after.p_all_on_time > plan.before.p_all_on_time + 0.01)

  return (
    <Dialog title="Optimise today's plan" onClose={close} wide>
      {failed && <p className="inline-error">{failed}</p>}
      {!plan && !failed && (
        <div className="optimising">
          <div className="skeleton" style={{ height: 160 }} />
          <p className="muted">Searching for a better plan with OR-Tools, then checking it in 600 simulated days. This takes a few seconds. Nothing changes yet.</p>
        </div>
      )}
      {plan && (
        <>
          <div className="opt-grid">
            {ROWS.map(([k, label, show, better]) => {
              const b = plan.before[k], a = plan.after[k]
              const good = better === 'lower' ? a < b - 0.005 : a > b + 0.005
              const worse = better === 'lower' ? a > b + 0.005 : a < b - 0.005
              return (
                <div key={k} className="opt-cell">
                  <span className="muted">{label}</span>
                  <span className="opt-nums"><s>{show(b)}</s><span aria-hidden="true">→</span><b className={good ? 'is-good' : worse ? 'is-bad' : ''}>{show(a)}</b></span>
                </div>
              )
            })}
          </div>
          <h3>What would change</h3>
          {plan.changes.length ? <ul className="bullets">{plan.changes.map((c, i) => <li key={i}>{c}</li>)}</ul>
            : <p className="muted">Nothing. Today's plan is already the best one found.</p>}
          <div className="form-actions">
            <button className="btn" onClick={close}>Not now</button>
            <button className="btn btn-primary" disabled={!!busy || !plan.changes.length}
              onClick={() => run('Applying the new plan', api.improvePlan, helps ? 'New plan applied' : 'Plan re-checked')}>Apply this plan</button>
          </div>
          <p className="form-note">The applied plan is recomputed with the full 1,000-run forecast, so the final numbers can differ slightly from this preview.</p>
        </>
      )}
    </Dialog>
  )
}
