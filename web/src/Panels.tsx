import { useEffect, useMemo, useState } from 'react'
import { api, ago, money, KIND_LABEL } from './api'
import type { Analysis, Info, Json, Op, Part, Project, QuoteRow } from './api'
import type { Feature } from './features'
import { opCost } from './features'
import type { QuoteSettings } from './Workspace'

export interface FeedbackDraft { topic: string; field?: string; model_value?: Json; expected?: string; comment?: string }

const STATUS_TONE: Record<string, string> = {
  confirmed: 'good', 'on sheet': 'good', corrected: 'warn', ambiguous: 'warn', unverified: 'warn',
  'not printed': 'bad', 'possibly missed': 'warn', 'dropped as a dimension': 'warn', 'reply cut off': 'warn',
}
const show = (v: Json) => (v === null || v === undefined ? '—' : typeof v === 'object' ? JSON.stringify(v) : String(v))

// ------------------------------------------------------------------------------------------------ overview

export function OverviewPanel({ part, an, features, qty, info, reading, onRead, onRebuild, onTab, onPick, selFeature, onDelete, onRename, onAddFiles }: {
  part: Part; an: Analysis | null; features: Feature[]; qty: number; info: Info | null
  reading: { kind: string; done: number; total: number } | null
  onRead: () => void; onRebuild: () => void; onTab: (t: 'read' | 'check' | 'quote') => void; onPick: (k: string | null) => void
  selFeature: string | null; onDelete: () => void; onRename: (n: string) => void; onAddFiles: (f: File[]) => void
}) {
  const est = an?.estimate
  const br = est?.breaks?.find((b: Json) => b.qty === qty) || est?.breaks?.[0]
  const f = part.model?.features
  const issues = an ? an.agreement.filter((g) => g.status !== 'agrees').length : 0
  const asks = an ? an.checks.filter((c) => c.level !== 'check').length : 0
  const hasReading = !!part.reading
  return (
    <div className="panel">
      <input className="part-name" defaultValue={part.name} key={part.name} onBlur={(e) => e.target.value !== part.name && onRename(e.target.value)} aria-label="Part name" />
      <div className="files">
        <span className={`file-chip ${part.files.model ? '' : 'missing'}`}>
          {part.files.model ? <>3D <b>{part.files.model}</b>{part.model?.source === 'rebuilt' ? ' (rebuilt from the drawing)' : ''}</> : 'No 3D model'}
        </span>
        <span className={`file-chip ${part.files.drawing ? '' : 'missing'}`}>
          {part.files.drawing ? <>2D <b>{part.files.drawing}</b>{part.files.pages && part.files.pages > 1 ? ` · ${part.files.pages} pages` : ''}</> : 'No drawing'}
        </span>
        <label className="chip">+ file<input type="file" hidden multiple accept=".step,.stp,.stl,.pdf,.png,.jpg,.jpeg" onChange={(e) => onAddFiles(Array.from(e.target.files || []))} /></label>
      </div>

      {br ? (
        <div className="kpis">
          <div className="kpi big"><span>Unit price at {br.qty}</span><b>{money(br.unit, est.currency)}</b><small>{money(br.total, est.currency)} for the lot · {br.hours} h</small></div>
          <div className="kpi"><span>Cycle</span><b>{est.cycle_min} min</b><small>setup {est.setup_min} min</small></div>
          <div className="kpi"><span>Stock</span><b>{est.stock.size}</b><small>{est.stock.material || est.stock.class} · {est.stock.mass_kg} kg</small></div>
        </div>
      ) : est?.missing ? <div className="note warn">{est.missing.join(' ')}</div> : null}

      <div className="next-steps">
        {!hasReading && part.files.drawing && (
          <div className="step-card">
            <b>Read the drawing</b>
            <span>Six questions to the drawing model ({info?.reader.label}). About 10 s each once it is warm.</span>
            {info?.reader.privacy && <span className="muted small">{info.reader.privacy}</span>}
            <button className="btn small primary" disabled={!!reading || info?.reader.kind === 'none'} onClick={onRead}>
              {reading ? `Reading ${KIND_LABEL[reading.kind]} (${reading.done + 1}/${reading.total})…` : 'Read all six'}
            </button>
          </div>
        )}
        {hasReading && part.reading?.recorded && (
          <div className="note">Reading recorded earlier by <b>{part.reading.reader?.model || 'the model'}</b> ({part.reading.reader?.date}). Mistakes are left in on purpose: see the cross-check.</div>
        )}
        {!part.model && hasReading && (
          <div className="step-card">
            <b>No 3D model: build one</b>
            <span>Turned parts are rebuilt exactly from the profile; blocks get their size and every hole group.</span>
            <button className="btn small primary" onClick={onRebuild}>Build 3D from the drawing</button>
          </div>
        )}
        {part.model && !part.files.drawing && (
          <div className="step-card">
            <b>Add the drawing</b>
            <span>Threads, fits, tolerances, material and finish are only on the drawing. Without it, holes are quoted as plain drilled holes.</span>
          </div>
        )}
        {an && (issues > 0 || asks > 0) && (
          <button className="step-card warn" onClick={() => onTab('check')}>
            <b>{issues} disagreement{issues === 1 ? '' : 's'} between drawing and model, {asks} question{asks === 1 ? '' : 's'} for the customer</b>
            <span>Settle these before sending the quote →</span>
          </button>
        )}
      </div>

      {f && (
        <div className="facts">
          <h4>Measured on the 3D model</h4>
          <dl>
            <dt>Type</dt><dd>{f.part_type || 'mesh only'}</dd>
            <dt>Envelope</dt><dd>{f.bbox.size.map((x) => +x.toFixed(2)).join(' × ')} mm</dd>
            <dt>Volume</dt><dd>{(f.volume_mm3 / 1000).toFixed(2)} cm³</dd>
            <dt>Area</dt><dd>{(f.area_mm2 / 100).toFixed(1)} cm²</dd>
            {f.faces !== undefined && <><dt>Faces</dt><dd>{f.faces} ({Object.entries(f.face_types || {}).map(([k, v]) => `${v} ${k}`).join(', ')})</dd></>}
            {f.holes && <><dt>Holes</dt><dd>{f.holes.reduce((a: number, h: Json) => a + h.count, 0)} in {f.holes.length} group{f.holes.length === 1 ? '' : 's'}</dd></>}
            {f.pockets && f.pockets.length > 0 && <><dt>Pockets</dt><dd>{f.pockets.length}</dd></>}
          </dl>
          {part.model?.notes?.map((n, i) => <p key={i} className="note small">{n}</p>)}
        </div>
      )}

      {features.length > 0 && (
        <div className="feature-list">
          <h4>Features <span className="muted small">click to find them on the part and the drawing</span></h4>
          {features.filter((x) => x.kind !== 'stock').map((x) => (
            <button key={x.key} className={`feature-row ${selFeature === x.key ? 'on' : ''}`} onClick={() => onPick(selFeature === x.key ? null : x.key)}>
              <span className="fr-label">{x.label}</span>
              <span className="fr-detail">{x.detail}</span>
              {x.status && x.status !== 'agrees' && <span className={`pill ${x.status.replace(' ', '-')}`}>{x.status}</span>}
              <span className="fr-cost">{x.cost ? money(x.cost, est?.currency) : ''}</span>
            </button>
          ))}
        </div>
      )}
      <button className="link danger small" onClick={onDelete}>Delete this part</button>
    </div>
  )
}

// ------------------------------------------------------------------------------------------------- reading

export function ReadPanel({ part, info, reading, onRead, onEdit, onFocusText, onFeedback }: {
  part: Part; info: Info | null; reading: { kind: string; done: number; total: number } | null
  onRead: (kinds?: string[]) => void; onEdit: (kind: string, ans: Json, revert?: boolean) => void
  onFocusText: (t: string) => void; onFeedback: (d: FeedbackDraft) => void
}) {
  const [editing, setEditing] = useState<string | null>(null)
  const [text, setText] = useState('')
  const r = part.reading
  const kinds = info?.kinds || Object.keys(KIND_LABEL)
  if (!part.files.drawing) return <div className="panel"><p className="muted">Add a drawing (PDF or image) to read it.</p></div>
  return (
    <div className="panel">
      <div className="row between">
        <div>
          <b>{r ? (r.recorded ? 'Recorded reading' : 'Reading') : 'Not read yet'}</b>
          <div className="muted small">{r ? `${r.reader?.model || r.reader || ''} · ${r.text_source === 'pdf' ? 'checked against the PDF text' : 'image only, not checked'}` : info?.reader.label}</div>
        </div>
        <button className="btn small" disabled={!!reading || info?.reader.kind === 'none'} onClick={() => onRead()}>
          {reading ? `${KIND_LABEL[reading.kind]} ${reading.done + 1}/${reading.total}…` : r ? 'Read all again' : 'Read all six'}
        </button>
      </div>
      {r?.status_counts && (
        <div className="status-counts">
          {Object.entries(r.status_counts as Record<string, number>).map(([k, v]) => <span key={k} className={`pill ${STATUS_TONE[k] || ''}`}>{v} {k}</span>)}
        </div>
      )}
      {kinds.map((k) => {
        const ans = part.answers?.[k]
        const det = r?.details?.[k]
        const edited = part.edits && k in part.edits
        const items: Json[] = det?.items || []
        const st = (field: Json) => items.find((it) => String(it.field) === String(field))
        return (
          <div key={k} className="read-card">
            <div className="rc-head">
              <b>{KIND_LABEL[k]}</b>
              {edited && <span className="pill warn">edited by you</span>}
              {part.memory_hints?.[k] && !edited && (
                <span className="pill memo" title="From your corrections on other parts">
                  you corrected {Object.entries(part.memory_hints[k]).sort((a, b) => b[1] - a[1]).slice(0, 2).map(([f, n]) => `${f.replace(/_/g, ' ')} ${n}×`).join(', ')} before
                </span>
              )}
              {reading?.kind === k && <span className="pill live"><span className="spinner" /> reading…</span>}
              {det?.seconds !== undefined && reading?.kind !== k && <span className="muted small">{det.seconds}s</span>}
              {det?.fallback && <span className="muted small" title="The reader was busy, so an earlier reading of this same sheet stands in. Re-read to try again.">earlier reading</span>}
              <span className="grow" />
              <button className="link small" onClick={() => { setEditing(editing === k ? null : k); setText(JSON.stringify(ans ?? null, null, 1)) }}>{editing === k ? 'Close' : 'Edit'}</button>
              {edited && <button className="link small" onClick={() => onEdit(k, null, true)}>Undo edit</button>}
              <button className="link small" disabled={!!reading || info?.reader.kind === 'none'} onClick={() => onRead([k])}>Re-read</button>
              <button className="link small" onClick={() => onFeedback({ topic: `Reading: ${KIND_LABEL[k]}`, field: k, model_value: det?.model_answer ?? ans })}>Report</button>
            </div>
            {editing === k ? (
              <div className="rc-edit">
                <textarea rows={Math.min(16, text.split('\n').length + 1)} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} />
                <div className="row gap">
                  <button className="btn small primary" onClick={() => { try { onEdit(k, JSON.parse(text)); setEditing(null) } catch { alert('That is not valid JSON.') } }}>Save correction</button>
                  <span className="muted small">Your correction is used everywhere and remembered; the model's answer is kept.</span>
                </div>
              </div>
            ) : ans === undefined ? <p className="muted small">Not read.</p> : <AnswerView kind={k} ans={ans} st={st} onFocusText={onFocusText} />}
            {!edited && items.filter((it) => it.status === 'corrected').map((it, i) => (
              <p key={i} className="small"><b>Corrected from the sheet:</b> the model wrote “{String(it.model)}”, the PDF prints “{String(it.sheet)}”</p>
            ))}
            {det?.cut_off && !edited && <p className="small warn-text">The model repeated itself and its reply was cut off: check this list against the sheet.</p>}
            {det?.dropped?.length > 0 && !edited && <p className="small muted">Plain dimensions left out of the callouts: {det.dropped.join(', ')}</p>}
            {det?.missed?.length > 0 && <p className="small warn-text">Possibly missed on the sheet: {det.missed.join(', ')}</p>}
          </div>
        )
      })}
    </div>
  )
}

function AnswerView({ kind, ans, st, onFocusText }: { kind: string; ans: Json; st: (f: Json) => Json; onFocusText: (t: string) => void }) {
  if (ans === null) return <p className="muted small">The model answered null.</p>
  if (kind === 'read_dims' || kind === 'read_callouts') {
    return (
      <div className="chips">
        {(ans as Json[]).map((v, i) => {
          const s = st(i)
          return <button key={i} className={`vchip ${STATUS_TONE[s?.status] || ''}`} title={s ? `${s.status}${s.sheet && s.sheet !== v ? ` (sheet: ${s.sheet})` : ''}` : ''} onClick={() => onFocusText(s?.sheet || v)}>{String(v)}</button>
        })}
      </div>
    )
  }
  if (kind === 'extract_holes') {
    const rows = (ans as Json[]) || []
    return (
      <table className="mini">
        <thead><tr><th>#</th><th>Kind</th><th>Size</th><th>Depth</th><th>Extra</th></tr></thead>
        <tbody>{rows.map((h, i) => (
          <tr key={i} onClick={() => onFocusText(h.thread || `Ø${h.dia}`)}>
            <td>{h.count}×</td><td>{h.kind}</td><td>{h.thread || `Ø${h.dia}`}</td><td>{show(h.depth)}</td>
            <td>{[h.fit, h.cbore_dia && `⌴Ø${h.cbore_dia}`, h.csk_dia && `⌵Ø${h.csk_dia}`, h.pcd && `PCD Ø${h.pcd}`].filter(Boolean).join(' ')}</td>
          </tr>))}</tbody>
      </table>
    )
  }
  if (kind === 'extract_profile') {
    return (
      <>
        <table className="mini">
          <thead><tr><th>Ø</th><th>Length</th><th>Tol</th></tr></thead>
          <tbody>{(ans.segments || []).map((s: Json, i: number) => <tr key={i} onClick={() => onFocusText(`Ø${s.dia}`)}><td>Ø{s.dia}</td><td>{s.length}</td><td>{show(s.tol)}</td></tr>)}</tbody>
        </table>
        <p className="small">Thread {show(ans.thread?.size)} · groove {ans.groove ? `Ø${ans.groove.dia} × ${ans.groove.width}` : '—'} · cross hole {ans.cross_hole ? `Ø${ans.cross_hole.dia}` : '—'}</p>
      </>
    )
  }
  return (
    <dl className="fields">
      {Object.entries(ans as Record<string, Json>).map(([f, v]) => {
        const s = st(f)
        return (
          <div key={f} className="field" onClick={() => typeof v === 'string' && onFocusText(s?.sheet || v)}>
            <dt>{f.replace(/_/g, ' ')}</dt>
            <dd>{show(v)}{s && <span className={`dot-status ${STATUS_TONE[s.status] || ''}`} title={s.status + (s.sheet && s.sheet !== v ? ` (sheet: ${s.sheet})` : '')} />}</dd>
          </div>
        )
      })}
    </dl>
  )
}

// --------------------------------------------------------------------------------------------- cross-check

export function CheckPanel({ an, onFaces, onFeedback, features, onPick }: {
  an: Analysis | null; onFaces: (faces: number[], on: boolean) => void; onFeedback: (d: FeedbackDraft) => void
  features: Feature[]; onPick: (k: string | null) => void
}) {
  if (!an) return <div className="panel muted">Working…</div>
  const order = ['differs', 'drawing only', 'model only', 'agrees']
  const ag = [...an.agreement].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status))
  const featOf = (faces: number[]) => features.find((f) => f.faces.some((x) => faces.includes(x)) && f.kind !== 'stock')
  return (
    <div className="panel">
      <h4>Drawing vs 3D model</h4>
      {ag.length === 0 && (an as Json).rebuilt && <p className="note small">This 3D model was rebuilt from the reading, so there is nothing independent to check the reading against. Add the customer's STEP file to cross-check them.</p>}
      {ag.length === 0 && !(an as Json).rebuilt && <p className="muted small">Needs both a reading and a 3D model.</p>}
      {ag.map((g, i) => (
        <div key={i} className={`agree-row ${g.status.replace(' ', '-')}`} onMouseEnter={() => g.faces.length && onFaces(g.faces, true)} onMouseLeave={() => onFaces([], false)}
          onClick={() => { const f = featOf(g.faces); if (f) onPick(f.key) }}>
          <span className={`pill ${g.status.replace(' ', '-')}`}>{g.status}</span>
          <div className="ar-body">
            <b>{g.topic}</b>
            {g.note && <span>{g.note}</span>}
          </div>
          {g.status !== 'agrees' && <button className="link small" onClick={(e) => { e.stopPropagation(); onFeedback({ topic: `Cross-check: ${g.topic}`, model_value: g.note }) }}>Report</button>}
        </div>
      ))}
      <h4>Manufacturing checks</h4>
      {an.checks.length === 0 && <p className="muted small">Nothing flagged.</p>}
      {an.checks.map((c, i) => (
        <div key={i} className={`check-row ${c.level}`}>
          <span className={`pill ${c.level === 'ask' ? 'bad' : c.level === 'risk' ? 'warn' : ''}`}>{c.level === 'ask' ? 'ask customer' : c.level}</span>
          <div className="ar-body"><b>{c.topic}</b><span>{c.finding}</span>{c.why && <span className="muted small">{c.why}</span>}</div>
        </div>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------------------------------------------- quote

const MACHINE_ORDER = ['saw', 'mill', 'lathe', 'lathe_live_tool', 'grinder', 'bench', 'inspection']

export function QuotePanel({ an, info, qs, onQs, features, selFeature, onPick, hlOp, onHoverOp, onPinOp, onFeedback, onSave, quotes, partName, project, snapshot }: {
  an: Analysis | null; info: Info | null; qs: QuoteSettings; onQs: (p: Partial<QuoteSettings>) => void
  features: Feature[]; selFeature: string | null; onPick: (k: string | null) => void
  hlOp: Op | null; onHoverOp: (o: Op | null) => void; onPinOp: (o: Op | null) => void
  onFeedback: (d: FeedbackDraft) => void; onSave: (label?: string) => Promise<void>; quotes: QuoteRow[]
  partName: string; project: Project; snapshot: () => string | null
}) {
  const [open, setOpen] = useState<number | null>(null)
  const [saving, setSaving] = useState(false)
  const est = an?.estimate
  if (!an) return <div className="panel muted">Working…</div>
  if (!est || est.missing) return <div className="panel"><div className="note warn">{est?.missing?.join(' ') || 'Nothing to quote yet.'}</div></div>
  const cur = est.currency
  const breaks: Json[] = est.breaks
  const qi = Math.min(qs.qtyIndex, breaks.length - 1)
  const br = breaks[qi]
  const qty = br.qty
  const ops: Op[] = est.routing
  const sel = features.find((f) => f.key === selFeature)
  const split = [
    { k: 'Material', v: br.material, c: '#8d99ae' }, { k: 'Machining', v: br.machining, c: '#ff7a1a' },
    { k: 'Setup', v: br.setup, c: '#2f6fdf' }, { k: 'Outside', v: br.outside, c: '#0e9384' },
  ]
  const total = split.reduce((a, b) => a + b.v, 0) || 1
  const byMachine = MACHINE_ORDER.map((m) => ({ m, v: ops.filter((o) => o.machine === m).reduce((a, o) => a + opCost(o, qty), 0) })).filter((x) => x.v > 0)
  const treatments = qs.treatments ?? est.outside.map((o: Json) => o.name)

  return (
    <div className="panel quote">
      <div className="q-inputs">
        <label>Material
          <select value={qs.material} onChange={(e) => onQs({ material: e.target.value })}>
            <option value="">From the drawing ({est.stock.class})</option>
            {(info?.materials || []).map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
        </label>
        <label>Quantities
          <input value={qs.quantities} placeholder={breaks.map((b) => b.qty).join(', ')} onChange={(e) => onQs({ quantities: e.target.value, qtyIndex: 0 })} />
          <small className="muted">{an.quantities_from === 'rfq' && !qs.quantities ? 'from the RFQ text' : an.quantities_from === 'shop default' && !qs.quantities ? 'shop defaults' : 'set by you'}</small>
        </label>
      </div>
      <div className="q-treat">
        <span className="muted small">Outside processing:</span>
        {(info?.treatments || []).map((t) => (
          <label key={t} className="check">
            <input type="checkbox" checked={treatments.includes(t)} onChange={(e) => onQs({ treatments: e.target.checked ? [...treatments, t] : treatments.filter((x: string) => x !== t) })} />{t.replace(/_/g, ' ')}
          </label>
        ))}
        {qs.treatments !== null && <button className="link small" onClick={() => onQs({ treatments: null })}>from drawing</button>}
      </div>

      <div className="q-breaks">
        {breaks.map((b, i) => (
          <button key={b.qty} className={i === qi ? 'on' : ''} onClick={() => onQs({ qtyIndex: i })}>
            <span>{b.qty} pcs</span><b>{money(b.unit, cur)}</b><small>{money(b.total, cur)}</small>
          </button>
        ))}
      </div>

      <div className="q-split" role="img" aria-label={split.map((s) => `${s.k} ${money(s.v, cur)}`).join(', ')}>
        <div className="bar">{split.filter((s) => s.v > 0).map((s) => <i key={s.k} style={{ width: `${(s.v / total) * 100}%`, background: s.c }} title={`${s.k}: ${money(s.v, cur)}`} />)}</div>
        <div className="bar-legend">{split.map((s) => <span key={s.k}><i style={{ background: s.c }} />{s.k} <b>{money(s.v, cur)}</b></span>)}</div>
        <div className="muted small">per part at {qty} pcs{est.margin ? `, before ${Math.round(est.margin * 100)}% margin` : ', no margin added'}</div>
      </div>

      {sel && (
        <div className="feature-focus">
          <div className="row between"><b>{sel.label}</b><button className="link small" onClick={() => onPick(null)}>clear</button></div>
          <span className="muted small">{sel.detail}{sel.note ? ` · ${sel.note}` : ''}</span>
          {sel.ops.length ? sel.ops.map((o) => <div key={o.op} className="ff-op"><span>{o.op} {o.name}</span><b>{money(opCost(o, qty), cur)}</b></div>) : <span className="muted small">No machining line on these faces.</span>}
        </div>
      )}

      <h4>Routing <span className="muted small">hover a line to see the faces it machines, click to pin</span></h4>
      <div className="routing">
        {ops.map((o) => {
          const on = hlOp?.op === o.op
          return (
            <div key={o.op} className={`op ${on ? 'on' : ''} ${sel && !sel.ops.some((x) => x.op === o.op) ? 'faded' : ''}`}
              onMouseEnter={() => onHoverOp(o)} onMouseLeave={() => onHoverOp(null)} onClick={() => onPinOp(o)}>
              <span className="op-n">{o.op}</span>
              <div className="op-body">
                <b>{o.name}</b>
                <span className="muted small">{o.machine.replace(/_/g, ' ')} · {o.setup_min ? `${o.setup_min} min setup · ` : ''}{o.cycle_min} min/part{o.faces?.length ? ` · ${o.faces.length} face${o.faces.length === 1 ? '' : 's'}` : ''}</span>
                {open === o.op && (
                  <div className="op-basis">
                    <code>{o.basis}</code>
                    <span className="muted small">rate {money(an.shop.rates[o.machine], cur)}/h · from {o.from.join(', ') || 'whole part'}</span>
                    <button className="link small" onClick={(e) => { e.stopPropagation(); onFeedback({ topic: `Quote line ${o.op}: ${o.name}`, model_value: { setup_min: o.setup_min, cycle_min: o.cycle_min, basis: o.basis } }) }}>Report this line</button>
                  </div>
                )}
              </div>
              <span className="op-cost">{money(opCost(o, qty), cur)}</span>
              <button className="link small op-more" onClick={(e) => { e.stopPropagation(); setOpen(open === o.op ? null : o.op) }}>{open === o.op ? '−' : 'how'}</button>
            </div>
          )
        })}
      </div>

      <div className="q-machines">
        {byMachine.map((x) => (
          <div key={x.m} className="qm-row"><span>{x.m.replace(/_/g, ' ')}</span><div className="qm-bar"><i style={{ width: `${(x.v / Math.max(...byMachine.map((y) => y.v))) * 100}%` }} /></div><b>{money(x.v, cur)}</b></div>
        ))}
      </div>

      <div className="q-stock">
        <h4>Stock</h4>
        <p><b>{est.stock.size}</b> {est.stock.shape} of {est.stock.material || est.stock.class}, {est.stock.mass_kg} kg, {money(est.stock.cost, cur)}</p>
        <p className="muted small">{est.stock.basis}. {est.stock.cost_basis}.</p>
      </div>
      {est.outside.length > 0 && (
        <div><h4>Outside processing</h4>{est.outside.map((o: Json) => <p key={o.name} className="small">{o.name}: {money(o.per_part, cur)} per part, lot minimum {money(o.lot_minimum, cur)} <span className="muted">({o.from})</span></p>)}</div>
      )}
      {est.assumptions.length > 0 && <div><h4>Assumptions</h4><ul className="small">{est.assumptions.map((a: string, i: number) => <li key={i}>{a}</li>)}</ul></div>}
      <div><h4>Not included</h4><ul className="small muted">{est.not_included.map((a: string, i: number) => <li key={i}>{a}</li>)}</ul></div>

      <div className="q-actions">
        <button className="btn primary" disabled={saving} onClick={async () => { setSaving(true); try { await onSave() } finally { setSaving(false) } }}>{saving ? 'Saving…' : 'Save quote version'}</button>
        <button className="btn" onClick={() => printQuote(an, partName, project, snapshot())}>Print / PDF</button>
      </div>
      {quotes.length > 0 && <p className="muted small">{quotes.length} saved version{quotes.length === 1 ? '' : 's'}, latest {ago(quotes[0].created)}. See History.</p>}
      <p className="muted small">Rates and times are the example shop settings until you set your own under Shop rates.</p>
    </div>
  )
}

function esc(s: Json) {
  return String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!))
}

function printQuote(an: Analysis, partName: string, project: Project, img: string | null) {
  const est = an.estimate
  const cur = est.currency
  const w = window.open('', '_blank')
  if (!w) return
  const rows = est.routing.map((o: Op) => `<tr><td>${o.op}</td><td>${esc(o.name)}</td><td>${esc(o.machine)}</td><td>${o.setup_min}</td><td>${o.cycle_min}</td></tr>`).join('')
  const br = est.breaks.map((b: Json) => `<tr><td>${b.qty}</td><td>${money(b.unit, cur)}</td><td>${money(b.total, cur)}</td></tr>`).join('')
  const open = an.agreement.filter((g) => g.status !== 'agrees').map((g) => `<li>${esc(g.topic)}: ${esc(g.note || g.status)}</li>`).join('')
  const asks = an.checks.filter((c) => c.level === 'ask').map((c) => `<li>${esc(c.finding)}</li>`).join('')
  w.document.write(`<!doctype html><title>Quote: ${esc(partName)}</title><style>
    body{font:13px/1.45 system-ui,sans-serif;margin:32px;color:#14161b}h1{font-size:20px;margin:0}table{border-collapse:collapse;width:100%;margin:8px 0 16px}
    td,th{border-bottom:1px solid #ddd;padding:4px 6px;text-align:left}th{font-weight:600;background:#f5f6f8}.top{display:flex;gap:24px;align-items:flex-start}
    img{width:320px;border:1px solid #e3e6eb;border-radius:8px;background:#f7f8fa}.muted{color:#667}</style>
    <div class="top"><div><h1>Quotation: ${esc(partName)}</h1><p class="muted">${esc(project.name)}${project.customer ? ' · ' + esc(project.customer) : ''} · ${new Date().toLocaleDateString()}</p>
    <p>Material: <b>${esc(est.stock.material || est.stock.class)}</b>, stock ${esc(est.stock.size)}</p>
    <table><tr><th>Quantity</th><th>Unit price</th><th>Total</th></tr>${br}</table></div>${img ? `<img src="${img}">` : ''}</div>
    <h3>Routing</h3><table><tr><th>Op</th><th>Operation</th><th>Machine</th><th>Setup min</th><th>Cycle min</th></tr>${rows}</table>
    ${open ? `<h3>Open points (drawing vs model)</h3><ul>${open}</ul>` : ''}${asks ? `<h3>Questions</h3><ul>${asks}</ul>` : ''}
    <h3>Not included</h3><ul>${est.not_included.map((x: string) => `<li>${esc(x)}</li>`).join('')}</ul>
    <p class="muted">Draft prepared with CADGlance. Check every value against the drawing before sending.</p><script>setTimeout(()=>print(),300)</script>`)
  w.document.close()
}

// ------------------------------------------------------------------------------------------------------ RFQ

export function RfqPanel({ an, project }: { an: Analysis | null; project: Project }) {
  if (!project.rfq_text) return <div className="panel"><p className="muted">No RFQ text yet. Open "RFQ text" above the parts and paste the customer's email: quantities, material, finish and documents are picked out and checked against the drawing.</p></div>
  const f = an?.rfq?.found
  const rows: [string, Json][] = f ? [
    ['Quantities', f.quantities?.join(', ')], ['Annual volume', f.annual?.value],
    ['Material', f.material ? `${f.material.class || ''}${f.material.grades?.length ? ` (${f.material.grades.join(', ')})` : ''}` : null],
    ['Treatments', (f.treatments || []).map((t: Json) => t.value ?? t).join(', ')], ['Delivery', f.delivery?.value], ['Quote due', f.quote_due?.value],
    ['Documents', (f.documents || []).map((d: Json) => d.value ?? d).join(', ')], ['Incoterm', f.incoterm?.value], ['Packaging', f.packaging?.value],
  ] : []
  return (
    <div className="panel">
      <blockquote className="rfq-quote">{project.rfq_text}</blockquote>
      <h4>Found in the RFQ</h4>
      <dl className="fields">{rows.filter(([, v]) => v !== undefined && v !== null && v !== '').map(([k, v]) => <div className="field" key={k}><dt>{k}</dt><dd>{show(v)}</dd></div>)}</dl>
      <h4>RFQ vs drawing</h4>
      {(an?.rfq?.compare || []).length === 0 && <p className="muted small">No conflicts found.</p>}
      {(an?.rfq?.compare || []).map((c, i) => (
        <div key={i} className={`check-row ${c.level}`}><span className={`pill ${c.level === 'ask' ? 'bad' : 'warn'}`}>{c.level}</span><div className="ar-body"><span>{c.finding}</span>{c.source && <span className="muted small">“{c.source}”</span>}</div></div>
      ))}
    </div>
  )
}

// -------------------------------------------------------------------------------------------------- history

export function HistoryPanel({ part, an }: { part: Part; an: Analysis | null }) {
  const [q, setQ] = useState<Json | null>(null)
  return (
    <div className="panel">
      <h4>Quote versions</h4>
      {part.quotes.length === 0 && <p className="muted small">None saved yet. Save one from the Quote tab.</p>}
      {part.quotes.map((x) => (
        <button key={x.id} className="history-row" onClick={async () => setQ(q?.id === x.id ? null : await api.quote(x.id))}>
          <b>{x.label}</b><span className="muted small">{ago(x.created)}</span>
          <span>{x.summary.breaks.map(([n, u]) => `${n} @ ${money(u, x.summary.currency)}`).join(' · ')}</span>
        </button>
      ))}
      {q && (
        <div className="note small">
          <b>{q.label}</b>: {q.payload.estimate.routing.length} operations, material {q.payload.estimate.stock.material || q.payload.estimate.stock.class}, settings {JSON.stringify({ material: q.payload.settings?.material || 'from drawing', quantities: q.payload.settings?.quantities })}
        </div>
      )}
      <h4>Similar parts in this workspace</h4>
      {!an?.similar?.length && <p className="muted small">None yet. Parts are matched on type, size, holes and material once they have been analysed.</p>}
      {an?.similar?.map((s) => (
        <a key={s.id} className="similar-row" href={`#/p/${s.project_id}/${s.id}`}>
          <div><b>{s.name}</b> <span className="muted small">in {s.project}</span></div>
          <span className="pill">{Math.round(s.score * 100)}% alike</span>
          {s.summary?.breaks?.length > 0 && <span className="small">last priced {s.summary.breaks.map(([n, u]: [number, number]) => `${n} @ ${money(u, s.summary.currency)}`).join(' · ')}</span>}
          {s.differences.length > 0 && <span className="muted small">{s.differences.slice(0, 3).join('; ')}</span>}
        </a>
      ))}
      {part.reading && (
        <>
          <h4>Reading</h4>
          <p className="small muted">{part.reading.recorded ? 'Recorded' : 'Read'} {part.reading.date || part.reading.reader?.date} by {part.reading.reader?.model || part.reading.reader}. {Object.keys(part.edits || {}).length} question(s) corrected by you.</p>
        </>
      )}
    </div>
  )
}

// ------------------------------------------------------------------------------------------------- feedback

export function FeedbackModal({ draft, part, project, info, onClose }: {
  draft: FeedbackDraft; part: Part; project: Project; info: Info | null; onClose: () => void
}) {
  const [expected, setExpected] = useState(draft.expected || '')
  const [comment, setComment] = useState(draft.comment || '')
  const [include, setInclude] = useState(!!part.sample)
  const [result, setResult] = useState<{ issue_url: string; body: string } | null>(null)
  const preview = useMemo(() => JSON.stringify(draft.model_value ?? null).slice(0, 300), [draft])
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [onClose])
  const send = async () => {
    const r = await api.feedback({ project_id: project.id, part_id: part.id, topic: draft.topic, field: draft.field,
      model_value: draft.model_value, expected, comment, include_values: include, sample: part.sample })
    setResult(r)
  }
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Feedback">
        <h3>Feedback: {draft.topic}</h3>
        {!result ? (
          <>
            <p className="muted small">Saved in this workspace's memory. You can then open a pre-filled GitHub issue on {info?.issues_repo} and decide whether to submit it.</p>
            <label>What CADGlance showed<code className="block">{preview}</code></label>
            <label>What it should be<input value={expected} onChange={(e) => setExpected(e.target.value)} placeholder="e.g. M6x1, Ø30 H7, 2 setups not 1" /></label>
            <label>Comment<textarea rows={3} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="What went wrong, and how you would quote it" /></label>
            <label className="check"><input type="checkbox" checked={include} onChange={(e) => setInclude(e.target.checked)} /> Put the values in the issue {part.sample ? '(sample part, nothing confidential)' : '(leave off for a customer drawing)'}</label>
            <div className="row gap"><button className="btn primary" onClick={send}>Save feedback</button><button className="btn" onClick={onClose}>Cancel</button></div>
          </>
        ) : (
          <>
            <p>Saved. The issue below opens on GitHub for you to review; nothing is posted until you submit it there.</p>
            <pre className="issue-preview">{result.body}</pre>
            <div className="row gap"><a className="btn primary" href={result.issue_url} target="_blank" rel="noreferrer">Open the GitHub issue</a><button className="btn" onClick={onClose}>Done</button></div>
          </>
        )}
      </div>
    </div>
  )
}
