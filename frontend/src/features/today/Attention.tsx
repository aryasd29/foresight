import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { RiskBadge } from '../../components/ui/Badges'
import { Icon } from '../../components/ui/Icon'
import { fmt } from '../../lib/format'
import { ATTENTION_AT } from '../../lib/risk'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'

/** The cars most likely to be late, each with its reason and a one-click fix when one exists. */
export function Attention() {
  const { state, open, run, busy } = useLoadedLane()
  const risky = Object.entries(state.forecast.jobs)
    .filter(([id, f]) => f.p_late >= ATTENTION_AT && state.jobs[id]?.status !== 'done')
    .sort((a, b) => b[1].p_late - a[1].p_late)
  const [reasons, setReasons] = useState<Record<string, string>>({})
  const key = `${risky.map(([id]) => id).join(',')}|${state.log.length}`
  useEffect(() => {
    let live = true
    const ids = key.split('|')[0].split(',').filter(Boolean).slice(0, 6)
    Promise.all(ids.map(id => api.explain(id).then(e => [id, e.factors[0] || ''] as const).catch(() => [id, ''] as const)))
      .then(rows => { if (live) setReasons(Object.fromEntries(rows)) })
    return () => { live = false }
  }, [key])

  const fixFor = (id: string) => state.recommendations.findIndex(r => r.action.job_id === id)
  const shown = new Set(risky.map(([id]) => fixFor(id)).filter(i => i >= 0))
  const extras = state.recommendations.map((r, i) => ({ r, i })).filter(e => !shown.has(e.i))
  const { can } = useAuth()
  const canFix = can('plan')
  const apply = (i: number) => run('Making the change', () => api.applyFix(i), 'Change made')

  return (
    <section className="card">
      <header className="card-head">
        <h2>Needs your attention</h2>
        {risky.length > 0 && <span className="count">{risky.length}</span>}
      </header>
      {risky.length === 0 ? (
        <div className="clear-road">
          <Icon name="check" size={22} />
          <div><b>Clear road ahead</b><span>Every car has a good chance of being ready on time. Foresight checks again after every change.</span></div>
        </div>
      ) : (
        <ul className="alerts">
          {risky.map(([id, f]) => {
            const j = state.jobs[id], fi = fixFor(id), fix = state.recommendations[fi]
            return (
              <li key={id} className="alert">
                <button className="alert-main" onClick={() => open({ kind: 'job', id })}>
                  <span className="alert-top"><b>{j.car}</b><span className="muted">{j.customer}</span><RiskBadge p={f.p_late} /></span>
                  <span>Promised {fmt(j.promised)}, likely ready {fmt(f.p50)}</span>
                  {reasons[id] && <span className="alert-why">{reasons[id]}</span>}
                  {j.notified && <span className="chip-note"><Icon name="check" size={14} />Customer already told</span>}
                </button>
                {fix && canFix && (
                  <div className="alert-fix">
                    <span><span className="muted">Suggested fix</span>{fix.title}</span>
                    <button className="btn btn-primary" disabled={!!busy} onClick={() => apply(fi)}>Do it</button>
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
      {extras.length > 0 && canFix && (
        <details className="more">
          <summary>{extras.length} more way{extras.length > 1 ? 's' : ''} to tighten the day</summary>
          <ul className="extras">
            {extras.map(({ r, i }) => (
              <li key={i}><span><b>{r.title}</b><span className="muted">{r.why}</span></span>
                <button className="btn" disabled={!!busy} onClick={() => apply(i)}>Do it</button></li>
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}
