// "Design furniture with AI" chat: talk to the local model, preview the piece
// in 3D, refine it, then add it to the room or save it to My designs.
import * as THREE from 'three';
import { OrbitControls } from './vendor/OrbitControls.js';
import { api } from './api.js';
import { buildDesign } from './designs.js';
import { loadModel, buildModel } from './models.js';

const $ = (id) => document.getElementById(id);
const EXAMPLES = [
  'Round oak dining table for 4',
  'Modern grey 3-seat sofa with black metal legs',
  'White dresser with 6 drawers and brass handles',
  'Mustard velvet armchair',
  'Tall walnut bookcase with 5 shelves',
  'Floor lamp with a cone shade',
];
const REFINES = ['Make it bigger', 'Darker colour', 'Add more drawers', 'Make it lower'];

export class DesignerDialog {
  constructor({ onAdd, onSaved, toast }) {
    this.onAdd = onAdd; this.onSaved = onSaved; this.toast = toast;
    this.dlg = $('designerDialog');
    this.messages = [];
    this.spec = null;
    this.busy = false;
    $('chatForm').addEventListener('submit', (e) => { e.preventDefault(); this.send($('chatInput').value); });
    $('pvAdd').addEventListener('click', () => { if (this.spec) { this.onAdd(this.spec); this.dlg.close(); } });
    $('pvSave').addEventListener('click', () => this.save());
    for (const b of this.dlg.querySelectorAll('[data-close]')) b.addEventListener('click', () => this.dlg.close());
    this.dlg.addEventListener('close', () => this.stopRender());
  }

  async open() {
    this.dlg.showModal();
    if (!this.messages.length) this.reset();
    this.startRender();
    $('chatInput').focus();
    this.checkStatus();
  }

  // Open with a saved design loaded, ready for changes ("make it darker").
  openWith(spec) {
    this.reset();
    const intro = `Here is your ${spec.name}. What would you like to change?`;
    this.spec = JSON.parse(JSON.stringify(spec));
    this.messages = [{ role: 'user', content: `Design: ${spec.name}` }, { role: 'assistant', content: intro }];
    $('chatLog').innerHTML = '';
    this.bot(intro);
    this.renderExamples();
    this.dlg.showModal();
    this.startRender();
    this.showPreview(this.spec);
    $('chatInput').focus();
    this.checkStatus();
  }

  reset() {
    this.messages = []; this.spec = null;
    $('chatLog').innerHTML = '';
    this.bot('Hi! Tell me what piece of furniture you want: the type, size, colour or style. ' +
      'I’ll design it in 3D. Then you can ask for changes like “make it taller”.');
    this.showPreview(null);
    this.renderExamples();
  }

  async checkStatus() {
    const box = $('aiStatus');
    try {
      const s = await api.get('/api/designer/status');
      this.available = s.available;
      $('aiHint').textContent = String(s.model || '').startsWith('groq/')
        ? 'Uses Groq cloud AI. Each answer takes a few seconds.'
        : 'Runs on this computer with a local AI model. Each answer takes about 5–30 seconds.';
      box.hidden = s.available;
      if (!s.available) box.innerHTML = `<b>The AI isn’t ready.</b> ${s.message}<br>To fix: <code>${s.fix.replace(/^Run: /, '')}</code>, then reopen this window.`;
    } catch { this.available = false; box.hidden = false; box.textContent = 'Could not check the AI.'; }
    $('chatSend').disabled = !this.available || this.busy;
  }

  renderExamples() {
    const ex = $('chatExamples');
    ex.innerHTML = '';
    for (const t of this.spec ? REFINES : EXAMPLES) {
      const b = document.createElement('button');
      b.type = 'button'; b.textContent = t;
      b.addEventListener('click', () => this.send(t));
      ex.append(b);
    }
    if (this.spec) {
      const b = document.createElement('button');
      b.type = 'button'; b.textContent = '↺ Start a new design';
      b.addEventListener('click', () => this.reset());
      ex.append(b);
    }
  }

  bubble(cls, text, meta) {
    const d = document.createElement('div');
    d.className = `msg ${cls}`;
    d.textContent = text;
    if (meta) { const m = document.createElement('span'); m.className = 'meta'; m.textContent = meta; d.append(m); }
    $('chatLog').append(d);
    $('chatLog').scrollTop = $('chatLog').scrollHeight;
    return d;
  }
  bot(text, meta) { return this.bubble('bot', text, meta); }

  async send(text) {
    text = (text || '').trim();
    if (!text || this.busy) return;
    if (this.available === false) { this.checkStatus(); return; }
    $('chatInput').value = '';
    this.messages.push({ role: 'user', content: text });
    this.bubble('user', text);
    const typing = this.bubble('bot typing', this.spec ? 'Updating the design' : 'Designing');
    this.setBusy(true);
    try {
      const r = await api.json('POST', '/api/designer/chat', { messages: this.messages.slice(-12), current: this.spec });
      typing.remove();
      this.spec = r.spec;
      this.messages.push({ role: 'assistant', content: r.reply });
      this.bot(r.reply, `${r.seconds}s · ${r.model}`);
      this.showPreview(r.spec, r.notes);
    } catch (e) {
      typing.remove();
      this.messages.pop();
      const m = this.bot(`Sorry, that didn’t work: ${e.message}${e.fix ? `\n${e.fix}` : ''}`);
      m.classList.add('err');
    } finally {
      this.setBusy(false);
      this.renderExamples();
      $('chatInput').focus();
    }
  }

  setBusy(b) {
    this.busy = b;
    $('chatSend').disabled = b || this.available === false;
    $('chatInput').disabled = b;
    for (const x of $('chatExamples').querySelectorAll('button')) x.disabled = b;
    $('pvAdd').disabled = b || !this.spec || !this.previewReady;
    $('pvSave').disabled = b || !this.spec || !this.previewReady;
  }

  async save() {
    if (!this.spec) return;
    try {
      const prompt = this.messages.find((m) => m.role === 'user')?.content || '';
      await api.json('POST', '/api/library', { spec: this.spec, prompt });
      this.toast(`Saved “${this.spec.name}” to My designs.`);
      this.onSaved?.();
    } catch (e) { this.toast(`Could not save: ${e.message}`, 'error'); }
  }

  // ---------------------------------------------------------------- preview
  ensureRenderer() {
    if (this.r) return;
    const r = (this.r = new THREE.WebGLRenderer({ antialias: true, alpha: true }));
    r.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    r.outputColorSpace = THREE.SRGBColorSpace;
    r.toneMapping = THREE.ACESFilmicToneMapping;
    r.shadowMap.enabled = true;
    $('previewWrap').append(r.domElement);
    this.scene = new THREE.Scene();
    this.scene.add(new THREE.HemisphereLight(0xf4f1ea, 0x44514a, 1.5));
    const sun = new THREE.DirectionalLight(0xfff4e2, 2);
    sun.position.set(2, 4, 3); sun.castShadow = true; sun.shadow.mapSize.set(1024, 1024);
    this.scene.add(sun);
    const ground = new THREE.Mesh(new THREE.CircleGeometry(4, 48), new THREE.ShadowMaterial({ opacity: 0.25 }));
    ground.rotation.x = -Math.PI / 2; ground.receiveShadow = true;
    this.scene.add(ground);
    this.cam = new THREE.PerspectiveCamera(35, 1, 0.01, 100);
    this.controls = new OrbitControls(this.cam, r.domElement);
    this.controls.enableDamping = true;
    this.controls.autoRotate = true;
    this.controls.autoRotateSpeed = 1.2;
    this.controls.maxPolarAngle = Math.PI * 0.49;
    this.controls.addEventListener('start', () => { this.controls.autoRotate = false; });
    new ResizeObserver(() => this.resize()).observe($('previewWrap'));
  }

  resize() {
    if (!this.r) return;
    const w = $('previewWrap').clientWidth, h = $('previewWrap').clientHeight;
    this.r.setSize(w, h, false);
    this.cam.aspect = w / Math.max(1, h);
    this.cam.updateProjectionMatrix();
  }

  async showPreview(spec, notes = []) {
    this.ensureRenderer();
    const token = (this.pvToken = (this.pvToken || 0) + 1);
    if (this.obj) {
      this.scene.remove(this.obj);
      if (!this.obj.userData.shared) this.obj.traverse((o) => { if (o.isMesh) { o.geometry.dispose(); for (const m of [].concat(o.material)) m.dispose(); } });
      this.obj = null;
    }
    $('previewEmpty').hidden = !!spec;
    $('previewInfo').hidden = !spec;
    this.previewReady = false;
    $('pvAdd').disabled = true; $('pvSave').disabled = true; // enabled once the piece is shown
    if (!spec) { this.shown = null; return; }
    let built = null;
    if (spec.model) {
      $('previewEmpty').hidden = false;
      $('previewEmpty').textContent = 'Loading the 3D model…';
      try { built = buildModel(await loadModel(spec.model), [spec.width, spec.height, spec.depth], spec.tint); } catch { built = null; }
      if (token !== this.pvToken) return;
      $('previewEmpty').hidden = true;
      $('previewEmpty').innerHTML = 'Your design will appear here.<br><small>Drag to turn it around.</small>';
    }
    if (built) built.userData.shared = true; // geometry and textures belong to the model cache
    this.obj = built || buildDesign(spec);
    this.scene.add(this.obj);
    const sphere = new THREE.Box3().setFromObject(this.obj).getBoundingSphere(new THREE.Sphere());
    // A change to the same piece keeps the camera, so "shorter" or "wider" is visible.
    const prev = this.shown;
    const keep = prev && prev.type === spec.type && this.frameR && sphere.radius < this.frameR * 1.2 && sphere.radius > this.frameR * 0.6;
    if (!keep) {
      this.frameR = sphere.radius;
      this.controls.target.copy(sphere.center);
      const dist = sphere.radius / Math.sin((35 * Math.PI) / 360) * 1.1;
      this.cam.position.copy(sphere.center).add(new THREE.Vector3(0.7, 0.55, 1).normalize().multiplyScalar(dist));
      this.controls.autoRotate = true;
    }
    this.controls.update();
    if (prev && prev.type === spec.type) {
      notes = [...notes];
      for (const [k, label] of [['width', 'Width'], ['height', 'Height'], ['depth', 'Depth']]) {
        if (Math.abs(prev[k] - spec[k]) >= 0.005) notes.unshift(`${label}: ${prev[k].toFixed(2)} → ${spec[k].toFixed(2)} m`);
      }
    }
    this.shown = spec;
    $('pvName').textContent = spec.name;
    $('pvSize').textContent = `${spec.width.toFixed(2)} × ${spec.height.toFixed(2)} × ${spec.depth.toFixed(2)} m (W × H × D) · ` +
      (spec.model ? 'real 3D model' + (spec.tint ? ', recoloured' : '') : `${spec.material}, built from shapes`);
    const ul = $('pvNotes');
    ul.innerHTML = '';
    for (const n of notes) { const li = document.createElement('li'); li.textContent = n; ul.append(li); }
    this.previewReady = true;
    $('pvAdd').disabled = this.busy; $('pvSave').disabled = this.busy; // last: everything above is shown
  }

  startRender() {
    this.ensureRenderer();
    this.resize();
    this.r.setAnimationLoop(() => { this.controls.update(); this.r.render(this.scene, this.cam); });
  }
  stopRender() { this.r?.setAnimationLoop(null); }
}
