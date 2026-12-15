import { useEffect, useImperativeHandle, useRef, useState, forwardRef } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import type { MeshData } from './api'

export type Display = 'shaded' | 'xray' | 'wire'
export type ViewName = 'iso' | 'front' | 'back' | 'top' | 'bottom' | 'right' | 'left'
export interface Label { key: string; text: string; sub?: string; faces: number[]; tone?: string }
export interface Section { on: boolean; axis: 'x' | 'y' | 'z'; at: number; flip: boolean }

export interface ViewerHandle { view: (v: ViewName) => void; fit: () => void; snapshot: () => string | null }

interface Props {
  mesh: MeshData | null
  colourOf: (face: number) => string
  highlight: Set<number> | null
  selected: number | null
  display: Display
  section: Section
  measuring: boolean
  labels: Label[]
  showLabels: boolean
  showEdges: boolean
  onHover?: (face: number | null, x: number, y: number) => void
  onPick?: (face: number | null) => void
  onLabel?: (key: string) => void
}

const BASE = new THREE.Color('#b9c0ca')
const DIM = new THREE.Color('#e9ecf1')
const ACCENT = new THREE.Color('#ff7a1a')
const DIRS: Record<ViewName, [number, number, number]> = {
  iso: [1, -1.25, 0.9], front: [0, -1, 0], back: [0, 1, 0], top: [0, 0, 1], bottom: [0, 0, -1], right: [1, 0, 0],
  left: [-1, 0, 0],
}

const Viewer3D = forwardRef<ViewerHandle, Props>(function Viewer3D(p, ref) {
  const host = useRef<HTMLDivElement>(null)
  const labelHost = useRef<HTMLDivElement>(null)
  const st = useRef<{
    renderer?: THREE.WebGLRenderer; scene?: THREE.Scene; camera?: THREE.PerspectiveCamera; controls?: OrbitControls
    group?: THREE.Group; faces: Map<number, THREE.Mesh>; edges?: THREE.LineSegments; plane: THREE.Plane
    centre: THREE.Vector3; radius: number; tween?: { from: THREE.Vector3; to: THREE.Vector3; t0: number; target: THREE.Vector3 }
    centroids: Map<number, THREE.Vector3>; capMat?: THREE.Material; grid?: THREE.GridHelper
    measure: THREE.Vector3[]; measureObj?: THREE.Group; props: Props
  }>({ faces: new Map(), plane: new THREE.Plane(new THREE.Vector3(-1, 0, 0), 0), centre: new THREE.Vector3(),
    radius: 50, centroids: new Map(), measure: [], props: p })
  st.current.props = p
  const [measureText, setMeasureText] = useState<{ text: string; x: number; y: number } | null>(null)

  // ------------------------------------------------------------------------------------- scene, once
  useEffect(() => {
    const el = host.current!
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true })
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    renderer.localClippingEnabled = true
    renderer.outputColorSpace = THREE.SRGBColorSpace
    el.appendChild(renderer.domElement)
    const scene = new THREE.Scene()
    const pmrem = new THREE.PMREMGenerator(renderer)
    scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture
    scene.environmentIntensity = 0.55
    const key = new THREE.DirectionalLight(0xffffff, 1.4)
    key.position.set(1, -2, 3)
    const fill = new THREE.DirectionalLight(0xdfe8ff, 0.5)
    fill.position.set(-2, 1.5, 1)
    scene.add(key, fill, new THREE.AmbientLight(0xffffff, 0.15))
    const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 100000)
    camera.up.set(0, 0, 1)
    const controls = new OrbitControls(camera, renderer.domElement)
    controls.enableDamping = true
    controls.dampingFactor = 0.12
    Object.assign(st.current, { renderer, scene, camera, controls })

    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight
      renderer.setSize(w, h, false)
      renderer.domElement.style.width = '100%'
      renderer.domElement.style.height = '100%'
      camera.aspect = w / Math.max(h, 1)
      camera.updateProjectionMatrix()
    }
    let lastW = 0
    const ro = new ResizeObserver(() => {
      resize()
      const w = el.clientWidth
      if (lastW && Math.abs(w - lastW) / lastW > 0.25 && st.current.props.mesh) setView('iso', false)
      lastW = w
    })
    ro.observe(el)
    resize()

    let raf = 0
    const loop = () => {
      raf = requestAnimationFrame(loop)
      const s = st.current
      if (s.tween) {
        const k = Math.min(1, (performance.now() - s.tween.t0) / 380)
        const e = 1 - Math.pow(1 - k, 3)
        camera.position.lerpVectors(s.tween.from, s.tween.to, e)
        controls.target.copy(s.tween.target)
        if (k >= 1) s.tween = undefined
      }
      controls.update()
      renderer.render(scene, camera)
      placeLabels()
    }
    loop()

    // picking
    const ray = new THREE.Raycaster()
    const ndc = new THREE.Vector2()
    let down: { x: number; y: number } | null = null
    const hit = (ev: PointerEvent) => {
      const r = renderer.domElement.getBoundingClientRect()
      ndc.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1)
      ray.setFromCamera(ndc, camera)
      const objs = [...st.current.faces.values()].filter((m) => m.visible)
      const hits = ray.intersectObjects(objs, false)
      const sec = st.current.props.section
      const h = hits.find((x) => !sec.on || st.current.plane.distanceToPoint(x.point) >= -1e-6)
      return h ? { face: h.object.userData.face as number, point: h.point } : null
    }
    const move = (ev: PointerEvent) => {
      if (down) return
      const h = hit(ev)
      const r = renderer.domElement.getBoundingClientRect()
      st.current.props.onHover?.(h ? h.face : null, ev.clientX - r.left, ev.clientY - r.top)
      renderer.domElement.style.cursor = h ? 'pointer' : 'grab'
    }
    const pdown = (ev: PointerEvent) => { down = { x: ev.clientX, y: ev.clientY } }
    const pup = (ev: PointerEvent) => {
      const d = down
      down = null
      if (!d || Math.hypot(ev.clientX - d.x, ev.clientY - d.y) > 4) return
      const h = hit(ev)
      const s = st.current
      if (s.props.measuring) {
        if (!h) return
        if (s.measure.length >= 2) s.measure = []
        s.measure.push(h.point.clone())
        drawMeasure()
        return
      }
      s.props.onPick?.(h ? h.face : null)
    }
    const leave = () => st.current.props.onHover?.(null, 0, 0)
    renderer.domElement.addEventListener('pointermove', move)
    renderer.domElement.addEventListener('pointerdown', pdown)
    renderer.domElement.addEventListener('pointerup', pup)
    renderer.domElement.addEventListener('pointerleave', leave)
    return () => {
      cancelAnimationFrame(raf)
      ro.disconnect()
      controls.dispose()
      renderer.dispose()
      pmrem.dispose()
      el.removeChild(renderer.domElement)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // --------------------------------------------------------------------------------------- the part
  useEffect(() => {
    const s = st.current
    const { scene } = s
    if (!scene) return
    if (s.group) {
      scene.remove(s.group)
      s.group.traverse((o) => {
        const m = o as THREE.Mesh
        m.geometry?.dispose?.()
        ;(m.material as THREE.Material)?.dispose?.()
      })
    }
    if (s.grid) scene.remove(s.grid)
    s.faces.clear()
    s.centroids.clear()
    s.measure = []
    drawMeasure()
    if (!p.mesh) return
    const g = new THREE.Group()
    for (const f of p.mesh.faces) {
      const geo = new THREE.BufferGeometry()
      geo.setAttribute('position', new THREE.Float32BufferAttribute(f.positions, 3))
      geo.setIndex(f.indices)
      geo.computeVertexNormals()
      geo.computeBoundingSphere()
      const mat = new THREE.MeshStandardMaterial({ color: BASE, metalness: 0.15, roughness: 0.55, side: THREE.DoubleSide,
        clippingPlanes: [s.plane], clipShadows: true, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 })
      const m = new THREE.Mesh(geo, mat)
      m.userData.face = f.id
      s.faces.set(f.id, m)
      if (geo.boundingSphere) s.centroids.set(f.id, geo.boundingSphere.center.clone())
      g.add(m)
    }
    const segs: number[] = []
    for (const e of p.mesh.edges) {
      for (let i = 0; i + 5 < e.length; i += 3) segs.push(e[i], e[i + 1], e[i + 2], e[i + 3], e[i + 4], e[i + 5])
    }
    const eg = new THREE.BufferGeometry()
    eg.setAttribute('position', new THREE.Float32BufferAttribute(segs, 3))
    s.edges = new THREE.LineSegments(eg, new THREE.LineBasicMaterial({ color: 0x1b1f27, transparent: true, opacity: 0.85,
      clippingPlanes: [s.plane] }))
    g.add(s.edges)
    scene.add(g)
    s.group = g
    const b = p.mesh.bbox
    const min = new THREE.Vector3(...(b.min as [number, number, number]))
    const max = new THREE.Vector3(...(b.max as [number, number, number]))
    s.centre = min.clone().add(max).multiplyScalar(0.5)
    s.radius = Math.max(1, max.distanceTo(min) / 2)
    const size = Math.max(max.x - min.x, max.y - min.y) * 1.8
    const step = Math.pow(10, Math.floor(Math.log10(size / 4)))
    const grid = new THREE.GridHelper(Math.ceil(size / step) * step, Math.ceil(size / step), 0xb8bec8, 0xdde1e7)
    grid.rotation.x = Math.PI / 2
    grid.position.set(s.centre.x, s.centre.y, min.z - 0.01)
    ;(grid.material as THREE.Material).transparent = true
    ;(grid.material as THREE.Material).opacity = 0.6
    scene.add(grid)
    s.grid = grid
    setView('iso', false)
    applyLook()
    applySection()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.mesh])

  // -------------------------------------------------------------------------------- look and section
  useEffect(() => { applyLook() })
  useEffect(() => { applySection() }, [p.section.on, p.section.axis, p.section.at, p.section.flip, p.mesh])
  useEffect(() => { if (!p.measuring) { st.current.measure = []; drawMeasure() } }, [p.measuring])

  function applyLook() {
    const s = st.current
    const pr = s.props
    const hl = pr.highlight && pr.highlight.size ? pr.highlight : null
    for (const [id, m] of s.faces) {
      const mat = m.material as THREE.MeshStandardMaterial
      const c = new THREE.Color(pr.colourOf(id) || '#c9ced6')
      const on = !hl || hl.has(id)
      const picked = pr.selected === id
      mat.color.copy(hl && on ? ACCENT : on ? c : DIM)
      mat.emissive.set(picked ? '#ff7a1a' : hl && on ? '#ff7a1a' : '#000000')
      mat.emissiveIntensity = picked ? 0.45 : hl && on ? 0.18 : 0
      mat.wireframe = pr.display === 'wire'
      const transparent = pr.display === 'xray' || (!!hl && !on)
      mat.transparent = transparent
      mat.opacity = pr.display === 'xray' ? (on && hl ? 0.85 : 0.28) : hl && !on ? 0.35 : 1
      mat.depthWrite = !transparent
      mat.needsUpdate = true
    }
    if (s.edges) s.edges.visible = pr.showEdges && pr.display !== 'wire'
  }

  function applySection() {
    const s = st.current
    const sec = s.props.section
    if (!s.props.mesh) return
    const b = s.props.mesh.bbox
    const i = { x: 0, y: 1, z: 2 }[sec.axis]
    const lo = b.min[i], hi = b.max[i]
    const pos = lo + (hi - lo) * sec.at
    const n = new THREE.Vector3(0, 0, 0)
    n.setComponent(i, sec.flip ? 1 : -1)
    s.plane.normal.copy(n)
    s.plane.constant = sec.flip ? -pos : pos
    if (!sec.on) { s.plane.normal.set(0, 0, -1); s.plane.constant = 1e9 }
  }

  function setView(v: ViewName, animate = true) {
    const s = st.current
    if (!s.camera || !s.controls) return
    const d = new THREE.Vector3(...DIRS[v]).normalize()
    const up = v === 'top' || v === 'bottom' ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(0, 0, 1)
    s.camera.up.copy(up)
    // fit the bounding box corners as seen from this direction, for both the vertical and horizontal field of view
    const right = new THREE.Vector3().crossVectors(up, d).normalize()
    const upv = new THREE.Vector3().crossVectors(d, right).normalize()
    const b = s.props.mesh?.bbox
    const vfov = (s.camera.fov * Math.PI) / 180
    const tanV = Math.tan(vfov / 2), tanH = tanV * s.camera.aspect
    let dist = s.radius * 3
    if (b) {
      dist = 0
      for (const x of [b.min[0], b.max[0]]) for (const y of [b.min[1], b.max[1]]) for (const z of [b.min[2], b.max[2]]) {
        const c = new THREE.Vector3(x, y, z).sub(s.centre)
        const depth = c.dot(d)
        dist = Math.max(dist, depth + Math.abs(c.dot(right)) / tanH, depth + Math.abs(c.dot(upv)) / tanV)
      }
      dist *= 1.12
    }
    const to = s.centre.clone().add(d.clone().multiplyScalar(dist))
    s.camera.near = dist / 100
    s.camera.far = dist * 100
    s.camera.updateProjectionMatrix()
    if (!animate) {
      s.camera.position.copy(to)
      s.controls.target.copy(s.centre)
      s.controls.update()
      return
    }
    s.tween = { from: s.camera.position.clone(), to, t0: performance.now(), target: s.centre.clone() }
  }

  function drawMeasure() {
    const s = st.current
    if (s.measureObj && s.group) s.group.remove(s.measureObj)
    s.measureObj = undefined
    setMeasureText(null)
    if (!s.group || !s.measure.length) return
    const grp = new THREE.Group()
    const r = s.radius * 0.012
    for (const pt of s.measure) {
      const dot = new THREE.Mesh(new THREE.SphereGeometry(r, 16, 12), new THREE.MeshBasicMaterial({ color: 0xff7a1a, depthTest: false }))
      dot.position.copy(pt)
      dot.renderOrder = 10
      grp.add(dot)
    }
    if (s.measure.length === 2) {
      const lg = new THREE.BufferGeometry().setFromPoints(s.measure)
      const line = new THREE.Line(lg, new THREE.LineBasicMaterial({ color: 0xff7a1a, depthTest: false }))
      line.renderOrder = 10
      grp.add(line)
    }
    s.group.add(grp)
    s.measureObj = grp
  }

  function placeLabels() {
    const s = st.current
    const box = labelHost.current
    if (!box || !s.camera || !s.renderer) return
    const w = s.renderer.domElement.clientWidth, h = s.renderer.domElement.clientHeight
    const proj = (v: THREE.Vector3) => {
      const q = v.clone().project(s.camera!)
      return { x: (q.x * 0.5 + 0.5) * w, y: (-q.y * 0.5 + 0.5) * h, behind: q.z > 1 }
    }
    // place each label at its feature, then push overlapping labels apart vertically
    const placed: { el: HTMLElement; x: number; y: number; w: number; h: number }[] = []
    for (const el of Array.from(box.children) as HTMLElement[]) {
      const faces = (el.dataset.faces || '').split(',').filter(Boolean).map(Number)
      const pts = faces.map((f) => s.centroids.get(f)).filter(Boolean) as THREE.Vector3[]
      if (!pts.length) { el.style.display = 'none'; continue }
      const c = pts.reduce((a, b) => a.add(b.clone()), new THREE.Vector3()).multiplyScalar(1 / pts.length)
      const q = proj(c)
      el.style.display = q.behind ? 'none' : ''
      if (!q.behind) placed.push({ el, x: q.x, y: q.y, w: el.offsetWidth || 80, h: el.offsetHeight || 20 })
    }
    placed.sort((a, b) => a.y - b.y)
    for (let i = 0; i < placed.length; i++) {
      const a = placed[i]
      for (let j = 0; j < i; j++) {
        const b = placed[j]
        if (Math.abs(a.x - b.x) < Math.max(a.w, b.w) && Math.abs(a.y - b.y) < b.h + 3) a.y = b.y + b.h + 3
      }
      // keep the whole label inside the pane (the tag sits 10px right of and 12px above its anchor)
      const x = Math.max(-6, Math.min(a.x, w - a.w - 14)), y = Math.max(16, Math.min(a.y, h - a.h))
      a.el.style.transform = `translate(${x}px, ${y}px)`
    }
    if (s.measure.length === 2) {
      const mid = s.measure[0].clone().add(s.measure[1]).multiplyScalar(0.5)
      const q = proj(mid)
      const d = s.measure[0].distanceTo(s.measure[1])
      const dx = Math.abs(s.measure[0].x - s.measure[1].x), dy = Math.abs(s.measure[0].y - s.measure[1].y),
        dz = Math.abs(s.measure[0].z - s.measure[1].z)
      const text = `${d.toFixed(2)} mm  (Δx ${dx.toFixed(2)} · Δy ${dy.toFixed(2)} · Δz ${dz.toFixed(2)})`
      setMeasureText((old) => (old && old.text === text && Math.abs(old.x - q.x) < 0.5 && Math.abs(old.y - q.y) < 0.5 ? old : { text, x: q.x, y: q.y }))
    }
  }

  useImperativeHandle(ref, () => ({
    view: (v) => setView(v),
    fit: () => setView('iso'),
    snapshot: () => st.current.renderer?.domElement.toDataURL('image/png') ?? null,
  }))

  return (
    <div className="viewer3d">
      <div ref={host} className="viewer3d-canvas" />
      <div ref={labelHost} className="viewer3d-labels" style={{ display: p.showLabels ? '' : 'none' }}>
        {p.labels.map((l) => (
          <button key={l.key} data-faces={l.faces.join(',')} className={`tag3d ${l.tone || ''}`}
            onClick={() => p.onLabel?.(l.key)}>
            <b>{l.text}</b>{l.sub ? <span>{l.sub}</span> : null}
          </button>
        ))}
      </div>
      {measureText && (
        <div className="measure-label" style={{ transform: `translate(${measureText.x}px, ${measureText.y}px)` }}>
          {measureText.text}
        </div>
      )}
    </div>
  )
})

export default Viewer3D
