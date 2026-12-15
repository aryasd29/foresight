import { useEffect, useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import { Icon } from '../ui/Icon'
import { Logo } from '../ui/Logo'
import { AccountMenu } from './AccountMenu'
import { NotificationsMenu } from './Notifications'
import { homeFor, navFor, type NavItem } from './nav'

/** The app bar: the mark, every page, search, the assistant, help and the signed-in person.
 *  On phones and small tablets the pages move into a full-screen menu. */
export function GlobalNav() {
  const { state, open } = useLoadedLane()
  const { session, can } = useAuth()
  const me = session!.user
  const atRisk = state.kpis.at_risk
  const links = navFor(me, can)
  const [menu, setMenu] = useState(false)
  const { pathname } = useLocation()

  useEffect(() => { setMenu(false) }, [pathname])
  useEffect(() => {
    if (!menu) return
    document.body.classList.add('no-scroll')
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setMenu(false) }
    const wide = () => { if (window.innerWidth > 833) setMenu(false) }
    window.addEventListener('keydown', esc); window.addEventListener('resize', wide)
    return () => { document.body.classList.remove('no-scroll'); window.removeEventListener('keydown', esc); window.removeEventListener('resize', wide) }
  }, [menu])

  const link = (l: NavItem) => (
    <li key={l.to}>
      <NavLink to={l.to} end={l.to === '/'} className={({ isActive }) => `gnav-link${isActive ? ' on' : ''}`} onClick={() => setMenu(false)}>
        <Icon name={l.icon} size={16} />{l.label}
        {l.to === '/cars' && atRisk > 0 && <span className="nav-count" title={`${atRisk} at risk`}>{atRisk}<span className="sr-only"> at risk</span></span>}
      </NavLink>
    </li>
  )
  const panel = (kind: 'search' | 'chat' | 'help') => () => { setMenu(false); open({ kind }) }

  return (<>
    <header className={`gnav${menu ? ' gnav-open' : ''}`}>
      <nav className="gnav-inner" aria-label="Main">
        <NavLink to={me.tech_id ? '/my-day' : homeFor(can).to} className="gnav-brand" aria-label="Foresight home">
          <Logo size={22} /><span className="wordmark" aria-hidden="true">Foresight</span>
        </NavLink>
        <ul className="gnav-links">{links.map(link)}</ul>
        <div className="gnav-tools">
          <button className="gnav-search" onClick={panel('search')} aria-label="Search" aria-keyshortcuts="/" title="Search (/)"><Icon name="search" size={16} /><span>Search cars or pages</span><kbd>/</kbd></button>
          <button className="gnav-icon" onClick={panel('chat')} aria-label="Assistant" aria-keyshortcuts="A" title="Assistant (A)"><Icon name="chat" size={16} /></button>
          <button className="gnav-icon gnav-help" onClick={panel('help')} aria-label="Help" aria-keyshortcuts="?" title="Help (?)"><Icon name="help" size={16} /></button>
          <NotificationsMenu />
          <AccountMenu />
          <button className="gnav-icon gnav-burger" aria-label={menu ? 'Close menu' : 'Menu'} aria-expanded={menu} aria-controls="gmenu" onClick={() => setMenu(m => !m)}>
            <span /><span />
          </button>
        </div>
      </nav>
    </header>
    {/* Outside the header: the header's blur would otherwise trap this fixed menu inside the 48px bar. */}
    {menu && (
      <nav className="gmenu" id="gmenu" aria-label="Pages">
        <ul>{links.map(link)}</ul>
        <ul className="gmenu-more">
          <li><button onClick={panel('help')}><Icon name="help" size={16} />Help and shortcuts</button></li>
        </ul>
      </nav>
    )}
  </>)
}
