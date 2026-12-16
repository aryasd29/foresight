import { Fragment, type ReactNode } from 'react'

/** Tiny renderer for the assistant's replies: paragraphs, headings, tables, bullet/numbered lists, **bold**, *italic* or _italic_. */
function inline(text: string): ReactNode[] {
  const out: ReactNode[] = []
  const re = /(\*\*[^*]+\*\*|\*[^*\s](?:[^*]*[^*\s])?\*|_[^_]+_)/g
  let last = 0
  let m: RegExpExecArray | null
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index))
    const t = m[0]
    out.push(t.startsWith('**') ? <b key={m.index}>{t.slice(2, -2)}</b> : <i key={m.index}>{t.slice(1, -1)}</i>)
    last = m.index + t.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

/** The cells of a table row such as `| Creta | 60% |`. The outer bars are optional. */
const cells = (line: string) => line.replace(/^\||\|$/g, '').split('|').map(c => c.trim())
/** The line under a table's header, such as `|---|:--:|`. */
const isRule = (line: string | undefined) => !!line && line.includes('|') && /^[\s|:-]+$/.test(line) && line.includes('-')

export function Markdown({ text }: { text: string }) {
  const blocks: ReactNode[] = []
  let list: { ordered: boolean; items: string[] } | null = null
  const flush = () => {
    if (!list) return
    const items = list.items.map((it, i) => <li key={i}>{inline(it)}</li>)
    blocks.push(list.ordered ? <ol key={blocks.length}>{items}</ol> : <ul key={blocks.length}>{items}</ul>)
    list = null
  }
  const lines = text.split('\n').map(l => l.trim())
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    if (line.includes('|') && isRule(lines[i + 1])) {
      flush()
      const head = cells(line)
      const rows: string[][] = []
      for (i += 2; i < lines.length && lines[i].includes('|'); i++) rows.push(cells(lines[i]))
      i--
      blocks.push(
        <div className="bubble-table" key={blocks.length}>
          <table>
            <thead><tr>{head.map((c, k) => <th key={k}>{inline(c)}</th>)}</tr></thead>
            <tbody>{rows.map((r, n) => <tr key={n}>{head.map((_, k) => <td key={k}>{inline(r[k] ?? '')}</td>)}</tr>)}</tbody>
          </table>
        </div>)
      continue
    }
    const title = line.match(/^#{1,6}\s+(.*)$/)
    if (title) { flush(); blocks.push(<p key={blocks.length}><b>{inline(title[1].replace(/\*\*/g, ''))}</b></p>); continue }
    if (/^(-{3,}|\*{3,})$/.test(line)) { flush(); continue }  // a divider: the spacing already separates the parts
    const bullet = line.match(/^[-*•]\s+(.*)$/)
    const num = line.match(/^\d+[.)]\s+(.*)$/)
    if (bullet || num) {
      const ordered = !!num
      if (!list || list.ordered !== ordered) { flush(); list = { ordered, items: [] } }
      list.items.push((bullet || num)![1])
      continue
    }
    flush()
    if (line) blocks.push(<p key={blocks.length}>{inline(line)}</p>)
  }
  flush()
  return <Fragment>{blocks}</Fragment>
}
