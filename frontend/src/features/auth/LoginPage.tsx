import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api/client'
import { useAuth } from '../../state/AuthContext'
import { Icon } from '../../components/ui/Icon'
import { Logo } from '../../components/ui/Logo'
import type { DemoAccount, Session } from '../../types'
import { SignUpForm } from './AccountPages'

const WHAT: Record<string, string> = {
  manager: 'Plans the day and approves changes',
  technician: 'Sees their bay and reports problems',
  admin: 'Runs every workshop and who works in it',
  viewer: 'Sees everything, changes nothing',
}

/** The front door. Staff and admins sign in with the same kind of account; the choice keeps what only an admin
    needs (the demo admin, setting up a new dealership) out of everyone else's way. */
export function LoginPage() {
  const { adopt, health } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [demo, setDemo] = useState<DemoAccount[]>([])
  const [mode, setMode] = useState<'staff' | 'admin' | 'new'>('staff')
  const passwordBox = useRef<HTMLInputElement>(null)
  const choose = (m: typeof mode) => { setMode(m); setError(null); setEmail(''); setPassword('') }
  useEffect(() => { document.title = 'Sign in | Foresight'; api.demoAccounts().then(setDemo).catch(() => setDemo([])) }, [])

  const go = (signIn: () => Promise<Session>) => {
    setBusy(true); setError(null)
    signIn().then(s => {
      // someone who runs several workshops starts from all of them
      if (s.workshops.length > 1) navigate('/dealership', { replace: true })
      adopt(s)
    }).catch(e => setError(e.message)).finally(() => setBusy(false))
  }

  const shown = demo.filter(d => (d.role === 'admin') === (mode === 'admin'))
  const tryDemo = (d: DemoAccount) => {
    if (!d.needs_password) return go(() => api.demoLogin(d.id))
    setEmail(d.email); setPassword(''); setError(null); passwordBox.current?.focus()
  }
  const initials = (name: string) => name.split(' ').map(x => x[0]).join('').slice(0, 2)
  return (
    <main className="login">
      <div className="login-wrap">
        <header className="login-brand">
          <span className="login-mark"><Logo size={44} /><span className="wordmark">Foresight</span></span>
          <h1>{mode === 'new' ? 'Set up your dealership' : mode === 'admin' ? 'Admin sign in' : 'Sign in'}</h1>
          <p>Dispatch planning for dealership service departments.</p>
        </header>
        {mode !== 'new' && (
          <div className="seg login-tabs" role="tablist" aria-label="Who is signing in">
            <button role="tab" aria-selected={mode === 'staff'} className={mode === 'staff' ? 'on' : ''} onClick={() => choose('staff')}>Staff</button>
            <button role="tab" aria-selected={mode === 'admin'} className={mode === 'admin' ? 'on' : ''} onClick={() => choose('admin')}>Admin</button>
          </div>
        )}
        {mode === 'new' ? <SignUpForm /> : <form className="login-box" onSubmit={e => { e.preventDefault(); go(() => api.login(email, password)) }}>
          <div className="field"><label htmlFor="l-email">Work email</label>
            <input id="l-email" type="email" autoComplete="username" required value={email} onChange={e => setEmail(e.target.value)} placeholder="you@dealership.com" /></div>
          <div className="field"><label htmlFor="l-pw">Password</label>
            <input id="l-pw" ref={passwordBox} type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} /></div>
          {error && <p className="inline-error" role="alert">{error}</p>}
          <button className="btn btn-primary btn-lg" disabled={busy}>Sign in</button>
          <p className="form-note">{mode === 'admin'
            ? 'Forgot your password? Another admin at your dealership can send you a reset link.'
            : 'Forgot your password? Ask your admin for a reset link. New to a workshop? Ask its admin for an invite link.'}</p>
          {shown.length > 0 && (
            <>
              <p className="login-or">{mode === 'admin' ? 'or use the demo admin' : 'or try a demo account'}</p>
              <div className="demo-list">
                {shown.map(d => (
                  <button key={d.id} type="button" className="demo-acct" disabled={busy} onClick={() => tryDemo(d)}>
                    <i className="avatar" aria-hidden="true">{initials(d.name)}</i>
                    <span><b>{d.name}</b><span>{d.needs_password ? 'Needs the admin password' : `${d.role_label} · ${d.store}. ${WHAT[d.role]}`}</span></span>
                    <Icon name={d.needs_password ? 'key' : 'chevron'} size={16} />
                  </button>
                ))}
              </div>
            </>
          )}
          {health && !health.llm && <p className="form-note">No language model connected. The assistant will use built-in answers.</p>}
        </form>}
        {mode === 'admin' && health?.signup && <p className="login-switch">Dealership not on Foresight yet? <button className="link-btn" onClick={() => choose('new')}>Set it up</button></p>}
        {mode === 'new' && <p className="login-switch"><button className="link-btn" onClick={() => choose('admin')}>Back to sign in</button></p>}
        <p className="login-small">Team Vortex · Tek-Qubit: Women of Impact 2026. A prototype: the dealership data is synthetic.</p>
      </div>
    </main>
  )
}
