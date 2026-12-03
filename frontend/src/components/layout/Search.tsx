import { useMemo, useRef, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { carRows, WATCH_AT } from '../../lib/risk'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import { RiskBadge } from '../ui/Badges'
import { Icon, type IconName } from '../ui/Icon'
import { useOverlay } from '../ui/Overlay'
import { navFor } from './nav'

interface Item { key: string; group: string; icon: IconName; title: string; sub?: string; right?: ReactNode; go: () => void }

/** One box to find any car (by model, customer, repair order or technician), page or action. Opens with "/". */
export function SearchPalette() {
  const { state, open, close, busy } = useLoadedLane()
  const { session, can } = useAuth()
  const navigate = useNavigate()
  const ref = useOverlay(close)
  const list = useRef<HTMLDivElement>(null)
  const [q, setQ] = useState('')
  const [active, setActive] = useState(0)

  const items = useMemo(() => {
    const t = q.trim().toLowerCase()
    const has = (s: string) => s.toLowerCase().includes(t)
    const rows = carRows(state)
    const cars = (t
      ? rows.filter(r => has(`${r.job.car} ${r.job.customer} ${r.job.ro_number} ${r.techName ?? ''}`))
      : rows.filter(r => r.forecast && r.job.status !== 'done' && r.forecast.p_late >= WATCH_AT).sort((a, b) => b.forecast!.p_late - a.forecast!.p_late)
    ).slice(0, t ? 8 : 5)
    const out: Item[] = cars.map(r => ({
      key: r.job.id, group: t ? 'Cars' : 'Cars at risk', icon: 'car', title: r.job.car, sub: `${r.job.customer} · ${r.job.ro_number}`,
      right: r.forecast ? <RiskBadge p={r.forecast.p_late} done={r.job.status === 'done'} /> : <span className="muted">Off today's schedule</span>,
      go: () => open({ kind: 'job', id: r.job.id }),
    }))
    const actions: Item[] = []
    if (can('plan') && state.kpis.scheduled > 0 && !busy) actions.push({ key: 'a-opt', group: 'Actions', icon: 'bolt', title: "Optimise today's plan", go: () => open({ kind: 'optimise' }) })
    if ((can('plan') || can('report_own')) && !busy) actions.push({ key: 'a-rep', group: 'Actions', icon: 'warning', title: 'Report a problem', go: () => open({ kind: 'report' }) })
    actions.push({ key: 'a-ask', group: 'Actions', icon: 'chat', title: 'Ask the assistant', go: () => open({ kind: 'chat' }) })
    actions.push({ key: 'a-help', group: 'Actions', icon: 'help', title: 'Open help', go: () => open({ kind: 'help' }) })
    const pages: Item[] = navFor(session!.user, can).map(l => ({ key: l.to, group: 'Pages', icon: l.icon, title: l.label, go: () => { close(); navigate(l.to) } }))
    return [...out, ...actions.filter(a => !t || has(a.title)), ...pages.filter(p => !t || has(p.title))]
  }, [q, state, session, can, busy, open, close, navigate])

  const pick = Math.min(active, Math.max(items.length - 1, 0))
  const move = (by: number) => {
    const next = Math.max(0, Math.min(items.length - 1, pick + by))
    setActive(next)
    list.current?.querySelector(`[data-i="${next}"]`)?.scrollIntoView({ block: 'nearest' })
  }

  return (
    <div className="scrim scrim-top" onMouseDown={e => e.target === e.currentTarget && close()}>
      <div className="palette" role="dialog" aria-modal="true" aria-label="Search" tabIndex={-1} ref={ref}>
        <div className="palette-input">
          <Icon name="search" size={18} />
          <input value={q} placeholder="Search cars, customers, repair orders or pages" autoComplete="off" spellCheck={false}
            role="combobox" aria-expanded="true" aria-controls="palette-list" aria-activedescendant={items[pick] ? `pal-${pick}` : undefined}
            aria-label="Search"
            onChange={e => { setQ(e.target.value); setActive(0) }}
            onKeyDown={e => {
              if (e.key === 'ArrowDown') { e.preventDefault(); move(1) }
              else if (e.key === 'ArrowUp') { e.preventDefault(); move(-1) }
              else if (e.key === 'Enter' && items[pick]) { e.preventDefault(); items[pick].go() }
            }} />
          <kbd aria-hidden="true">Esc</kbd>
        </div>
        <div className="palette-list" id="palette-list" role="listbox" ref={list} aria-label="Results">
          {items.length === 0 && <p className="palette-empty">Nothing matches "{q.trim()}"</p>}
          {items.map((it, i) => (
            <div key={it.key} role="presentation">
              {(i === 0 || items[i - 1].group !== it.group) && <p className="palette-group" role="presentation">{it.group}</p>}
              <button id={`pal-${i}`} data-i={i} role="option" aria-selected={i === pick} tabIndex={-1}
                className={`palette-item${i === pick ? ' on' : ''}`}
                onMouseMove={() => i !== pick && setActive(i)} onClick={it.go}>
                <Icon name={it.icon} size={16} />
                <span className="palette-main"><b>{it.title}</b>{it.sub && <span>{it.sub}</span>}</span>
                {it.right}
              </button>
            </div>
          ))}
        </div>
        <div className="palette-foot" aria-hidden="true">
          <span><kbd>↑</kbd><kbd>↓</kbd> to move</span>
          <span><kbd>Enter</kbd> to open</span>
          <span><kbd>Esc</kbd> to close</span>
        </div>
      </div>
    </div>
  )
}
