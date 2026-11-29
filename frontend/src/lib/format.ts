/** Time helpers. The API speaks float hours: 8.5 means 8:30 AM. */
export function fmt(h: number | null | undefined): string {
  if (h == null || Number.isNaN(h)) return '—'
  if (h >= 24) return 'tomorrow'
  let hh = Math.floor(h)
  let mm = Math.round((h - hh) * 60)
  if (mm === 60) { hh += 1; mm = 0 }
  const ap = hh >= 12 ? 'PM' : 'AM'
  const h12 = hh > 12 ? hh - 12 : hh
  return `${h12}:${String(mm).padStart(2, '0')} ${ap}`
}

export const pct = (p: number) => `${Math.round(p * 100)}%`

/** float hours -> "HH:MM" for <input type="time"> */
export function toInput(h: number): string {
  let hh = Math.floor(h), mm = Math.round((h - hh) * 60)
  if (mm === 60) { hh += 1; mm = 0 }
  return `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}`
}

export function fromInput(s: string): number {
  const [h, m] = s.split(':').map(Number)
  return h + (m || 0) / 60
}
