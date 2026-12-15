import type { AuditRow, ChatReply, Compare, DemoAccount, Explanation, Health, Invite, LaneState, Learned, LinkInfo, LiveConfig, Me, Notices, PlanPreview, PendingAction, Pulse, Session } from '../types'

/** Called when the server says the session has ended, so the app can show the sign-in page. */
let onSignedOut: (() => void) | null = null
export const setSignedOutHandler = (fn: (() => void) | null) => { onSignedOut = fn }

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(`/api${path}`, { credentials: 'same-origin', ...init })
  } catch {
    throw new Error('The Foresight server is not responding. Check that it is still running.')
  }
  if (res.status === 401 && !path.startsWith('/auth/')) onSignedOut?.()
  if (!res.ok) {
    // a hosting timeout (Vercel stops a request after 60 seconds) comes back as 502 or 504 with no message of ours
    let msg = res.status === 504 || res.status === 502
      ? 'That took too long, so the server stopped waiting for it. Check the screen has updated, then try again.'
      : `The server returned an error (${res.status}).`
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') msg = body.detail
      else if (Array.isArray(body.detail)) msg = body.detail.map((d: { msg: string }) => d.msg).join('; ')
    } catch { /* keep the default message */ }
    throw new Error(msg)
  }
  return res.json() as Promise<T>
}

const json = (method: string, body?: unknown): RequestInit => ({
  method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body),
})

export const api = {
  state: () => call<LaneState>('/state'),
  health: () => call<Health>('/health'),

  me: () => call<Session>('/auth/me'),
  login: (email: string, password: string) => call<Session>('/auth/login', json('POST', { email, password })),
  demoAccounts: () => call<DemoAccount[]>('/auth/demo-accounts'),
  demoLogin: (id: string) => call<Session>(`/auth/demo/${id}`, json('POST')),
  logout: () => call<{ ok: boolean }>('/auth/logout', json('POST')),
  signup: (b: { name: string; email: string; password: string; workshop: string }) => call<Session>('/auth/signup', json('POST', b)),
  linkInfo: (code: string) => call<LinkInfo>(`/auth/link/${encodeURIComponent(code)}`),
  join: (b: { code: string; name: string; email: string; password: string }) => call<Session>('/auth/join', json('POST', b)),
  resetPassword: (code: string, password: string) => call<Session>('/auth/reset', json('POST', { code, password })),
  changePassword: (current: string, next: string) => call<Session>('/auth/password', json('POST', { current, new: next })),

  notifications: () => call<Notices>('/notifications'),
  live: () => call<LiveConfig>('/live'),
  pulse: () => call<Pulse>('/pulse'),
  readNotifications: (ids?: number[]) => call<Notices>('/notifications/read', json('POST', { ids: ids ?? null })),
  handleNotification: (id: number, resolution: 'approved' | 'declined' | 'done') =>
    call<{ state: LaneState; notifications: Notices }>(`/notifications/${id}/handle`, json('POST', { resolution })),

  invites: () => call<Invite[]>('/invites'),
  makeInvite: (b: { role: string; tech_id?: string | null; email?: string | null }) => call<Invite>('/invites', json('POST', b)),
  cancelInvite: (id: string) => call<{ ok: boolean }>(`/invites/${id}`, { method: 'DELETE' }),
  resetLink: (uid: string) => call<{ path: string; expires: number; name: string }>(`/users/${uid}/reset-link`, json('POST')),

  renameStore: (name: string) => call<Session>('/store', json('PATCH', { name })),
  users: () => call<Me[]>('/users'),
  addUser: (u: Record<string, unknown>) => call<Me>('/users', json('POST', u)),
  updateUser: (id: string, u: Record<string, unknown>) => call<Me>(`/users/${id}`, json('PATCH', u)),
  removeUser: (id: string) => call<{ ok: boolean }>(`/users/${id}`, { method: 'DELETE' }),
  audit: () => call<AuditRow[]>('/audit'),
  previewPlan: () => call<PlanPreview>('/replan/preview'),
  moveCar: (job_id: string, tech_id: string) => call<LaneState>('/moves', json('POST', { job_id, tech_id })),
  undoMoves: () => call<LaneState>('/plan/undo-moves', json('POST')),

  improvePlan: () => call<LaneState>('/replan', json('POST')),
  applyFix: (index: number) => call<LaneState>(`/recommendations/${index}/apply`, json('POST')),
  setClock: (to: number) => call<LaneState>('/clock', json('POST', { to })),
  report: (event: Record<string, unknown>) => call<LaneState>('/events', json('POST', event)),
  setAutopilot: (autopilot: boolean) => call<LaneState>('/settings', json('POST', { autopilot })),

  addBooking: (b: Record<string, unknown>) => call<LaneState>('/bookings', json('POST', b)),
  removeBooking: (id: string) => call<LaneState>(`/bookings/${id}`, { method: 'DELETE' }),
  addTechnician: (t: Record<string, unknown>) => call<LaneState>('/technicians', json('POST', t)),
  updateTechnician: (id: string, u: Record<string, unknown>) => call<LaneState>(`/technicians/${id}`, json('PATCH', u)),
  removeTechnician: (id: string) => call<LaneState>(`/technicians/${id}`, { method: 'DELETE' }),

  loadSampleDay: () => call<LaneState>('/day/sample', json('POST')),
  startEmptyDay: () => call<LaneState>('/day/empty', json('POST')),
  uploadDay: (bookings: File, technicians?: File | null) => {
    const fd = new FormData()
    fd.append('bookings', bookings)
    if (technicians) fd.append('technicians', technicians)
    return call<LaneState>('/day/upload', { method: 'POST', body: fd })
  },

  explain: (id: string) => call<Explanation>(`/jobs/${id}/explain`),
  compare: () => call<Compare>('/compare'),
  learned: () => call<Learned>('/learned'),
  chat: (message: string, conversation_id: string | null) => call<ChatReply>('/chat', json('POST', { message, conversation_id })),
  confirmAction: (id: string) => call<{ action: PendingAction; state: LaneState }>(`/assistant/actions/${id}/confirm`, json('POST')),
  rejectAction: (id: string) => call<{ action: PendingAction }>(`/assistant/actions/${id}/reject`, json('POST')),
}
