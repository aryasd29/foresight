/** The Foresight mark: a gauge with its needle. */
export function Logo({ size = 30 }: { size?: number }) {
  return (
    <svg className="logo" width={size} height={size} viewBox="0 0 40 40" aria-hidden="true">
      <circle cx="20" cy="20" r="17" fill="none" stroke="var(--logo-ring)" strokeWidth="3" />
      <path d="M5.3 25A16 16 0 0 1 30 7.6" fill="none" stroke="var(--logo-arc)" strokeWidth="3" strokeLinecap="round" />
      <path className="logo-needle" d="M20 20l7-8" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
      <circle cx="20" cy="20" r="2.6" fill="currentColor" />
    </svg>
  )
}
