import { useMemo, useState } from 'react'
import { Plate, RiskBadge, StageBadge } from '../../components/ui/Badges'
import { Icon } from '../../components/ui/Icon'
import { fmt } from '../../lib/format'
import { ATTENTION_AT, carRows, type CarRow } from '../../lib/risk'
import { useLoadedLane } from '../../state/LaneContext'

type Filter = 'all' | 'risk' | 'bay' | 'parts' | 'done'
type Sort = 'risk' | 'promised' | 'tech'

const FILTERS: [Filter, string, (r: CarRow) => boolean][] = [
  ['all', 'All cars', () => true],
  ['risk', 'At risk', r => !!r.forecast && r.forecast.p_late >= ATTENTION_AT && r.stage !== 'done'],
  ['bay', 'In the bay', r => r.stage === 'in_bay'],
  ['parts', 'Waiting for parts', r => r.stage === 'waiting_part'],
  ['done', 'Finished', r => r.stage === 'done'],
]

/** Every repair order for today in one sortable, searchable list. */
export function CarsPage() {
  const { state, open } = useLoadedLane()
  const [filter, setFilter] = useState<Filter>('all')
  const [sort, setSort] = useState<Sort>('risk')
  const [q, setQ] = useState('')
  const all = useMemo(() => carRows(state), [state])
  const rows = useMemo(() => {
    const test = FILTERS.find(f => f[0] === filter)![2]
    const t = q.trim().toLowerCase()
    const list = all.filter(r => test(r) && (!t || `${r.job.car} ${r.job.customer} ${r.job.ro_number} ${r.job.label} ${r.techName ?? ''}`.toLowerCase().includes(t)))
    const risk = (r: CarRow) => (r.stage === 'done' || !r.forecast ? -1 : r.forecast.p_late)
    return list.sort((a, b) =>
      sort === 'risk' ? risk(b) - risk(a) || a.job.promised - b.job.promised
      : sort === 'promised' ? a.job.promised - b.job.promised
      : (a.techName ?? 'zz').localeCompare(b.techName ?? 'zz') || a.job.appointment - b.job.appointment)
  }, [all, filter, sort, q])

  return (
    <div className="page">
      <header className="page-head">
        <h1>Cars today</h1>
        <p>{all.length} repair orders. Select a row for the full story of that car.</p>
      </header>
      <div className="toolbar">
        <div className="segmented" role="tablist" aria-label="Filter">
          {FILTERS.map(([k, label, test]) => (
            <button key={k} role="tab" aria-selected={filter === k} className={filter === k ? 'on' : ''} onClick={() => setFilter(k)}>
              {label}<span>{all.filter(test).length}</span>
            </button>
          ))}
        </div>
        <div className="toolbar-right">
          <div className="input-icon"><Icon name="search" size={16} /><label htmlFor="cars-q" className="sr-only">Search cars</label>
            <input id="cars-q" value={q} onChange={e => setQ(e.target.value)} placeholder="Search this list" /></div>
          <label className="inline-field">Sort by
            <select value={sort} onChange={e => setSort(e.target.value as Sort)}>
              <option value="risk">Risk of being late</option><option value="promised">Promised time</option><option value="tech">Technician</option>
            </select>
          </label>
        </div>
      </div>
      <section className="card card-flush">
        {rows.length === 0 ? <p className="empty">No cars match. Clear the search or choose another filter.</p> : (
          <div className="table-scroll">
            <table className="table table-click">
              <thead><tr><th>Repair order</th><th>Car</th><th>Work</th><th>Technician</th><th>Promised</th><th>Likely ready</th><th>Stage</th><th>Risk</th></tr></thead>
              <tbody>
                {rows.map(r => (
                  <tr key={r.job.id} tabIndex={0} onClick={() => open({ kind: 'job', id: r.job.id })}
                    onKeyDown={e => { if (e.key === 'Enter') open({ kind: 'job', id: r.job.id }) }}>
                    <td><Plate ro={r.job.ro_number} /></td>
                    <td><b>{r.job.car}</b>{r.job.urgent && <span className="tag tag-urgent">Urgent</span>}<br /><span className="muted">{r.job.customer}</span></td>
                    <td>{r.job.label}</td>
                    <td>{r.techName ? <>{r.techName}<br /><span className="muted">{r.bay}</span></> : <span className="muted">Not scheduled</span>}</td>
                    <td>{fmt(r.job.promised)}</td>
                    <td>{r.forecast ? fmt(r.forecast.p50) : '—'}</td>
                    <td><StageBadge stage={r.stage} /></td>
                    <td>{r.forecast ? <RiskBadge p={r.forecast.p_late} done={r.stage === 'done'} /> : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}
