import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { useAuth } from '../../state/AuthContext'
import type { DemoAccount } from '../../types'

const WHAT: Record<string, string> = {
  manager: 'Plans the day and approves changes',
  technician: 'Sees their bay and reports problems',
  admin: 'Manages people, bays and access',
  viewer: 'Sees everything, changes nothing',
}

/** The front door: email and password, plus one-click demo accounts when the server allows them. */
export function LoginPage() {
  const { signIn, demoSignIn, health } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [demo, setDemo] = useState<DemoAccount[]>([])
  useEffect(() => { document.title = 'Sign in | Foresight'; api.demoAccounts().then(setDemo).catch(() => setDemo([])) }, [])

  const go = (fn: () => Promise<void>) => {
    setBusy(true); setError(null)
    fn().catch(e => setError(e.message)).finally(() => setBusy(false))
  }

  return (
    <main className="login">
      <section className="login-hero" aria-label="Foresight">
        <svg className="login-dial" viewBox="0 0 200 120" aria-hidden="true">
          <path d="M20 105a80 80 0 0 1 160 0" className="login-dial-track" />
          <path d="M20 105a80 80 0 0 1 118-70" className="login-dial-value" />
          <circle cx="138" cy="35" r="7" className="login-dial-tip" />
        </svg>
        <h1 className="wordmark">FORESIGHT</h1>
        <p>Predictive dispatch for dealership service. Foresight forecasts which cars will miss their promised time, suggests a better plan, and waits for your approval.</p>
        <p className="login-small">Team Vortex · Tek-Qubit: Women of Impact 2026</p>
      </section>
      <section className="login-side">
        <form className="login-box" onSubmit={e => { e.preventDefault(); go(() => signIn(email, password)) }}>
          <h2>Sign in</h2>
          <div className="field"><label htmlFor="l-email">Work email</label>
            <input id="l-email" type="email" autoComplete="username" required value={email} onChange={e => setEmail(e.target.value)} placeholder="you@dealership.com" /></div>
          <div className="field"><label htmlFor="l-pw">Password</label>
            <input id="l-pw" type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} /></div>
          {error && <p className="inline-error" role="alert">{error}</p>}
          <button className="btn btn-primary btn-lg" disabled={busy}>Sign in</button>
          {demo.length > 0 && (
            <>
              <p className="muted login-or">Or try a demo account</p>
              <div className="demo-grid">
                {demo.map(d => (
                  <button key={d.id} type="button" className="demo-acct" disabled={busy} onClick={() => go(() => demoSignIn(d.id))}>
                    <b>{d.name}</b><span>{d.role_label} · {d.store}</span><span className="muted">{WHAT[d.role]}</span>
                  </button>
                ))}
              </div>
              <p className="form-note">Demo accounts are switched on for the hackathon. Passwords are stored hashed, and every action is checked against the person's role on the server.</p>
            </>
          )}
          {health && !health.llm && <p className="form-note">No language model is connected yet, so Ask Foresight will use its built-in answers.</p>}
        </form>
      </section>
    </main>
  )
}
