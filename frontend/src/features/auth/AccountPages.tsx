import { useEffect, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api/client'
import { Logo } from '../../components/ui/Logo'
import { Dialog } from '../../components/ui/Overlay'
import { useAuth } from '../../state/AuthContext'
import { useLane } from '../../state/LaneContext'
import type { LinkInfo } from '../../types'

/** The frame shared by every page someone sees before they are signed in. */
export function Front({ title, lead, children }: { title: string; lead?: ReactNode; children: ReactNode }) {
  return (
    <main className="login">
      <div className="login-wrap">
        <header className="login-brand">
          <span className="login-mark"><Logo size={44} /><span className="wordmark">Foresight</span></span>
          <h1>{title}</h1>
          {lead && <p>{lead}</p>}
        </header>
        {children}
        <p className="login-small">Team Vortex · Tek-Qubit: Women of Impact 2026.</p>
      </div>
    </main>
  )
}

const PW_NOTE = 'At least 8 characters. A short phrase is easy to remember and hard to guess.'

function useBusy() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const go = (fn: () => Promise<void>) => {
    setBusy(true); setError(null)
    fn().catch(e => setError(e.message)).finally(() => setBusy(false))
  }
  return { busy, error, go, setError }
}

/** A new dealership: its first workshop and its admin. */
export function SignUpForm() {
  const { adopt } = useAuth()
  const [f, setF] = useState({ name: '', email: '', password: '', workshop: '' })
  const { busy, error, go } = useBusy()
  return (
    <form className="login-box" onSubmit={e => { e.preventDefault(); go(async () => adopt(await api.signup(f))) }}>
      <div className="field"><label htmlFor="s-shop">Workshop name</label>
        <input id="s-shop" required minLength={2} maxLength={60} value={f.workshop} onChange={e => setF({ ...f, workshop: e.target.value })} placeholder="Koramangala Service Centre" />
        <span className="form-note">More than one? Start with any of them. You can add the others once you're in.</span></div>
      <div className="field"><label htmlFor="s-name">Your name</label>
        <input id="s-name" required autoComplete="name" maxLength={80} value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></div>
      <div className="field"><label htmlFor="s-email">Work email</label>
        <input id="s-email" type="email" required autoComplete="username" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} placeholder="you@dealership.com" /></div>
      <div className="field"><label htmlFor="s-pw">Password</label>
        <input id="s-pw" type="password" required minLength={8} autoComplete="new-password" value={f.password} onChange={e => setF({ ...f, password: e.target.value })} />
        <span className="form-note">{PW_NOTE}</span></div>
      {error && <p className="inline-error" role="alert">{error}</p>}
      <button className="btn btn-primary btn-lg" disabled={busy}>Create dealership</button>
      <p className="form-note">You become the dealership's admin: you run all of its workshops and choose who works in each. Your dealership is separate from every other one. Only the people you invite see its cars and its day, and other dealerships' admins can't see you.</p>
      <p className="form-note">The workshop starts with a made-up sample day, the same one the demo accounts use, so you can try things straight away. Load your own bookings and technicians in Setup, then invite your team from People.</p>
    </form>
  )
}

function useLink(code: string) {
  const [info, setInfo] = useState<LinkInfo | null>(null)
  const [bad, setBad] = useState<string | null>(null)
  useEffect(() => { api.linkInfo(code).then(setInfo).catch(e => setBad(e.message)) }, [code])
  return { info, bad }
}

function BadLink({ message }: { message: string }) {
  return (
    <Front title="This link doesn't work" lead={message}>
      <a className="btn btn-primary btn-lg" href="/">Go to sign in</a>
    </Front>
  )
}

/** Someone opening an invite link: they choose their own name and password. */
export function JoinPage({ code }: { code: string }) {
  const { adopt } = useAuth()
  const navigate = useNavigate()
  const { info, bad } = useLink(code)
  const [f, setF] = useState({ name: '', email: '', password: '' })
  const { busy, error, go } = useBusy()
  useEffect(() => { document.title = 'Join | Foresight' }, [])
  useEffect(() => { if (info?.email) setF(x => ({ ...x, email: info.email! })) }, [info])
  if (bad) return <BadLink message={bad} />
  if (!info) return <Front title="Checking your invite…"><p className="muted">One moment.</p></Front>
  if (info.kind !== 'invite') return <BadLink message="This is a password reset link, not an invite." />
  return (
    <Front title={`Join ${info.store}`} lead={<>You've been invited as <b>{info.role_label}</b>{info.role === 'admin' ? ', who runs every workshop in the dealership' : null}{info.bay ? <> for <b>{info.bay}</b></> : null}. Choose how you'll sign in.</>}>
      <form className="login-box" onSubmit={e => {
        e.preventDefault()
        go(async () => { const s = await api.join({ code, ...f }); navigate('/', { replace: true }); adopt(s) })
      }}>
        <div className="field"><label htmlFor="j-name">Your name</label>
          <input id="j-name" required autoComplete="name" maxLength={80} value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></div>
        <div className="field"><label htmlFor="j-email">Work email</label>
          <input id="j-email" type="email" required autoComplete="username" readOnly={!!info.email} value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></div>
        <div className="field"><label htmlFor="j-pw">Password</label>
          <input id="j-pw" type="password" required minLength={8} autoComplete="new-password" value={f.password} onChange={e => setF({ ...f, password: e.target.value })} />
          <span className="form-note">{PW_NOTE}</span></div>
        {error && <p className="inline-error" role="alert">{error}</p>}
        <button className="btn btn-primary btn-lg" disabled={busy}>Join {info.store}</button>
      </form>
    </Front>
  )
}

/** Someone opening a reset link their admin made: they set a new password and are signed in. */
export function ResetPage({ code }: { code: string }) {
  const { adopt } = useAuth()
  const navigate = useNavigate()
  const { info, bad } = useLink(code)
  const [pw, setPw] = useState('')
  const [again, setAgain] = useState('')
  const { busy, error, go, setError } = useBusy()
  useEffect(() => { document.title = 'New password | Foresight' }, [])
  if (bad) return <BadLink message={bad} />
  if (!info) return <Front title="Checking your link…"><p className="muted">One moment.</p></Front>
  if (info.kind !== 'reset') return <BadLink message="This is an invite, not a password reset link." />
  return (
    <Front title="Choose a new password" lead={<>For <b>{info.name}</b> ({info.email}) at {info.store}. Other devices will be signed out.</>}>
      <form className="login-box" onSubmit={e => {
        e.preventDefault()
        if (pw !== again) { setError('The two passwords are different.'); return }
        go(async () => { const s = await api.resetPassword(code, pw); navigate('/', { replace: true }); adopt(s) })
      }}>
        <div className="field"><label htmlFor="r-pw">New password</label>
          <input id="r-pw" type="password" required minLength={8} autoComplete="new-password" value={pw} onChange={e => setPw(e.target.value)} />
          <span className="form-note">{PW_NOTE}</span></div>
        <div className="field"><label htmlFor="r-pw2">Type it again</label>
          <input id="r-pw2" type="password" required minLength={8} autoComplete="new-password" value={again} onChange={e => setAgain(e.target.value)} /></div>
        {error && <p className="inline-error" role="alert">{error}</p>}
        <button className="btn btn-primary btn-lg" disabled={busy}>Save and sign in</button>
      </form>
    </Front>
  )
}

/** An invite or reset link opened by someone who is already signed in. */
export function SignedInLink() {
  const { session, signOut } = useAuth()
  return (
    <Front title="You're already signed in" lead={<>You're signed in as <b>{session!.user.name}</b>. Sign out to use this link.</>}>
      <div className="login-box">
        <button className="btn btn-primary btn-lg" onClick={() => signOut()}>Sign out</button>
        <a className="btn btn-lg" href="/">Stay signed in</a>
      </div>
    </Front>
  )
}

/** Change your own password. Other devices are signed out; this one carries on. */
export function PasswordDialog() {
  const { adopt } = useAuth()
  const { close, setToast } = useLane()
  const [f, setF] = useState({ current: '', next: '', again: '' })
  const { busy, error, go, setError } = useBusy()
  return (
    <Dialog title="Change password" onClose={close}>
      <form className="form" onSubmit={e => {
        e.preventDefault()
        if (f.next !== f.again) { setError('The two new passwords are different.'); return }
        go(async () => { adopt(await api.changePassword(f.current, f.next)); close(); setToast('Password changed. Other devices have been signed out') })
      }}>
        <div className="field"><label htmlFor="p-cur">Current password</label>
          <input id="p-cur" type="password" required autoComplete="current-password" value={f.current} onChange={e => setF({ ...f, current: e.target.value })} /></div>
        <div className="field"><label htmlFor="p-new">New password</label>
          <input id="p-new" type="password" required minLength={8} autoComplete="new-password" value={f.next} onChange={e => setF({ ...f, next: e.target.value })} />
          <span className="form-note">{PW_NOTE}</span></div>
        <div className="field"><label htmlFor="p-new2">Type it again</label>
          <input id="p-new2" type="password" required minLength={8} autoComplete="new-password" value={f.again} onChange={e => setF({ ...f, again: e.target.value })} /></div>
        {error && <p className="inline-error" role="alert">{error}</p>}
        <div className="form-actions"><button className="btn btn-primary" disabled={busy}>Change password</button></div>
      </form>
    </Dialog>
  )
}
