import { useEffect, useRef, useState } from 'react'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import { Icon } from '../ui/Icon'

/** The signed-in person: who and where they are, day or night mode, and sign out. */
export function AccountMenu() {
  const { session, signOut } = useAuth()
  const { theme, toggleTheme, open } = useLoadedLane()
  const [shown, setShown] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!shown) return
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setShown(false) }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setShown(false) }
    document.addEventListener('mousedown', away); window.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', away); window.removeEventListener('keydown', esc) }
  }, [shown])
  const me = session!.user
  const initials = me.name.split(' ').map(x => x[0]).join('').slice(0, 2)
  const pick = (fn: () => void) => () => { setShown(false); fn() }
  return (
    <div className="account" ref={box}>
      <button className="account-btn" aria-haspopup="menu" aria-expanded={shown} onClick={() => setShown(s => !s)} title={`${me.name}, ${me.role_label}`}>
        <i className="avatar" aria-hidden="true">{initials}</i>
        <span className="sr-only">Account menu for {me.name}</span>
      </button>
      {shown && (
        <div className="menu" role="menu">
          <div className="menu-who"><b>{me.name}</b><span>{me.role_label} · {session!.workshops.length > 1 ? 'All workshops' : session!.store.name}</span><span>{me.email}</span></div>
          <button role="menuitem" onClick={pick(toggleTheme)}><Icon name={theme === 'dark' ? 'sun' : 'moon'} size={16} />{theme === 'dark' ? 'Day mode' : 'Night mode'}</button>
          <button role="menuitem" onClick={pick(() => open({ kind: 'password' }))}><Icon name="key" size={16} />Change password</button>
          <button role="menuitem" onClick={pick(() => signOut())}><Icon name="logout" size={16} />Sign out</button>
        </div>
      )}
    </div>
  )
}
