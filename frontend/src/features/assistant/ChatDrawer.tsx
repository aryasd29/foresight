import { useEffect, useRef, useState } from 'react'
import { Icon } from '../../components/ui/Icon'
import { Markdown } from '../../components/ui/Markdown'
import { Drawer } from '../../components/ui/Overlay'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import type { PendingAction, ToolTrace } from '../../types'

const TOOL_WORDS: Record<string, string> = {
  get_lane_overview: 'Read today\'s lane', find_car: 'Looked up the car', explain_car: 'Checked why',
  get_recommendations: 'Checked fixes', get_bay_status: 'Checked the bays', get_learned_patterns: 'Checked history',
  get_activity_log: 'Read the activity log', what_if_technician_leaves: 'Simulated a technician leaving',
  what_if_move: 'Simulated a move', what_if_part_delay: 'Simulated a late part', preview_better_plan: 'Ran the optimiser',
  propose_better_plan: 'Prepared a new plan', propose_recommendation: 'Prepared a fix', propose_move: 'Prepared a move',
  propose_undo_hand_moves: 'Prepared an undo of your moves',
}

function Tools({ tools }: { tools: ToolTrace[] }) {
  if (!tools.length) return null
  return (
    <ul className="tool-trace" aria-label="What Foresight checked">
      {tools.map((t, i) => (
        <li key={i} className={t.ok ? '' : 'tool-failed'} title={t.error ?? t.name}>
          <i aria-hidden="true" />{TOOL_WORDS[t.name] ?? t.name}
        </li>
      ))}
    </ul>
  )
}

function ActionCard({ a }: { a: PendingAction }) {
  const { decide, busy } = useLoadedLane()
  const { can } = useAuth()
  return (
    <div className={`proposal proposal-${a.status}`}>
      <div><span className="proposal-kicker">{a.status === 'pending' ? 'Proposed change' : a.status === 'applied' ? 'Applied' : a.status === 'rejected' ? 'Not applied' : 'Could not apply'}</span>
        <b>{a.summary}</b>{a.detail && <span className="muted">{a.detail}</span>}</div>
      {a.status === 'pending' && (can('plan') ? (
        <div className="proposal-actions">
          <button className="btn btn-primary" disabled={!!busy} onClick={() => decide(a, true)}>Apply</button>
          <button className="btn" disabled={!!busy} onClick={() => decide(a, false)}>Not now</button>
        </div>
      ) : <span className="muted">A service manager needs to approve this.</span>)}
    </div>
  )
}

export function ChatDrawer() {
  const { state, chat, ask, asking, llm, close, newChat } = useLoadedLane()
  const { health, can } = useAuth()
  const all = can('view_all')  // a technician can ask only about their own bay
  const [q, setQ] = useState('')
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [chat.length, asking])

  const riskiest = Object.entries(state.forecast.jobs).sort((a, b) => b[1].p_late - a[1].p_late)[0]
  const ideas = (!all ? ['What is next in my bay?', 'Which of my cars are at risk?'] : [
    'How is today looking?',
    riskiest && state.jobs[riskiest[0]] ? `Why is the ${state.jobs[riskiest[0]].car} at risk?` : null,
    'What should I do next?',
    'Find a better plan for today',
  ]).filter(Boolean) as string[]

  return (
    <Drawer title="Assistant" onClose={close}
      footer={
        <div className="chat-foot">
          {!asking && <div className="ideas">{ideas.map(s => <button key={s} className="chip" onClick={() => ask(s)}>{s}</button>)}</div>}
          <form className="chat-form" onSubmit={e => { e.preventDefault(); if (q.trim()) { ask(q.trim()); setQ('') } }}>
            <label htmlFor="chat-q" className="sr-only">Your question</label>
            <input id="chat-q" data-autofocus value={q} maxLength={2000} onChange={e => setQ(e.target.value)} placeholder={all ? 'Ask about a car, a technician or a what-if' : 'Ask about the cars in your bay'} autoComplete="off" />
            <button className="btn btn-primary" disabled={asking || !q.trim()}>Ask</button>
          </form>
        </div>
      }>
      <div className="chat">
        <div className="chat-status">
          <span className={`pulse${llm ? '' : ' pulse-off'}`} aria-hidden="true" />
          <span title={health?.model ?? undefined}>{llm ? 'Answers use the live forecast' : 'No language model connected: built-in answers only'}</span>
          {chat.length > 0 && <button className="link-btn" onClick={newChat}>New chat</button>}
        </div>
        {chat.length === 0 && (
          <div className="chat-intro">
            {all ? <p>Ask about today's cars, technicians or parts. What-ifs don't change the plan; proposed changes need a service manager to press <b>Apply</b>.</p>
              : <p>Ask about the cars in your bay, or how to do a job. For the rest of the workshop, ask your service manager.</p>}
          </div>
        )}
        {chat.map((m, i) => (
          <div key={i} className={`bubble ${m.role === 'user' ? 'bubble-you' : 'bubble-fs'}`}>
            {m.role === 'assistant' && m.tools && <Tools tools={m.tools} />}
            {m.role === 'user' ? m.content : <Markdown text={m.content} />}
            {m.actions?.map(a => <ActionCard key={a.id} a={a} />)}
            {m.note && <p className="muted chat-note"><Icon name="warning" size={14} />{m.note}</p>}
          </div>
        ))}
        {asking && <div className="bubble bubble-fs typing" aria-label="Thinking"><i /><i /><i /></div>}
        <div ref={end} />
      </div>
    </Drawer>
  )
}
