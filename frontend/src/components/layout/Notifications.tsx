import { useEffect, useRef, useState } from 'react'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import { fmt } from '../../lib/format'
import type { Notice } from '../../types'
import { Icon } from '../ui/Icon'

export function ago(at: number): string {
  const s = Math.max(0, Date.now() / 1000 - at)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return new Date(at * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
}

const RESOLVED: Record<string, string> = { approved: 'Customer said yes', declined: 'Customer said no', done: 'Dealt with' }

/** What a manager can do about a notification: answer for the customer, or mark it as dealt with. */
export function NoticeActions({ n }: { n: Notice }) {
  const { handleNotice, busy } = useLoadedLane()
  const { can } = useAuth()
  if (n.handled_by) return <p className="notice-done"><Icon name="check" size={14} />{RESOLVED[n.resolution ?? 'done']} · {n.handled_by.split(' ')[0]}</p>
  if (!n.action || !can('plan') || n.to !== 'managers') return null
  return (
    <div className="notice-actions">
      {n.action === 'approve_extra' ? (<>
        <button className="btn btn-sm btn-primary" disabled={!!busy} onClick={() => handleNotice(n, 'approved')}>Customer said yes</button>
        <button className="btn btn-sm" disabled={!!busy} onClick={() => handleNotice(n, 'declined')}>Customer said no</button>
      </>) : (
        <button className="btn btn-sm" disabled={!!busy} onClick={() => handleNotice(n, 'done')}>Mark as dealt with</button>
      )}
    </div>
  )
}

/** The bell: everything other people changed that this person should know about. */
export function NotificationsMenu() {
  const { notices, readNotices, open, state, live } = useLoadedLane()
  const [shown, setShown] = useState(false)
  const [perm, setPerm] = useState(typeof Notification === 'undefined' ? 'unsupported' : Notification.permission)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!shown) return
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setShown(false) }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setShown(false) }
    document.addEventListener('mousedown', away); window.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', away); window.removeEventListener('keydown', esc) }
  }, [shown])

  const pick = (n: Notice) => {
    if (!n.read) readNotices([n.id])
    const id = n.job_ids.find(j => state.jobs[j])
    if (id) { setShown(false); open({ kind: 'job', id }) }
  }
  const ask = () => { Notification.requestPermission().then(setPerm).catch(() => setPerm('denied')) }
  const count = notices.unread
  return (
    <div className="account notices" ref={box}>
      <button className="gnav-icon notices-btn" aria-haspopup="dialog" aria-expanded={shown} onClick={() => setShown(s => !s)}
        aria-label={count ? `Notifications, ${count} unread` : 'Notifications'} title="Notifications">
        <Icon name="bell" size={16} />
        {count > 0 && <span className="notices-count" aria-hidden="true">{count > 9 ? '9+' : count}</span>}
        {live === 'offline' && <span className="notices-offline" aria-hidden="true" />}
      </button>
      {shown && (
        <div className="menu notices-menu" role="dialog" aria-label="Notifications">
          <header className="notices-head">
            <b>Notifications</b>
            <span className={`live-dot live-${live}`}>{live === 'live' ? 'Live' : live === 'offline' ? 'Reconnecting…' : 'Connecting…'}</span>
            {count > 0 && <button className="link-btn" onClick={() => readNotices()}>Mark all read</button>}
          </header>
          {perm === 'default' && (
            <button className="notices-perm" onClick={ask}><Icon name="bell" size={14} />Also alert me when Foresight is in another tab</button>
          )}
          {notices.items.length === 0 ? (
            <p className="empty notices-empty">Nothing yet. When someone else changes something that affects you, it shows up here.</p>
          ) : (
            <ul className="notices-list">
              {notices.items.map(n => (
                <li key={n.id} className={`notif${n.read ? '' : ' unread'}${n.action && !n.handled_by && n.to === 'managers' ? ' needs' : ''}`}>
                  <button className="notice-main" onClick={() => pick(n)}>
                    <b>{n.title}</b>
                    {n.text && <span>{n.text}</span>}
                    <small>{fmt(n.clock)} workshop time · {ago(n.at)}</small>
                  </button>
                  <NoticeActions n={n} />
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
