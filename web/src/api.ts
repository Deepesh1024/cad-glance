// Typed calls to the workspace API (api/app.py).

export type Json = any // eslint-disable-line @typescript-eslint/no-explicit-any

export interface Info {
  reader: { kind: string; label: string; privacy: string | null }
  hosted: boolean
  auto_read?: boolean
  kinds: string[]
  issues_repo: string
  materials: string[]
  treatments: string[]
}

export interface Sample {
  id: string
  family: 'block' | 'shaft' | 'flange'
  title: string
  material: string | null
  drawing_no: string | null
  envelope: Json
}

export interface QuoteRow { id: string; created: number; label: string; summary: { currency: string; breaks: [number, number][] } }

export interface PartSummary {
  id: string
  project_id: string
  name: string
  sample: string | null
  files: { model?: string; drawing?: string; pages?: number }
  has_model: boolean
  model_source: string | null
  has_reading: boolean
  quotes: QuoteRow[]
}

export interface Project {
  id: string
  name: string
  customer: string | null
  rfq_text: string | null
  due: string | null
  status: string
  notes: string | null
  created: number
  updated: number
  n_parts?: number
  parts?: PartSummary[]
}

export interface SheetPage {
  page: number
  image: string
  width: number
  height: number
  has_text: boolean
  texts: { text: string; box: [number, number, number, number] }[]
}

export interface Features {
  part_type: 'turned' | 'prismatic' | null
  bbox: { min: number[]; max: number[]; size: number[] }
  volume_mm3: number
  area_mm2: number
  faces?: number
  face_area?: number[]
  face_types?: Record<string, number>
  holes: Json[] | null
  pockets?: Json[]
  profile?: Json
  outer_faces?: number[]
  tap_candidates?: string[]
  mesh_only?: boolean
  triangles?: number
}

export interface Part {
  id: string
  project_id: string
  name: string
  sample: string | null
  files: { model?: string; drawing?: string; pages?: number }
  model: { source: string; file: string; kind: string; features: Features; notes: string[]; version: string } | null
  reading: Json | null
  edits: Record<string, Json>
  settings: Json
  sheet: { pages: SheetPage[] } | null
  answers: Record<string, Json>
  quotes: QuoteRow[]
  memory_hints?: Record<string, Record<string, number>>
}

export interface Op {
  op: number
  name: string
  machine: string
  setup_min: number
  cycle_min: number
  setup_cost: number
  cycle_cost: number
  basis: string
  from: string[]
  faces?: number[]
}

export interface Agreement {
  topic: string
  status: 'agrees' | 'differs' | 'model only' | 'drawing only'
  note?: string
  faces: number[]
  drawing?: number
  model?: number
}

export interface Analysis {
  merged: Json
  agreement: Agreement[]
  checks: { level: string; topic: string; finding: string; why?: string; source?: string }[]
  estimate: Json
  face_cost: Record<string, number>
  quantities_from: string
  rfq: { found: Json; compare: { level: string; finding: string; source?: string }[] } | null
  similar: { id: string; name: string; project: string; project_id: string; score: number; differences: string[]; summary: Json }[]
  shop: { currency: string; rates: Record<string, number> }
}

export interface MeshData {
  faces: { id: number; type: string; positions: number[]; indices: number[] }[]
  edges: number[][]
  bbox: { min: number[]; max: number[] }
}

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method, credentials: 'same-origin' }
  if (body instanceof FormData) init.body = body
  else if (body !== undefined) {
    init.body = JSON.stringify(body)
    init.headers = { 'Content-Type': 'application/json' }
  }
  const r = await fetch(url, init)
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`
    try {
      const j = await r.json()
      if (j.detail) msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch { /* not JSON */ }
    throw new Error(msg)
  }
  try {
    return (await r.json()) as T
  } catch {
    throw new Error('starting') // the server answered with a page, not data: it is still starting up
  }
}

export const sleep = (ms: number) => new Promise((res) => setTimeout(res, ms))

export interface Job { status: 'running' | 'done' | 'error'; kind: string; elapsed: number; error?: string; result?: Json }

export const api = {
  info: () => call<Info>('GET', '/api/info'),
  samples: () => call<{ samples: Sample[] }>('GET', '/api/samples'),
  projects: () => call<Project[]>('GET', '/api/projects'),
  project: (id: string) => call<Project>('GET', `/api/projects/${id}`),
  createProject: (b: Partial<Project>) => call<Project>('POST', '/api/projects', b),
  fromSample: (samples: string[], withModel = true) =>
    call<Project>('POST', '/api/projects/from-sample', { samples, with_model: withModel }),
  updateProject: (id: string, b: Partial<Project>) => call<Project>('PATCH', `/api/projects/${id}`, b),
  deleteProject: (id: string) => call<{ ok: boolean }>('DELETE', `/api/projects/${id}`),
  addSamplePart: (prid: string, sample: string, withModel = true) =>
    call<Part>('POST', `/api/projects/${prid}/parts`, { sample, with_model: withModel }),
  uploadPart: (prid: string, files: File[], name?: string) => {
    const f = new FormData()
    files.forEach((x) => f.append('files', x))
    if (name) f.append('name', name)
    return call<Part>('POST', `/api/projects/${prid}/parts`, f)
  },
  addFiles: (pid: string, files: File[]) => {
    const f = new FormData()
    files.forEach((x) => f.append('files', x))
    return call<Part>('POST', `/api/parts/${pid}/files`, f)
  },
  part: (id: string) => call<Part>('GET', `/api/parts/${id}`),
  updatePart: (id: string, b: Json) => call<Part>('PATCH', `/api/parts/${id}`, b),
  deletePart: (id: string) => call<{ ok: boolean }>('DELETE', `/api/parts/${id}`),
  mesh: (id: string) => call<MeshData>('GET', `/api/parts/${id}/mesh`),
  read: (id: string, kind: string) => call<Json>('POST', `/api/parts/${id}/read/${kind}`),
  readJob: (id: string, kind: string) => call<{ job: string }>('POST', `/api/parts/${id}/read/${kind}?background=1`),
  job: (jid: string) => call<Job>('GET', `/api/jobs/${jid}`),
  warm: () => call<{ state: string }>('GET', '/api/warm'),
  editAnswer: (id: string, kind: string, answer: Json, revert = false) =>
    call<Part>('PUT', `/api/parts/${id}/answers/${kind}`, { answer, revert }),
  rebuild: (id: string) => call<Part>('POST', `/api/parts/${id}/rebuild`),
  analyze: (id: string, b: Json) => call<Analysis>('POST', `/api/parts/${id}/analyze`, b),
  saveQuote: (id: string, label?: string) => call<{ id: string }>('POST', `/api/parts/${id}/quotes`, { label }),
  quote: (qid: string) => call<Json>('GET', `/api/quotes/${qid}`),
  shop: () => call<{ shop: Json; overrides: Json }>('GET', '/api/shop'),
  putShop: (overrides: Json) => call<{ shop: Json; overrides: Json }>('PUT', '/api/shop', { overrides }),
  memory: () => call<Json>('GET', '/api/memory'),
  feedback: (b: Json) => call<{ issue_url: string; body: string; title: string }>('POST', '/api/feedback', b),
}

export const KIND_LABEL: Record<string, string> = {
  read_title: 'Title block',
  read_dims: 'Dimensions',
  read_callouts: 'Callouts',
  extract_holes: 'Hole table',
  extract_envelope: 'Stock size',
  extract_profile: 'Shaft profile',
}

export function money(v: number | null | undefined, cur = 'USD') {
  if (v === null || v === undefined || Number.isNaN(v)) return '–'
  return new Intl.NumberFormat('en', { style: 'currency', currency: cur, maximumFractionDigits: 2 }).format(v)
}

export function ago(t: number) {
  const s = Date.now() / 1000 - t
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.round(s / 60)} min ago`
  if (s < 86400) return `${Math.round(s / 3600)} h ago`
  return new Date(t * 1000).toLocaleDateString()
}
