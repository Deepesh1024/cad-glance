import { useCallback, useEffect, useState } from 'react'
import { api, ago, money } from './api'
import type { Info, Project, Sample } from './api'
import { go } from './App'
import Workspace from './Workspace'

export default function ProjectView({ id, partId, info, samples, onChanged, onDeleted }: {
  id: string; partId?: string; info: Info | null; samples: Sample[]; onChanged: () => void; onDeleted: () => void
}) {
  const [p, setP] = useState<Project | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [rfqOpen, setRfqOpen] = useState(false)
  const [adding, setAdding] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [rfqText, setRfqText] = useState('')
  const [rfqVersion, setRfqVersion] = useState(0)

  const load = useCallback(() => api.project(id).then((x) => { setP(x); setRfqText(x.rfq_text || '') }).catch((e) => setErr(e.message)), [id])
  useEffect(() => { load() }, [load])
  useEffect(() => {
    if (p && !partId && p.parts?.length) go({ page: 'project', id, part: p.parts[0].id })
  }, [p, partId, id])

  const save = async (b: Partial<Project>) => {
    const x = await api.updateProject(id, b)
    setP(x)
    onChanged()
  }

  const upload = async (files: File[]) => {
    if (!files.length) return
    setBusy('Reading the files…')
    try {
      const part = await api.uploadPart(id, files)
      await load()
      onChanged()
      go({ page: 'project', id, part: part.id })
      setAdding(false)
    } catch (e) { setErr((e as Error).message) } finally { setBusy(null) }
  }
  const addSample = async (s: string, withModel: boolean) => {
    setBusy('Adding the sample…')
    try {
      const part = await api.addSamplePart(id, s, withModel)
      await load()
      onChanged()
      go({ page: 'project', id, part: part.id })
      setAdding(false)
    } catch (e) { setErr((e as Error).message) } finally { setBusy(null) }
  }

  if (err) return <div className="page-pad"><div className="toast error static">{err}</div></div>
  if (!p) return <div className="page-pad muted">Loading…</div>
  const parts = p.parts || []
  const current = parts.find((x) => x.id === partId)

  return (
    <div className="project">
      <header className="project-head">
        <div className="ph-main">
          <input className="ph-name" defaultValue={p.name} key={p.name} onBlur={(e) => e.target.value !== p.name && save({ name: e.target.value })} aria-label="RFQ name" />
          <div className="ph-meta">
            <label>Customer <input defaultValue={p.customer || ''} key={'c' + p.customer} onBlur={(e) => e.target.value !== (p.customer || '') && save({ customer: e.target.value })} placeholder="Who asked" /></label>
            <label>Due <input type="date" defaultValue={p.due || ''} onChange={(e) => save({ due: e.target.value })} /></label>
            <label>Status
              <select value={p.status} onChange={(e) => save({ status: e.target.value })}>
                {['open', 'quoted', 'won', 'lost', 'no bid'].map((s) => <option key={s}>{s}</option>)}
              </select>
            </label>
            <button className={`chip ${rfqOpen ? 'on' : ''}`} onClick={() => setRfqOpen(!rfqOpen)}>RFQ text {p.rfq_text ? '' : '(empty)'}</button>
            <button className="chip danger" onClick={async () => { if (confirm(`Delete "${p.name}" and its parts? This cannot be undone.`)) { await api.deleteProject(id); onDeleted() } }}>Delete</button>
          </div>
        </div>
        {rfqOpen && (
          <div className="rfq-edit">
            <textarea value={rfqText} onChange={(e) => setRfqText(e.target.value)} rows={4}
              placeholder="Paste the customer's email or RFQ text: quantities, material, finish, certificates, delivery…" />
            <div className="row gap">
              <button className="btn small primary" disabled={rfqText === (p.rfq_text || '')} onClick={async () => { await save({ rfq_text: rfqText }); setRfqVersion((v) => v + 1) }}>Save and re-check</button>
              <span className="muted small">Quantities, material, finish and documents are picked out and checked against the drawing.</span>
            </div>
          </div>
        )}
        <div className="parts-strip">
          {parts.map((x) => (
            <a key={x.id} href={`#/p/${id}/${x.id}`} className={`part-tab ${x.id === partId ? 'on' : ''}`}>
              <span className="pt-name">{x.name}</span>
              <span className="pt-meta">
                {x.has_model ? (x.model_source === 'rebuilt' ? '3D rebuilt' : '3D') : ''}{x.has_model && x.files.drawing ? ' + ' : ''}{x.files.drawing ? '2D' : ''}
                {x.quotes?.[0] ? ` · ${money(x.quotes[0].summary.breaks[0]?.[1], x.quotes[0].summary.currency)} @ ${x.quotes[0].summary.breaks[0]?.[0]}` : ''}
              </span>
            </a>
          ))}
          <button className="part-tab add" onClick={() => setAdding(!adding)}>+ Add part</button>
        </div>
        {adding && (
          <div className="add-part">
            <label className="dropzone small">
              <input type="file" multiple accept=".step,.stp,.stl,.pdf,.png,.jpg,.jpeg" hidden onChange={(e) => upload(Array.from(e.target.files || []))} />
              <b>Upload a STEP, STL or drawing</b><span>Choose a model and its drawing together to cross-check them.</span>
            </label>
            <div className="add-samples">
              <span className="muted small">or a sample:</span>
              {samples.map((s) => (
                <span key={s.id} className="chip-group">
                  <button className="chip" onClick={() => addSample(s.id, true)}>{s.title.toLowerCase()} ({s.id})</button>
                  <button className="chip ghost" title="Drawing only" onClick={() => addSample(s.id, false)}>2D</button>
                </span>
              ))}
            </div>
            {busy && <span className="muted small">{busy}</span>}
          </div>
        )}
      </header>
      {current ? (
        <Workspace key={current.id + ':' + rfqVersion} partId={current.id} project={p} info={info}
          onChanged={() => { load(); onChanged() }}
          onDeleted={() => { load(); onChanged(); go({ page: 'project', id }) }} />
      ) : (
        <div className="empty-project">
          {parts.length === 0 ? (
            <>
              <h2>Add the first part</h2>
              <p className="muted">Drop the customer's STEP model and its PDF drawing, or try one of the samples.</p>
              <label className="dropzone">
                <input type="file" multiple accept=".step,.stp,.stl,.pdf,.png,.jpg,.jpeg" hidden onChange={(e) => upload(Array.from(e.target.files || []))} />
                <b>Choose files</b><span>STEP, STP, STL, PDF, PNG or JPG</span>
              </label>
              <div className="add-samples">
                {samples.map((s) => <button key={s.id} className="chip" onClick={() => addSample(s.id, true)}>{s.title.toLowerCase()} ({s.id})</button>)}
              </div>
              {busy && <p className="muted">{busy}</p>}
            </>
          ) : <p className="muted">Pick a part above. Last change {ago(p.updated)}.</p>}
        </div>
      )}
    </div>
  )
}
