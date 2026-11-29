import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { fmt, pct } from '../../lib/format'
import { riskLevel, stageOf } from '../../lib/risk'
import { useLoadedLane } from '../../state/LaneContext'
import type { Workshop } from './scene'

/** The workshop floor in 3D, drawn from the live plan. three.js is loaded only when this page opens. */
export function WorkshopPage() {
  const { state, open, panel } = useLoadedLane()
  const wrap = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const labels = useRef<HTMLDivElement>(null)
  const scene = useRef<Workshop | null>(null)
  const [status, setStatus] = useState<'loading' | 'ready' | 'nogl'>('loading')
  const selected = panel?.kind === 'job' ? panel.id : null
  const sync = useRef({ state, selected })
  sync.current = { state, selected }

  useEffect(() => {
    let dead = false
    import('./scene').then(({ Workshop, webglAvailable }) => {
      if (dead || !canvas.current || !wrap.current || !labels.current) return
      if (!webglAvailable()) { setStatus('nogl'); return }
      const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
      scene.current = new Workshop(canvas.current, wrap.current, labels.current,
        p => { if (p?.kind === 'job') open({ kind: 'job', id: p.id }) }, reduce)
      scene.current.sync(sync.current.state, sync.current.selected)
      setStatus('ready')
    }).catch(() => setStatus('nogl'))
    return () => { dead = true; scene.current?.dispose(); scene.current = null }
  }, [open])

  useEffect(() => { scene.current?.sync(state, selected) }, [state, selected])

  const inBay = state.technicians.map(t => {
    const id = (state.plan[t.id] || []).find(j => state.jobs[j]?.status === 'in_progress')
    return { t, job: id ? state.jobs[id] : null, p: id ? state.forecast.jobs[id]?.p_late ?? 0 : 0 }
  })
  const waiting = Object.values(state.jobs).filter(j => stageOf(j, state.clock) === 'waiting_part')

  return (
    <div className="page page-wide">
      <header className="page-head">
        <h1>Workshop</h1>
        <p>The floor at {fmt(state.clock)}, drawn from the live plan. Drag to turn, scroll to zoom, select a car to open it. When the plan changes, the cars drive to their new places.</p>
      </header>
      <div className="ws-wrap" ref={wrap}>
        <canvas ref={canvas} className="ws-canvas" aria-label="3D view of the workshop. The same information is listed below the view." />
        <div ref={labels} className="ws-labels" aria-hidden="true" />
        {status === 'loading' && <div className="ws-msg">Opening the workshop…</div>}
        {status === 'nogl' && <div className="ws-msg">This browser can't draw 3D. Everything shown here is also on <Link to="/">Today</Link> and in the list below.</div>}
        <ul className="ws-key" aria-hidden="true">
          <li><i className="lamp lamp-ok" />On track</li><li><i className="lamp lamp-watch" />Watch</li><li><i className="lamp lamp-late" />Likely late</li>
        </ul>
      </div>
      <section className="card">
        <header className="card-head"><h2>Bays right now</h2>{waiting.length > 0 && <span className="muted">{waiting.length} waiting for parts</span>}</header>
        <ul className="bay-list">
          {inBay.map(({ t, job, p }) => (
            <li key={t.id}>
              <span className={`lamp lamp-${job ? riskLevel(p) : 'idle'}`} aria-hidden="true" />
              <b>{t.bay}</b><span>{t.name}</span>
              {job ? <button className="link-btn" onClick={() => open({ kind: 'job', id: job.id })}>{job.car}, {job.label} · {pct(p)} late risk</button>
                : <span className="muted">{state.clock >= t.shift_end ? 'Shift over' : 'Free'}</span>}
            </li>
          ))}
        </ul>
      </section>
    </div>
  )
}
