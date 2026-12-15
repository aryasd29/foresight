import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, setSignedOutHandler } from '../api/client'
import type { Health, Permission, Session } from '../types'

interface AuthValue {
  session: Session | null
  /** true until the first "am I signed in?" check finishes */
  checking: boolean
  health: Health | null
  can: (p: Permission) => boolean
  signIn: (email: string, password: string) => Promise<void>
  demoSignIn: (id: string) => Promise<void>
  signOut: () => Promise<void>
  /** take a session the server just issued (sign-up, invite, reset link, password change) */
  adopt: (s: Session) => void
}

const Ctx = createContext<AuthValue | null>(null)

export function useAuth(): AuthValue {
  const v = useContext(Ctx)
  if (!v) throw new Error('useAuth must be used inside <AuthProvider>')
  return v
}

/* As on any website, a browser is signed in as one person at a time, in every tab: the sign-in cookie is
   shared. When it changes in one tab, the others hear about it on this channel straight away, so no tab
   keeps showing (and acting for) the person who was signed in before. */
type SessionMsg = { uid: string | null; name?: string }
const channel = typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel('foresight-session') : null
const announce = (s: Session | null) => channel?.postMessage({ uid: s?.user.id ?? null, name: s?.user.name } satisfies SessionMsg)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null)
  const [checking, setChecking] = useState(true)
  const [health, setHealth] = useState<Health | null>(null)
  // set when another tab signed this browser in as someone else
  const [switched, setSwitched] = useState<string | null>(null)
  const current = useRef<string | null>(null)
  current.current = session?.user.id ?? null

  useEffect(() => {
    setSignedOutHandler(() => setSession(null))
    api.me().then(setSession).catch(() => setSession(null)).finally(() => setChecking(false))
    api.health().then(setHealth).catch(() => setHealth(null))
    return () => setSignedOutHandler(null)
  }, [])

  useEffect(() => {
    // what the browser is signed in as now, compared with what this tab shows
    const follow = (uid: string | null, name?: string) => {
      if (uid === current.current) return
      if (uid === null) { setSwitched(null); setSession(null); return }  // signed out elsewhere: show sign-in
      if (current.current === null) { api.me().then(setSession).catch(() => {}); return }  // signed in elsewhere
      setSwitched(name ?? 'someone else')
    }
    const onMessage = (e: MessageEvent<SessionMsg>) => follow(e.data.uid, e.data.name)
    // a backstop for changes the channel can't report (another browser window that's closed, an expired session)
    const recheck = () => {
      if (document.visibilityState !== 'visible' || current.current === null) return
      fetch('/api/auth/me', { credentials: 'same-origin' }).then(async res => {
        if (res.status === 401) follow(null)  // signed out; a network hiccup changes nothing
        else if (res.ok) {
          const s = await res.json() as Session
          follow(s.user.id, s.user.name)
          // the same person, but the workshop was renamed on another screen: show the new name
          if (s.user.id === current.current) setSession(prev => (prev && prev.store.name !== s.store.name ? s : prev))
        }
      }).catch(() => { /* offline for a moment: the live connection reconnects by itself */ })
    }
    channel?.addEventListener('message', onMessage)
    document.addEventListener('visibilitychange', recheck)
    window.addEventListener('focus', recheck)
    return () => {
      channel?.removeEventListener('message', onMessage)
      document.removeEventListener('visibilitychange', recheck)
      window.removeEventListener('focus', recheck)
    }
  }, [])

  const take = useCallback((s: Session) => { setSwitched(null); setSession(s); announce(s) }, [])
  const signIn = useCallback(async (email: string, password: string) => { take(await api.login(email, password)) }, [take])
  const demoSignIn = useCallback(async (id: string) => { take(await api.demoLogin(id)) }, [take])
  const signOut = useCallback(async () => { try { await api.logout() } finally { setSession(null); announce(null) } }, [])
  const can = useCallback((p: Permission) => !!session?.user.permissions.includes(p), [session])

  const adopt = take
  const value = useMemo(() => ({ session, checking, health, can, signIn, demoSignIn, signOut, adopt }),
    [session, checking, health, can, signIn, demoSignIn, signOut, adopt])
  return (
    <Ctx.Provider value={value}>
      {children}
      {switched && session && <SwitchedAccount from={session.user.name} to={switched} />}
    </Ctx.Provider>
  )
}

/** Covers the page when another tab signed this browser in as someone else. There's no way to carry on as the
 *  old person here: their session has ended. */
function SwitchedAccount({ from, to }: { from: string; to: string }) {
  return (
    <div className="scrim scrim-center">
      <div className="dialog" role="alertdialog" aria-modal="true" aria-labelledby="switched-title" aria-describedby="switched-text">
        <header className="overlay-head"><h2 id="switched-title">You're now signed in as {to}</h2></header>
        <div className="overlay-body">
          <p id="switched-text">
            Someone signed in as {to} in another tab, so {from} was signed out of this browser. A browser is signed in
            as one person at a time, in every tab. To show two people side by side, open the second one in a private
            window or on another device.
          </p>
          <div><button className="btn btn-primary" autoFocus onClick={() => window.location.reload()}>Continue as {to}</button></div>
        </div>
      </div>
    </div>
  )
}
