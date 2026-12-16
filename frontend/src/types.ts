export type JobStatus = 'scheduled' | 'in_progress' | 'done' | 'cancelled' | 'no_show'

export interface Part { name: string; vendor: string; eta: number; source: 'vendor' | 'sister'; sister_available: boolean; confirmed: boolean }
export interface Job {
  id: string; ro_number: string; car: string; customer: string; type: string; label: string
  book_hours: number; appointment: number; promised: number; part: Part | null
  urgent: boolean; arrived: boolean; status: JobStatus; extra_hours: number; notified: boolean
}
export interface Technician { id: string; name: string; bay: string; ev_certified: boolean; shift_start: number; shift_end: number }
export interface JobForecast { tech: string; p_late: number; p_no_show: number; p50: number; p80: number; plan_start: number; plan_end: number }
export interface Forecast { jobs: Record<string, JobForecast>; expected_late: number; expected_blocked_hours: number; p_all_on_time: number; idle: Record<string, number[]>; runs: number }
export interface Recommendation {
  action: { kind: 'move' | 'transfer'; job_id: string; from_tech: string | null; to_tech: string | null; position: number | null }
  gain: number; risk_before: number; risk_after: number; late_reduction: number; blocked_reduction: number
  title: string; why: string; car: string
}
export interface LogEntry { time: number; agent: 'Forecast' | 'Dispatch' | 'Parts' | 'Customer' | 'Event' | 'Manager' | 'Technician'; text: string; job_ids: string[]; by?: string | null }
export interface JobType { label: string; noun: string; book_hours: number; needs_ev?: boolean }
export interface LaneState {
  clock: number; autopilot: boolean; technicians: Technician[]; jobs: Record<string, Job>
  plan: Record<string, string[]>; forecast: Forecast
  kpis: { at_risk: number; scheduled: number; expected_late: number; blocked_hours: number; p_all_on_time: number }
  recommendations: Recommendation[]; log: LogEntry[]; job_types: Record<string, JobType>; sister_store: string; events: number
  /** cars a manager moved by hand since Foresight last planned the day; undoing puts them back */
  hand_moves: { job_id: string; car: string }[]
  /** changes with every change to the day, so open screens know to fetch it again */
  version: number
  suppliers: string[]
  /** where today's bookings came from: the made-up sample day, an empty day, or the workshop's own upload */
  day_kind: 'sample' | 'empty' | 'upload'
}
export interface Explanation {
  job_id: string; car?: string; customer?: string; type?: string; bay?: string; technician?: string
  promised?: number; p50?: number; p80?: number; p_late?: number; status?: JobStatus
  factors: string[]; decisions: string[]; customer_notified?: boolean; summary?: string
}
export interface CompareRow { label: string; without: number; with: number; unit: string; better: 'lower' | 'higher' }
export interface Compare { rows: CompareRow[]; events: number; jobs: Record<string, { with: number; without: number | null }> }
export interface Learned {
  counts: Record<string, number>
  fingerprint: Record<string, Record<string, { mean: number; p90: number; n: number } | null>>
  suppliers: Record<string, { on_time: number; median: number; p90: number; n: number }>
  no_show: { before_930: number; after_930: number }
}
export interface ToolTrace { name: string; ok: boolean; error?: string | null }
export interface PendingAction { id: string; kind: string; summary: string; status: 'pending' | 'applied' | 'rejected' | 'expired' | 'failed'; detail?: string | null }
export interface ChatMessage { role: 'user' | 'assistant'; content: string; source?: string; note?: string; tools?: ToolTrace[]; actions?: PendingAction[] }
export interface ChatReply { reply: string; source: string; status: string; note?: string; tools: ToolTrace[]; pending_actions: PendingAction[]; conversation_id: string; model: string }

export type Role = 'admin' | 'manager' | 'technician' | 'viewer'
/** `view_all`: the whole workshop. Without it (technicians) the server sends only the person's own bay. */
export type Permission = 'view' | 'view_all' | 'ask' | 'simulate' | 'plan' | 'setup' | 'report_own' | 'users' | 'dealership'
export interface Me { id: string; name: string; email: string; role: Role; role_label: string; store_id: string; tech_id: string | null; permissions: Permission[] }
/** `demo`: one of the built-in demo workshops (Bengaluru North, Whitefield), which keep their names */
export interface Store { id: string; name: string; demo: boolean }
/** `store`: the workshop this screen has open. `workshops`: for an admin, every workshop of the dealership; otherwise empty */
export interface Session { user: Me; store: Store; workshops: { id: string; name: string }[] }
/** One workshop on the Dealership page: its day in a few numbers, and who runs it */
export interface WorkshopSummary extends Store {
  clock: number; day_kind: LaneState['day_kind']; bays: number; cars: number; at_risk: number; scheduled: number
  expected_late: number; blocked_hours: number; p_all_on_time: number; managers: string[]; technicians: number; people: number
}
/** `needs_password`: the demo admin, when the server has FORESIGHT_ADMIN_PASSWORD set */
export interface DemoAccount { id: string; name: string; email: string; role: Role; role_label: string; store: string; needs_password: boolean }
export interface Health { ok: boolean; llm: boolean; provider: string; model: string; demo_login: boolean; signup: boolean }
export interface AuditRow { at: number; store: string; user: string | null; action: string; detail: string }

export type ReportKind = 'part_delay' | 'part_arrived' | 'walk_in' | 'cancellation' | 'no_show' | 'job_overrun' | 'tech_leaves'
  | 'part_needed' | 'extra_work' | 'job_start' | 'job_done' | 'message'

export interface Notice {
  id: number; at: number; clock: number; to: string; kind: string; title: string; text: string; job_ids: string[]
  by: string | null; by_tech: string | null; action: 'approve_extra' | 'acknowledge' | null; data: Record<string, unknown>
  handled_by: string | null; handled_at: number | null; resolution: 'approved' | 'declined' | 'done' | null; read: boolean
}
export interface Notices { items: Notice[]; unread: number }

/** How this screen hears about changes (see the server's live.py). */
export type LiveConfig =
  | { mode: 'sse' }
  | { mode: 'poll'; every: number }
  | { mode: 'supabase'; url: string; key: string; channel: string; every: number }

/** What a screen checks when it hears that something changed. */
export interface Pulse { version: number; unread: number; account: string }
export interface LinkInfo { kind: 'invite' | 'reset'; store: string; role: Role | null; role_label: string | null; email: string | null; bay?: string | null; name?: string }
export interface Invite { id: string; role: Role; role_label: string; tech_id: string | null; email: string | null; created_by: string | null; expires: number; path?: string }

export interface PlanNumbers { expected_late: number; p_all_on_time: number; blocked_hours: number }
export interface PlanPreview { changes: string[]; before: PlanNumbers; after: PlanNumbers }
