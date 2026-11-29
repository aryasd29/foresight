import * as THREE from 'three'
import { riskLevel, stageOf } from '../../lib/risk'
import type { LaneState } from '../../types'

/**
 * The workshop as a small 3D scene: one lift per technician, a queue, a parts hold and a pickup row.
 * Cars drive between them when the plan changes. Everything here is drawn from the live lane state.
 */

const C = { ok: '#3fd5ff', watch: '#ffb547', late: '#ff4d5e', idle: '#3a3f48', done: '#4a515c' }
const PAINT = ['#d9dde3', '#20242b', '#8c1d24', '#1f3d6b', '#6d7480', '#b9c2cc', '#2f4f3a', '#c5a572', '#3b3f8f', '#f2f2ef']
const LANE_Z = 1.9
const BAY_Z = -3.4
const SLOTS = {
  queue: [[3.4, 6.2], [7.6, 6.2], [11.8, 6.2], [3.4, 12], [7.6, 12], [11.8, 12]],
  hold: [[-2.4, 6.2], [-2.4, 12]],
  ready: [[-12.6, 6.2], [-8.2, 6.2], [-12.6, 12], [-8.2, 12]],
} as const

type Pt = readonly [number, number]
export type Pick = { kind: 'job'; id: string } | { kind: 'tech'; id: string } | null

interface CarObj { outer: THREE.Group; ring: THREE.Mesh<THREE.RingGeometry, THREE.MeshBasicMaterial>; target: string; label: HTMLDivElement }
interface Anim { id: string; pts: Pt[]; t0: number; dur: number }
interface Trail { mesh: THREE.Mesh<THREE.TubeGeometry, THREE.MeshBasicMaterial>; t0: number; len: number }
interface Bay { bar: THREE.Mesh<THREE.BoxGeometry, THREE.MeshBasicMaterial>; glow: THREE.PointLight; x: number }

const hash = (s: string) => { let h = 0; for (const ch of s) h = (h * 31 + ch.charCodeAt(0)) | 0; return Math.abs(h) }
const easeIO = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2)

export function webglAvailable(): boolean {
  try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2') || c.getContext('webgl')) } catch { return false }
}

export class Workshop {
  private R: THREE.WebGLRenderer
  private scene = new THREE.Scene()
  private cam = new THREE.PerspectiveCamera(34, 1, 0.5, 200)
  private cars: Record<string, CarObj> = {}
  private techs: Record<string, THREE.Group> = {}
  private bays: Record<string, Bay> = {}
  private picks: THREE.Object3D[] = []
  private anims: Anim[] = []
  private trails: Trail[] = []
  private cageLight: THREE.PointLight
  private floor: THREE.Mesh | null = null
  private bayKey = ''
  private az = 0.32; private pol = 0.92; private rad = 42
  private tgt = new THREE.Vector3(0, 0, 4.4)
  private intro: number | null
  private running = true
  private frame = 0
  private ray = new THREE.Raycaster()
  private ro: ResizeObserver
  private first = true
  private risk: Record<string, number> = {}
  private selected: string | null = null
  private extra = { queue: 0, ready: 0, hold: 0 }
  private overflow: HTMLDivElement

  constructor(private canvas: HTMLCanvasElement, private wrap: HTMLElement, private labels: HTMLElement,
    private onPick: (p: Pick) => void, private reduceMotion: boolean) {
    const R = new THREE.WebGLRenderer({ canvas, antialias: true })
    R.setPixelRatio(Math.min(2, window.devicePixelRatio))
    R.shadowMap.enabled = true; R.shadowMap.type = THREE.PCFSoftShadowMap
    R.toneMapping = THREE.ACESFilmicToneMapping; R.toneMappingExposure = 1.3
    R.outputColorSpace = THREE.SRGBColorSpace
    this.R = R
    this.intro = reduceMotion ? null : performance.now()

    const S = this.scene
    S.background = new THREE.Color('#090b0e'); S.fog = new THREE.Fog('#090b0e', 50, 95)
    const env = new THREE.Scene(); env.background = new THREE.Color('#0b0d10')
    for (const [x, y, z, w, d] of [[0, 9, 0, 30, 1.2], [-8, 9, 4, 1.2, 14], [8, 9, 4, 1.2, 14], [0, 4, -12, 26, 2]]) {
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, 0.2, d), new THREE.MeshBasicMaterial({ color: '#ffffff' })); m.position.set(x, y, z); env.add(m)
    }
    const pm = new THREE.PMREMGenerator(R)
    S.environment = pm.fromScene(env, 0.04).texture
    pm.dispose()

    S.add(new THREE.HemisphereLight('#b8cde0', '#15171b', 0.9))
    const fill = new THREE.DirectionalLight('#9fc8ff', 0.7); fill.position.set(14, 10, 18); S.add(fill)
    const sun = new THREE.DirectionalLight('#fff3e6', 2.4); sun.position.set(-10, 22, 14); sun.castShadow = true
    sun.shadow.mapSize.set(2048, 2048)
    Object.assign(sun.shadow.camera, { left: -22, right: 22, top: 18, bottom: -18, near: 1, far: 70 })
    sun.shadow.bias = -0.0004; S.add(sun)

    const wallM = new THREE.MeshStandardMaterial({ color: '#1d2027', roughness: 0.9 })
    const back = new THREE.Mesh(new THREE.BoxGeometry(32, 3.4, 0.4), wallM); back.position.set(0, 1.7, -8.2); back.receiveShadow = true; S.add(back)
    const side = new THREE.Mesh(new THREE.BoxGeometry(0.4, 3.4, 24), wallM); side.position.set(-16.2, 1.7, 4); S.add(side)

    // the parts cage, lit amber while any car waits for a part
    const cage = new THREE.Group(); cage.position.set(14.2, 0, -5.6)
    const cb = new THREE.Mesh(new THREE.BoxGeometry(2.6, 2.2, 3.2, 6, 5, 7), new THREE.MeshStandardMaterial({ color: '#4a505a', metalness: 0.7, roughness: 0.4, wireframe: true }))
    cb.position.y = 1.1; cage.add(cb)
    const crateM = new THREE.MeshStandardMaterial({ color: '#6b5a43', roughness: 0.85 })
    for (const [x, y, z] of [[-0.5, 0.3, -0.6], [0.5, 0.3, -0.6], [0, 0.85, -0.6], [0, 0.3, 0.7]]) {
      const c = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.55, 0.9), crateM); c.position.set(x, y, z); c.castShadow = true; cage.add(c)
    }
    this.cageLight = new THREE.PointLight(C.watch, 0, 7, 2); this.cageLight.position.set(0, 2.6, 0); cage.add(this.cageLight); S.add(cage)

    this.overflow = document.createElement('div'); this.overflow.className = 'ws-overflow'; labels.appendChild(this.overflow)

    // orbit by dragging, zoom with the wheel, select by clicking
    let down: { x: number; y: number; az: number; pol: number; moved: boolean } | null = null
    canvas.addEventListener('pointerdown', e => { this.intro = null; down = { x: e.clientX, y: e.clientY, az: this.az, pol: this.pol, moved: false }; canvas.setPointerCapture(e.pointerId) })
    canvas.addEventListener('pointermove', e => {
      if (down) {
        const dx = e.clientX - down.x, dy = e.clientY - down.y
        if (Math.abs(dx) + Math.abs(dy) > 4) down.moved = true
        this.az = Math.max(-1.1, Math.min(1.1, down.az - dx * 0.005))
        this.pol = Math.max(0.5, Math.min(1.25, down.pol - dy * 0.004))
      } else canvas.style.cursor = this.pick(e) ? 'pointer' : 'grab'
    })
    canvas.addEventListener('pointerup', e => { if (down && !down.moved) this.onPick(this.pick(e)); down = null })
    canvas.addEventListener('wheel', e => { e.preventDefault(); this.intro = null; this.rad = Math.max(22, Math.min(62, this.rad + e.deltaY * 0.02)) }, { passive: false })
    this.ro = new ResizeObserver(() => this.resize()); this.ro.observe(wrap)
    this.resize()
    this.frame = requestAnimationFrame(this.loop)
  }

  /** Bring the scene in line with the lane: lifts, cars, technicians, colours. */
  sync(state: LaneState, selected: string | null) {
    this.selected = selected
    this.risk = Object.fromEntries(Object.entries(state.forecast.jobs).map(([id, f]) => [id, f.p_late]))
    this.buildBays(state)

    const pos: Record<string, Pt> = {}
    const queue: string[] = [], hold: string[] = [], ready: string[] = []
    const techOf: Record<string, string> = {}
    for (const [t, ids] of Object.entries(state.plan)) for (const id of ids) techOf[id] = t
    for (const j of Object.values(state.jobs)) {
      const stage = stageOf(j, state.clock)
      if (stage === 'cancelled' || stage === 'no_show') continue
      if (stage === 'done') ready.push(j.id)
      else if (stage === 'in_bay' && this.bays[techOf[j.id]]) pos[j.id] = [this.bays[techOf[j.id]].x, BAY_Z]
      else if (stage === 'waiting_part') hold.push(j.id)
      else if (techOf[j.id]) queue.push(j.id)
    }
    const start = (id: string) => state.forecast.jobs[id]?.plan_start ?? 99
    queue.sort((a, b) => start(a) - start(b))
    ready.sort((a, b) => (state.forecast.jobs[b]?.plan_end ?? 0) - (state.forecast.jobs[a]?.plan_end ?? 0))
    const place = (ids: string[], slots: readonly (readonly number[])[], key: keyof typeof this.extra) => {
      ids.slice(0, slots.length).forEach((id, i) => { pos[id] = [slots[i][0], slots[i][1]] })
      this.extra[key] = Math.max(0, ids.length - slots.length)
    }
    place(queue, SLOTS.queue, 'queue'); place(hold, SLOTS.hold, 'hold'); place(ready, SLOTS.ready, 'ready')
    const more = [this.extra.queue && `${this.extra.queue} more in the queue`, this.extra.hold && `${this.extra.hold} more waiting for parts`, this.extra.ready && `${this.extra.ready} more ready`].filter(Boolean)
    this.overflow.textContent = more.join(' · ')
    this.overflow.hidden = more.length === 0

    const now = performance.now()
    for (const id of Object.keys(this.cars)) if (!pos[id]) this.removeCar(id)
    const movers: [string, Pt[], boolean][] = []
    for (const j of Object.values(state.jobs)) {
      const p = pos[j.id]; if (!p) continue
      let o = this.cars[j.id]
      if (!o) {
        o = this.makeCar(j.id, j.car)
        if (this.first || this.reduceMotion) o.outer.position.set(p[0], 0, p[1])
        else { o.outer.position.set(17, 0, LANE_Z); movers.push([j.id, [[17, LANE_Z], [17, LANE_Z], [p[0], LANE_Z], p], false]) }
        o.target = p.join()
      } else if (o.target !== p.join()) {
        const fromBay = o.outer.position.z < 0
        if (this.reduceMotion) o.outer.position.set(p[0], 0, p[1])
        else movers.push([j.id, [[o.outer.position.x, o.outer.position.z], [o.outer.position.x, LANE_Z], [p[0], LANE_Z], p], fromBay])
        o.target = p.join()
      }
      const r = this.risk[j.id] ?? 0, sel = selected === j.id, done = j.status === 'done'
      o.ring.material.color.set(sel ? '#ffffff' : done ? C.done : C[riskLevel(r)])
      o.ring.material.opacity = sel ? 0.95 : done ? 0.2 : r >= 0.15 ? 0.8 : 0.35
      o.label.className = `ws-label ws-${done ? 'done' : riskLevel(r)}${sel ? ' ws-sel' : ''}`
      o.label.textContent = j.car
    }
    // cars leaving a bay go first, then a short gap between each so they never collide on the lane
    let delay = 0
    movers.sort((a, b) => Number(b[2]) - Number(a[2])).forEach(([id, pts]) => {
      this.anims = this.anims.filter(a => a.id !== id)
      this.anims.push({ id, pts, t0: now + delay, dur: 2400 })
      const path = new THREE.CurvePath<THREE.Vector3>()
      for (let i = 0; i < 3; i++) if (pts[i][0] !== pts[i + 1][0] || pts[i][1] !== pts[i + 1][1])
        path.add(new THREE.LineCurve3(new THREE.Vector3(pts[i][0], 0.06, pts[i][1]), new THREE.Vector3(pts[i + 1][0], 0.06, pts[i + 1][1])))
      if (path.curves.length) {
        const waiting = hold.includes(id)
        const mesh = new THREE.Mesh(new THREE.TubeGeometry(path, 90, 0.09, 6, false), new THREE.MeshBasicMaterial({ color: waiting ? C.watch : C.ok, transparent: true, opacity: 0, depthWrite: false }))
        this.scene.add(mesh); this.trails.push({ mesh, t0: now + delay - 300, len: 2700 })
      }
      delay += 1300
    })

    // lifts: cyan working, amber if its car is at risk, red if a part holds it, dark when empty
    for (const t of state.technicians) {
      const bay = this.bays[t.id]; if (!bay) continue
      const inBay = (state.plan[t.id] || []).find(id => state.jobs[id]?.status === 'in_progress')
      const gone = state.clock >= t.shift_end
      const c = gone ? C.idle : inBay ? C[riskLevel(this.risk[inBay] ?? 0)] : C.idle
      bay.bar.material.color.set(c); bay.glow.color.set(c); bay.glow.intensity = inBay && !gone ? 6 : 1
      let m = this.techs[t.id]
      if (!m) m = this.techs[t.id] = this.makeTech(t.id)
      m.visible = !gone
      m.position.set(bay.x + 1.95, 0, -1.2)
    }
    for (const id of Object.keys(this.techs)) if (!this.bays[id]) { this.scene.remove(this.techs[id]); delete this.techs[id] }
    this.cageLight.intensity = hold.length ? 12 : 0
    this.first = false
  }

  dispose() {
    this.running = false
    cancelAnimationFrame(this.frame)
    this.ro.disconnect()
    this.scene.traverse(o => {
      const m = o as THREE.Mesh
      if (m.geometry) m.geometry.dispose()
      const mat = m.material as THREE.Material | THREE.Material[] | undefined
      if (Array.isArray(mat)) mat.forEach(x => x.dispose()); else mat?.dispose()
    })
    this.R.dispose()
    this.labels.innerHTML = ''
  }

  // ------------------------------------------------------------------ building

  private buildBays(state: LaneState) {
    const key = state.technicians.map(t => `${t.id}:${t.bay}`).join('|')
    if (key === this.bayKey) return
    this.bayKey = key
    for (const b of Object.values(this.bays)) { this.scene.remove(b.bar); this.scene.remove(b.glow) }
    this.scene.children.filter(o => o.userData.bayPart).forEach(o => this.scene.remove(o))
    this.bays = {}
    const n = Math.max(1, state.technicians.length), gap = Math.min(4.6, 28 / n)
    const postM = new THREE.MeshStandardMaterial({ color: '#3a3f48', metalness: 0.8, roughness: 0.35 })
    state.technicians.forEach((t, i) => {
      const x = (i - (n - 1) / 2) * gap
      for (const dx of [-1.55, 1.55]) {
        const p = new THREE.Mesh(new THREE.BoxGeometry(0.22, 2.6, 0.32), postM); p.position.set(x + dx, 1.3, BAY_Z); p.castShadow = true
        p.userData.bayPart = true; this.scene.add(p)
      }
      const bar = new THREE.Mesh(new THREE.BoxGeometry(3.4, 0.08, 0.06), new THREE.MeshBasicMaterial({ color: C.idle })); bar.position.set(x, 2.9, -7.98); this.scene.add(bar)
      const glow = new THREE.PointLight(C.ok, 1, 6, 2); glow.position.set(x, 2.6, -7.2); this.scene.add(glow)
      this.bays[t.id] = { bar, glow, x }
    })
    this.drawFloor(state)
  }

  private drawFloor(state: LaneState) {
    if (this.floor) { this.scene.remove(this.floor); this.floor.geometry.dispose() }
    const fc = document.createElement('canvas'); fc.width = 2048; fc.height = 1536
    const g = fc.getContext('2d')!
    g.fillStyle = '#23262c'; g.fillRect(0, 0, 2048, 1536)
    let seed = 7
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647)
    for (let i = 0; i < 9000; i++) { g.fillStyle = `rgba(255,255,255,${rnd() * 0.025})`; g.fillRect(rnd() * 2048, rnd() * 1536, 2, 2) }
    const fx = (x: number) => ((x + 16) / 32) * 2048, fz = (z: number) => ((z + 8) / 24) * 1536
    const xs = state.technicians.map(t => this.bays[t.id].x)
    const half = xs.length > 1 ? (xs[1] - xs[0]) / 2 : 2.3
    g.strokeStyle = 'rgba(235,238,242,.55)'; g.lineWidth = 5
    for (const x of [...xs.map(v => v - half), (xs[xs.length - 1] ?? 0) + half]) { g.beginPath(); g.moveTo(fx(x), fz(-7.4)); g.lineTo(fx(x), fz(0.2)); g.stroke() }
    g.setLineDash([36, 28]); g.strokeStyle = 'rgba(255,181,71,.45)'
    g.beginPath(); g.moveTo(fx(-15.5), fz(LANE_Z)); g.lineTo(fx(15.5), fz(LANE_Z)); g.stroke(); g.setLineDash([])
    g.textAlign = 'center'; g.fillStyle = 'rgba(235,238,242,.22)'
    g.font = '600 64px "Saira Semi Condensed", sans-serif'
    state.technicians.forEach(t => g.fillText(t.bay.toUpperCase(), fx(this.bays[t.id].x), fz(-0.6)))
    g.font = '600 46px "Saira Semi Condensed", sans-serif'; g.fillStyle = 'rgba(235,238,242,.25)'
    g.fillText('QUEUE', fx(7.6), fz(15.3)); g.fillText('PARTS HOLD', fx(-2.4), fz(15.3)); g.fillText('READY FOR PICKUP', fx(-10.4), fz(15.3))
    g.strokeStyle = 'rgba(235,238,242,.22)'; g.lineWidth = 4
    for (const [x, z] of [...SLOTS.queue, ...SLOTS.hold, ...SLOTS.ready]) g.strokeRect(fx(x - 1.5), fz(z - 2.5), fx(x + 1.5) - fx(x - 1.5), fz(z + 2.5) - fz(z - 2.5))
    const tex = new THREE.CanvasTexture(fc); tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 8
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(32, 24), new THREE.MeshStandardMaterial({ map: tex, roughness: 0.42, metalness: 0.3 }))
    floor.rotation.x = -Math.PI / 2; floor.position.z = 4; floor.receiveShadow = true
    this.scene.add(floor); this.floor = floor
  }

  private makeCar(id: string, name: string): CarObj {
    const grp = new THREE.Group()
    const prof = new THREE.Shape()
    ;[[-2.15, 0.3], [2.15, 0.3], [2.22, 0.58], [2.02, 0.78], [0.95, 0.9], [-1.8, 0.93], [-2.18, 0.82], [-2.22, 0.5]].forEach(([x, y], i) => (i ? prof.lineTo(x, y) : prof.moveTo(x, y)))
    const paint = PAINT[hash(id) % PAINT.length]
    const body = new THREE.Mesh(new THREE.ExtrudeGeometry(prof, { depth: 1.72, bevelEnabled: true, bevelThickness: 0.08, bevelSize: 0.06, bevelSegments: 3 }),
      new THREE.MeshPhysicalMaterial({ color: paint, metalness: 0.55, roughness: 0.32, clearcoat: 1, clearcoatRoughness: 0.12 }))
    body.position.z = -0.86; grp.add(body)
    const gh = new THREE.Shape()
    ;[[0.95, 0.88], [0.22, 1.34], [-0.95, 1.37], [-1.72, 0.91]].forEach(([x, y], i) => (i ? gh.lineTo(x, y) : gh.moveTo(x, y)))
    const cab = new THREE.Mesh(new THREE.ExtrudeGeometry(gh, { depth: 1.5, bevelEnabled: true, bevelThickness: 0.06, bevelSize: 0.05, bevelSegments: 2 }),
      new THREE.MeshPhysicalMaterial({ color: '#0b0e12', metalness: 0.2, roughness: 0.08, clearcoat: 1, envMapIntensity: 1.6 }))
    cab.position.z = -0.75; grp.add(cab)
    const wM = new THREE.MeshStandardMaterial({ color: '#101114', roughness: 0.8 }), rimM = new THREE.MeshStandardMaterial({ color: '#9aa1aa', metalness: 0.9, roughness: 0.3 })
    for (const [x, z] of [[1.35, 0.93], [1.35, -0.93], [-1.4, 0.93], [-1.4, -0.93]]) {
      const w = new THREE.Mesh(new THREE.CylinderGeometry(0.36, 0.36, 0.26, 24), wM); w.rotation.x = Math.PI / 2; w.position.set(x, 0.36, z); grp.add(w)
      const r = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.22, 0.27, 16), rimM); r.rotation.x = Math.PI / 2; r.position.set(x, 0.36, z); grp.add(r)
    }
    const hl = new THREE.Mesh(new THREE.BoxGeometry(0.04, 0.07, 1.4), new THREE.MeshBasicMaterial({ color: '#dff6ff' })); hl.position.set(2.24, 0.72, 0); grp.add(hl)
    const tl = new THREE.Mesh(new THREE.BoxGeometry(0.04, 0.06, 1.5), new THREE.MeshBasicMaterial({ color: '#ff2b3b' })); tl.position.set(-2.27, 0.8, 0); grp.add(tl)
    grp.traverse(o => { if ((o as THREE.Mesh).isMesh) { o.castShadow = true; o.userData = { kind: 'job', id }; this.picks.push(o) } })
    grp.rotation.y = Math.PI / 2
    const outer = new THREE.Group(); outer.add(grp)
    const ring = new THREE.Mesh(new THREE.RingGeometry(2.3, 2.42, 64), new THREE.MeshBasicMaterial({ color: C.ok, transparent: true, opacity: 0, depthWrite: false }))
    ring.rotation.x = -Math.PI / 2; ring.position.y = 0.02; ring.scale.set(0.75, 1, 1); outer.add(ring)
    this.scene.add(outer)
    const label = document.createElement('div'); label.className = 'ws-label'; label.textContent = name; this.labels.appendChild(label)
    const car = { outer, ring, target: '', label }
    this.cars[id] = car
    return car
  }

  private removeCar(id: string) {
    const c = this.cars[id]
    this.scene.remove(c.outer)
    c.label.remove()
    this.picks = this.picks.filter(o => !(o.userData.kind === 'job' && o.userData.id === id))
    delete this.cars[id]
  }

  private makeTech(id: string) {
    const grp = new THREE.Group(), m = new THREE.MeshStandardMaterial({ color: '#2c3440', roughness: 0.7 })
    const body = new THREE.Mesh(new THREE.CapsuleGeometry(0.26, 0.85, 6, 14), m); body.position.y = 0.72; grp.add(body)
    const stripe = new THREE.Mesh(new THREE.CylinderGeometry(0.275, 0.275, 0.07, 18), new THREE.MeshBasicMaterial({ color: C.ok })); stripe.position.y = 0.95; grp.add(stripe)
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.2, 18, 14), new THREE.MeshStandardMaterial({ color: '#c9ced6', roughness: 0.4 })); head.position.y = 1.48; grp.add(head)
    grp.traverse(o => { if ((o as THREE.Mesh).isMesh) { o.castShadow = true; o.userData = { kind: 'tech', id }; this.picks.push(o) } })
    this.scene.add(grp)
    return grp
  }

  // ------------------------------------------------------------------ frame loop

  private resize() {
    const w = this.wrap.clientWidth, h = this.wrap.clientHeight
    if (!w || !h) return
    this.R.setSize(w, h, false); this.cam.aspect = w / h; this.cam.updateProjectionMatrix()
  }

  private pick(e: PointerEvent): Pick {
    const r = this.canvas.getBoundingClientRect()
    const v = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1)
    this.ray.setFromCamera(v, this.cam)
    const hit = this.ray.intersectObjects(this.picks.filter(o => o.parent?.visible !== false && o.parent?.parent?.visible !== false), false)[0]
    return hit ? (hit.object.userData as Pick) : null
  }

  private loop = (now: number) => {
    if (!this.running) return
    this.anims = this.anims.filter(a => {
      const o = this.cars[a.id]; if (!o) return false
      let t = (now - a.t0) / a.dur; if (t < 0) return true; t = Math.min(1, t)
      const P = a.pts, L: number[] = []; let tot = 0
      for (let i = 0; i < 3; i++) { const l = Math.hypot(P[i + 1][0] - P[i][0], P[i + 1][1] - P[i][1]); L.push(l); tot += l }
      let d = easeIO(t) * tot, i = 0
      while (i < 2 && d > L[i]) { d -= L[i]; i++ }
      const f = L[i] ? d / L[i] : 1
      o.outer.position.set(P[i][0] + (P[i + 1][0] - P[i][0]) * f, 0, P[i][1] + (P[i + 1][1] - P[i][1]) * f)
      const turn = -Math.sign(P[2][0] - P[1][0]) * Math.PI / 2
      o.outer.rotation.y = i === 1 ? turn * Math.min(1, f * 4) * (f > 0.75 ? 1 - (f - 0.75) * 4 : 1) : 0
      if (t >= 1) { o.outer.rotation.y = 0; return false }
      return true
    })
    this.trails = this.trails.filter(tr => {
      const age = now - tr.t0
      tr.mesh.material.opacity = age < 0 ? 0 : age < tr.len ? Math.min(0.9, age / 300) : Math.max(0, 0.9 - (age - tr.len - 1500) / 1500)
      if (age > tr.len + 3000) { this.scene.remove(tr.mesh); tr.mesh.geometry.dispose(); tr.mesh.material.dispose(); return false }
      return true
    })
    const k = Math.sin(now / 380) * 0.5 + 0.5
    for (const [id, o] of Object.entries(this.cars)) if ((this.risk[id] ?? 0) >= 0.4 && this.selected !== id && o.label.className.includes('ws-late')) o.ring.material.opacity = 0.45 + 0.5 * k
    if (this.intro !== null) {
      const p = Math.min(1, (now - this.intro) / 2200), e = 1 - Math.pow(1 - p, 4)
      this.az = -1 + 1.32 * e; this.pol = 0.42 + 0.5 * e; this.rad = 70 - 28 * e
      if (p >= 1) this.intro = null
    }
    this.cam.position.set(this.tgt.x + this.rad * Math.sin(this.pol) * Math.sin(this.az), this.rad * Math.cos(this.pol), this.tgt.z + this.rad * Math.sin(this.pol) * Math.cos(this.az))
    this.cam.lookAt(this.tgt)
    this.R.render(this.scene, this.cam)

    // HTML name tags that follow the cars
    const w = this.wrap.clientWidth, h = this.wrap.clientHeight, v = new THREE.Vector3()
    for (const o of Object.values(this.cars)) {
      v.set(o.outer.position.x, 1.9, o.outer.position.z).project(this.cam)
      o.label.style.transform = `translate(-50%, -100%) translate(${((v.x + 1) / 2) * w}px, ${((1 - v.y) / 2) * h}px)`
      o.label.style.visibility = v.z < 1 ? 'visible' : 'hidden'
    }
    this.frame = requestAnimationFrame(this.loop)
  }
}
