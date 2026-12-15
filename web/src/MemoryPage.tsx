import { useEffect, useState } from 'react'
import { api, ago, KIND_LABEL } from './api'
import type { Json } from './api'

const show = (v: Json) => (v === null || v === undefined ? '—' : typeof v === 'object' ? JSON.stringify(v) : String(v))

export default function MemoryPage() {
  const [m, setM] = useState<Json | null>(null)
  useEffect(() => { api.memory().then(setM).catch(() => setM({ corrections: [], feedback: [], most_corrected: [] })) }, [])
  if (!m) return <div className="page-pad muted">Loading…</div>
  return (
    <div className="page-pad memory">
      <h1>Memory</h1>
      <p className="muted">What this workspace keeps between visits: RFQs, parts, quote versions, every correction you made to a reading, and your feedback. It lives in one SQLite file next to the app.</p>
      <div className="kpis">
        <div className="kpi"><span>RFQs</span><b>{m.projects}</b></div>
        <div className="kpi"><span>Parts</span><b>{m.parts}</b></div>
        <div className="kpi"><span>Quote versions</span><b>{m.quotes}</b></div>
        <div className="kpi"><span>Corrections</span><b>{m.corrections.length}</b></div>
      </div>
      <div className="mem-grid">
        <section>
          <h2>Fields you correct most</h2>
          <p className="muted small">Where the reader needs a second look. Check these first on new drawings.</p>
          {m.most_corrected.length === 0 && <p className="muted small">No corrections yet. Edit a reading in a part's Reading tab.</p>}
          {m.most_corrected.map(([k, n]: [string, number]) => {
            const [q, ...f] = k.split('.')
            return <div key={k} className="mem-row"><b>{KIND_LABEL[q] || q}</b><span>{f.join('.')}</span><span className="pill">{n}×</span></div>
          })}
          <h2>Recent corrections</h2>
          {m.corrections.slice(0, 30).map((c: Json) => (
            <a key={c.id} className="mem-row" href={c.project_id ? `#/p/${c.project_id}/${c.part_id}` : undefined}>
              <b>{c.part_name || 'deleted part'}</b><span>{KIND_LABEL[c.question] || c.question} · {c.field}</span>
              <span><s>{show(c.model_value)}</s> → <b>{show(c.your_value)}</b></span><span className="muted small">{ago(c.created)}</span>
            </a>
          ))}
        </section>
        <section>
          <h2>Feedback</h2>
          {m.feedback.length === 0 && <p className="muted small">None yet. Use "Report" on a reading, a cross-check or a quote line.</p>}
          {m.feedback.map((f: Json) => (
            <div key={f.id} className="mem-row col">
              <b>{f.topic}</b>
              {f.expected && <span>should be: {f.expected}</span>}
              {f.comment && <span className="muted">{f.comment}</span>}
              <span className="row gap small"><span className="muted">{ago(f.created)}</span><a href={f.issue_url} target="_blank" rel="noreferrer">Open as a GitHub issue</a></span>
            </div>
          ))}
        </section>
      </div>
    </div>
  )
}
