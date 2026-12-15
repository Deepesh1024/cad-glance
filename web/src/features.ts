// Turn one analysis into features that the 3D view, the drawing and the quote all point at.
import type { Agreement, Analysis, Features, Json, Op, SheetPage } from './api'
import type { Mark } from './DrawingViewer'

export interface Feature {
  key: string
  kind: 'stock' | 'hole' | 'segment' | 'groove' | 'cross' | 'thread' | 'pocket'
  label: string
  detail: string
  faces: number[]
  status?: Agreement['status']
  note?: string
  ops: Op[]
  cost: number
  tokens: string[]
}

// Fixed order, never cycled: feature identity (categorical)
export const CAT = ['#2f6fdf', '#0e9384', '#7a5af8', '#d4458c', '#c4661f', '#3f8f2f', '#1a8fbf', '#8d6a3e']
// Reserved for agreement state, always shown with a word as well
export const STATUS: Record<string, string> = {
  agrees: '#2f9e5b', differs: '#e0a21a', 'model only': '#4a86d8', 'drawing only': '#d6453d',
}
export const NEUTRAL = '#b9c0ca'

const n = (v: Json) => (v === null || v === undefined || v === '' ? null : Number(v))
const fmt = (v: Json) => (n(v) === null ? '?' : String(+Number(v).toFixed(3)))

export function opCost(op: Op, qty: number) {
  return (op.cycle_cost || 0) + (op.setup_cost || 0) / Math.max(1, qty)
}

export function buildFeatures(a: Analysis | null, feats: Features | null | undefined, qty: number): Feature[] {
  if (!a) return []
  const m = a.merged || {}
  const ops: Op[] = a.estimate?.routing || []
  const out: Feature[] = []
  const agreeBy = (faces: number[]) => a.agreement.find((g) => g.faces.length && faces.some((f) => g.faces.includes(f)))
  const opsOn = (faces: number[]) => ops.filter((o) => (o.faces || []).some((f) => faces.includes(f)))
  const costOn = (faces: number[]) => {
    let c = 0
    for (const [f, v] of Object.entries(a.face_cost || {})) if (faces.includes(Number(f))) c += v
    return c
  }
  const env = m.extract_envelope
  if (env?._faces?.length) {
    const faces: number[] = env._faces
    const label = env.type === 'turned' ? `Ø${fmt(env.max_dia)} × ${fmt(env.length)}` : `${fmt(env.length)} × ${fmt(env.width)} × ${fmt(env.height)}`
    out.push({ key: 'stock', kind: 'stock', label: env.type === 'turned' ? 'Turned outside' : 'Outside faces', detail: label,
      faces, ops: opsOn(faces), cost: costOn(faces), tokens: [], status: undefined })
  }
  ;(m.extract_holes || []).forEach((h: Json, i: number) => {
    const faces: number[] = h._faces || []
    if (!faces.length) return
    const size = h.thread ? h.thread : `Ø${fmt(h.dia)}`
    const extra = [h.fit, h.cbore_dia ? `⌴Ø${fmt(h.cbore_dia)}` : null, h.csk_dia ? `⌵Ø${fmt(h.csk_dia)}` : null,
      h.pcd ? `on PCD Ø${fmt(h.pcd)}` : null].filter(Boolean).join(' ')
    const g = agreeBy(faces)
    out.push({ key: `hole-${i}`, kind: 'hole', label: `${h.count}× ${size}`,
      detail: `${extra ? extra + ', ' : ''}${h.depth === 'THRU' || h.depth === null ? 'through' : fmt(h.depth) + ' deep'}`,
      faces, status: g?.status, note: g?.note, ops: opsOn(faces), cost: costOn(faces),
      tokens: [h.thread ? String(h.thread).split(/[x×-]/)[0] : `Ø${fmt(h.dia)}`].filter(Boolean) })
  })
  const prof = m.extract_profile
  ;(prof?.segments || []).forEach((s: Json, i: number) => {
    const faces: number[] = s._faces || []
    if (!faces.length) return
    const g = agreeBy(faces)
    out.push({ key: `seg-${i}`, kind: 'segment', label: `Ø${fmt(s.dia)}${s.tol ? ' ' + s.tol : ''}`,
      detail: `${fmt(s.length)} mm long`, faces, status: g?.status, note: g?.note, ops: opsOn(faces), cost: costOn(faces),
      tokens: [`Ø${fmt(s.dia)}`] })
  })
  if (prof?.thread?._faces?.length) {
    const faces = prof.thread._faces
    out.push({ key: 'thread', kind: 'thread', label: String(prof.thread.size), detail: `${fmt(prof.thread.length)} mm, ${prof.thread.end} end`,
      faces, ops: opsOn(faces).filter((o) => /thread/i.test(o.name)), cost: 0, tokens: [String(prof.thread.size).split(/[x×-]/)[0]] })
  }
  if (prof?.groove?._faces?.length) {
    const faces = prof.groove._faces
    out.push({ key: 'groove', kind: 'groove', label: `Groove Ø${fmt(prof.groove.dia)}`, detail: `${fmt(prof.groove.width)} mm wide`,
      faces, status: agreeBy(faces)?.status, ops: opsOn(faces), cost: costOn(faces), tokens: ['GROOVE', `Ø${fmt(prof.groove.dia)}`] })
  }
  if (prof?.cross_hole?._faces?.length) {
    const faces = prof.cross_hole._faces
    out.push({ key: 'cross', kind: 'cross', label: `Cross hole Ø${fmt(prof.cross_hole.dia)}`, detail: `at ${fmt(prof.cross_hole.x)} mm`,
      faces, status: agreeBy(faces)?.status, ops: opsOn(faces), cost: costOn(faces), tokens: [`Ø${fmt(prof.cross_hole.dia)}`] })
  }
  ;(feats?.pockets || []).forEach((pk: Json, i: number) => {
    const faces: number[] = pk.faces
    out.push({ key: `pocket-${i}`, kind: 'pocket', label: `Pocket ${fmt(pk.depth)} deep`,
      detail: `${(pk.volume / 1000).toFixed(1)} cm³ removed`, faces, ops: opsOn(faces), cost: costOn(faces), tokens: [] })
  })
  void qty
  return out
}

export function faceIndex(features: Feature[]) {
  const map = new Map<number, Feature>()
  for (const f of features) if (f.kind !== 'stock' && f.kind !== 'thread') for (const id of f.faces) map.set(id, f)
  for (const f of features) for (const id of f.faces) if (!map.has(id)) map.set(id, f)
  return map
}

// sequential ramp, one hue, light to dark
const RAMP = ['#fdeedd', '#fbd3ad', '#f6b17a', '#ee8b49', '#d96a26', '#b24f15', '#863a0e']
export function costColour(v: number, max: number) {
  if (!max || v <= 0) return '#eef0f3'
  const t = Math.min(1, Math.sqrt(v / max))
  return RAMP[Math.min(RAMP.length - 1, Math.floor(t * (RAMP.length - 1) + 0.5))]
}
export const COST_RAMP = RAMP

// Find a feature's text on the sheet (callouts, sizes), for marking the drawing
const bare = (s: string) => s.replace(/\s+/g, '').replace(/×/g, 'x').toUpperCase()
export function findOnSheet(page: SheetPage | undefined, tokens: string[], limit = 6): Mark[] {
  if (!page || !tokens.length) return []
  const out: Mark[] = []
  for (const t of page.texts) {
    const b = bare(t.text)
    if (tokens.some((k) => k && b.includes(bare(k)) && (!/^Ø/.test(k) || new RegExp(bare(k).replace('.', '\\.') + '(?![\\d.])').test(b)))) {
      out.push({ box: t.box, tone: 'feature', title: t.text })
      if (out.length >= limit) break
    }
  }
  return out
}

export function findText(page: SheetPage | undefined, text: string | null | undefined): Mark | null {
  if (!page || !text) return null
  const want = bare(String(text))
  if (!want) return null
  const exact = page.texts.find((t) => bare(t.text) === want)
  const hit = exact || page.texts.find((t) => bare(t.text).includes(want)) || page.texts.find((t) => want.includes(bare(t.text)) && bare(t.text).length > 3)
  return hit ? { box: hit.box, tone: 'focus', title: hit.text } : null
}
