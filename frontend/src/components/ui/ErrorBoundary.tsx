import { Component, type ErrorInfo, type ReactNode } from 'react'
import { Logo } from './Logo'

interface Props {
  /** What to show instead of the broken part. `reset` draws it again. */
  fallback: (error: Error, reset: () => void) => ReactNode
  /** When this changes (a new page, a new panel), the boundary forgets the error and tries again. */
  resetKey?: unknown
  /** Where the error happened, for the browser console. */
  where: string
  children: ReactNode
}

interface State { error: Error | null }

/** Catches an error while drawing part of the screen, so that part shows a way out instead of the whole app going blank.
 *  React only offers this as a class component. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`[Foresight] ${this.props.where} stopped working:`, error, info.componentStack)
  }

  componentDidUpdate(prev: Props) {
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null })
  }

  reset = () => this.setState({ error: null })

  render() {
    return this.state.error ? this.props.fallback(this.state.error, this.reset) : this.props.children
  }
}

/** The last line of defence: everything else has failed, so offer a reload. Uses no app state. */
export function AppCrashed({ error }: { error: Error }) {
  return (
    <div className="boot" role="alert">
      <div className="boot-card">
        <h1 className="boot-brand"><Logo /><span className="wordmark">Foresight</span></h1>
        <p>Something went wrong and Foresight stopped. Your work is saved on the server.</p>
        <p className="muted">{error.message}</p>
        <button className="btn btn-primary" onClick={() => window.location.reload()}>Reload Foresight</button>
      </div>
    </div>
  )
}

/** A page that failed to draw. The navigation bars stay, so the person can carry on elsewhere. */
export function PageCrashed({ error, reset, home, onHome }: { error: Error; reset: () => void; home: string; onHome: () => void }) {
  return (
    <div className="page" role="alert">
      <header className="page-head">
        <h1>This page couldn't be shown</h1>
        <p>Something went wrong while drawing it. Nothing was changed, and the rest of Foresight still works.</p>
      </header>
      <p className="muted">{error.message}</p>
      <p style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button className="btn btn-primary" onClick={reset}>Try again</button>
        <button className="btn" onClick={onHome}>Back to {home}</button>
        <button className="btn" onClick={() => window.location.reload()}>Reload the page</button>
      </p>
    </div>
  )
}
