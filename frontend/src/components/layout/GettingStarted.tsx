import { useEffect, useState } from 'react'
import { useLoadedLane } from '../../state/LaneContext'
import { Icon } from '../ui/Icon'
import { INTRO_EVENT } from './Help'

export interface Step { title: string; text: string }

const seen = (key: string) => { try { return localStorage.getItem(key) === '1' } catch { return false } }

/** First-visit tips for one role, dismissed once and brought back from Help. */
export function GettingStarted({ id, steps }: { id: string; steps: Step[] }) {
  const key = `foresight-intro-${id}`
  const { open } = useLoadedLane()
  const [hidden, setHidden] = useState(() => seen(key))
  useEffect(() => {
    const again = () => setHidden(false)
    window.addEventListener(INTRO_EVENT, again)
    return () => window.removeEventListener(INTRO_EVENT, again)
  }, [])
  if (hidden) return null
  const dismiss = () => { try { localStorage.setItem(key, '1') } catch { /* private mode */ } setHidden(true) }
  return (
    <section className="card intro" aria-labelledby={`${key}-h`}>
      <header className="card-head">
        <h2 id={`${key}-h`}>Getting started</h2>
        <div className="intro-actions">
          <button className="link-btn" onClick={() => open({ kind: 'help' })}><Icon name="help" size={16} />Read the guide</button>
          <button className="btn" onClick={dismiss}>Got it</button>
        </div>
      </header>
      <ol className="intro-steps">
        {steps.map((s, i) => <li key={s.title}><span className="intro-n">{i + 1}</span><div><b>{s.title}</b><p>{s.text}</p></div></li>)}
      </ol>
    </section>
  )
}
