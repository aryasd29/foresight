import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useLane } from '../../state/LaneContext'

export const KEYS: [string, string][] = [
  ['/', 'Search cars, customers and pages'],
  ['R', 'Report a problem'],
  ['A', 'Open the assistant'],
  ['T', 'Go to Today'],
  ['C', 'Go to Cars'],
  ['?', 'Open help'],
  ['Esc', 'Close a panel'],
]

/** Single-key shortcuts, ignored while typing or when a panel is open. Ctrl+K (Cmd+K) also opens search. */
export function useShortcuts() {
  const { open, close, panel, state } = useLane()
  const navigate = useNavigate()
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!state) return
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        if (panel?.kind === 'search') close()
        else if (!panel) open({ kind: 'search' })
        return
      }
      const el = e.target as HTMLElement
      if (panel || e.metaKey || e.ctrlKey || e.altKey || el.isContentEditable || /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) return
      const k = e.key.toLowerCase()
      if (e.key === '/') open({ kind: 'search' })
      else if (k === 'r') open({ kind: 'report' })
      else if (k === 'a') open({ kind: 'chat' })
      else if (k === 't') navigate('/')
      else if (k === 'c') navigate('/cars')
      else if (e.key === '?') open({ kind: 'help' })
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, close, panel, state, navigate])
}
