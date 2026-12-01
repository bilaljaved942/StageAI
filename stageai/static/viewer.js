// Three.js room viewer/editor. Y-up, metres, bottom-centre object pivots.
import * as THREE from 'three';
import { OrbitControls } from './vendor/OrbitControls.js';
import { TransformControls } from './vendor/TransformControls.js';
import { GLTFLoader } from './vendor/GLTFLoader.js';
import { GLTFExporter } from './vendor/GLTFExporter.js';
import { buildFurniture } from './furniture.js';
import { buildDesign } from './designs.js';
import { loadModel, buildModel } from './models.js';

const BG = 0xeceeed;

// Procedural oak plank floor (no image files needed). Cached per room size.
const woodCache = new Map();
function woodFloor(W, D) {
  const key = `${W.toFixed(2)}x${D.toFixed(2)}`;
  if (woodCache.has(key)) return woodCache.get(key);
  const c = document.createElement('canvas');
  c.width = 512; c.height = 512;
  const g = c.getContext('2d');
  const rows = 8, h = 512 / rows;
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let r = 0; r < rows; r++) {
    let x = -rnd() * 256;
    while (x < 512) {
      const len = 180 + rnd() * 200;
      const tone = 168 + rnd() * 26;
      g.fillStyle = `rgb(${tone + 34}, ${tone + 4}, ${tone - 38})`;
      g.fillRect(x, r * h, len, h);
      g.globalAlpha = 0.08;
      for (let k = 0; k < 6; k++) {
        g.fillStyle = rnd() > 0.5 ? '#5a3a1a' : '#ffffff';
        g.fillRect(x, r * h + rnd() * h, len, 1 + rnd() * 2);
      }
      g.globalAlpha = 1;
      g.fillStyle = 'rgba(70, 45, 20, .35)';
      g.fillRect(x, r * h, 2, h);
      x += len;
    }
    g.fillStyle = 'rgba(70, 45, 20, .3)';
    g.fillRect(0, r * h, 512, 2);
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(W / 2.4, D / 2.4);
  t.anisotropy = 8;
  woodCache.set(key, t);
  return t;
}
const DEG = Math.PI / 180;
const WALL_T = 0.1;
const EYE = 1.6;

function disposeTree(root, { geometries = true, materials = true, maps = true } = {}) {
  root.traverse((o) => {
    if (!o.isMesh) return;
    if (geometries) o.geometry?.dispose();
    if (materials) {
      for (const m of [].concat(o.material || [])) {
        if (maps) for (const k of ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'aoMap', 'emissiveMap']) m[k]?.dispose?.();
        m.dispose();
      }
    }
  });
}

function structureKind(name) {
  const n = (name || '').toLowerCase();
  if (n.includes('ceiling')) return 'ceiling';
  if (n.includes('floor') || n.includes('ground')) return 'floor';
  if (n.includes('wall')) return 'walls';
  return null;
}

export class Viewer {
  constructor(container, hooks) {
    this.container = container;
    this.hooks = hooks; // { assetUrl, onSelect, onTransformEnd, onTransformLive, onCamera }
    this.data = null;
    this.objects = new Map(); // id -> { root, key, data }
    this.glbCache = new Map();
    this.textures = new Map();
    this.selectedId = null;
    this.mode = 'perspective';
    this.visibility = { floor: true, walls: true, ceiling: true, cutaway: true };
    this.snap = true;
    this.clamp = true;
    this.wireframe = false;
    this.keys = new Set();
    this.walk = { yaw: 0, pitch: 0 };
    this.clock = new THREE.Clock();
    this.syncToken = 0;

    const r = (this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true }));
    r.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    r.outputColorSpace = THREE.SRGBColorSpace;
    r.toneMapping = THREE.ACESFilmicToneMapping;
    r.toneMappingExposure = 1.05;
    r.shadowMap.enabled = true;
    r.shadowMap.type = THREE.PCFSoftShadowMap;
    r.domElement.className = 'viewport-canvas';
    r.domElement.setAttribute('aria-label', '3D room view');
    r.domElement.tabIndex = 0;
    container.prepend(r.domElement);

    const s = (this.scene = new THREE.Scene());
    s.background = new THREE.Color(BG);
    this.persp = new THREE.PerspectiveCamera(50, 1, 0.03, 500);
    this.persp.position.set(5, 4.5, 6);
    this.ortho = new THREE.OrthographicCamera(-5, 5, 5, -5, 0.1, 500);
    this.ortho.position.set(0, 60, 0);
    this.ortho.up.set(0, 0, -1);
    this.ortho.lookAt(0, 0, 0);
    this.camera = this.persp;

    s.add(new THREE.HemisphereLight(0xfbf8f2, 0xb9b1a3, 1.25));
    const sun = (this.sun = new THREE.DirectionalLight(0xfff3e0, 2.1));
    sun.position.set(4, 8, 5);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.bias = -0.0004;
    sun.shadow.normalBias = 0.02;
    s.add(sun, sun.target);
    s.add(new THREE.AmbientLight(0xffffff, 0.3));

    this.grid = new THREE.GridHelper(40, 40, 0xc9cfcc, 0xdadfdc);
    this.grid.position.y = -0.003;
    this.grid.material.transparent = true;
    this.grid.material.opacity = 0.8;
    this.grid.name = 'EditorGrid';
    s.add(this.grid);

    this.shell = new THREE.Group(); this.shell.name = 'RoomShell'; s.add(this.shell);
    this.objectsRoot = new THREE.Group(); this.objectsRoot.name = 'Objects'; s.add(this.objectsRoot);
    this.selBox = new THREE.Box3Helper(new THREE.Box3(), 0x0f766e);
    this.selBox.visible = false; this.selBox.name = 'SelectionBox';
    s.add(this.selBox);

    this.orbit = new OrbitControls(this.persp, r.domElement);
    this.orbit.enableDamping = true;
    this.orbit.dampingFactor = 0.12;
    this.orbit.maxPolarAngle = Math.PI * 0.495;
    this.orbit.minDistance = 0.3;
    this.orbit.maxDistance = 120;
    this.orbit.target.set(0, 0.8, 0);
    this.orbit.zoomSpeed = 0.5; // gentler trackpad / wheel zoom
    this.orbitTop = new OrbitControls(this.ortho, r.domElement);
    this.orbitTop.enableRotate = false;
    this.orbitTop.screenSpacePanning = true;
    this.orbitTop.enabled = false;
    this.orbitTop.zoomSpeed = 0.5;
    for (const c of [this.orbit, this.orbitTop]) c.addEventListener('end', () => this.hooks.onCamera?.());

    const tc = (this.tc = new TransformControls(this.persp, r.domElement));
    tc.setSize(0.9);
    tc.addEventListener('dragging-changed', (e) => {
      this.orbit.enabled = !e.value && this.mode === 'perspective';
      this.orbitTop.enabled = !e.value && this.mode === 'top';
      if (e.value) this.dragStart = true;
      else this.finishDrag();
    });
    tc.addEventListener('objectChange', () => this.onGizmoChange());
    tc.name = 'TransformGizmo';
    s.add(tc);
    this.setGizmoMode('translate');

    const el = r.domElement;
    el.addEventListener('pointerdown', (e) => this.onPointerDown(e));
    el.addEventListener('pointerup', (e) => this.onPointerUp(e));
    el.addEventListener('pointermove', (e) => this.onPointerMove(e));
    el.addEventListener('contextmenu', (e) => e.preventDefault());
    window.addEventListener('keydown', (e) => { if (this.mode === 'walk' && !e.target.closest?.('input,textarea,select')) this.keys.add(e.code); });
    window.addEventListener('keyup', (e) => this.keys.delete(e.code));
    window.addEventListener('blur', () => this.keys.clear());

    new ResizeObserver(() => this.resize()).observe(container);
    this.resize();
    this.loader = new GLTFLoader();
    r.setAnimationLoop(() => this.frame());
  }

  // ------------------------------------------------------------ sizing
  resize() {
    const w = Math.max(1, this.container.clientWidth), h = Math.max(1, this.container.clientHeight);
    this.renderer.setSize(w, h, false);
    this.persp.aspect = w / h;
    this.persp.updateProjectionMatrix();
    this.fitOrtho(false);
  }

  roomSize() {
    const room = this.data?.room || { width: 5, depth: 4, height: 2.7 };
    return { W: room.width, D: room.depth, H: room.height };
  }

  fitOrtho(resetZoom = true) {
    const { W, D } = this.roomSize();
    const w = Math.max(1, this.container.clientWidth), h = Math.max(1, this.container.clientHeight);
    const span = Math.max(W, D) * 0.62 + 0.6;
    const aspect = w / h;
    const halfH = aspect >= 1 ? span : span / aspect;
    this.ortho.left = -halfH * aspect; this.ortho.right = halfH * aspect;
    this.ortho.top = halfH; this.ortho.bottom = -halfH;
    if (resetZoom) { this.ortho.zoom = 1; this.orbitTop.target.set(0, 0, 0); this.ortho.position.set(0, 60, 0); }
    this.ortho.updateProjectionMatrix();
  }

  // ------------------------------------------------------------ camera
  setMode(mode) {
    const prev = this.mode;
    this.mode = mode;
    this.keys.clear();
    this.orbit.enabled = mode === 'perspective';
    this.orbitTop.enabled = mode === 'top';
    this.camera = mode === 'top' ? this.ortho : this.persp;
    this.tc.camera = this.camera;
    if (mode === 'top') this.fitOrtho(prev !== 'top');
    if (mode === 'walk') {
      const { W, D } = this.roomSize();
      this.persp.position.set(0, EYE, Math.max(0, D / 2 - 0.6));
      this.walk.yaw = 0; this.walk.pitch = -0.08;
      this.persp.rotation.order = 'YXZ';
      this.persp.rotation.set(this.walk.pitch, this.walk.yaw, 0);
      this.tc.detach();
      this.selBox.visible = false;
      void W;
    } else if (prev === 'walk') {
      this.persp.rotation.order = 'XYZ';
      this.resetCamera();
      if (this.selectedId) this.select(this.selectedId);
    }
    this.hooks.onCamera?.();
  }

  // Stand where the photo was taken (photo-3d rooms): same position, direction and field of view.
  photoView(cam) {
    const ok = (a) => Array.isArray(a) && a.length === 3 && a.every(Number.isFinite);
    if (!cam || !ok(cam.position) || !ok(cam.target)) return false;
    if (this.mode !== 'perspective') this.setMode('perspective');
    this.persp.fov = Number.isFinite(cam.fov) ? Math.min(100, Math.max(20, cam.fov)) : 50;
    this.persp.updateProjectionMatrix();
    this.persp.position.fromArray(cam.position);
    this.orbit.target.fromArray(cam.target);
    this.persp.lookAt(this.orbit.target);
    this.orbit.update();
    this.hooks.onCamera?.();
    return true;
  }

  resetCamera() {
    const { W, D, H } = this.roomSize();
    if (this.persp.fov !== 50) { this.persp.fov = 50; this.persp.updateProjectionMatrix(); }
    if (this.mode === 'top') { this.fitOrtho(true); return; }
    if (this.mode === 'walk') { this.setMode('walk'); return; }
    const r = Math.max(W, D);
    this.persp.position.set(W * 0.55 + r * 0.35, H * 0.9 + r * 0.55, D * 0.55 + r * 0.75);
    this.orbit.target.set(0, Math.min(0.8, H / 3), 0);
    this.persp.lookAt(this.orbit.target);
    this.orbit.update();
    this.hooks.onCamera?.();
  }

  getCameraState() {
    if (this.mode === 'top') {
      return { mode: 'top', target: this.orbitTop.target.toArray(), zoom: this.ortho.zoom };
    }
    return { mode: this.mode === 'walk' ? 'perspective' : this.mode,
      position: this.persp.position.toArray().map((v) => +v.toFixed(4)),
      target: this.orbit.target.toArray().map((v) => +v.toFixed(4)) };
  }

  setCameraState(c) {
    if (!c || !c.mode) { this.setMode('perspective'); this.resetCamera(); return; }
    const ok = (a) => Array.isArray(a) && a.length === 3 && a.every(Number.isFinite);
    if (c.mode === 'top') {
      this.setMode('top');
      if (ok(c.target)) { this.orbitTop.target.fromArray(c.target); this.ortho.position.set(c.target[0], 60, c.target[2]); }
      if (Number.isFinite(c.zoom) && c.zoom > 0) { this.ortho.zoom = c.zoom; this.ortho.updateProjectionMatrix(); }
      this.orbitTop.update();
    } else {
      this.setMode('perspective');
      if (ok(c.position) && ok(c.target)) {
        this.persp.position.fromArray(c.position);
        this.orbit.target.fromArray(c.target);
        this.orbit.update();
      } else this.resetCamera();
    }
  }

  // Zoom by a factor (>1 zooms in). Animated over a few frames.
  zoom(factor) {
    if (this.mode === 'top') {
      this.zoomAnim = { kind: 'top', from: this.ortho.zoom, to: Math.min(20, Math.max(0.2, this.ortho.zoom * factor)), t: 0 };
    } else if (this.mode === 'walk') {
      const dir = new THREE.Vector3(0, 0, -1).applyEuler(new THREE.Euler(0, this.walk.yaw, 0));
      const step = factor > 1 ? 0.6 : -0.6;
      this.zoomAnim = { kind: 'walk', from: this.persp.position.clone(), to: this.persp.position.clone().addScaledVector(dir, step), t: 0 };
    } else {
      const off = this.persp.position.clone().sub(this.orbit.target);
      const d = Math.min(this.orbit.maxDistance, Math.max(this.orbit.minDistance, off.length() / factor));
      this.zoomAnim = { kind: 'orbit', from: this.persp.position.clone(), to: this.orbit.target.clone().addScaledVector(off.normalize(), d), t: 0 };
    }
  }

  stepZoom(dt) {
    const z = this.zoomAnim;
    if (!z) return;
    z.t = Math.min(1, z.t + dt / 0.18);
    const e = 1 - (1 - z.t) ** 3;
    if (z.kind === 'top') { this.ortho.zoom = z.from + (z.to - z.from) * e; this.ortho.updateProjectionMatrix(); }
    else this.persp.position.lerpVectors(z.from, z.to, e);
    if (z.kind === 'walk' && this.data?.shell) {
      const { W, D } = this.roomSize(), p = this.persp.position;
      p.x = Math.max(-W / 2 + 0.2, Math.min(W / 2 - 0.2, p.x));
      p.z = Math.max(-D / 2 + 0.2, Math.min(D / 2 - 0.2, p.z));
    }
    if (z.t >= 1) { this.zoomAnim = null; this.hooks.onCamera?.(); }
  }

  // ------------------------------------------------------------ settings
  setVisibility(v) { Object.assign(this.visibility, v); this.applyVisibility(); }
  setSnap(on) {
    this.snap = on;
    this.tc.setTranslationSnap(on ? 0.1 : null);
    this.tc.setRotationSnap(on ? 15 * DEG : null);
    this.tc.setScaleSnap(on ? 0.05 : null);
  }
  setClamp(on) { this.clamp = on; }
  setWireframe(on) {
    this.wireframe = on;
    const apply = (root) => root.traverse((o) => { if (o.isMesh) for (const m of [].concat(o.material)) m.wireframe = on; });
    apply(this.shell); apply(this.objectsRoot);
  }
  setGizmoMode(mode) {
    this.gizmoMode = mode;
    this.tc.setMode(mode);
    this.tc.showX = mode !== 'rotate';
    this.tc.showZ = mode !== 'rotate';
    this.tc.showY = true;
    this.setSnap(this.snap);
  }

  // ------------------------------------------------------------ loading
  textureFor(name) {
    if (!this.textures.has(name)) {
      const tex = new THREE.TextureLoader().load(this.hooks.assetUrl(name));
      tex.colorSpace = THREE.SRGBColorSpace;
      tex.anisotropy = this.renderer.capabilities.getMaxAnisotropy();
      tex.name = name;
      this.textures.set(name, tex);
    }
    return this.textures.get(name);
  }

  loadGLB(asset) {
    if (!this.glbCache.has(asset)) {
      this.glbCache.set(asset, this.loader.loadAsync(this.hooks.assetUrl(asset)));
    }
    return this.glbCache.get(asset);
  }

  // Release everything belonging to the previous project.
  async clearProject() {
    this.tc.detach();
    this.selectedId = null;
    this.selBox.visible = false;
    for (const { root, data } of this.objects.values()) {
      this.objectsRoot.remove(root);
      if (!data.asset && !data.model) disposeTree(root);
    }
    this.objects.clear();
    this.clearShell();
    for (const p of this.glbCache.values()) {
      try { disposeTree((await p).scene); } catch { /* failed loads have nothing to free */ }
    }
    this.glbCache.clear();
    for (const t of this.textures.values()) t.dispose();
    this.textures.clear();
    this.shellKey = null;
    this.data = null;
  }

  clearShell() {
    for (const c of [...this.shell.children]) { this.shell.remove(c); disposeTree(c, { maps: false }); }
  }

  // Build the procedural rectangular room: floor (photo-projected texture
  // when available), four walls and an optional ceiling, as separate meshes.
  buildShell(data, forExport = false) {
    const g = new THREE.Group();
    g.name = 'Room';
    const { width: W, depth: D, height: H } = data.room;
    const floorMat = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.72 });
    if (data.floor_texture) floorMat.map = this.textureFor(data.floor_texture);
    else floorMat.map = woodFloor(W, D);
    floorMat.name = 'Floor material';
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(W, D), floorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.name = 'Floor';
    floor.receiveShadow = true;
    floor.userData.surface = 'floor';
    g.add(floor);
    const wallMat = new THREE.MeshStandardMaterial({ color: data.wall_color || '#f1eee8', roughness: 0.95 });
    wallMat.name = 'Wall material';
    const walls = [
      ['Wall back', W + 2 * WALL_T, WALL_T, 0, -D / 2 - WALL_T / 2, [0, 0, 1]],
      ['Wall front', W + 2 * WALL_T, WALL_T, 0, D / 2 + WALL_T / 2, [0, 0, -1]],
      ['Wall left', WALL_T, D, -W / 2 - WALL_T / 2, 0, [1, 0, 0]],
      ['Wall right', WALL_T, D, W / 2 + WALL_T / 2, 0, [-1, 0, 0]],
    ];
    // photo-3d rooms: each wall's inside face carries its own photo texture
    const faceOf = { 'Wall back': [4, 'back'], 'Wall front': [5, 'front'], 'Wall left': [0, 'left'], 'Wall right': [1, 'right'] };
    const photoFace = (texName, repeatX, offsetX, repeatY = 1, offsetY = 0) => {
      const base = this.textureFor(texName);
      const t = repeatX === 1 && repeatY === 1 ? base : base.clone();
      t.repeat.set(repeatX, repeatY); t.offset.set(offsetX, offsetY);
      const mat = new THREE.MeshStandardMaterial({ color: 0xffffff, map: t, roughness: 0.9 });
      mat.name = `${texName.split('-').slice(0, 2).join(' ')} material`;
      return mat;
    };
    for (const [name, w, d, x, z, n] of walls) {
      const [face, key] = faceOf[name];
      const texName = data.wall_textures?.[key];
      let mat = forExport ? wallMat : wallMat.clone();
      if (texName) {
        const wide = key === 'back' || key === 'front';
        const inner = wide ? photoFace(texName, W / (W + 2 * WALL_T), WALL_T / (W + 2 * WALL_T)) : photoFace(texName, 1, 0);
        mat = Array.from({ length: 6 }, (_, i) => (i === face ? inner : wallMat));
      }
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, H, d), mat);
      m.position.set(x, H / 2, z);
      m.name = name;
      m.receiveShadow = true;
      m.userData.surface = 'walls';
      m.userData.inward = new THREE.Vector3(...n);
      m.userData.plane = new THREE.Vector3(x - (n[0] * WALL_T) / 2, 0, z - (n[2] * WALL_T) / 2);
      g.add(m);
    }
    if (data.settings?.ceiling !== false) {
      const plain = new THREE.MeshStandardMaterial({ color: 0xf3f2ee, roughness: 0.95 });
      plain.name = 'Ceiling material';
      const cmat = data.ceiling_texture
        ? Array.from({ length: 6 }, (_, i) => (i === 3 ? photoFace(data.ceiling_texture, W / (W + 2 * WALL_T), WALL_T / (W + 2 * WALL_T), D / (D + 2 * WALL_T), WALL_T / (D + 2 * WALL_T)) : plain))
        : plain;
      const c = new THREE.Mesh(new THREE.BoxGeometry(W + 2 * WALL_T, 0.06, D + 2 * WALL_T), cmat);
      c.position.y = H + 0.03;
      c.name = 'Ceiling';
      c.userData.surface = 'ceiling';
      g.add(c);
    }
    if (!forExport && this.wireframe) g.traverse((o) => { if (o.isMesh) for (const m of [].concat(o.material)) m.wireframe = true; });
    return g;
  }

  async sync(data) {
    const token = ++this.syncToken;
    this.data = data;
    const shellKey = data.shell ? JSON.stringify([data.room, data.floor_texture, data.ceiling_texture, data.wall_textures, data.wall_color, data.settings?.ceiling !== false]) : 'none';
    if (shellKey !== this.shellKey) {
      this.clearShell();
      if (data.shell) this.shell.add(this.buildShell(data));
      this.shellKey = shellKey;
      const { W, D, H } = this.roomSize();
      const r = Math.max(W, D, H);
      Object.assign(this.sun.shadow.camera, { left: -r, right: r, top: r, bottom: -r, near: 0.5, far: r * 6 });
      this.sun.position.set(r * 0.6, r * 1.6, r * 0.8);
      this.sun.shadow.camera.updateProjectionMatrix();
      this.grid.scale.setScalar(Math.max(1, Math.ceil(r / 10)));
    }
    const assets = [...new Set(data.objects.filter((o) => o.asset).map((o) => o.asset))];
    const loaded = new Map();
    await Promise.all(assets.map(async (a) => {
      try { loaded.set(a, await this.loadGLB(a)); } catch (e) { console.warn('GLB load failed', a, e); loaded.set(a, null); }
    }));
    const modelIds = [...new Set(data.objects.filter((o) => o.model).map((o) => o.model))];
    await Promise.all(modelIds.map(async (id) => {
      try { loaded.set('model:' + id, await loadModel(id)); } catch (e) { console.warn('Model load failed', id, e); loaded.set('model:' + id, null); }
    }));
    if (token !== this.syncToken) return; // a newer sync superseded this one
    const seen = new Set();
    let reselect = false;
    for (const o of data.objects) {
      seen.add(o.id);
      const key = JSON.stringify([o.kind, o.dimensions, o.color, o.asset, o.mesh_name, o.design || null, o.model || null, o.tint || null,
        o.model ? !!loaded.get('model:' + o.model) : 0]);
      let entry = this.objects.get(o.id);
      if (!entry || entry.key !== key) {
        if (entry) { this.objectsRoot.remove(entry.root); if (!entry.data.asset && !entry.data.model) disposeTree(entry.root); }
        const root = this.makeObject(o, loaded);
        entry = { root, key, data: o };
        this.objects.set(o.id, entry);
        this.objectsRoot.add(root);
        if (this.selectedId === o.id) reselect = true;
      }
      entry.data = o;
      entry.root.position.fromArray(o.position);
      entry.root.rotation.set(0, o.rotation * DEG, 0);
      entry.root.scale.set(1, 1, 1);
      entry.root.name = o.name;
    }
    for (const [id, entry] of [...this.objects]) {
      if (!seen.has(id)) {
        if (this.tc.object === entry.root) this.tc.detach();
        this.objectsRoot.remove(entry.root);
        if (!entry.data.asset && !entry.data.model) disposeTree(entry.root);
        this.objects.delete(id);
      }
    }
    if (this.selectedId && !this.objects.has(this.selectedId)) this.select(null);
    else if (reselect) this.select(this.selectedId);
    this.applyVisibility();
  }

  makeObject(o, loaded) {
    const root = new THREE.Group();
    root.userData.objectId = o.id;
    if (o.asset) {
      const gltf = loaded.get(o.asset);
      let src = null;
      gltf?.scene.traverse((n) => { if (!src && (n.name === o.mesh_name || n.userData?.name === o.mesh_name)) src = n; });
      if (src) {
        const inner = new THREE.Group();
        inner.name = 'Mesh';
        const c = src.clone(true); // shares geometry + materials with the cache
        c.position.set(0, 0, 0); c.rotation.set(0, 0, 0); c.scale.set(1, 1, 1);
        c.traverse((m) => { if (m.isMesh) { m.castShadow = o.group !== 'structure'; m.receiveShadow = true;
          for (const mt of [].concat(m.material)) mt.wireframe = this.wireframe; } });
        inner.add(c);
        const b = o.base_dimensions || o.dimensions;
        inner.scale.set(o.dimensions[0] / b[0], o.dimensions[1] / b[1], o.dimensions[2] / b[2]);
        root.add(inner);
      } else {
        root.add(this.placeholder(o));
      }
    } else if (o.model) {
      const m = loaded.get('model:' + o.model);
      if (m) {
        const g = buildModel(m, o.dimensions, o.tint);
        if (this.wireframe) g.traverse((n) => { if (n.isMesh) for (const mm of [].concat(n.material)) mm.wireframe = true; });
        root.add(g);
      } else root.add(this.placeholder(o));
    } else {
      const g = o.design ? buildDesign(o.design, o.dimensions, o.color) : buildFurniture(o.kind, o.dimensions, o.color);
      if (this.wireframe) g.traverse((m) => { if (m.isMesh) for (const mm of [].concat(m.material)) mm.wireframe = true; });
      root.add(g);
    }
    return root;
  }

  placeholder(o) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(...o.dimensions),
      new THREE.MeshStandardMaterial({ color: 0xd46a6a, wireframe: true }));
    m.position.y = o.dimensions[1] / 2;
    m.name = 'Missing mesh';
    return m;
  }

  applyVisibility() {
    for (const m of this.shell.children[0]?.children || []) {
      m.visible = this.visibility[m.userData.surface] !== false;
    }
    for (const { root, data } of this.objects.values()) {
      let vis = data.visible !== false;
      if (data.group === 'structure') {
        const k = structureKind(data.name + ' ' + (data.mesh_name || ''));
        if (k && this.visibility[k] === false) vis = false;
        root.userData.surface = k;
      }
      root.visible = vis;
      root.userData.baseVisible = vis;
    }
  }

  updateCutaway() {
    const cam = this.camera.position;
    const walking = this.mode === 'walk';
    const cut = this.visibility.cutaway && !walking;
    const H = this.roomSize().H;
    const top = this.mode === 'top';
    for (const m of this.shell.children[0]?.children || []) {
      const s = m.userData.surface;
      if (this.visibility[s] === false) { m.visible = false; continue; }
      if (s === 'walls') {
        const outside = cam.clone().sub(m.userData.plane).dot(m.userData.inward) < 0;
        m.visible = !(cut && outside && !top);
      } else if (s === 'ceiling') {
        m.visible = !cut || (!top && cam.y < H);
      } else m.visible = true;
    }
    for (const { root, data } of this.objects.values()) {
      if (data.group !== 'structure' || !root.userData.baseVisible) continue;
      const s = root.userData.surface;
      if (!cut) { root.visible = true; continue; }
      if (s === 'ceiling') root.visible = !top && cam.y < data.position[1];
      else if (s === 'walls') {
        const p = root.position;
        const n = Math.abs(p.x) > Math.abs(p.z) ? new THREE.Vector3(-Math.sign(p.x), 0, 0) : new THREE.Vector3(0, 0, -Math.sign(p.z));
        root.visible = top || cam.clone().sub(p).dot(n) >= 0;
      } else root.visible = true;
    }
  }

  // ------------------------------------------------------------ selection
  select(id) {
    this.selectedId = id;
    const entry = id ? this.objects.get(id) : null;
    if (entry && this.mode !== 'walk') this.tc.attach(entry.root);
    else this.tc.detach();
    this.selBox.visible = !!entry && this.mode !== 'walk';
  }

  pick(e) {
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
    const ray = new THREE.Raycaster();
    ray.setFromCamera(ndc, this.camera);
    const hits = ray.intersectObjects(this.objectsRoot.children, true);
    for (const h of hits) {
      let o = h.object, visible = true;
      while (o && o !== this.objectsRoot) { if (!o.visible) visible = false; if (o.userData.objectId) break; o = o.parent; }
      if (visible && o?.userData.objectId) return o.userData.objectId;
    }
    return null;
  }

  onPointerDown(e) {
    this.down = { x: e.clientX, y: e.clientY, button: e.button, gizmo: this.tc.axis !== null };
    if (this.mode === 'walk' && (e.button === 0 || e.button === 2)) {
      this.looking = true;
      this.renderer.domElement.setPointerCapture(e.pointerId);
    }
  }

  onPointerMove(e) {
    if (this.mode === 'walk' && this.looking) {
      this.walk.yaw -= e.movementX * 0.004;
      this.walk.pitch = Math.max(-1.3, Math.min(1.3, this.walk.pitch - e.movementY * 0.004));
      this.persp.rotation.set(this.walk.pitch, this.walk.yaw, 0);
    }
  }

  onPointerUp(e) {
    if (this.looking) { this.looking = false; try { this.renderer.domElement.releasePointerCapture(e.pointerId); } catch { /* */ } }
    const d = this.down; this.down = null;
    if (!d || d.button !== 0 || d.gizmo || this.mode === 'walk') return;
    if (Math.hypot(e.clientX - d.x, e.clientY - d.y) > 5) return;
    const id = this.pick(e);
    this.hooks.onSelect?.(id);
  }

  // Keep objects on/above the floor and (procedural rooms) inside the walls
  // using the rotated footprint. Oversized furniture is centred, never squashed.
  constrain(root, data, dims) {
    root.position.y = Math.max(0, root.position.y);
    if (!this.data?.shell || !this.clamp || data.group === 'structure') return false;
    const { W, D } = this.roomSize();
    const a = root.rotation.y, c = Math.abs(Math.cos(a)), s = Math.abs(Math.sin(a));
    const ex = (c * dims[0] + s * dims[2]) / 2, ez = (s * dims[0] + c * dims[2]) / 2;
    let tooBig = false;
    const lim = (v, half, e) => { if (e > half) { tooBig = true; return 0; } return Math.max(-half + e, Math.min(half - e, v)); };
    root.position.x = lim(root.position.x, W / 2, ex);
    root.position.z = lim(root.position.z, D / 2, ez);
    return tooBig;
  }

  liveDims(entry) {
    const s = entry.root.scale;
    return entry.data.dimensions.map((v, i) => Math.max(0.02, Math.abs(v * [s.x, s.y, s.z][i])));
  }

  onGizmoChange() {
    const entry = this.objects.get(this.selectedId);
    if (!entry) return;
    const dims = this.liveDims(entry);
    this.constrain(entry.root, entry.data, dims);
    this.hooks.onTransformLive?.(entry.data.id, this.readTransform(entry, dims));
  }

  readTransform(entry, dims) {
    const r = entry.root;
    // Yaw from the quaternion: robust when Euler angles flip through X/Z = 180.
    const v = new THREE.Vector3(1, 0, 0).applyQuaternion(r.quaternion);
    const rot = Math.atan2(-v.z, v.x) / DEG;
    return { position: r.position.toArray().map((v) => +v.toFixed(4)),
      rotation: +(((rot + 180) % 360 + 360) % 360 - 180).toFixed(2),
      dimensions: dims.map((v) => +v.toFixed(4)) };
  }

  finishDrag() {
    const entry = this.objects.get(this.selectedId);
    if (!entry || !this.dragStart) return;
    this.dragStart = false;
    const t = this.readTransform(entry, this.liveDims(entry));
    entry.root.scale.set(1, 1, 1);
    this.hooks.onTransformEnd?.(entry.data.id, t);
  }

  // ------------------------------------------------------------ frame
  frame() {
    const dt = Math.min(0.1, this.clock.getDelta());
    this.stepZoom(dt);
    if (this.mode === 'walk') this.walkStep(dt);
    else if (this.mode === 'top') this.orbitTop.update();
    else this.orbit.update();
    this.updateCutaway();
    const entry = this.objects.get(this.selectedId);
    if (entry && this.selBox.visible) { this.selBox.box.setFromObject(entry.root); }
    this.renderer.render(this.scene, this.camera);
  }

  walkStep(dt) {
    const k = this.keys;
    const f = (k.has('KeyW') || k.has('ArrowUp') ? 1 : 0) - (k.has('KeyS') || k.has('ArrowDown') ? 1 : 0);
    const sd = (k.has('KeyD') ? 1 : 0) - (k.has('KeyA') ? 1 : 0);
    const turn = (k.has('KeyQ') || k.has('ArrowLeft') ? 1 : 0) - (k.has('KeyE') || k.has('ArrowRight') ? 1 : 0);
    if (turn) {
      this.walk.yaw += turn * 1.8 * dt;
      this.persp.rotation.set(this.walk.pitch, this.walk.yaw, 0);
    }
    if (!f && !sd) return;
    const speed = (k.has('ShiftLeft') || k.has('ShiftRight') ? 3 : 1.5) * dt;
    const y = this.walk.yaw;
    const p = this.persp.position;
    p.x += (-Math.sin(y) * f + Math.cos(y) * sd) * speed;
    p.z += (-Math.cos(y) * f - Math.sin(y) * sd) * speed;
    if (this.data?.shell) {
      const { W, D } = this.roomSize();
      p.x = Math.max(-W / 2 + 0.2, Math.min(W / 2 - 0.2, p.x));
      p.z = Math.max(-D / 2 + 0.2, Math.min(D / 2 - 0.2, p.z));
    }
    p.y = EYE;
  }

  // ------------------------------------------------------------ export
  // Build a clean export graph from scene state (never from the inspection
  // view): full shell regardless of visibility toggles, no grid/gizmos/boxes.
  async exportGLB(data) {
    const root = new THREE.Group();
    root.name = data.name || 'StageAI room';
    const restoreWire = this.wireframe;
    if (restoreWire) this.setWireframe(false);
    try {
      if (data.shell) {
        const shell = this.buildShell(data, true);
        for (const m of shell.children) m.visible = true;
        root.add(shell);
        for (const name of [data.floor_texture, data.ceiling_texture, ...Object.values(data.wall_textures || {})]) {
          if (!name) continue;
          const tex = this.textureFor(name);
          if (!tex.image) await new Promise((res) => { const t0 = Date.now(); const i = setInterval(() => { if (tex.image || Date.now() - t0 > 8000) { clearInterval(i); res(); } }, 50); });
        }
      }
      const used = new Map();
      for (const o of data.objects) {
        if (o.visible === false) continue;
        const entry = this.objects.get(o.id);
        if (!entry) continue;
        const c = entry.root.clone(true);
        c.traverse((n) => { n.visible = true; });
        c.position.fromArray(o.position);
        c.rotation.set(0, o.rotation * DEG, 0);
        c.scale.set(1, 1, 1);
        const n = used.get(o.name) || 0; used.set(o.name, n + 1);
        c.name = n ? `${o.name} (${n + 1})` : o.name;
        c.userData = { stageai_id: o.id, kind: o.kind, group: o.group };
        root.add(c);
      }
      const exporter = new GLTFExporter();
      const result = await exporter.parseAsync(root, { binary: true, onlyVisible: true, maxTextureSize: 4096 });
      return result;
    } finally {
      if (restoreWire) this.setWireframe(true);
    }
  }

  snapshotPNG(maxSize = 360) {
    this.renderer.render(this.scene, this.camera);
    const src = this.renderer.domElement;
    const s = Math.min(1, maxSize / Math.max(src.width, src.height));
    const c = document.createElement('canvas');
    c.width = Math.round(src.width * s); c.height = Math.round(src.height * s);
    c.getContext('2d').drawImage(src, 0, 0, c.width, c.height);
    return c.toDataURL('image/png');
  }
}
