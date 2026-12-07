import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api } from '../api/client'
import type { ChatMessage, Compare, LaneState, PendingAction, ReportKind } from '../types'

export type Panel =
  | null
  | { kind: 'job'; id: string }
  | { kind: 'chat' }
  | { kind: 'activity' }
  | { kind: 'report'; preset?: { kind?: ReportKind; jobId?: string } }
  | { kind: 'compare' }
  | { kind: 'optimise' }
  | { kind: 'help' }
  | { kind: 'search' }

interface LaneContextValue {
  state: LaneState | null
  /** Why the first load failed, if it did. */
  bootError: string | null
  retry: () => void
  /** Label of the action in flight, or null. Controls are disabled while set. */
  busy: string | null
  error: string | null
  clearError: () => void
  toast: string | null
  clearToast: () => void
  setToast: (message: string) => void
  /** Run an action that returns the new lane state; `done` becomes the confirmation message. */
  run: (label: string, action: () => Promise<LaneState>, done?: string) => void
  panel: Panel
  open: (panel: Panel) => void
  close: () => void
  chat: ChatMessage[]
  asking: boolean
  ask: (question: string) => void
  /** Apply or dismiss a change the assistant proposed. */
  decide: (action: PendingAction, apply: boolean) => void
  newChat: () => void
  llm: boolean | null
  compare: Compare | null
  openCompare: () => void
  theme: 'light' | 'dark'
  toggleTheme: () => void
}

const Ctx = createContext<LaneContextValue | null>(null)

export function useLane(): LaneContextValue {
  const v = useContext(Ctx)
  if (!v) throw new Error('useLane must be used inside <LaneProvider>')
  return v
}

/** Same as useLane, for components that only render once the lane has loaded. */
export function useLoadedLane() {
  const v = useLane()
  if (!v.state) throw new Error('Lane state is not loaded yet')
  return v as LaneContextValue & { state: LaneState }
}

function changeSummary(before: LaneState['kpis'], after: LaneState['kpis']): string {
  const parts: string[] = []
  if (after.at_risk !== before.at_risk) parts.push(`cars at risk ${before.at_risk} to ${after.at_risk}`)
  if (Math.abs(after.expected_late - before.expected_late) >= 0.1)
    parts.push(`cars expected late ${before.expected_late.toFixed(1)} to ${after.expected_late.toFixed(1)}`)
  return parts.length ? parts.join(', ') : 'the forecast is up to date'
}

export { changeSummary }

export function LaneProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<LaneState | null>(null)
  const [bootError, setBootError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [toast, setToast] = useState<string | null>(null)
  const [panel, setPanel] = useState<Panel>(null)
  const [chat, setChat] = useState<ChatMessage[]>([])
  const [asking, setAsking] = useState(false)
  const [llm, setLlm] = useState<boolean | null>(null)
  const [compare, setCompare] = useState<Compare | null>(null)
  const [theme, setTheme] = useState<'light' | 'dark'>(() => (document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'))
  const latest = useRef<LaneState | null>(null)
  const conversation = useRef<string | null>(null)

  const put = useCallback((s: LaneState) => { latest.current = s; setState(s) }, [])

  const load = useCallback(() => {
    setBootError(null)
    api.state().then(put).catch(e => setBootError(e.message))
    api.health().then(h => setLlm(h.llm)).catch(() => setLlm(false))
  }, [put])
  useEffect(load, [load])

  useEffect(() => {
    if (!toast) return
    const t = setTimeout(() => setToast(null), 6000)
    return () => clearTimeout(t)
  }, [toast])

  const run = useCallback<LaneContextValue['run']>((label, action, done) => {
    setBusy(label); setError(null)
    const before = latest.current?.kpis
    action()
      .then(s => {
        put(s)
        // forms that exist only to make this change close once it has worked
        setPanel(p => (p?.kind === 'report' || p?.kind === 'optimise' ? null : p))
        if (done) setToast(before && s.kpis.scheduled ? `${done}: ${changeSummary(before, s.kpis)}.` : `${done}.`)
      })
      .catch(e => setError(e.message))
      .finally(() => setBusy(null))
  }, [put])

  const ask = useCallback((question: string) => {
    setPanel({ kind: 'chat' })
    setChat(c => [...c, { role: 'user', content: question }])
    setAsking(true)
    api.chat(question, conversation.current)
      .then(r => {
        conversation.current = r.conversation_id
        setChat(c => [...c, { role: 'assistant', content: r.reply, source: r.source, note: r.note, tools: r.tools, actions: r.pending_actions }])
      })
      .catch(e => setChat(c => [...c, { role: 'assistant', content: `That question could not be answered: ${e.message}` }]))
      .finally(() => setAsking(false))
  }, [])

  const mark = useCallback((a: PendingAction) =>
    setChat(c => c.map(m => (m.actions?.some(x => x.id === a.id) ? { ...m, actions: m.actions.map(x => (x.id === a.id ? a : x)) } : m))), [])

  const decide = useCallback((action: PendingAction, apply: boolean) => {
    if (!apply) {
      api.rejectAction(action.id).then(r => mark(r.action)).catch(e => setError(e.message))
      return
    }
    setBusy('Applying the change'); setError(null)
    const before = latest.current?.kpis
    api.confirmAction(action.id)
      .then(r => { put(r.state); mark(r.action); setToast(before ? `${action.summary}: ${changeSummary(before, r.state.kpis)}.` : 'Change applied.') })
      .catch(e => { setError(e.message); mark({ ...action, status: 'failed', detail: e.message }) })
      .finally(() => setBusy(null))
  }, [mark, put])

  const newChat = useCallback(() => { conversation.current = null; setChat([]) }, [])

  const openCompare = useCallback(() => {
    setCompare(null); setPanel({ kind: 'compare' })
    api.compare().then(setCompare).catch(e => { setError(e.message); setPanel(null) })
  }, [])

  const toggleTheme = useCallback(() => {
    setTheme(t => {
      const next = t === 'dark' ? 'light' : 'dark'
      document.documentElement.dataset.theme = next
      try { localStorage.setItem('foresight-theme', next) } catch { /* private mode: the choice lasts for this visit */ }
      return next
    })
  }, [])

  const value = useMemo<LaneContextValue>(() => ({
    state, bootError, retry: load, busy, error, clearError: () => setError(null), toast, clearToast: () => setToast(null), setToast, run,
    panel, open: setPanel, close: () => setPanel(null), chat, asking, ask, decide, newChat, llm, compare, openCompare, theme, toggleTheme,
  }), [state, bootError, load, busy, error, toast, run, panel, chat, asking, ask, decide, newChat, llm, compare, openCompare, theme, toggleTheme])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
