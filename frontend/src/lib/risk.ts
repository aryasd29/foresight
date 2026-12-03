import type { Job, JobForecast, LaneState } from '../types'

export type RiskLevel = 'ok' | 'watch' | 'late'

/** Thresholds shared by every screen, so a car is never amber in one place and red in another. */
export const WATCH_AT = 0.15
export const LATE_AT = 0.4
export const ATTENTION_AT = 0.25

export const riskLevel = (p: number): RiskLevel => (p >= LATE_AT ? 'late' : p >= WATCH_AT ? 'watch' : 'ok')
export const riskWord: Record<RiskLevel, string> = { ok: 'On track', watch: 'Some risk', late: 'Likely late' }
/** The legend wording, with the thresholds spelled out, used wherever the three colours appear. */
export const riskRange: Record<RiskLevel, string> = {
  ok: `under ${WATCH_AT * 100}% chance of being late`,
  watch: `${WATCH_AT * 100}–${LATE_AT * 100}% chance`,
  late: `over ${LATE_AT * 100}% chance`,
}

export type Stage = 'booked' | 'waiting_part' | 'in_bay' | 'done' | 'cancelled' | 'no_show'
export const stageWord: Record<Stage, string> = {
  booked: 'Booked', waiting_part: 'Waiting for part', in_bay: 'In the bay', done: 'Finished', cancelled: 'Cancelled', no_show: 'Did not come',
}

export function stageOf(job: Job, clock: number): Stage {
  if (job.status === 'done') return 'done'
  if (job.status === 'in_progress') return 'in_bay'
  if (job.status === 'cancelled') return 'cancelled'
  if (job.status === 'no_show') return 'no_show'
  if (job.part && job.part.eta > clock) return 'waiting_part'
  return 'booked'
}

export interface CarRow { job: Job; forecast: JobForecast | null; techName: string | null; bay: string | null; stage: Stage }

/** Every repair order for today, joined with its forecast and technician. */
export function carRows(state: LaneState): CarRow[] {
  const where = new Map<string, { name: string; bay: string }>()
  for (const t of state.technicians) for (const id of state.plan[t.id] || []) where.set(id, { name: t.name, bay: t.bay })
  return Object.values(state.jobs).map(job => ({
    job, forecast: state.forecast.jobs[job.id] || null,
    techName: where.get(job.id)?.name ?? null, bay: where.get(job.id)?.bay ?? null, stage: stageOf(job, state.clock),
  }))
}
