import { RealtimeClient } from '@supabase/realtime-js'
import { api, openWorkshopId } from '../api/client'
import type { LiveConfig } from '../types'

export type LiveStatus = 'connecting' | 'live' | 'offline'

export interface LiveHandlers {
  /** something may have changed: the day's version and this person's unread count as the server has them now */
  onPulse: (p: { version: number; unread: number }) => void
  onStatus: (s: LiveStatus) => void
  /** this browser's session ended (the next request shows the sign-in page) */
  onSignedOut: () => void
  /** this person's role, bay or workshop changed: the page has to load again */
  onAccountChanged: () => void
}

/**
 * Keep this screen current. The server says how (GET /api/live):
 * - sse: one server that stays running keeps a connection open and sends a message on every change;
 * - supabase: hosted, the server posts "changed" to a Supabase Realtime channel and this screen, listening
 *   there, asks /api/pulse what changed; it also checks now and then in case a message was missed;
 * - poll: hosted without Supabase, this screen asks /api/pulse every few seconds.
 * Returns a function that stops listening.
 */
export function listen(h: LiveHandlers): () => void {
  let stop: () => void = () => {}
  let closed = false
  let retry: ReturnType<typeof setTimeout> | undefined
  const begin = () => {
    api.live()
      .then(cfg => { if (!closed) stop = cfg.mode === 'sse' ? viaStream(h) : viaPulse(cfg, h) })
      .catch(() => {
        // a 401 shows the sign-in page by itself; anything else: try again shortly
        if (!closed) { h.onStatus('offline'); retry = setTimeout(begin, 5000) }
      })
  }
  begin()
  return () => { closed = true; if (retry) clearTimeout(retry); stop() }
}

function viaStream(h: LiveHandlers): () => void {
  let es: EventSource | null = null
  let retry: ReturnType<typeof setTimeout> | undefined
  let closed = false
  const connect = () => {
    const at = openWorkshopId()  // this connection can't carry the header the other requests do
    es = new EventSource(`/api/stream${at ? `?workshop=${encodeURIComponent(at)}` : ''}`)
    es.onopen = () => h.onStatus('live')
    es.onmessage = ev => {
      h.onStatus('live')
      try { h.onPulse(JSON.parse(ev.data) as { version: number; unread: number }) } catch { /* a malformed message: the next one will do */ }
    }
    es.addEventListener('signout', () => { es?.close(); h.onSignedOut() })
    es.addEventListener('account', () => { es?.close(); h.onAccountChanged() })
    es.onerror = () => {
      h.onStatus('offline')
      // the browser retries by itself unless the server refused the connection outright
      if (es?.readyState === EventSource.CLOSED && !closed) {
        retry = setTimeout(() => { api.pulse().then(p => { h.onPulse(p); connect() }).catch(() => { /* a 401 shows the sign-in page */ }) }, 5000)
      }
    }
  }
  connect()
  return () => { closed = true; es?.close(); if (retry) clearTimeout(retry) }
}

function viaPulse(cfg: Exclude<LiveConfig, { mode: 'sse' }>, h: LiveHandlers): () => void {
  let account: string | null = null
  let inFlight = false
  let again = false
  let closed = false
  let listening = cfg.mode === 'poll'

  // several messages in a burst become one or two checks, never overlapping ones
  const check = () => {
    if (closed) return
    if (inFlight) { again = true; return }
    inFlight = true
    api.pulse()
      .then(p => {
        if (closed) return
        if (account !== null && p.account !== account) { closed = true; h.onAccountChanged(); return }
        account = p.account
        if (listening) h.onStatus('live')
        h.onPulse(p)
      })
      .catch(() => { if (!closed) h.onStatus('offline') })  // a 401 shows the sign-in page by itself
      .finally(() => { inFlight = false; if (again) { again = false; check() } })
  }

  let client: RealtimeClient | null = null
  if (cfg.mode === 'supabase') {
    client = new RealtimeClient(`${cfg.url.replace(/^http/, 'ws')}/realtime/v1`, { params: { apikey: cfg.key } })
    const channel = client.channel(cfg.channel, { config: { broadcast: { self: false } } })
    channel.on('broadcast', { event: 'changed' }, () => check())
    channel.subscribe(status => {
      if (closed) return
      if (status === 'SUBSCRIBED') { listening = true; check() }  // catch up on anything missed while connecting
      else { listening = false; h.onStatus('offline') }
    })
  }

  check()
  const timer = setInterval(() => { if (!document.hidden) check() }, cfg.every * 1000)
  const onVisible = () => { if (!document.hidden) check() }
  document.addEventListener('visibilitychange', onVisible)
  return () => {
    closed = true
    clearInterval(timer)
    document.removeEventListener('visibilitychange', onVisible)
    if (client) { client.removeAllChannels().catch(() => {}); client.disconnect() }
  }
}
