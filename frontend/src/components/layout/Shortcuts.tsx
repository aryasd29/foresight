import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useLane } from '../../state/LaneContext'
import { Dialog } from '../ui/Overlay'

const KEYS: [string, string][] = [
  ['/', 'Find a car or customer'],
  ['R', 'Report a problem'],
  ['A', 'Open the assistant'],
  ['T', 'Go to Today'],
  ['C', 'Go to Cars'],
  ['?', 'Show this list'],
  ['Esc', 'Close a panel'],
]

/** Single-key shortcuts, ignored while typing or when a panel is open. */
export function useShortcuts() {
  const { open, panel, state } = useLane()
  const navigate = useNavigate()
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement
      if (!state || panel || e.metaKey || e.ctrlKey || e.altKey || /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) return
      const k = e.key.toLowerCase()
      if (k === 'r') open({ kind: 'report' })
      else if (k === 'a') open({ kind: 'chat' })
      else if (k === 't') navigate('/')
      else if (k === 'c') navigate('/cars')
      else if (e.key === '?') open({ kind: 'shortcuts' })
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, panel, state, navigate])
}

export function ShortcutsDialog({ onClose }: { onClose: () => void }) {
  return (
    <Dialog title="Keyboard shortcuts" onClose={onClose}>
      <dl className="keys">
        {KEYS.map(([k, what]) => <div key={k}><dt><kbd>{k}</kbd></dt><dd>{what}</dd></div>)}
      </dl>
    </Dialog>
  )
}
