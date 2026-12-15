import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../../state/AuthContext'
import { useLane } from '../../state/LaneContext'
import type { Permission } from '../../types'
import { homeFor } from './nav'

/** The shortcuts that do something for this person. */
export const keysFor = (can: (p: Permission) => boolean): [string, string][] => [
  ['/', 'Search cars, customers and pages'],
  ['R', 'Report a problem'],
  ['A', 'Open the assistant'],
  ['T', `Go to ${homeFor(can).label}`],
  ...(can('view_all') ? [['C', 'Go to Cars'] as [string, string]] : []),
  ['?', 'Open help'],
  ['Esc', 'Close a panel'],
]

/** Single-key shortcuts, ignored while typing or when a panel is open. Ctrl+K (Cmd+K) also opens search. */
export function useShortcuts() {
  const { open, close, panel, state } = useLane()
  const { can } = useAuth()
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
      else if (k === 't') navigate(homeFor(can).to)
      else if (k === 'c' && can('view_all')) navigate('/cars')
      else if (e.key === '?') open({ kind: 'help' })
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, close, panel, state, navigate, can])
}
