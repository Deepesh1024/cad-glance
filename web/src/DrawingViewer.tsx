import { useEffect, useRef, useState } from 'react'
import type { SheetPage } from './api'

export interface Mark { box: [number, number, number, number]; tone: string; title?: string }

interface Props {
  partId: string
  pages: SheetPage[]
  page: number
  onPage: (n: number) => void
  marks: Mark[]
  focus: Mark | null
}

// Pan with drag, zoom with the wheel (towards the pointer), double-click to fit.
export default function DrawingViewer({ partId, pages, page, onPage, marks, focus }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const [t, setT] = useState({ k: 1, x: 0, y: 0 })
  const drag = useRef<{ x: number; y: number; tx: number; ty: number } | null>(null)
  const pg = pages.find((x) => x.page === page) || pages[0]

  const fit = () => {
    const el = box.current
    if (!el || !pg) return
    const k = Math.min(el.clientWidth / pg.width, el.clientHeight / pg.height) * 0.96
    setT({ k, x: (el.clientWidth - pg.width * k) / 2, y: (el.clientHeight - pg.height * k) / 2 })
  }
  useEffect(fit, [pg?.image, partId]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(() => fit())
    ro.observe(el)
    return () => ro.disconnect()
  }, [pg?.image]) // eslint-disable-line react-hooks/exhaustive-deps

  // bring a focused mark into view
  useEffect(() => {
    const el = box.current
    if (!focus || !el || !pg) return
    const [x0, y0, x1, y1] = focus.box
    const cx = ((x0 + x1) / 2) * pg.width, cy = ((y0 + y1) / 2) * pg.height
    const k = Math.max(t.k, (Math.min(el.clientWidth / pg.width, el.clientHeight / pg.height) * 2.2))
    setT({ k, x: el.clientWidth / 2 - cx * k, y: el.clientHeight / 2 - cy * k })
  }, [focus]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const el = box.current
    if (!el) return
    const wheel = (e: WheelEvent) => {
      e.preventDefault()
      const r = el.getBoundingClientRect()
      const mx = e.clientX - r.left, my = e.clientY - r.top
      setT((o) => {
        const k = Math.min(12, Math.max(0.05, o.k * Math.exp(-e.deltaY * 0.0015)))
        return { k, x: mx - ((mx - o.x) * k) / o.k, y: my - ((my - o.y) * k) / o.k }
      })
    }
    el.addEventListener('wheel', wheel, { passive: false })
    return () => el.removeEventListener('wheel', wheel)
  }, [])

  if (!pg) return <div className="empty-view">No drawing in this part.</div>
  return (
    <div className="drawing-viewer">
      <div ref={box} className="drawing-stage" onDoubleClick={fit}
        onPointerDown={(e) => { drag.current = { x: e.clientX, y: e.clientY, tx: t.x, ty: t.y }; (e.target as HTMLElement).setPointerCapture?.(e.pointerId) }}
        onPointerMove={(e) => { const d = drag.current; if (d) setT((o) => ({ ...o, x: d.tx + e.clientX - d.x, y: d.ty + e.clientY - d.y })) }}
        onPointerUp={() => { drag.current = null }}>
        <div className="drawing-sheet" style={{ width: pg.width, height: pg.height, transform: `translate(${t.x}px, ${t.y}px) scale(${t.k})` }}>
          <img src={`/api/parts/${partId}/file/${pg.image}`} width={pg.width} height={pg.height} draggable={false} alt="Drawing" />
          <svg className="drawing-marks" viewBox={`0 0 ${pg.width} ${pg.height}`} width={pg.width} height={pg.height}>
            {marks.map((m, i) => (
              <rect key={i} className={`mark ${m.tone}`} x={m.box[0] * pg.width - 4} y={m.box[1] * pg.height - 4}
                width={(m.box[2] - m.box[0]) * pg.width + 8} height={(m.box[3] - m.box[1]) * pg.height + 8} rx={4}
                vectorEffect="non-scaling-stroke">
                {m.title ? <title>{m.title}</title> : null}
              </rect>
            ))}
            {focus && (
              <rect className="mark focus" x={focus.box[0] * pg.width - 8} y={focus.box[1] * pg.height - 8}
                width={(focus.box[2] - focus.box[0]) * pg.width + 16} height={(focus.box[3] - focus.box[1]) * pg.height + 16}
                rx={6} vectorEffect="non-scaling-stroke" />
            )}
          </svg>
        </div>
      </div>
      <div className="drawing-tools">
        {pages.length > 1 && (
          <select value={page} onChange={(e) => onPage(Number(e.target.value))}>
            {pages.map((x) => <option key={x.page} value={x.page}>Page {x.page}</option>)}
          </select>
        )}
        <button onClick={() => setT((o) => ({ ...o, k: o.k * 1.25 }))} title="Zoom in">+</button>
        <button onClick={() => setT((o) => ({ ...o, k: o.k / 1.25 }))} title="Zoom out">−</button>
        <button onClick={fit} title="Fit the sheet">Fit</button>
        <span className="muted small">{pg.has_text ? 'PDF text found: every value is checked against it' : 'Image only: values are not checked against text'}</span>
      </div>
    </div>
  )
}
