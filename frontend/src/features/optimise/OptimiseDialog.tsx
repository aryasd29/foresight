import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { Dialog } from '../../components/ui/Overlay'
import { useLoadedLane } from '../../state/LaneContext'
import type { PlanPreview } from '../../types'
import { HandMoves } from '../today/HandMoves'

// the last field is the smallest difference worth colouring; anything less is simulation noise
const ROWS: [keyof PlanPreview['before'], string, (v: number) => string, 'lower' | 'higher', number][] = [
  ['expected_late', 'Expected late cars', v => v.toFixed(1), 'lower', 0.05],
  ['p_all_on_time', 'Chance all cars are on time', v => `${Math.round(v * 100)}%`, 'higher', 0.02],
  ['blocked_hours', 'Bay hours waiting on parts', v => v.toFixed(1), 'lower', 0.1],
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
      {plan && <HandMoves boxed />}
      {!plan && !failed && (
        <div className="optimising">
          <div className="skeleton" style={{ height: 160 }} />
          <p className="muted">Searching for a better plan with OR-Tools, then checking it in 600 simulated days. This takes a few seconds. Your plan stays as it is until you press Apply.</p>
        </div>
      )}
      {plan && !plan.changes.length && (
        <>
          <p>Today's plan is already the best one found. There is nothing to change.</p>
          <p className="muted">Try again after something changes, such as a late part or a walk-in.</p>
          <div className="form-actions"><button className="btn btn-primary" onClick={close}>Close</button></div>
        </>
      )}
      {plan && plan.changes.length > 0 && (
        <>
          <div className="opt-grid">
            {ROWS.map(([k, label, show, better, noise]) => {
              const b = plan.before[k], a = plan.after[k]
              const good = better === 'lower' ? a < b - noise : a > b + noise
              const worse = better === 'lower' ? a > b + noise : a < b - noise
              return (
                <div key={k} className="opt-cell">
                  <span className="muted">{label}</span>
                  <span className="opt-nums"><s>{show(b)}</s><span aria-hidden="true">→</span><b className={good ? 'is-good' : worse ? 'is-bad' : ''}>{show(a)}</b></span>
                </div>
              )
            })}
          </div>
          <p className="muted">Current plan on the left, proposed plan on the right. Nothing changes until you press Apply.</p>
          <h3>What would change</h3>
          <ul className="bullets">{plan.changes.map((c, i) => <li key={i}>{c}</li>)}</ul>
          <div className="form-actions">
            <button className="btn" onClick={close}>Cancel</button>
            <button className="btn btn-primary" disabled={!!busy}
              onClick={() => run('Applying the new plan', api.improvePlan, helps ? 'New plan applied' : 'Plan re-checked')}>Apply this plan</button>
          </div>
          <p className="form-note">The applied plan is recomputed with the full 1,000-run forecast, so the final numbers can differ slightly from this preview.</p>
        </>
      )}
    </Dialog>
  )
}
