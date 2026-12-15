import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, money, KIND_LABEL } from './api'
import type { Analysis, Info, MeshData, Op, Part, Project } from './api'
import Viewer3D from './Viewer3D'
import type { Display, Label, Section, ViewerHandle, ViewName } from './Viewer3D'
import DrawingViewer from './DrawingViewer'
import type { Mark } from './DrawingViewer'
import { buildFeatures, CAT, costColour, COST_RAMP, faceIndex, findOnSheet, findText, NEUTRAL, opCost, STATUS } from './features'
import type { Feature } from './features'
import { CheckPanel, FeedbackModal, HistoryPanel, OverviewPanel, QuotePanel, ReadPanel, RfqPanel } from './Panels'
import type { FeedbackDraft } from './Panels'

type Tab = 'overview' | 'read' | 'check' | 'quote' | 'rfq' | 'history'
type ColourBy = 'features' | 'cost' | 'check' | 'plain'

export interface QuoteSettings { material: string; quantities: string; treatments: string[] | null; qtyIndex: number }

export default function Workspace({ partId, project, info, onChanged, onDeleted }: {
  partId: string; project: Project; info: Info | null; onChanged: () => void; onDeleted: () => void
}) {
  const [part, setPart] = useState<Part | null>(null)
  const [mesh, setMesh] = useState<MeshData | null>(null)
  const [an, setAn] = useState<Analysis | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [tab, setTab] = useState<Tab>('overview')
  const [view, setView] = useState<'3d' | '2d' | 'split'>('split')
  const [display, setDisplay] = useState<Display>('shaded')
  const [colourBy, setColourBy] = useState<ColourBy>('features')
  const [section, setSection] = useState<Section>({ on: false, axis: 'x', at: 0.5, flip: false })
  const [labels, setLabels] = useState(true)
  const [edges, setEdges] = useState(true)
  const [measuring, setMeasuring] = useState(false)
  const [hover, setHover] = useState<{ face: number; x: number; y: number } | null>(null)
  const [selFace, setSelFace] = useState<number | null>(null)
  const [selFeature, setSelFeature] = useState<string | null>(null)
  const [hlOp, setHlOp] = useState<Op | null>(null)
  const [pinOp, setPinOp] = useState<Op | null>(null)
  const [page, setPage] = useState(1)
  const [focus, setFocus] = useState<Mark | null>(null)
  const [reading, setReading] = useState<{ kind: string; done: number; total: number } | null>(null)
  const [qs, setQs] = useState<QuoteSettings>({ material: '', quantities: '', treatments: null, qtyIndex: 0 })
  const [fb, setFb] = useState<FeedbackDraft | null>(null)
  const [analyzing, setAnalyzing] = useState(false)
  const viewer = useRef<ViewerHandle>(null)
  const timer = useRef<number>(0)

  const loadPart = useCallback(async () => {
    const p = await api.part(partId)
    setPart(p)
    const s = p.settings || {}
    setQs((o) => ({ material: s.material ?? o.material, quantities: (s.quantities || []).join(', '), treatments: s.treatments ?? null, qtyIndex: s.qty_index || 0 }))
    if (p.model) api.mesh(partId).then(setMesh).catch(() => setMesh(null))
    else setMesh(null)
    if (!p.sheet && p.model) setView('3d')
    if (p.sheet && !p.model) setView('2d')
    return p
  }, [partId])

  const analyze = useCallback(async (s: QuoteSettings) => {
    setAnalyzing(true)
    try {
      const quantities = s.quantities.split(/[^\d]+/).filter(Boolean).map(Number)
      const a = await api.analyze(partId, { material: s.material || null, quantities, treatments: s.treatments, qty_index: s.qtyIndex })
      setAn(a)
      setErr(null)
    } catch (e) { setErr((e as Error).message) } finally { setAnalyzing(false) }
  }, [partId])

  useEffect(() => {
    loadPart().then((p) => {
      const s = p.settings || {}
      analyze({ material: s.material || '', quantities: (s.quantities || []).join(', '), treatments: s.treatments ?? null, qtyIndex: s.qty_index || 0 })
    }).catch((e) => setErr(e.message))
  }, [loadPart, analyze])

  const changeQs = (patch: Partial<QuoteSettings>) => {
    const next = { ...qs, ...patch }
    setQs(next)
    clearTimeout(timer.current)
    timer.current = window.setTimeout(() => analyze(next), 350)
  }

  const qty = an?.estimate?.breaks?.[Math.min(qs.qtyIndex, (an?.estimate?.breaks?.length || 1) - 1)]?.qty || 1
  const features = useMemo(() => buildFeatures(an, part?.model?.features, qty), [an, part, qty])
  const byFace = useMemo(() => faceIndex(features), [features])
  const featColour = useMemo(() => {
    const m = new Map<string, string>()
    features.filter((f) => f.kind !== 'stock').forEach((f, i) => m.set(f.key, CAT[i % CAT.length]))
    return m
  }, [features])
  // cost colour: every face shows the total cost of the feature it belongs to (where the money goes)
  const maxCost = useMemo(() => Math.max(0, ...features.map((f) => f.cost)), [features])
  const faceStatus = useMemo(() => {
    const m = new Map<number, string>()
    for (const g of an?.agreement || []) for (const f of g.faces) if (!m.has(f) || g.status !== 'agrees') m.set(f, g.status)
    return m
  }, [an])

  const colourOf = useCallback((face: number) => {
    if (colourBy === 'plain') return NEUTRAL
    if (colourBy === 'cost') return costColour(byFace.get(face)?.cost || 0, maxCost)
    if (colourBy === 'check') { const s = faceStatus.get(face); return s ? STATUS[s] : NEUTRAL }
    const f = byFace.get(face)
    return f && f.kind !== 'stock' ? featColour.get(f.key) || NEUTRAL : NEUTRAL
  }, [colourBy, an, maxCost, faceStatus, byFace, featColour])

  const activeOp = pinOp || hlOp
  const highlight = useMemo(() => {
    if (activeOp) return new Set(activeOp.faces || [])
    if (selFeature) return new Set(features.find((f) => f.key === selFeature)?.faces || [])
    return null
  }, [activeOp, selFeature, features])

  const sheetPage = part?.sheet?.pages.find((x) => x.page === page) || part?.sheet?.pages[0]
  const selF = features.find((f) => f.key === selFeature) || null
  const marks = useMemo(() => (selF ? findOnSheet(sheetPage, selF.tokens) : []), [selF, sheetPage])

  const viewLabels: Label[] = useMemo(() => features.filter((f) => f.kind !== 'stock' && f.faces.length).map((f) => ({
    key: f.key, text: f.label, sub: f.cost ? money(f.cost, an?.estimate?.currency) : undefined, faces: f.faces,
    tone: f.status === 'differs' ? 'warn' : f.status === 'model only' ? 'info' : '',
  })), [features, an])

  const pickFeature = (key: string | null) => {
    setSelFeature(key)
    setPinOp(null)
    const f = features.find((x) => x.key === key)
    if (f && sheetPage) {
      const m = findOnSheet(sheetPage, f.tokens, 1)[0]
      if (m) setFocus({ ...m, tone: 'focus' })
    }
  }

  const readAll = async (kinds?: string[]) => {
    if (!part) return
    const list = kinds || (info?.kinds || []).filter((k) => k !== 'extract_profile' || (an?.merged?.extract_envelope?.type ?? part.answers?.extract_envelope?.type) !== 'prismatic')
    setErr(null)
    for (let i = 0; i < list.length; i++) {
      setReading({ kind: list[i], done: i, total: list.length })
      try { await api.read(partId, list[i]) } catch (e) { setErr(`${KIND_LABEL[list[i]]}: ${(e as Error).message}`); break }
    }
    setReading(null)
    await loadPart()
    await analyze(qs)
    onChanged()
  }

  const rebuild = async () => {
    try {
      await api.rebuild(partId)
      await loadPart()
      await analyze(qs)
      setView('split')
      onChanged()
    } catch (e) { setErr((e as Error).message) }
  }

  const hoverFeature = hover ? byFace.get(hover.face) : null
  const hoverOps = hover && an ? (an.estimate?.routing || []).filter((o: Op) => (o.faces || []).includes(hover.face)) : []
  const cur = an?.estimate?.currency || 'USD'

  if (err && !part) return <div className="page-pad"><div className="toast error static">{err}</div></div>
  if (!part) return <div className="page-pad muted">Loading the part…</div>
  const hasModel = !!mesh
  const hasSheet = !!part.sheet?.pages?.length

  return (
    <div className="workspace">
      <section className="stage">
        <div className="stage-bar">
          <div className="seg">
            <button className={view === '3d' ? 'on' : ''} onClick={() => setView('3d')} disabled={!hasModel}>3D</button>
            <button className={view === 'split' ? 'on' : ''} onClick={() => setView('split')} disabled={!hasModel || !hasSheet}>Split</button>
            <button className={view === '2d' ? 'on' : ''} onClick={() => setView('2d')} disabled={!hasSheet}>Drawing</button>
          </div>
          {hasModel && view !== '2d' && (
            <>
              <div className="seg" title="Standard views">
                {(['iso', 'front', 'top', 'right'] as ViewName[]).map((v) => (
                  <button key={v} onClick={() => viewer.current?.view(v)}>{v === 'iso' ? 'Iso' : v[0].toUpperCase() + v.slice(1)}</button>
                ))}
              </div>
              <div className="seg" title="Colour the part by">
                {(['features', 'cost', 'check', 'plain'] as ColourBy[]).map((c) => (
                  <button key={c} className={colourBy === c ? 'on' : ''} onClick={() => setColourBy(c)}>
                    {c === 'features' ? 'Features' : c === 'cost' ? 'Cost' : c === 'check' ? 'Cross-check' : 'Plain'}
                  </button>
                ))}
              </div>
              <div className="seg">
                <button className={display === 'xray' ? 'on' : ''} onClick={() => setDisplay(display === 'xray' ? 'shaded' : 'xray')}>X-ray</button>
                <button className={display === 'wire' ? 'on' : ''} onClick={() => setDisplay(display === 'wire' ? 'shaded' : 'wire')}>Wire</button>
                <button className={edges ? 'on' : ''} onClick={() => setEdges(!edges)}>Edges</button>
                <button className={labels ? 'on' : ''} onClick={() => setLabels(!labels)}>Labels</button>
                <button className={section.on ? 'on' : ''} onClick={() => setSection({ ...section, on: !section.on })}>Section</button>
                <button className={measuring ? 'on' : ''} onClick={() => setMeasuring(!measuring)}>Measure</button>
              </div>
            </>
          )}
          <span className="grow" />
          {analyzing && <span className="muted small">updating…</span>}
        </div>
        {section.on && hasModel && view !== '2d' && (
          <div className="section-bar">
            <span>Section</span>
            <div className="seg small">
              {(['x', 'y', 'z'] as const).map((a) => <button key={a} className={section.axis === a ? 'on' : ''} onClick={() => setSection({ ...section, axis: a })}>{a.toUpperCase()}</button>)}
            </div>
            <input type="range" min={0} max={1} step={0.005} value={section.at} onChange={(e) => setSection({ ...section, at: Number(e.target.value) })} />
            <button className="chip" onClick={() => setSection({ ...section, flip: !section.flip })}>Flip</button>
          </div>
        )}
        <div className={`stage-body ${view}`}>
          {hasModel && view !== '2d' && (
            <div className="pane pane3d">
              <Viewer3D ref={viewer} mesh={mesh} colourOf={colourOf} highlight={highlight} selected={selFace}
                display={display} section={section} measuring={measuring} labels={viewLabels} showLabels={labels && !activeOp}
                showEdges={edges}
                onHover={(f, x, y) => setHover(f === null ? null : { face: f, x, y })}
                onPick={(f) => { setSelFace(f); const ft = f === null ? null : byFace.get(f); pickFeature(ft && ft.kind !== 'stock' ? ft.key : null); if (f !== null) setTab((t) => (t === 'overview' ? 'quote' : t)) }}
                onLabel={(k) => { pickFeature(k); setTab('quote') }} />
              {hover && hoverFeature && !measuring && (
                <div className="hover-card" style={{ left: hover.x + 14, top: hover.y + 14 }}>
                  <b>{hoverFeature.label}</b> <span className="muted">{hoverFeature.detail}</span>
                  {hoverFeature.status && <div className={`status-line ${hoverFeature.status.replace(' ', '-')}`}>{hoverFeature.status}{hoverFeature.note ? `: ${hoverFeature.note}` : ''}</div>}
                  {hoverOps.length > 0 && (
                    <ul>{hoverOps.map((o: Op) => <li key={o.op}><span>{o.op} {o.name}</span><b>{money(opCost(o, qty), cur)}</b></li>)}</ul>
                  )}
                  <div className="muted small">face {hover.face} · {part.model?.features.face_area?.[hover.face]?.toFixed(1)} mm²</div>
                </div>
              )}
              <div className="legend">
                {colourBy === 'cost' && (
                  <div className="legend-ramp"><span>Cost of each feature at qty {qty}</span><div className="ramp">{COST_RAMP.map((c) => <i key={c} style={{ background: c }} />)}</div><span className="muted">low → high</span></div>
                )}
                {colourBy === 'check' && (
                  <div className="legend-status">{Object.entries(STATUS).filter(([k]) => k !== 'drawing only').map(([k, c]) => <span key={k}><i style={{ background: c }} />{k}</span>)}</div>
                )}
                {part.model?.source === 'rebuilt' && <div className="legend-note">3D rebuilt from the drawing{part.model.features.part_type === 'prismatic' ? ': hole positions are illustrative' : ''}</div>}
                {part.model?.features.mesh_only && <div className="legend-note">STL mesh: size and volume only. Add the drawing for holes and threads.</div>}
                {measuring && <div className="legend-note">Click two points on the part to measure.</div>}
              </div>
            </div>
          )}
          {hasSheet && view !== '3d' && (
            <div className="pane pane2d">
              <DrawingViewer partId={partId} pages={part.sheet!.pages} page={page} onPage={setPage} marks={marks} focus={focus} />
            </div>
          )}
          {!hasModel && !hasSheet && <div className="empty-view">This part has no files yet.</div>}
          {!hasModel && hasSheet && view === '2d' && (
            <div className="rebuild-cta">
              <b>No 3D model</b>
              <span>Build one from the drawing reading: turned parts come out exact, blocks get their size and every hole group.</span>
              <button className="btn small primary" disabled={!part.answers?.extract_envelope && !part.answers?.extract_profile} onClick={rebuild}>Build 3D from the drawing</button>
              <label className="btn small">Add a STEP or STL<input type="file" hidden accept=".step,.stp,.stl" onChange={async (e) => { const f = Array.from(e.target.files || []); if (f.length) { try { await api.addFiles(partId, f); await loadPart(); await analyze(qs); setView('split'); onChanged() } catch (x) { setErr((x as Error).message) } } }} /></label>
            </div>
          )}
        </div>
      </section>

      <aside className="inspector">
        <div className="tabs">
          {([['overview', 'Overview'], ['read', 'Reading'], ['check', `Cross-check${an ? ` (${an.agreement.filter((g) => g.status !== 'agrees').length + an.checks.filter((c) => c.level !== 'check').length})` : ''}`], ['quote', 'Quote'], ['rfq', 'RFQ'], ['history', 'History']] as [Tab, string][]).map(([k, l]) => (
            <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{l}</button>
          ))}
        </div>
        {err && <div className="toast error static" onClick={() => setErr(null)}>{err}</div>}
        <div className="inspector-body">
          {tab === 'overview' && <OverviewPanel part={part} an={an} features={features} qty={qty} info={info} reading={reading}
            onRead={() => readAll()} onRebuild={rebuild} onTab={setTab} onPick={pickFeature} selFeature={selFeature}
            onDelete={async () => { if (confirm(`Delete the part "${part.name}"?`)) { await api.deletePart(partId); onDeleted() } }}
            onRename={async (name) => { setPart(await api.updatePart(partId, { name })); onChanged() }}
            onAddFiles={async (f) => { try { await api.addFiles(partId, f); await loadPart(); await analyze(qs); onChanged() } catch (x) { setErr((x as Error).message) } }} />}
          {tab === 'read' && <ReadPanel part={part} info={info} reading={reading} onRead={readAll}
            onEdit={async (kind, ans, revert) => { try { const p = await api.editAnswer(partId, kind, ans, revert); setPart(p); await analyze(qs) } catch (x) { setErr((x as Error).message) } }}
            onFocusText={(t) => { const m = findText(sheetPage, t); if (m) { setFocus(m); if (view === '3d') setView('split') } }}
            onFeedback={setFb} />}
          {tab === 'check' && <CheckPanel an={an} onFaces={(faces, on) => setHlOp(on ? ({ faces } as Op) : null)}
            onFeedback={setFb} features={features} onPick={pickFeature} />}
          {tab === 'quote' && <QuotePanel an={an} info={info} qs={qs} onQs={changeQs} features={features} selFeature={selFeature}
            onPick={pickFeature} hlOp={activeOp} onHoverOp={setHlOp} onPinOp={(o) => setPinOp(pinOp?.op === o?.op ? null : o)}
            onFeedback={setFb} partName={part.name} project={project} snapshot={() => viewer.current?.snapshot() || null}
            onSave={async (label) => { await api.saveQuote(partId, label); await loadPart(); onChanged() }} quotes={part.quotes} />}
          {tab === 'rfq' && <RfqPanel an={an} project={project} />}
          {tab === 'history' && <HistoryPanel part={part} an={an} />}
        </div>
      </aside>
      {fb && <FeedbackModal draft={fb} part={part} project={project} info={info} onClose={() => setFb(null)} />}
    </div>
  )
}

export type { Feature }
