import { useMemo, useRef, useState, useEffect } from 'react'
import { carRows } from '../../lib/risk'
import { useLoadedLane } from '../../state/LaneContext'
import { Icon } from '../ui/Icon'
import { RiskBadge } from '../ui/Badges'

/** Jump straight to any car by model, customer or repair-order number. Press "/" to focus. */
export function Search() {
  const { state, open } = useLoadedLane()
  const [q, setQ] = useState('')
  const [active, setActive] = useState(0)
  const [focused, setFocused] = useState(false)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement
      if (e.key === '/' && !/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) { e.preventDefault(); input.current?.focus() }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const results = useMemo(() => {
    const t = q.trim().toLowerCase()
    if (!t) return []
    return carRows(state).filter(r => `${r.job.car} ${r.job.customer} ${r.job.ro_number} ${r.techName ?? ''}`.toLowerCase().includes(t)).slice(0, 6)
  }, [q, state])

  const choose = (id: string) => { open({ kind: 'job', id }); setQ(''); input.current?.blur() }

  return (
    <div className="search">
      <Icon name="search" size={16} />
      <label htmlFor="car-search" className="sr-only">Find a car</label>
      <input id="car-search" ref={input} value={q} placeholder="Find a car or customer" autoComplete="off"
        role="combobox" aria-expanded={focused && results.length > 0} aria-controls="search-results"
        onChange={e => { setQ(e.target.value); setActive(0) }}
        onFocus={() => setFocused(true)} onBlur={() => setTimeout(() => setFocused(false), 120)}
        onKeyDown={e => {
          if (e.key === 'ArrowDown') { e.preventDefault(); setActive(a => Math.min(a + 1, results.length - 1)) }
          if (e.key === 'ArrowUp') { e.preventDefault(); setActive(a => Math.max(a - 1, 0)) }
          if (e.key === 'Enter' && results[active]) choose(results[active].job.id)
          if (e.key === 'Escape') { setQ(''); input.current?.blur() }
        }} />
      <kbd aria-hidden="true">/</kbd>
      {focused && q.trim() && (
        <ul className="search-results" id="search-results" role="listbox">
          {results.length === 0 && <li className="search-empty">No car matches "{q.trim()}"</li>}
          {results.map((r, i) => (
            <li key={r.job.id} role="option" aria-selected={i === active}>
              <button className={i === active ? 'on' : ''} onMouseEnter={() => setActive(i)} onMouseDown={e => { e.preventDefault(); choose(r.job.id) }}>
                <span><b>{r.job.car}</b> {r.job.customer}</span>
                {r.forecast ? <RiskBadge p={r.forecast.p_late} done={r.job.status === 'done'} /> : <span className="muted">Off today's schedule</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
