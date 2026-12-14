import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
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

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null)
  const [checking, setChecking] = useState(true)
  const [health, setHealth] = useState<Health | null>(null)

  useEffect(() => {
    setSignedOutHandler(() => setSession(null))
    api.me().then(setSession).catch(() => setSession(null)).finally(() => setChecking(false))
    api.health().then(setHealth).catch(() => setHealth(null))
    return () => setSignedOutHandler(null)
  }, [])

  const signIn = useCallback(async (email: string, password: string) => { setSession(await api.login(email, password)) }, [])
  const demoSignIn = useCallback(async (id: string) => { setSession(await api.demoLogin(id)) }, [])
  const signOut = useCallback(async () => { try { await api.logout() } finally { setSession(null) } }, [])
  const can = useCallback((p: Permission) => !!session?.user.permissions.includes(p), [session])

  const adopt = useCallback((s: Session) => setSession(s), [])
  const value = useMemo(() => ({ session, checking, health, can, signIn, demoSignIn, signOut, adopt }),
    [session, checking, health, can, signIn, demoSignIn, signOut, adopt])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
