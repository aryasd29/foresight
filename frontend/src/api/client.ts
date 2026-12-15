import type { AuditRow, ChatReply, Compare, DemoAccount, Explanation, Health, Invite, LaneState, Learned, LinkInfo, LiveConfig, Me, Notices, PlanPreview, PendingAction, Pulse, Session, Store, Technician, WorkshopSummary } from '../types'

/** Called when the server says the session has ended, so the app can show the sign-in page. */
let onSignedOut: (() => void) | null = null
export const setSignedOutHandler = (fn: (() => void) | null) => { onSignedOut = fn }

/** Called when the workshop this screen has open was closed, or isn't in this admin's dealership. */
let onWorkshopGone: (() => void) | null = null
export const setWorkshopGoneHandler = (fn: (() => void) | null) => { onWorkshopGone = fn }

/* The workshop this screen has open. Every request names it, so an admin's action always lands in the workshop they
   are looking at, even with another one open in the next tab. The server ignores it for everyone but admins, who may
   only name their own dealership's workshops. Kept per tab; a new tab starts from the one used last. */
const WORKSHOP = 'foresight-workshop'
const stored = () => { try { return sessionStorage.getItem(WORKSHOP) ?? localStorage.getItem(WORKSHOP) } catch { return null } }
let workshop: string | null = stored()
export const openWorkshopId = () => workshop
export function setWorkshop(id: string) {
  workshop = id
  try { sessionStorage.setItem(WORKSHOP, id); localStorage.setItem(WORKSHOP, id) } catch { /* private mode */ }
}

export class ApiError extends Error {
  constructor(message: string, readonly status = 0) { super(message) }
}

async function call<T>(path: string, init?: RequestInit, at: string | null = workshop): Promise<T> {
  let res: Response
  try {
    res = await fetch(`/api${path}`, { credentials: 'same-origin', ...init, headers: { ...init?.headers, ...(at ? { 'X-Workshop': at } : {}) } })
  } catch {
    throw new ApiError('The Foresight server is not responding. Check that it is still running.')
  }
  if (res.status === 401 && !path.startsWith('/auth/')) onSignedOut?.()
  if (res.status === 410) onWorkshopGone?.()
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
    throw new ApiError(msg, res.status)
  }
  return res.json() as Promise<T>
}

const json = (method: string, body?: unknown): RequestInit => ({
  method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body),
})

export const api = {
  state: () => call<LaneState>('/state'),
  health: () => call<Health>('/health'),

  /** who is signed in, and the workshop this screen has open (or `at`, to open another) */
  me: (at?: string) => call<Session>('/auth/me', undefined, at),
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

  workshops: () => call<WorkshopSummary[]>('/workshops'),
  addWorkshop: (name: string, start: 'sample' | 'empty') => call<Store>('/workshops', json('POST', { name, start })),
  closeWorkshop: (id: string) => call<{ ok: boolean }>(`/workshops/${id}`, { method: 'DELETE' }),
  /** `at`: the workshop to rename, which need not be the open one */
  renameStore: (name: string, at: string) => call<Session>('/store', json('PATCH', { name }), at),
  /** another workshop's technicians, for moving someone there */
  techniciansAt: (id: string) => call<LaneState>('/state', undefined, id).then((s): Technician[] => s.technicians),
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
