import { useEffect } from 'react'
import { useLane } from '../../state/LaneContext'
import { Icon } from '../ui/Icon'
import { NoticeActions } from './Notifications'

/** The one place that tells the user an action is running, finished or failed,
 *  and that something someone else did needs their attention. */
export function Feedback() {
  const { busy, toast, clearToast, error, clearError, alert, dismissAlert, readNotices, open, state } = useLane()
  const waiting = !!alert?.action && !alert.handled_by && alert.to === 'managers'
  useEffect(() => {
    if (!alert || waiting) return
    const t = setTimeout(dismissAlert, 12000)
    return () => clearTimeout(t)
  }, [alert, waiting, dismissAlert])
  const view = () => {
    if (!alert) return
    readNotices([alert.id])
    const id = alert.job_ids.find(j => state?.jobs[j])
    if (id) open({ kind: 'job', id })
    dismissAlert()
  }
  return (
    <div className="feedback" aria-live="polite">
      {alert && (
        <div className={`alert-card${waiting ? ' needs' : ''}`} role="status">
          <span className="alert-icon"><Icon name="bell" size={16} /></span>
          <div className="alert-body">
            <b>{alert.title}</b>
            {alert.text && <span>{alert.text}</span>}
            <NoticeActions n={alert} />
          </div>
          <div className="alert-tools">
            {alert.job_ids.some(j => state?.jobs[j]) && <button className="link-btn" onClick={view}>View car</button>}
            <button className="icon-btn" aria-label="Dismiss" onClick={() => { readNotices([alert.id]); dismissAlert() }}><Icon name="close" size={16} /></button>
          </div>
        </div>
      )}
      {error && (
        <div className="snack snack-error" role="alert">
          <Icon name="warning" /><span>{error}</span>
          <button className="icon-btn" aria-label="Dismiss" onClick={clearError}><Icon name="close" size={16} /></button>
        </div>
      )}
      {busy && <div className="snack snack-busy"><i className="spinner" aria-hidden="true" />{busy}…</div>}
      {toast && !busy && (
        <div className="snack">
          <Icon name="check" /><span>{toast}</span>
          <button className="icon-btn" aria-label="Dismiss" onClick={clearToast}><Icon name="close" size={16} /></button>
        </div>
      )}
    </div>
  )
}
