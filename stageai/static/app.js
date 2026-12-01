// StageAI editor controller: project state, history, panels, dialogs.
import { api, assetUrl } from './api.js';
import { Viewer } from './viewer.js';
import { LIBRARY, BY_KIND, CATEGORIES, thumbnail } from './furniture.js';
import { designThumbnail, DESIGN_GROUP } from './designs.js';
import { PhotoDialog } from './upload.js';
import { DesignerDialog } from './designer-ui.js';

const $ = (id) => document.getElementById(id);
const HISTORY_LIMIT = 60;
const PROVENANCE = {
  'manual': 'Empty room you set up yourself',
  'guided-photo-projection': 'Built from your photo (guided layout)',
  'imported-glb': 'Imported 3D scene',
  'worldbuilder': 'WorldBuilder AI reconstruction',
};
const GROUP_TITLES = { structure: 'Room surfaces', furniture: 'Furniture', decor: 'Decor & lighting', marker: 'Doors & windows', imported: 'Reconstructed objects' };
const CATS = ['All', 'My designs', ...CATEGORIES.slice(1)];
const STARTS = [
  { key: 'photo', icon: 'i-camera', title: 'From a photo', text: 'Upload a photo of the room.' },
  { key: 'blank', icon: 'i-cube', title: 'Empty room', text: 'Start with a 5 × 4 m room.' },
  { key: 'glb', icon: 'i-import', title: 'Open a 3D scene', text: 'Open any .glb file.' },
].filter((s) => !(window.STAGEAI_WEB && s.key === 'glb')); // web demo: GLB import needs the desktop app

const state = {
  pid: null, scene: null, saved: null, history: [], future: [], selected: null,
  cap: null, original: null, settings: null, category: 'All', saving: false, editSnap: null,
  library: [], models: [], arranged: false, exported: false, everSaved: false,
};

const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { /* private mode */ } },
};

// ------------------------------------------------------------------ helpers
function toast(msg, kind = 'info', ms = 3800) {
  const t = document.createElement('div');
  t.className = `toast ${kind}`;
  t.textContent = msg;
  $('toasts').append(t);
  while ($('toasts').children.length > 2) $('toasts').firstElementChild.remove();
  setTimeout(() => t.remove(), ms);
}
function status(text) { $('statusText').textContent = text; }
function loading(text) { $('loading').hidden = !text; if (text) $('loadingText').textContent = text; }
const fmt = (v, d = 2) => (Math.round(v * 10 ** d) / 10 ** d).toString();
const newId = () => 'o' + Math.random().toString(16).slice(2, 10);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const obj = (id) => state.scene?.objects.find((o) => o.id === id);
const editable = (s) => JSON.stringify({ ...s, camera: undefined });

// ------------------------------------------------------------------ viewer
const viewer = new Viewer($('viewport'), {
  assetUrl: (name) => assetUrl(state.pid, name),
  onSelect: (id) => select(id),
  onTransformLive: (id, t) => { if (id === state.selected) fillTransform(t); },
  onTransformEnd: (id, t) => {
    const o = obj(id);
    if (!o) return;
    state.arranged = true;
    commit(() => { o.position = t.position; o.rotation = t.rotation; o.dimensions = t.dimensions; });
  },
});

const photo = new PhotoDialog({
  onDone: (pid, mode) => openProject(pid, { skipConfirm: true }).then(() => {
    if (mode === 'photo3d') goPhotoView();
    toast(mode === 'worldbuilder' ? 'Reconstruction imported.' : 'Your room is ready. Next: add furniture from the left.');
  }),
  getCapabilities: () => state.cap,
  toast,
});

const designer = new DesignerDialog({
  onAdd: (spec) => addDesign(spec),
  onSaved: () => { loadLibrary(); },
  toast,
});

// ------------------------------------------------------------------ project
async function openProject(pid, { skipConfirm = false } = {}) {
  if (!skipConfirm && !(await confirmDiscard())) return;
  loading('Opening room…');
  try {
    const p = await api.get(`/api/projects/${pid}`);
    await viewer.clearProject();
    state.pid = p.id;
    state.scene = p.scene;
    state.original = p.has_original ? p.original : null;
    state.settings = p.reconstruct_settings;
    state.history = []; state.future = [];
    state.selected = null;
    state.arranged = state.scene.objects.some((o) => !o.asset);
    state.exported = false;
    state.everSaved = state.scene.objects.length > 0;
    applySceneSettings();
    await viewer.sync(state.scene);
    viewer.setCameraState(state.scene.camera);
    setViewButtons(viewer.mode);
    state.saved = editable(state.scene);
    store.set('stageai:last', pid);
    $('emptyState').hidden = true;
    refreshAll();
    status(`Opened “${state.scene.name}”`);
    if (p.job && ['queued', 'running'].includes(p.job.status)) watchJob(pid);
  } catch (e) {
    toast(`Could not open the room: ${e.message}`, 'error');
    if (e.status === 404) store.set('stageai:last', null);
  } finally {
    loading(null);
  }
}

async function watchJob(pid) {
  for (;;) {
    let job;
    try { job = await api.get(`/api/projects/${pid}/job`); } catch { return; }
    if (state.pid !== pid) return;
    status(`Processing: ${job.message || job.stage} (${Math.round(job.progress * 100)}%)`);
    if (job.status === 'done') { await openProject(pid, { skipConfirm: true }); return; }
    if (['failed', 'interrupted'].includes(job.status)) { status(`Processing stopped: ${job.error?.message || job.status}`); return; }
    await new Promise((r) => setTimeout(r, 2000));
  }
}

function applySceneSettings() {
  const v = state.scene.settings?.view || {};
  $('vFloor').checked = v.floor !== false; $('vWalls').checked = v.walls !== false;
  $('vCeiling').checked = v.ceiling !== false; $('vCut').checked = v.cutaway !== false;
  $('pSnap').checked = v.snap !== false; $('pClamp').checked = v.clamp !== false;
  readViewToggles(false);
}

function readViewToggles(save = true) {
  const v = { floor: $('vFloor').checked, walls: $('vWalls').checked, ceiling: $('vCeiling').checked, cutaway: $('vCut').checked };
  viewer.setVisibility(v);
  viewer.setSnap($('pSnap').checked);
  viewer.setClamp($('pClamp').checked);
  if (save && state.scene) {
    state.scene.settings = { ...state.scene.settings, view: { ...v, snap: $('pSnap').checked, clamp: $('pClamp').checked } };
    updateSaveState();
  }
}

async function newBlank() {
  if (!(await confirmDiscard())) return;
  try {
    const p = await api.json('POST', '/api/projects', { name: 'My room' });
    state.saved = null; state.scene = null;
    await openProject(p.id, { skipConfirm: true });
    toast('Empty 5 × 4 m room ready. Set the real size on the right, then add furniture.');
  } catch (e) { toast(e.message, 'error'); }
}

async function save({ quiet = false } = {}) {
  if (!state.pid || state.saving) return false;
  state.saving = true;
  status('Saving…');
  state.scene.camera = viewer.getCameraState();
  try {
    await api.json('PUT', `/api/projects/${state.pid}`, { scene: state.scene });
    state.saved = editable(state.scene);
    state.everSaved = true;
    refreshAll();
    status(`Saved at ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`);
    if (!quiet) toast('Saved');
    return true;
  } catch (e) {
    toast(`Save failed: ${e.message}`, 'error', 6000);
    status('Save failed');
    return false;
  } finally { state.saving = false; }
}

function dirty() { return !!state.scene && editable(state.scene) !== state.saved; }

async function confirmDiscard() {
  if (!dirty()) return true;
  return window.confirm('You have unsaved changes in this room. Discard them?');
}

function updateSaveState() {
  const chip = $('saveState');
  if (!state.scene) { chip.textContent = 'Not saved'; chip.className = 'chip muted'; return; }
  const d = dirty();
  chip.textContent = d ? 'Unsaved changes' : 'Saved';
  chip.className = `chip ${d ? 'dirty' : 'ok'}`;
}

// ------------------------------------------------------------------ history
function pushHistory(snap = editable(state.scene)) {
  state.history.push(snap);
  if (state.history.length > HISTORY_LIMIT) state.history.shift();
  state.future = [];
}

function commit(mutate, { history = true } = {}) {
  if (!state.scene) return;
  const before = editable(state.scene);
  mutate(state.scene);
  if (editable(state.scene) === before) { refreshAll(); return; }
  if (history) pushHistory(before);
  afterChange();
}

function afterChange() {
  viewer.sync(state.scene);
  refreshAll();
}

function restore(snap) {
  const camera = state.scene.camera;
  state.scene = { ...JSON.parse(snap), camera };
  if (state.selected && !obj(state.selected)) state.selected = null;
  afterChange();
  viewer.select(state.selected);
}

function undo() { if (!state.history.length) return; state.future.push(editable(state.scene)); restore(state.history.pop()); status('Undone'); }
function redo() { if (!state.future.length) return; state.history.push(editable(state.scene)); restore(state.future.pop()); status('Redone'); }

// ------------------------------------------------------------------ objects
function footprintClamp(o) {
  o.position[1] = Math.max(0, o.position[1]);
  const s = state.scene;
  if (!s.shell || !$('pClamp').checked || o.group === 'structure') return false;
  const a = (o.rotation * Math.PI) / 180, c = Math.abs(Math.cos(a)), sn = Math.abs(Math.sin(a));
  const ex = (c * o.dimensions[0] + sn * o.dimensions[2]) / 2, ez = (sn * o.dimensions[0] + c * o.dimensions[2]) / 2;
  let big = false;
  const lim = (v, half, e) => { if (e > half) { big = true; return 0; } return Math.min(half - e, Math.max(-half + e, v)); };
  o.position[0] = +lim(o.position[0], s.room.width / 2, ex).toFixed(4);
  o.position[2] = +lim(o.position[2], s.room.depth / 2, ez).toFixed(4);
  return big;
}

// Footprint of an object on the floor (axis-aligned, after rotation), as [minX, maxX, minZ, maxZ].
function footprint(o, pos = o.position) {
  const a = (o.rotation * Math.PI) / 180, c = Math.abs(Math.cos(a)), sn = Math.abs(Math.sin(a));
  const ex = (c * o.dimensions[0] + sn * o.dimensions[2]) / 2, ez = (sn * o.dimensions[0] + c * o.dimensions[2]) / 2;
  return [pos[0] - ex, pos[0] + ex, pos[2] - ez, pos[2] + ez];
}

// New furniture goes to the free floor spot closest to the room centre instead of stacking.
function findFreeSpot(o) {
  const s = state.scene;
  if (!s.shell || o.group === 'structure' || o.kind === 'door' || o.kind === 'window') return;
  const others = s.objects.filter((x) => x.visible !== false && x.group !== 'structure' && x.kind !== 'door' && x.kind !== 'window').map((x) => footprint(x));
  if (!others.length) return;
  const gap = 0.12;
  // overlap area with everything already placed (0 = free spot)
  const overlap = (p) => {
    const f = footprint(o, p);
    let sum = 0;
    for (const g of others) {
      const w = Math.min(f[1], g[1] + gap) - Math.max(f[0], g[0] - gap), d = Math.min(f[3], g[3] + gap) - Math.max(f[2], g[2] - gap);
      if (w > 0 && d > 0) sum += w * d;
    }
    return sum;
  };
  const [ex, ez] = [(footprint(o, [0, 0, 0])[1]), (footprint(o, [0, 0, 0])[3])];
  const hw = s.room.width / 2 - ex, hd = s.room.depth / 2 - ez;
  if (hw < 0 || hd < 0) return;
  const step = 0.2, cands = [];
  for (let x = -hw; x <= hw + 1e-6; x += step) for (let z = -hd; z <= hd + 1e-6; z += step) cands.push([x, z]);
  cands.sort((p, q) => (p[0] ** 2 + p[1] ** 2) - (q[0] ** 2 + q[1] ** 2));
  // closest free spot; if the room is full, the spot with the least overlap
  let best = null, bestScore = Infinity;
  for (const [x, z] of cands) {
    const score = overlap([x, 0, z]);
    if (score === 0) { best = [x, z]; break; }
    if (score < bestScore - 1e-6) { bestScore = score; best = [x, z]; }
  }
  if (best) { o.position[0] = +best[0].toFixed(3); o.position[2] = +best[1].toFixed(3); }
}

function placeNew(o, label, mount = 'floor') {
  if (mount === 'floor') findFreeSpot(o);
  const big = footprintClamp(o);
  commit((s) => s.objects.push(o));
  select(o.id);
  setGizmo('translate');
  toast(big ? `${label} is larger than the room. Resize it or make the room bigger.` : `${label} added.`, big ? 'warn' : 'info');
}

function addFurniture(kind) {
  if (!state.scene) { toast('Start a room first with “New room”.', 'warn'); return; }
  const spec = BY_KIND[kind];
  const count = state.scene.objects.filter((o) => o.kind === kind).length;
  const o = { id: newId(), name: count ? `${spec.name} ${count + 1}` : spec.name, kind, group: spec.group,
    position: [0, spec.elevation || 0, 0], rotation: 0, dimensions: [...spec.dims], color: spec.color,
    asset: null, mesh_name: null, visible: true,
    evidence: spec.note ? `Library item; placed by you. ${spec.note}` : 'Library item; placed by you' };
  if (kind === 'door' || kind === 'window') o.position[2] = -state.scene.room.depth / 2 + o.dimensions[2] / 2;
  placeNew(o, spec.name);
}

function addDesign(spec) {
  if (!state.scene) { toast('Start a room first with “New room”, then add your design.', 'warn'); return; }
  const m = spec.model && MODEL_BY_ID(spec.model);
  if (m) { addModel(m, { name: spec.name, dims: [spec.width, spec.height, spec.depth], tint: spec.tint }); return; }
  const o = { id: newId(), name: spec.name.slice(0, 120), kind: 'design', group: DESIGN_GROUP[spec.type] || 'furniture',
    position: [0, spec.options?.elevation || 0, 0], rotation: 0, dimensions: [spec.width, spec.height, spec.depth],
    color: spec.colors.main, asset: null, mesh_name: null, visible: true, design: spec,
    evidence: 'Designed with AI (Groq or local Ollama); geometry built by StageAI' };
  placeNew(o, spec.name);
}

function duplicateSelected() {
  const o = obj(state.selected);
  if (!o) return;
  const c = JSON.parse(JSON.stringify(o));
  c.id = newId();
  c.name = `${o.name} copy`.slice(0, 120);
  c.position = [o.position[0] + 0.3, o.position[1], o.position[2] + 0.3];
  footprintClamp(c);
  commit((s) => s.objects.push(c));
  select(c.id);
  status(`Copied ${o.name}`);
}

function deleteSelected() {
  const o = obj(state.selected);
  if (o) removeObject(o);
}

function removeObject(o) {
  commit((s) => { s.objects = s.objects.filter((x) => x.id !== o.id); });
  if (state.selected === o.id) select(null);
  status(`Deleted ${o.name}`);
  toast(`Deleted “${o.name}”. Press Ctrl+Z to undo.`);
}

const ADDED_GROUPS = new Set(['furniture', 'decor', 'marker']);
function clearFurniture() {
  if (!state.scene) return;
  const n = state.scene.objects.filter((o) => ADDED_GROUPS.has(o.group)).length;
  if (!n) { toast('There is no furniture to remove.'); return; }
  if (!window.confirm(`Remove all ${n} added pieces from this room? You can undo this.`)) return;
  commit((s) => { s.objects = s.objects.filter((o) => !ADDED_GROUPS.has(o.group)); });
  select(null);
  toast(`Removed ${n} pieces. Press Ctrl+Z to undo.`);
}

function saveImage() {
  if (!state.scene) return;
  const a = document.createElement('a');
  a.href = viewer.snapshotPNG(2400);
  a.download = `${(state.scene.name || 'room').replace(/[^\w\- ]+/g, '').trim() || 'room'}.png`;
  a.click();
  toast('Image saved to your Downloads.');
}

function turnSelected() {
  const o = obj(state.selected);
  if (!o) return;
  state.arranged = true;
  commit(() => { o.rotation = ((o.rotation + 90 + 180) % 360 + 360) % 360 - 180; footprintClamp(o); });
}

function select(id) {
  state.selected = id && obj(id) ? id : null;
  viewer.select(state.selected);
  renderProps();
  renderTree();
  updateButtons();
  renderGuide();
}

// ------------------------------------------------------------------ rendering
function refreshAll() {
  renderRoom(); renderProps(); renderTree(); renderNotes(); updateButtons(); updateSaveState(); renderGuide();
  const n = state.scene?.objects.length || 0;
  $('objCount').textContent = `${n} object${n === 1 ? '' : 's'}`;
  $('sceneCount').textContent = n;
  const nameInput = $('projectName');
  nameInput.disabled = !state.scene;
  if (document.activeElement !== nameInput) nameInput.value = state.scene ? state.scene.name : 'No room open';
}

function updateButtons() {
  $('photoViewBtn').hidden = !state.scene?.camera?.photo;
  const has = !!state.scene, sel = !!state.selected;
  document.body.classList.toggle('no-room', !has);
  $('saveBtn').disabled = !has; $('exportBtn').disabled = !has; $('snapBtn').disabled = !has;
  $('clearBtn').disabled = !has || !state.scene.objects.some((o) => ADDED_GROUPS.has(o.group));
  $('undoBtn').disabled = !state.history.length; $('redoBtn').disabled = !state.future.length;
  $('dupBtn').disabled = !sel; $('delBtn').disabled = !sel;
  $('selBar').hidden = !sel || viewer.mode === 'walk';
  $('historyBar').hidden = !has;
  $('roomCard').hidden = !has;
  $('aboutCard').hidden = !has;
  for (const id of ['rW', 'rD', 'rH', 'rMeasured', 'rType']) $(id).disabled = !has;
}

// Guided steps: what to do next, always visible but small.
function steps() {
  const s = state.scene;
  const added = !!s && s.objects.some((o) => !o.asset);
  const imported = !!s && s.objects.some((o) => o.asset);
  return [
    { done: !!s, text: 'Create a room', hint: 'Click <b>New room</b> at the top.' },
    { done: added || imported, text: 'Add furniture', hint: 'Pick a piece on the left.' },
    { done: state.arranged || imported, text: 'Arrange it', hint: 'Click a piece, drag the arrows.' },
    { done: !!s && state.everSaved && !dirty(), text: 'Save your room', hint: 'Click <b>Save</b>.' },
    { done: state.exported, text: 'Download 3D', hint: 'Click <b>Download 3D</b>.' },
  ];
}

function renderGuide() {
  const list = steps();
  const current = list.findIndex((x) => !x.done);
  const ol = $('steps');
  ol.innerHTML = list.map((x, i) => `<li class="${x.done ? 'done' : i === current ? 'current' : ''}"><span class="dot2">${x.done ? '✓' : i + 1}</span><span>${x.text}</span></li>`).join('');
  const g = $('guide');
  if (!state.scene || viewer.mode === 'walk') { g.hidden = true; return; }
  g.hidden = false;
  if (state.selected) {
    g.innerHTML = '<span class="num">Tip</span><span>Drag the <b>arrows</b> to move it.</span>';
  } else if (current === -1) {
    g.innerHTML = '<span class="num">Done ✓</span><span>Saved and downloaded.</span>';
  } else {
    g.innerHTML = `<span class="num">Step ${current + 1} of ${list.length}</span><span>${list[current].hint}</span>`;
  }
}

function renderRoom() {
  const s = state.scene;
  if (!s) { for (const id of ['rW', 'rD', 'rH']) $(id).value = ''; $('reprocessBtn').hidden = true; return; }
  for (const [id, v] of [['rW', s.room.width], ['rD', s.room.depth], ['rH', s.room.height]]) {
    if (document.activeElement !== $(id)) $(id).value = fmt(v);
  }
  $('rMeasured').checked = s.room.source === 'user-measured';
  $('rType').value = s.room_type;
  $('reprocessBtn').hidden = !state.original;
}

function renderNotes() {
  const ul = $('notes');
  ul.innerHTML = '';
  if (!state.scene) { ul.innerHTML = '<li class="hint">Open a room to see how it was made.</li>'; return; }
  const s = state.scene;
  const notes = [`${PROVENANCE[s.provenance] || s.provenance}. ${fmt(s.room.width, 1)} × ${fmt(s.room.depth, 1)} m, ${fmt(s.room.height, 2)} m high (${s.room.source === 'user-measured' ? 'measured' : 'estimated'}).`, ...s.warnings];
  if (s.objects.some((o) => o.group === 'marker')) notes.push('Door and window markers are placed objects. They do not cut holes in walls.');
  if (s.objects.some((o) => o.design)) notes.push('AI-designed pieces are built from simple shapes by an AI model. They are stylised, not photo-real.');
  for (const n of notes) { const li = document.createElement('li'); li.textContent = n; ul.append(li); }
}

function renderTree() {
  const tree = $('sceneTree');
  tree.innerHTML = '';
  if (!state.scene) { tree.innerHTML = '<p class="empty-tree">No room open.</p>'; return; }
  const items = state.scene.objects;
  if (!items.length) { tree.innerHTML = '<p class="empty-tree">Nothing here yet. Add furniture from the “Add furniture” tab.</p>'; }
  for (const g of ['furniture', 'decor', 'marker', 'imported', 'structure']) {
    const list = items.filter((o) => o.group === g);
    if (!list.length) continue;
    const h = document.createElement('h4'); h.textContent = `${GROUP_TITLES[g]} (${list.length})`; tree.append(h);
    for (const o of list) {
      const row = document.createElement('div');
      row.className = 'tree-item' + (o.visible === false ? ' hidden-obj' : '');
      row.setAttribute('role', 'treeitem');
      row.setAttribute('aria-selected', String(o.id === state.selected));
      row.dataset.id = o.id;
      row.innerHTML = `<span class="sw" style="background:${o.color ? esc(o.color) : 'linear-gradient(135deg,#8c9b94,#5b6a64)'}"></span>
        <span class="nm" title="${esc(o.name)}">${o.design ? '✦ ' : ''}${esc(o.name)}</span>
        <button class="eye" aria-label="${o.visible === false ? 'Show' : 'Hide'} ${esc(o.name)}" title="${o.visible === false ? 'Show' : 'Hide'}"><svg class="i"><use href="#${o.visible === false ? 'i-eye-off' : 'i-eye'}"/></svg></button>
        <button class="rm" aria-label="Delete ${esc(o.name)}" title="Delete (you can undo)"><svg class="i"><use href="#i-trash"/></svg></button>`;
      row.addEventListener('click', (e) => {
        if (e.target.closest('.eye')) { commit(() => { o.visible = o.visible === false; }); return; }
        if (e.target.closest('.rm')) { removeObject(o); return; }
        select(o.id);
      });
      tree.append(row);
    }
  }
  tree.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' });
}

function fillTransform(t) {
  const set = (id, v) => { if (document.activeElement !== $(id)) $(id).value = fmt(v, 3); };
  set('pX', t.position[0]); set('pY', t.position[1]); set('pZ', t.position[2]);
  set('pW', t.dimensions[0]); set('pH', t.dimensions[1]); set('pD', t.dimensions[2]);
  if (document.activeElement !== $('pRotN')) $('pRotN').value = Math.round(t.rotation);
  $('pRot').value = Math.round(t.rotation);
}

function renderProps() {
  const o = obj(state.selected);
  $('propsCard').hidden = !o;
  $('selName').textContent = o ? o.name : '';
  if (!o) return;
  if (document.activeElement !== $('pName')) $('pName').value = o.name;
  $('pColor').disabled = !!o.asset;
  $('pColor').value = (o.model ? o.tint : o.color) || (o.model ? '#ffffff' : '#888888');
  $('pColor').title = o.asset ? 'Imported objects keep their own textures' : 'Colour';
  $('pKind').textContent = o.model ? 'Real 3D' : o.design ? 'AI design' : o.asset ? (o.group === 'structure' ? 'Room surface' : 'Imported') : (BY_KIND[o.kind]?.category || o.kind);
  fillTransform(o);
  $('pEvidence').textContent = o.evidence || '';
  const copy = JSON.parse(JSON.stringify(o));
  const big = footprintClamp(copy);
  $('pWarn').hidden = !big;
  $('pWarn').textContent = big ? 'This is bigger than the room. Make it smaller or make the room bigger.' : '';
}

// ------------------------------------------------------------------ library
async function loadLibrary() {
  const [lib, mods] = await Promise.all([
    api.get('/api/library').then((r) => r.items).catch(() => []),
    api.get('/api/models').then((r) => r.models).catch(() => []),
  ]);
  state.library = lib; state.models = mods;
  renderLibrary();
}

const MODEL_BY_ID = (id) => state.models.find((m) => m.id === id);

// Ready-made models: walls and ceilings get sensible heights; the rest stand on the floor.
function mountPosition(o, mount) {
  const room = state.scene.room;
  if (mount === 'ceiling') o.position[1] = Math.max(0, room.height - o.dimensions[1]);
  if (mount === 'wall') {
    o.position[1] = Math.max(0, Math.min(room.height - o.dimensions[1], 1.55 - o.dimensions[1] / 2));
    o.position[2] = -room.depth / 2 + o.dimensions[2] / 2 + 0.01;
  }
}

function addModel(m, { name, dims, tint } = {}) {
  if (!state.scene) { toast('Start a room first with “New room”.', 'warn'); return; }
  const label = (name || m.name).slice(0, 120);
  const o = { id: newId(), name: label, kind: 'model', group: m.group, position: [0, 0, 0], rotation: 0,
    dimensions: dims ? [...dims] : [...m.dims], color: tint || null, asset: null, mesh_name: null, visible: true,
    model: m.id, tint: tint || null, evidence: `Ready-made 3D model “${m.name}” from Poly Haven (CC0)${m.author ? `, by ${m.author}` : ''}` };
  mountPosition(o, m.mount);
  placeNew(o, label, m.mount);
}

function libCard({ key, title, sub, img, onAdd, badge, onDelete, onEdit, dataKind }) {
  const b = document.createElement('div');
  b.className = 'lib-card';
  b.setAttribute('role', 'button');
  b.tabIndex = 0;
  if (dataKind) b.dataset.kind = dataKind;
  b.dataset.key = key;
  b.title = `Add ${title}`;
  b.setAttribute('aria-label', `Add ${title}`);
  b.innerHTML = `<img alt="" src="${img}">${badge ? `<span class="badge">${badge}</span>` : ''}<b>${esc(title)}</b><small>${esc(sub)}</small><span class="add"><svg class="i"><use href="#i-plus"/></svg></span>`;
  if (onDelete || onEdit) {
    const acts = document.createElement('div');
    acts.className = 'card-acts';
    if (onEdit) {
      const ed = document.createElement('button');
      ed.type = 'button'; ed.className = 'edit-btn'; ed.title = 'Change it with AI'; ed.setAttribute('aria-label', `Edit ${title} with AI`);
      ed.innerHTML = '<svg class="i"><use href="#i-edit"/></svg>Edit';
      ed.addEventListener('click', (e) => { e.stopPropagation(); onEdit(); });
      acts.append(ed);
    }
    if (onDelete) {
      const del = document.createElement('button');
      del.type = 'button'; del.className = 'del-btn'; del.title = 'Delete from My designs'; del.setAttribute('aria-label', `Delete ${title} from My designs`);
      del.innerHTML = '<svg class="i"><use href="#i-trash"/></svg>Delete';
      del.addEventListener('click', (e) => { e.stopPropagation(); onDelete(); });
      acts.append(del);
    }
    b.append(acts);
  }
  const go = () => onAdd();
  b.addEventListener('click', go);
  b.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } });
  return b;
}

function renderLibrary() {
  const cats = $('libCats');
  cats.innerHTML = '';
  for (const c of CATS) {
    if (c === 'My designs' && !state.library.length) continue;
    const b = document.createElement('button');
    b.textContent = c === 'Markers' ? 'Doors & windows' : c;
    b.setAttribute('aria-pressed', String(c === state.category));
    b.addEventListener('click', () => { state.category = c; renderLibrary(); });
    cats.append(b);
  }
  const q = $('libSearch').value.trim().toLowerCase();
  const grid = $('libGrid');
  grid.innerHTML = '';
  const cards = [];
  if (state.category === 'All' || state.category === 'My designs') {
    for (const item of state.library) {
      const s = item.spec;
      if (q && !(`${s.name} ${s.type} ${item.prompt}`.toLowerCase().includes(q))) continue;
      let img = '';
      const mm = s.model && MODEL_BY_ID(s.model);
      if (mm) img = mm.thumb;
      else try { img = designThumbnail(s); } catch { /* no WebGL */ }
      cards.push(libCard({ key: 'lib:' + item.id, title: s.name, sub: `${fmt(s.width, 1)} × ${fmt(s.height, 1)} × ${fmt(s.depth, 1)} m`,
        img, badge: '✦ AI', onAdd: () => addDesign(s), onDelete: () => deleteDesign(item), onEdit: () => designer.openWith(s) }));
    }
  }
  if (state.category !== 'My designs') {
    for (const m of state.models) {
      if (state.category !== 'All' && m.category !== state.category) continue;
      if (q && !(`${m.name} ${m.category} ${m.type} ${(m.tags || []).join(' ')}`.toLowerCase().includes(q))) continue;
      cards.push(libCard({ key: 'model:' + m.id, dataKind: 'model:' + m.id, title: m.name, sub: `${m.dims.map((v) => fmt(v, 1)).join(' × ')} m`,
        img: m.thumb, badge: 'Real 3D', onAdd: () => addModel(m) }));
    }
  }
  for (const a of LIBRARY) {
    if (state.category === 'My designs') break;
    if (state.category !== 'All' && a.category !== state.category) continue;
    if (q && !(a.name.toLowerCase().includes(q) || a.category.toLowerCase().includes(q) || a.kind.includes(q))) continue;
    let img = '';
    try { img = thumbnail(a.kind); } catch { /* WebGL unavailable */ }
    cards.push(libCard({ key: a.kind, dataKind: a.kind, title: a.name, sub: `${a.dims.map((v) => fmt(v, 1)).join(' × ')} m`, img, onAdd: () => addFurniture(a.kind) }));
  }
  if (!cards.length) grid.innerHTML = '<p class="hint">Nothing matches. Try <b>Design with AI</b> to make it.</p>';
  for (const c of cards) grid.append(c);
}

async function deleteDesign(item) {
  if (!window.confirm(`Delete “${item.spec.name}” from My designs? Rooms that already use it keep their copy.`)) return;
  try { await api.json('DELETE', `/api/library/${item.id}`); toast('Deleted from My designs'); loadLibrary(); }
  catch (e) { toast(e.message, 'error'); }
}

// ------------------------------------------------------------------ edits
function bindProps() {
  const num = (id) => parseFloat($(id).value);
  const change = (fn) => () => {
    const o = obj(state.selected);
    if (!o) return;
    commit(() => fn(o));
  };
  $('pName').addEventListener('change', change((o) => { const v = $('pName').value.trim(); if (v) o.name = v.slice(0, 120); }));
  $('pColor').addEventListener('change', change((o) => {
    if (o.model) { o.tint = $('pColor').value; o.color = o.tint; } else if (!o.asset) o.color = $('pColor').value;
  }));
  for (const [id, i] of [['pX', 0], ['pY', 1], ['pZ', 2]]) {
    $(id).addEventListener('change', change((o) => { const v = num(id); if (Number.isFinite(v)) { o.position[i] = v; footprintClamp(o); state.arranged = true; } }));
  }
  for (const [id, i] of [['pW', 0], ['pH', 1], ['pD', 2]]) {
    $(id).addEventListener('change', change((o) => { const v = num(id); if (Number.isFinite(v) && v > 0) { o.dimensions[i] = Math.min(1000, Math.max(0.005, v)); footprintClamp(o); } }));
  }
  const rot = $('pRot');
  rot.addEventListener('pointerdown', () => { state.editSnap = editable(state.scene); });
  rot.addEventListener('input', () => {
    const o = obj(state.selected); if (!o) return;
    if (!state.editSnap) state.editSnap = editable(state.scene);
    o.rotation = +rot.value; footprintClamp(o);
    $('pRotN').value = rot.value;
    viewer.sync(state.scene);
  });
  rot.addEventListener('change', () => {
    if (state.editSnap && state.editSnap !== editable(state.scene)) { pushHistory(state.editSnap); state.arranged = true; }
    state.editSnap = null;
    refreshAll();
  });
  $('pRotN').addEventListener('change', change((o) => { const v = num('pRotN'); if (Number.isFinite(v)) { o.rotation = ((v + 180) % 360 + 360) % 360 - 180; footprintClamp(o); state.arranged = true; } }));

  const roomChange = () => {
    const s = state.scene; if (!s) return;
    const W = num('rW'), D = num('rD'), H = num('rH');
    if (!(W >= 1 && W <= 50 && D >= 1 && D <= 50)) { toast('Width and depth must be between 1 and 50 m.', 'warn'); renderRoom(); return; }
    if (!(H >= 1.8 && H <= 10)) { toast('Height must be between 1.8 and 10 m.', 'warn'); renderRoom(); return; }
    commit(() => {
      if (!s.shell) { // imported scenes: scale the whole scene along the changed axes
        const f = [W / s.room.width, H / s.room.height, D / s.room.depth];
        for (const o of s.objects) { o.position = o.position.map((v, i) => v * f[i]); o.dimensions = o.dimensions.map((v, i) => v * f[i]); }
      }
      s.room = { ...s.room, width: W, depth: D, height: H };
      if (s.shell) for (const o of s.objects) footprintClamp(o);
    });
  };
  for (const id of ['rW', 'rD', 'rH']) $(id).addEventListener('change', roomChange);
  $('rMeasured').addEventListener('change', () => commit((s) => { s.room = { ...s.room, source: $('rMeasured').checked ? 'user-measured' : 'estimated' }; }));
  $('rType').addEventListener('change', () => commit((s) => { s.room_type = $('rType').value; }));
  for (const id of ['vFloor', 'vWalls', 'vCeiling', 'vCut', 'pSnap', 'pClamp']) $(id).addEventListener('change', () => readViewToggles());
  $('projectName').addEventListener('change', () => {
    const v = $('projectName').value.trim();
    if (v) commit((s) => { s.name = v.slice(0, 120); }); else refreshAll();
  });
  $('projectName').addEventListener('keydown', (e) => { if (e.key === 'Enter') e.target.blur(); });
}

// ------------------------------------------------------------------ view
function setViewButtons(mode) {
  for (const b of document.querySelectorAll('[data-view]')) b.setAttribute('aria-pressed', String(b.dataset.view === mode));
  $('walkHint').hidden = mode !== 'walk';
  updateButtons();
  renderGuide();
}

function goPhotoView() {
  const cam = state.scene?.camera?.photo;
  if (!cam) return;
  viewer.photoView(cam);
  setViewButtons('perspective');
}

function setView(mode) {
  if (!state.scene && mode !== 'perspective') return;
  viewer.setMode(mode);
  setViewButtons(mode);
  if (mode === 'walk') viewer.renderer.domElement.focus();
}

function setGizmo(mode) {
  viewer.setGizmoMode(mode);
  for (const b of document.querySelectorAll('[data-gizmo]')) b.setAttribute('aria-pressed', String(b.dataset.gizmo === mode));
}

function toggleViewMenu(open) {
  const m = $('viewMenu');
  const show = open ?? m.hidden;
  m.hidden = !show;
  $('viewMenuBtn').setAttribute('aria-expanded', String(show));
}

// ------------------------------------------------------------------ export
async function exportGLB() {
  if (!state.scene) return;
  if (dirty() && !(await save({ quiet: true }))) return;
  loading('Preparing your 3D file…');
  status('Exporting…');
  try {
    const buf = await viewer.exportGLB(state.scene);
    const res = await api.blob(`/api/projects/${state.pid}/export`, { method: 'POST', body: buf,
      headers: { 'Content-Type': 'model/gltf-binary' } });
    const blob = await res.blob();
    const name = (res.headers.get('content-disposition') || '').match(/filename="([^"]+)"/)?.[1] || 'room.glb';
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = name; document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
    const meshes = res.headers.get('x-stageai-meshes');
    state.exported = true;
    renderGuide();
    toast(`Downloaded ${name} (${meshes} parts). Open it in Blender with File → Import → glTF 2.0.`);
    status(`Downloaded ${name}`);
  } catch (e) {
    toast(`Download failed: ${e.message}`, 'error', 7000);
    status('Download failed');
  } finally { loading(null); }
}

// ------------------------------------------------------------------ dialogs
function closeOn(dlg) { for (const b of dlg.querySelectorAll('[data-close]')) b.addEventListener('click', () => dlg.close()); }

function renderStartCards() {
  for (const wrap of document.querySelectorAll('[data-starts]')) {
    wrap.innerHTML = STARTS.map((s, i) => `<button class="start-card" data-start="${s.key}">
      <span class="num" aria-hidden="true">0${i + 1}</span><svg class="i big"><use href="#${s.icon}"/></svg><div><b>${s.title}</b><span>${s.text}</span></div></button>`).join('');
  }
}

function start(key) {
  if ($('newRoomDialog').open) $('newRoomDialog').close();
  ({ photo: () => photo.open(), blank: newBlank, glb: openGlbDialog, projects: showProjects })[key]();
}

async function showProjects() {
  const dlg = $('projectsDialog');
  const list = $('projectList');
  list.innerHTML = '<p class="hint">Loading…</p>';
  dlg.showModal();
  try {
    const { projects } = await api.get('/api/projects');
    list.innerHTML = projects.length ? '' : '<p class="hint">No saved rooms yet. Click “New room” to start one.</p>';
    for (const p of projects) {
      const row = document.createElement('div');
      row.className = 'project';
      const when = new Date(p.updated * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
      row.innerHTML = `${p.thumbnail ? `<img alt="" src="${assetUrl(p.id, p.thumbnail)}">` : '<div class="ph"></div>'}
        <div class="meta"><b>${esc(p.name)}</b><span>${p.objects} objects · ${when}</span></div>
        <div class="acts"><button class="btn small primary" data-a="open">Open</button>
        ${window.STAGEAI_WEB ? '' : `<a class="btn small" data-a="dl" href="/api/projects/${p.id}/bundle" title="Download a .stageai file to back up or share">Back up</a>`}
        <button class="btn small danger" data-a="del" aria-label="Delete ${esc(p.name)}">Delete</button></div>`;
      row.querySelector('[data-a="open"]').addEventListener('click', async () => { dlg.close(); await openProject(p.id); });
      row.querySelector('[data-a="del"]').addEventListener('click', async () => {
        if (!window.confirm(`Delete “${p.name}” permanently?`)) return;
        try {
          await api.json('DELETE', `/api/projects/${p.id}`);
          if (state.pid === p.id) { await viewer.clearProject(); state.pid = null; state.scene = null; state.saved = null; $('emptyState').hidden = false; refreshAll(); store.set('stageai:last', null); }
          row.remove();
          toast('Room deleted');
        } catch (e) { toast(e.message, 'error'); }
      });
      list.append(row);
    }
  } catch (e) { list.innerHTML = `<p class="warn">${esc(e.message)}</p>`; }
}

async function importBundle(file) {
  if (!file) return;
  for (const d of ['projectsDialog', 'newRoomDialog']) if ($(d).open) $(d).close();
  if (!(await confirmDiscard())) return;
  loading('Opening room file…');
  try {
    const p = await api.raw('/api/import/project', file, 'application/zip');
    loading(null);
    await openProject(p.id, { skipConfirm: true });
    toast('Room file opened.');
  } catch (e) { loading(null); toast(`Could not open the room file: ${e.message}`, 'error', 7000); }
}

function setupGlbDialog() {
  const dlg = $('glbDialog');
  closeOn(dlg);
  const input = $('glbInput');
  input.addEventListener('change', () => {
    const f = input.files[0];
    $('glbImportBtn').disabled = !f;
    $('glbError').hidden = true;
    if (f && !$('glbName').value) $('glbName').value = f.name.replace(/\.glb$/i, '').replace(/[_-]+/g, ' ');
  });
  $('glbImportBtn').addEventListener('click', async () => {
    const f = input.files[0];
    const scale = parseFloat($('glbScale').value);
    if (!f) return;
    if (!(scale >= 0.0001 && scale <= 10000)) { showGlbError('Metres per unit must be between 0.0001 and 10,000.'); return; }
    if (!(await confirmDiscard())) return;
    $('glbImportBtn').disabled = true;
    $('glbImportBtn').textContent = 'Importing…';
    try {
      const name = $('glbName').value.trim() || 'Imported scene';
      const p = await api.raw(`/api/import/glb?scale=${encodeURIComponent(scale)}&name=${encodeURIComponent(name)}`, f, 'model/gltf-binary');
      dlg.close();
      state.saved = null; state.scene = null;
      await openProject(p.id, { skipConfirm: true });
      toast(`Imported ${p.scene.objects.length} objects. Click any of them to move or resize it.`);
    } catch (e) { showGlbError(e.message); } finally {
      $('glbImportBtn').disabled = !input.files[0];
      $('glbImportBtn').textContent = 'Import';
    }
  });
}
function showGlbError(msg) { const b = $('glbError'); b.hidden = false; b.querySelector('b').textContent = msg; }

function openGlbDialog() {
  $('glbInput').value = ''; $('glbName').value = ''; $('glbScale').value = '1';
  $('glbImportBtn').disabled = true; $('glbError').hidden = true;
  $('glbDialog').showModal();
}

async function loadCapabilities(refresh = false) {
  try { state.cap = await api.get(`/api/capabilities${refresh ? '?refresh=true' : ''}`); } catch { state.cap = null; }
  if ($('photoDialog').open) photo.updateMode();
}

function showHardware() {
  const c = state.cap;
  const body = $('hwBody');
  if (!c) { body.innerHTML = '<p>Could not read hardware information.</p>'; $('hwDialog').showModal(); return; }
  const gpu = c.gpus.length ? c.gpus.map((g) => `${esc(g.name)} · ${g.vram_total_gb} GB total, ${g.vram_free_gb} GB free · driver ${esc(g.driver)}`).join('<br>') : 'No NVIDIA GPU detected';
  const wb = c.worldbuilder;
  const row = (k, v) => `<tr><td>${k}</td><td>${v}</td></tr>`;
  body.innerHTML = `
    <div class="hw-status">
      <div><span class="dot ok"></span>Rooms from photos: works here</div>
      <div><span class="dot ok"></span>Open / edit / download 3D files: works here</div>
      <div><span class="dot ${c.ai_available ? 'ok' : 'warn'}"></span>Full WorldBuilder AI reconstruction: ${c.ai_available ? 'ready' : 'not available on this computer'}</div>
    </div>
    ${c.issues.map((i) => `<div class="issue"><b>${esc(i.message)}</b><span>${esc(i.fix)}</span></div>`).join('')}
    <table class="hw-table">
      ${row('System', `${esc(c.os.system)} ${esc(c.os.release)} (${esc(c.os.machine)})${c.apple_silicon ? ' · Apple Silicon' : ''}`)}
      ${row('Editor Python', esc(c.python))}
      ${row('GPU', gpu)}
      ${row('CUDA toolkit', c.cuda_toolkit ? esc(c.cuda_toolkit) : 'Not found (nvcc)')}
      ${c.wsl !== null ? row('WSL', c.wsl ? 'Available' : 'Not available') : ''}
      ${row('Free disk', `${c.disk_free_gb} GB`)}
      ${row('WorldBuilder source', wb.present ? `${esc((wb.commit || '?').slice(0, 10))}${wb.matches_pin ? ' (pinned version)' : ' (differs from pin)'}` : 'Missing')}
      ${row('Inference Python', wb.python ? esc(wb.python) : 'Not configured (STAGEAI_WB_PYTHON)')}
      ${row('Checkpoints', Object.entries(wb.checkpoints).map(([k, v]) => `${esc(k)}: ${v ? 'found' : 'missing'}`).join('<br>'))}
      ${row('Local VLM URL', esc(wb.vlm_url))}
    </table>
    <p class="hint small">WorldBuilder needs Linux x86-64 and an NVIDIA GPU with about 24 GB VRAM. You can run it on another machine and open the result here with “Open a 3D scene”.</p>
    <div class="modal-actions"><span></span><button class="btn" id="hwRefresh">Check again</button></div>`;
  $('hwRefresh').addEventListener('click', async () => { await loadCapabilities(true); showHardware(); });
  if (!$('hwDialog').open) $('hwDialog').showModal();
}

// ------------------------------------------------------------------ keyboard
function onKey(e) {
  if (document.querySelector('dialog[open]')) return;
  const t = e.target;
  const typing = t.closest?.('input, textarea, select, [contenteditable]');
  const mod = e.ctrlKey || e.metaKey;
  if (mod && e.key.toLowerCase() === 's') { e.preventDefault(); save(); return; }
  if (typing) return;
  if (!mod && (e.key === '+' || e.key === '=')) { viewer.zoom(1.35); return; }
  if (!mod && (e.key === '-' || e.key === '_')) { viewer.zoom(1 / 1.35); return; }
  if (viewer.mode === 'walk') {
    if (e.key === 'Escape') { setView('perspective'); }
    return;
  }
  const k = e.key.toLowerCase();
  if (mod && k === 'z' && e.shiftKey) { e.preventDefault(); redo(); }
  else if (mod && k === 'z') { e.preventDefault(); undo(); }
  else if (mod && k === 'y') { e.preventDefault(); redo(); }
  else if (mod && k === 'd') { e.preventDefault(); duplicateSelected(); }
  else if (mod) return;
  else if (k === 'g') setGizmo('translate');
  else if (k === 'r') setGizmo('rotate');
  else if (k === 's') setGizmo('scale');
  else if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); deleteSelected(); }
  else if (e.key === 'Home') { viewer.resetCamera(); }
  else if (e.key === 'Escape') { toggleViewMenu(false); select(null); }
}

// ------------------------------------------------------------------ init
function bind() {
  if (window.STAGEAI_WEB) {
    document.body.classList.add('web');
    $('storageNote').textContent = 'Sizes in metres · rooms are saved in this browser';
  }
  renderStartCards();
  document.addEventListener('click', (e) => {
    const s = e.target.closest('[data-start]');
    if (s) { start(s.dataset.start); return; }
    if (!e.target.closest('.menu-wrap')) toggleViewMenu(false);
  });
  $('newRoomBtn').addEventListener('click', () => $('newRoomDialog').showModal());
  $('designBtn').addEventListener('click', () => designer.open());
  $('projectsBtn').addEventListener('click', showProjects);
  $('saveBtn').addEventListener('click', () => save());
  $('exportBtn').addEventListener('click', exportGLB);
  $('snapBtn').addEventListener('click', saveImage);
  $('clearBtn').addEventListener('click', clearFurniture);
  $('helpBtn').addEventListener('click', () => $('helpDialog').showModal());
  $('hardwareBtn').addEventListener('click', () => { $('helpDialog').close(); showHardware(); });
  $('undoBtn').addEventListener('click', undo);
  $('redoBtn').addEventListener('click', redo);
  $('dupBtn').addEventListener('click', duplicateSelected);
  $('delBtn').addEventListener('click', deleteSelected);
  $('turnBtn').addEventListener('click', turnSelected);
  $('deselectBtn').addEventListener('click', () => select(null));
  $('viewMenuBtn').addEventListener('click', () => toggleViewMenu());
  $('wireBtn').addEventListener('click', () => {
    const on = $('wireBtn').getAttribute('aria-pressed') !== 'true';
    $('wireBtn').setAttribute('aria-pressed', String(on));
    viewer.setWireframe(on);
  });
  $('resetCamBtn').addEventListener('click', () => { viewer.resetCamera(); toggleViewMenu(false); });
  $('photoViewBtn').addEventListener('click', () => { goPhotoView(); toggleViewMenu(false); });
  $('zoomInBtn').addEventListener('click', () => viewer.zoom(1.35));
  $('zoomOutBtn').addEventListener('click', () => viewer.zoom(1 / 1.35));
  $('zoomFitBtn').addEventListener('click', () => viewer.resetCamera());
  $('reprocessBtn').addEventListener('click', () => photo.open({ projectId: state.pid, original: state.original,
    name: state.scene.name, settings: state.settings ? { ...state.settings, room: state.scene.room, room_type: state.scene.room_type } : null }));
  for (const b of document.querySelectorAll('[data-view]')) b.addEventListener('click', () => setView(b.dataset.view));
  for (const b of document.querySelectorAll('[data-gizmo]')) b.addEventListener('click', () => setGizmo(b.dataset.gizmo));
  for (const b of document.querySelectorAll('[data-tab]')) b.addEventListener('click', () => {
    for (const x of document.querySelectorAll('[data-tab]')) x.setAttribute('aria-selected', String(x === b));
    $('libraryPane').hidden = b.dataset.tab !== 'library';
    $('scenePane').hidden = b.dataset.tab !== 'scene';
  });
  $('libSearch').addEventListener('input', renderLibrary);
  $('bundleInput').addEventListener('change', (e) => { importBundle(e.target.files[0]); e.target.value = ''; });
  for (const inp of document.querySelectorAll('.bundle-input')) inp.addEventListener('change', (e) => { importBundle(e.target.files[0]); e.target.value = ''; });
  $('projBlank').addEventListener('click', () => { $('projectsDialog').close(); newBlank(); });
  for (const d of ['projectsDialog', 'hwDialog', 'helpDialog', 'newRoomDialog']) closeOn($(d));
  setupGlbDialog();
  bindProps();
  window.addEventListener('keydown', onKey);
  window.addEventListener('beforeunload', (e) => { if (dirty()) { e.preventDefault(); e.returnValue = ''; } });
}

bind();
renderLibrary();
loadLibrary();
refreshAll();
loadCapabilities();
const last = store.get('stageai:last');
if (last && /^[0-9a-f]{32}$/.test(last)) openProject(last);

// Exposed for automated browser tests only.
window.__stageai = { state, viewer, select, addFurniture, addDesign, save, undo, redo, setView, openProject };
