import { NavLink } from 'react-router-dom'
import { api } from '../../api/client'
import { fmt } from '../../lib/format'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import type { Permission } from '../../types'
import { Icon } from '../ui/Icon'
import { Search } from './Search'

const LINKS: { to: string; label: string; need?: Permission; tech?: boolean }[] = [
  { to: '/my-day', label: 'My day', tech: true },
  { to: '/', label: 'Today' },
  { to: '/cars', label: 'Cars' },
  { to: '/workshop', label: 'Workshop' },
  { to: '/insights', label: 'Insights' },
  { to: '/setup', label: 'Setup', need: 'setup' },
  { to: '/people', label: 'People', need: 'users' },
]

export function TopBar() {
  const { state, run, busy, open, theme, toggleTheme } = useLoadedLane()
  const { session, can, signOut } = useAuth()
  const atRisk = state.kpis.at_risk
  const advance = (minutes: number) =>
    run('Moving the clock forward', () => api.setClock(Math.min(19, state.clock + minutes / 60)), 'Clock moved forward')
  const dayOver = state.clock >= 19
  const me = session!.user
  const initials = me.name.split(' ').map(x => x[0]).join('').slice(0, 2)
  const links = LINKS.filter(l => (l.need ? can(l.need) : true) && (!l.tech || !!me.tech_id))
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <NavLink to={me.tech_id ? '/my-day' : '/'} className="brand" aria-label="Foresight home">
          <svg width="30" height="30" viewBox="0 0 40 40" aria-hidden="true">
            <circle cx="20" cy="20" r="17" fill="none" stroke="var(--asphalt-line)" strokeWidth="3" />
            <path d="M5.3 25A16 16 0 0 1 30 7.6" fill="none" stroke="var(--marking)" strokeWidth="3" strokeLinecap="round" />
            <path d="M20 20l7-8" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
            <circle cx="20" cy="20" r="2.6" fill="currentColor" />
          </svg>
          <span className="wordmark">FORESIGHT</span>
        </NavLink>
        <nav className="nav" aria-label="Main">
          {links.map(({ to, label }) => (
            <NavLink key={to} to={to} end={to === '/'} className={({ isActive }) => (isActive ? 'on' : '')}>
              {label}{to === '/cars' && atRisk > 0 && <span className="nav-count" title={`${atRisk} at risk`}>{atRisk}</span>}
            </NavLink>
          ))}
        </nav>
        <Search />
        <div className="topbar-tools">
          <div className="clock" role="group" aria-label="Workshop clock">
            <Icon name="clock" size={16} />
            <span className="clock-time" title="The current time in the workshop">{fmt(state.clock)}</span>
            {can('plan') && <>
              <button disabled={!!busy || dayOver} onClick={() => advance(15)} title="Move the workshop clock forward 15 minutes">+15 min</button>
              <button disabled={!!busy || dayOver} onClick={() => advance(60)} title="Move the workshop clock forward 1 hour">+1 h</button>
            </>}
          </div>
          <button className="ask-pill" onClick={() => open({ kind: 'chat' })}><Icon name="spark" size={16} />Ask Foresight<kbd>A</kbd></button>
          <button className="icon-btn on-dark" onClick={toggleTheme} aria-label={theme === 'dark' ? 'Switch to day mode' : 'Switch to night mode'} title={theme === 'dark' ? 'Day mode' : 'Night mode'}>
            <Icon name={theme === 'dark' ? 'sun' : 'moon'} />
          </button>
          <div className="who" title={`${me.email} · ${session!.store.name}`}>
            <i aria-hidden="true">{initials}</i>
            <span><b>{me.name}</b><small>{me.role_label} · {session!.store.name}</small></span>
          </div>
          <button className="icon-btn on-dark" onClick={() => signOut()} aria-label="Sign out" title="Sign out"><Icon name="logout" /></button>
        </div>
      </div>
    </header>
  )
}
