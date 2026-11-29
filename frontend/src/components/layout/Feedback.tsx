import { useLane } from '../../state/LaneContext'
import { Icon } from '../ui/Icon'

/** The one place that tells the user an action is running, finished or failed. */
export function Feedback() {
  const { busy, toast, clearToast, error, clearError } = useLane()
  return (
    <div className="feedback" aria-live="polite">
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
