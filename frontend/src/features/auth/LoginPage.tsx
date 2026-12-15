import { useEffect, useState } from 'react'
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

/** The front door: email and password, plus one-click demo accounts when the server allows them. */
export function LoginPage() {
  const { adopt, health } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [demo, setDemo] = useState<DemoAccount[]>([])
  const [mode, setMode] = useState<'in' | 'up'>('in')
  useEffect(() => { document.title = 'Sign in | Foresight'; api.demoAccounts().then(setDemo).catch(() => setDemo([])) }, [])

  const go = (signIn: () => Promise<Session>) => {
    setBusy(true); setError(null)
    signIn().then(s => {
      // someone who runs several workshops starts from all of them
      if (s.workshops.length > 1) navigate('/dealership', { replace: true })
      adopt(s)
    }).catch(e => setError(e.message)).finally(() => setBusy(false))
  }

  const initials = (name: string) => name.split(' ').map(x => x[0]).join('').slice(0, 2)
  return (
    <main className="login">
      <div className="login-wrap">
        <header className="login-brand">
          <span className="login-mark"><Logo size={44} /><span className="wordmark">Foresight</span></span>
          <h1>{mode === 'in' ? 'Sign in' : 'Set up your dealership'}</h1>
          <p>Dispatch planning for dealership service departments.</p>
        </header>
        {health?.signup && (
          <div className="seg login-tabs" role="tablist" aria-label="Sign in or set up a dealership">
            <button role="tab" aria-selected={mode === 'in'} className={mode === 'in' ? 'on' : ''} onClick={() => setMode('in')}>Sign in</button>
            <button role="tab" aria-selected={mode === 'up'} className={mode === 'up' ? 'on' : ''} onClick={() => setMode('up')}>New dealership</button>
          </div>
        )}
        {mode === 'up' ? <SignUpForm /> : <form className="login-box" onSubmit={e => { e.preventDefault(); go(() => api.login(email, password)) }}>
          <div className="field"><label htmlFor="l-email">Work email</label>
            <input id="l-email" type="email" autoComplete="username" required value={email} onChange={e => setEmail(e.target.value)} placeholder="you@dealership.com" /></div>
          <div className="field"><label htmlFor="l-pw">Password</label>
            <input id="l-pw" type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} /></div>
          {error && <p className="inline-error" role="alert">{error}</p>}
          <button className="btn btn-primary btn-lg" disabled={busy}>Sign in</button>
          <p className="form-note">Forgot your password? Ask your admin for a reset link. New to a workshop? Ask its admin for an invite link.</p>
          {demo.length > 0 && (
            <>
              <p className="login-or">or try a demo account</p>
              <div className="demo-list">
                {demo.map(d => (
                  <button key={d.id} type="button" className="demo-acct" disabled={busy} onClick={() => go(() => api.demoLogin(d.id))}>
                    <i className="avatar" aria-hidden="true">{initials(d.name)}</i>
                    <span><b>{d.name}</b><span>{d.role_label} · {d.store}. {WHAT[d.role]}</span></span>
                    <Icon name="chevron" size={16} />
                  </button>
                ))}
              </div>
            </>
          )}
          {health && !health.llm && <p className="form-note">No language model connected. The assistant will use built-in answers.</p>}
        </form>}
        <p className="login-small">Team Vortex · Tek-Qubit: Women of Impact 2026. A prototype: the dealership data is synthetic.</p>
      </div>
    </main>
  )
}
