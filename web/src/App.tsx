import { useCallback, useEffect, useState } from 'react'
import { api, sleep, ago } from './api'
import type { Info, Project, Sample } from './api'
import ProjectView from './ProjectView'
import MemoryPage from './MemoryPage'
import ShopPage from './ShopPage'

type Route = { page: 'home' } | { page: 'project'; id: string; part?: string } | { page: 'memory' } | { page: 'shop' }

function parse(): Route {
  const h = location.hash.replace(/^#\/?/, '').split('/')
  if (h[0] === 'p' && h[1]) return { page: 'project', id: h[1], part: h[2] }
  if (h[0] === 'memory') return { page: 'memory' }
  if (h[0] === 'shop') return { page: 'shop' }
  return { page: 'home' }
}

export function go(r: Route) {
  const hash = r.page === 'project' ? `#/p/${r.id}${r.part ? '/' + r.part : ''}` : r.page === 'home' ? '#/' : `#/${r.page}`
  if (location.hash !== hash) location.hash = hash
}

export default function App() {
  const [route, setRoute] = useState<Route>(parse())
  const [info, setInfo] = useState<Info | null>(null)
  const [samples, setSamples] = useState<Sample[]>([])
  const [projects, setProjects] = useState<Project[]>([])
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const [starting, setStarting] = useState(false)
  const [warm, setWarm] = useState('idle')

  const refresh = useCallback(() => api.projects().then(setProjects).catch(() => {}), [])
  useEffect(() => {
    const on = () => setRoute(parse())
    window.addEventListener('hashchange', on)
    let alive = true
    // the server may be asleep: keep knocking (with a calm loading screen) until it answers
    const boot = async () => {
      for (let i = 0; alive; i++) {
        try {
          const inf = await api.info()
          if (!alive) return
          setInfo(inf); setStarting(false)
          api.samples().then((s) => setSamples(s.samples)).catch(() => {})
          refresh()
          if (inf.reader.kind !== 'none') wakeReader()
          return
        } catch {
          if (i > 0) setStarting(true)
          await sleep(Math.min(1500 + i * 500, 5000))
        }
      }
    }
    const wakeReader = async () => {
      for (let i = 0; alive && i < 120; i++) {
        try {
          const w = await api.warm()
          setWarm(w.state)
          if (w.state === 'ready' || w.state === 'off') return
        } catch { /* keep trying */ }
        await sleep(4000)
      }
    }
    boot()
    return () => { alive = false; window.removeEventListener('hashchange', on) }
  }, [refresh])

  const openSample = async (ids: string[], withModel = true) => {
    setBusy(ids.length > 1 ? 'Setting up the sample RFQ…' : 'Opening the sample…')
    setError(null)
    try {
      const p = await api.fromSample(ids, withModel)
      await refresh()
      go({ page: 'project', id: p.id, part: p.parts?.[0]?.id })
    } catch (e) { setError(String((e as Error).message)) } finally { setBusy(null) }
  }

  const newProject = async (files: File[]) => {
    setBusy(files.length ? 'Reading the files…' : 'Creating the RFQ…')
    setError(null)
    try {
      const name = files.length ? files[0].name.replace(/\.[^.]+$/, '') + ' RFQ' : 'New RFQ'
      const p = await api.createProject({ name })
      let part
      if (files.length) part = await api.uploadPart(p.id, files)
      await refresh()
      go({ page: 'project', id: p.id, part: part?.id })
    } catch (e) { setError(String((e as Error).message)) } finally { setBusy(null) }
  }

  return (
    <div className="app">
      <aside className="sidebar">
        <a className="brand" href="#/">
          <span className="brand-mark" aria-hidden>
            <svg viewBox="0 0 32 32" width="26" height="26"><rect width="32" height="32" rx="7" fill="#14161b" /><path d="M8 22V10h9a5 5 0 0 1 0 10h-5" fill="none" stroke="#ff7a1a" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" /><circle cx="17" cy="15" r="2" fill="#fff" /></svg>
          </span>
          <span><b>CADGlance</b><small>quoting workspace</small></span>
        </a>
        <button className="btn primary wide" onClick={() => newProject([])}>+ New RFQ</button>
        <nav className="side-nav">
          <a className={route.page === 'home' ? 'on' : ''} href="#/">Start</a>
          <a className={route.page === 'memory' ? 'on' : ''} href="#/memory">Memory</a>
          <a className={route.page === 'shop' ? 'on' : ''} href="#/shop">Shop rates</a>
        </nav>
        <div className="side-title">RFQs</div>
        <div className="side-projects">
          {projects.length === 0 && <p className="muted small pad">No RFQs yet. Open a sample or drop a file.</p>}
          {projects.map((p) => (
            <a key={p.id} href={`#/p/${p.id}`} className={route.page === 'project' && route.id === p.id ? 'on' : ''}>
              <span className="proj-name">{p.name}</span>
              <span className="proj-meta">{p.customer ? p.customer + ' · ' : ''}{p.n_parts} part{p.n_parts === 1 ? '' : 's'} · {ago(p.updated)}</span>
            </a>
          ))}
        </div>
        <div className="side-foot">
          {info && (
            <div className="reader-chip" title={info.reader.privacy || ''}>
              <span className={`dot ${info.reader.kind} ${info.hosted ? (warm === 'ready' ? 'ready' : 'warming') : ''}`} />
              <span>{info.reader.label}{info.hosted && <span className="muted"> · {warm === 'ready' ? 'ready' : 'warming up'}</span>}</span>
            </div>
          )}
          {info?.hosted && <p className="muted small">Demo workspace: yours alone, cleared after 6 hours.</p>}
        </div>
      </aside>
      {!info && starting && (
        <div className="splash">
          <div className="splash-box">
            <svg className="splash-logo" viewBox="0 0 48 48"><path d="M24 6 40 15v18L24 42 8 33V15z" fill="none" stroke="#ff7a1a" strokeWidth="2.2" strokeLinejoin="round" /><path d="M8 15l16 9 16-9M24 24v18" fill="none" stroke="#ff7a1a" strokeWidth="2.2" strokeLinejoin="round" /></svg>
            <h1>Starting your workspace</h1>
            <p>Loading the 3D engine and the drawing reader. This takes up to a minute the first time.</p>
            <div className="splash-bar"><i /></div>
          </div>
        </div>
      )}
      <main className="main">
        {error && <div className="toast error" onClick={() => setError(null)}>{error}</div>}
        {busy && <div className="toast">{busy}</div>}
        {route.page === 'home' && <Home samples={samples} projects={projects} info={info} onSample={openSample} onFiles={newProject} />}
        {route.page === 'project' && (
          <ProjectView key={route.id} id={route.id} partId={route.part} info={info} samples={samples}
            onChanged={refresh} onDeleted={() => { refresh(); go({ page: 'home' }) }} />
        )}
        {route.page === 'memory' && <MemoryPage />}
        {route.page === 'shop' && <ShopPage />}
      </main>
    </div>
  )
}

function Home({ samples, projects, info, onSample, onFiles }: {
  samples: Sample[]; projects: Project[]; info: Info | null
  onSample: (ids: string[], withModel?: boolean) => void; onFiles: (f: File[]) => void
}) {
  const [over, setOver] = useState(false)
  const fam = (f: string) => samples.filter((s) => s.family === f)
  return (
    <div className="home">
      <section className="hero">
        <div className="hero-text">
          <p className="eyebrow">Open-source RFQ workspace for machine shops</p>
          <h1>From a customer's drawing and 3D model to a quote you can defend, line by line.</h1>
          <p className="lede">
            Drop in a STEP model, a PDF drawing, or both. A 4B vision model trained on machining drawings reads the
            sheet, the 3D model is measured exactly, and the two are cross-checked feature by feature. Every routing
            line lights up the faces it machines.
          </p>
          <div className="hero-actions">
            <button className="btn primary" onClick={() => onSample(['block-2'])}>Open a sample part</button>
            <button className="btn" onClick={() => onSample(samples.map((s) => s.id))}>Load all 8 samples as one RFQ</button>
          </div>
        </div>
        <label className={`dropzone ${over ? 'over' : ''}`}
          onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); onFiles(Array.from(e.dataTransfer.files)) }}>
          <input type="file" multiple accept=".step,.stp,.stl,.pdf,.png,.jpg,.jpeg" hidden
            onChange={(e) => onFiles(Array.from(e.target.files || []))} />
          <div className="dz-icon" aria-hidden>
            <svg viewBox="0 0 48 48" width="44" height="44"><path d="M24 6 40 15v18L24 42 8 33V15z" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinejoin="round" /><path d="M8 15l16 9 16-9M24 24v18" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinejoin="round" /></svg>
          </div>
          <b>Drop a STEP, STL or PDF here</b>
          <span>or click to choose. Add a model and its drawing together to cross-check them.</span>
          {info?.reader.privacy && <span className="dz-note">{info.reader.privacy}</span>}
        </label>
      </section>

      <section className="samples">
        <div className="section-head">
          <h2>Samples</h2>
          <p className="muted">{info?.auto_read
            ? 'Each has a STEP model and a vector PDF drawing. Open one and the model reads the drawing live, then checks it against the 3D part. Open it as a drawing only to watch it rebuilt in 3D.'
            : 'Each has a STEP model, a vector PDF drawing and a reading made by the real model, mistakes included. Open one with its 3D model, or as a drawing only to try the 2D-to-3D rebuild.'}</p>
        </div>
        {(['block', 'shaft', 'flange'] as const).map((f) => (
          <div key={f} className="sample-row">
            <h3>{f === 'block' ? 'Milled blocks' : f === 'shaft' ? 'Turned shafts' : 'Flanges'}</h3>
            <div className="sample-grid">
              {fam(f).map((s) => (
                <div key={s.id} className="sample-card">
                  <button className="sample-thumb" onClick={() => onSample([s.id])} title="Open with its 3D model">
                    <img src={`/api/samples/${s.id}/drawing.png`} alt={`${s.title} drawing`} loading="lazy" />
                  </button>
                  <div className="sample-body">
                    <b>{s.title}</b>
                    <span className="muted small">{s.material || 'material not given'} · {s.envelope.type === 'turned' ? `Ø${s.envelope.max_dia} × ${s.envelope.length}` : `${s.envelope.length} × ${s.envelope.width} × ${s.envelope.height}`} mm</span>
                    <div className="sample-actions">
                      <button className="chip" onClick={() => onSample([s.id])}>3D + drawing</button>
                      <button className="chip" onClick={() => onSample([s.id], false)}>Drawing only → build 3D</button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        ))}
      </section>

      {projects.length > 0 && (
        <section className="recent">
          <h2>Recent RFQs</h2>
          <div className="recent-list">
            {projects.slice(0, 6).map((p) => (
              <a key={p.id} href={`#/p/${p.id}`} className="recent-card">
                <b>{p.name}</b>
                <span className="muted small">{p.customer || 'No customer'} · {p.n_parts} part{p.n_parts === 1 ? '' : 's'}</span>
                <span className="muted small">updated {ago(p.updated)}</span>
              </a>
            ))}
          </div>
        </section>
      )}

      <section className="how">
        <h2>What happens to a part</h2>
        <ol className="how-steps">
          <li><b>Read</b><span>Six questions, worded as in training: title block, dimensions, callouts, hole table, stock and shaft profile. Each answer is checked against the PDF's own text.</span></li>
          <li><b>Measure</b><span>The STEP model gives the exact stock, volume, every hole with its depth and position, pockets and the turned profile.</span></li>
          <li><b>Cross-check</b><span>Drawing and model are matched feature by feature. Threads, fits and tolerances come from the drawing, geometry from the model, and every disagreement is listed.</span></li>
          <li><b>Quote</b><span>Routing, cycle times, setups, outside processing and price breaks. Each line is tied to the faces it machines and to the rates you set.</span></li>
          <li><b>Remember</b><span>Projects, quote versions, your corrections and similar past parts stay in this workspace. Feedback can be filed as a GitHub issue.</span></li>
        </ol>
      </section>
    </div>
  )
}
