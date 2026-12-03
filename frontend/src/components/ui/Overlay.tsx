import { useEffect, useRef, type ReactNode } from 'react'
import { Icon } from './Icon'

/** Shared behaviour for drawers and dialogs: Escape closes, focus moves in and returns on close. */
export function useOverlay(onClose: () => void) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    const first = ref.current?.querySelector<HTMLElement>('[data-autofocus], input, select, button:not(.overlay-close)')
    ;(first ?? ref.current)?.focus()
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); onClose() } }
    window.addEventListener('keydown', onKey)
    document.body.classList.add('no-scroll')
    return () => { window.removeEventListener('keydown', onKey); document.body.classList.remove('no-scroll'); previous?.focus?.() }
  }, [onClose])
  return ref
}

function Head({ title, onClose }: { title: string; onClose: () => void }) {
  return (
    <header className="overlay-head">
      <h2>{title}</h2>
      <button className="icon-btn overlay-close" aria-label="Close" onClick={onClose}><Icon name="close" /></button>
    </header>
  )
}

export function Drawer({ title, onClose, children, footer }: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode }) {
  const ref = useOverlay(onClose)
  return (
    <div className="scrim scrim-side" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} ref={ref}>
        <Head title={title} onClose={onClose} />
        <div className="overlay-body">{children}</div>
        {footer && <div className="overlay-foot">{footer}</div>}
      </aside>
    </div>
  )
}

export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useOverlay(onClose)
  return (
    <div className="scrim scrim-center" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className={`dialog${wide ? ' dialog-wide' : ''}`} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} ref={ref}>
        <Head title={title} onClose={onClose} />
        <div className="overlay-body">{children}</div>
      </div>
    </div>
  )
}
