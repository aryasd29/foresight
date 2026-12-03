import { useId, type ReactNode } from 'react'

/** A term with a dotted underline that explains itself on hover, focus or tap. */
export function Term({ children, tip, align = 'start' }: { children: ReactNode; tip: ReactNode; align?: 'start' | 'end' }) {
  const id = useId()
  return (
    <span className={`tip tip-${align}`}>
      <button type="button" className="term" aria-describedby={id} onClick={e => e.stopPropagation()}>{children}</button>
      {/* hidden from the reading order, still read as the term's description */}
      <span role="tooltip" id={id} className="tip-body" aria-hidden="true">{tip}</span>
    </span>
  )
}
