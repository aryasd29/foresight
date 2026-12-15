import { useState } from 'react'

/** A one-time link to copy. The server keeps only a fingerprint of it, so it can't be shown again later. */
export function LinkToSend({ path, children, onDone }: { path: string; children: React.ReactNode; onDone: () => void }) {
  const [copied, setCopied] = useState(false)
  const url = `${window.location.origin}${path}`
  const copy = () => { navigator.clipboard?.writeText(url).then(() => setCopied(true)).catch(() => setCopied(false)) }
  return (
    <div className="form" aria-live="polite">
      <p>{children}</p>
      <div className="copy-link">
        <input readOnly value={url} aria-label="Link" onFocus={e => e.target.select()} />
        <button className="btn btn-primary" onClick={copy}>{copied ? 'Copied' : 'Copy'}</button>
      </div>
      <p className="form-note">Copy it now: it isn't shown again after you close this.</p>
      <div className="form-actions"><button className="btn" onClick={onDone}>Done</button></div>
    </div>
  )
}
