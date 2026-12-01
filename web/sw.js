// StageAI web demo: a service worker that answers the app's /api/* requests inside the browser,
// so the same front end runs on a static host. Rooms, photos and designs live in IndexedDB on the
// visitor's device. Only /api/designer/* (the Groq AI designer) goes to the server.
// Mirrors stageai/server.py, stageai/storage.py and the guided-layout part of stageai/imaging.py.
/* eslint-env serviceworker */

const DB_NAME = 'stageai-web';
const VERSION = 'web-1';
const MAX_UPLOAD = 25 * 1024 * 1024;
const MAX_PIXELS = 30_000_000;
const MIN_SIDE = 64;
const MAX_PREPARED_SIDE = 2560;
const MIN_CROP_PX = 32;
const FLOOR_SIZE = 768;
const MIN_FLOOR_AREA = 0.01;
const ID_RE = /^[0-9a-f]{32}$/;
const ASSET_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$/;
const GUIDED_NOTES = [
  'Guided layout: a user-guided rectangular approximation. No AI detection, segmentation or depth estimation was used.',
  'The floor texture is the photo projected through your four corners, so photographed furniture and anything blocking the floor is part of the texture.',
  'Hidden surfaces and exact dimensions cannot be recovered from one photo by this method.',
];

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (url.origin !== self.location.origin || !url.pathname.startsWith('/api/')) return;
  if (url.pathname.startsWith('/api/designer/')) return; // real server function
  e.respondWith(handle(e.request, url).catch((err) => {
    if (err instanceof HttpError) return json({ error: { code: err.code, message: err.message, fix: err.fix || '' } }, err.status);
    console.error(err);
    return json({ error: { code: 'internal', message: 'Something went wrong in the browser storage.', fix: 'Reload the page and try again.' } }, 500);
  }));
});

class HttpError extends Error {
  constructor(status, code, message, fix = '') { super(message); this.status = status; this.code = code; this.fix = fix; }
}

function json(data, status = 200, headers = {}) {
  return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', ...headers } });
}

// ------------------------------------------------------------------ IndexedDB
let dbp = null;
function db() {
  if (!dbp) {
    dbp = new Promise((resolve, reject) => {
      const r = indexedDB.open(DB_NAME, 1);
      r.onupgradeneeded = () => {
        const d = r.result;
        d.createObjectStore('projects', { keyPath: 'id' });
        d.createObjectStore('assets');
        d.createObjectStore('library', { keyPath: 'id' });
      };
      r.onsuccess = () => resolve(r.result);
      r.onerror = () => reject(r.error);
    });
  }
  return dbp;
}
async function tx(store, mode, fn) {
  const d = await db();
  return new Promise((resolve, reject) => {
    const t = d.transaction(store, mode);
    const s = t.objectStore(store);
    let out;
    Promise.resolve(fn(s)).then((v) => { out = v; });
    t.oncomplete = () => resolve(out);
    t.onerror = () => reject(t.error);
    t.onabort = () => reject(t.error || new HttpError(507, 'storage_full', 'The browser storage is full.', 'Delete some rooms in My rooms.'));
  });
}
const req = (r) => new Promise((resolve, reject) => { r.onsuccess = () => resolve(r.result); r.onerror = () => reject(r.error); });
const getP = (id) => tx('projects', 'readonly', (s) => req(s.get(id)));
const putP = (p) => tx('projects', 'readwrite', (s) => req(s.put(p)));
const allP = () => tx('projects', 'readonly', (s) => req(s.getAll()));
const getA = (pid, name) => tx('assets', 'readonly', (s) => req(s.get(`${pid}/${name}`)));
const putA = (pid, name, blob) => tx('assets', 'readwrite', (s) => req(s.put(blob, `${pid}/${name}`)));
async function deleteAssets(pid, keep = null) {
  await tx('assets', 'readwrite', (s) => new Promise((resolve, reject) => {
    const c = s.openCursor(IDBKeyRange.bound(`${pid}/`, `${pid}/￿`));
    c.onsuccess = () => {
      const cur = c.result;
      if (!cur) return resolve();
      const name = String(cur.key).slice(pid.length + 1);
      if (!keep || !keep.has(name)) cur.delete();
      cur.continue();
    };
    c.onerror = () => reject(c.error);
  }));
}

async function project(pid) {
  if (!ID_RE.test(pid)) throw new HttpError(404, 'not_found', 'Project not found.');
  const p = await getP(pid);
  if (!p) throw new HttpError(404, 'not_found', 'Project not found.');
  return p;
}
const now = () => Date.now() / 1000;
const newId = (n = 32) => [...crypto.getRandomValues(new Uint8Array(n / 2))].map((b) => b.toString(16).padStart(2, '0')).join('');
function defaultScene(name) {
  return { version: 1, name: String(name || 'Untitled room').slice(0, 120), room: { width: 5, depth: 4, height: 2.7, source: 'estimated' },
    room_type: 'living', shell: true, floor_texture: null, ceiling_texture: null, wall_textures: {}, openings: [],
    wall_color: '#e1e5e2', objects: [], camera: {}, settings: {}, warnings: [], provenance: 'manual' };
}
function payload(p) {
  return { id: p.id, scene: p.scene, has_original: !!p.meta.original, original: p.meta.original || null,
    prepared: p.meta.prepared || null, reconstruct_settings: p.meta.reconstruct_settings || null,
    updated: p.meta.updated, job: p.meta.job || null };
}
function checkScene(scene) {
  if (!scene || typeof scene !== 'object' || !scene.room || !Array.isArray(scene.objects)) {
    throw new HttpError(400, 'invalid_data', 'The room data is not valid.');
  }
  if (scene.objects.length > 5000) throw new HttpError(400, 'invalid_data', 'Too many objects in one room.');
  return { ...defaultScene(scene.name), ...scene };
}

// ------------------------------------------------------------------ routes
async function handle(request, url) {
  const p = url.pathname.replace(/\/+$/, '');
  const m = request.method;
  let r;
  if (p === '/api/health') return json({ ok: true, app: 'StageAI', version: VERSION, web: true });
  if (p === '/api/capabilities') return json(capabilities());
  if (p === '/api/models') return json({ models: await catalog() });
  if (p === '/api/library') {
    if (m === 'GET') {
      const items = await tx('library', 'readonly', (s) => req(s.getAll()));
      return json({ items: items.sort((a, b) => b.created - a.created) });
    }
    if (m === 'POST') {
      const body = await request.json();
      if (!body?.spec?.name) throw new HttpError(400, 'invalid_data', 'The design is not valid.');
      const item = { id: newId(12), created: now(), prompt: String(body.prompt || '').slice(0, 500), spec: body.spec };
      await tx('library', 'readwrite', (s) => req(s.put(item)));
      return json(item);
    }
  }
  if ((r = p.match(/^\/api\/library\/([0-9a-f]{12})$/)) && m === 'DELETE') {
    await tx('library', 'readwrite', (s) => req(s.delete(r[1])));
    return json({ ok: true });
  }
  if (p === '/api/projects') {
    if (m === 'GET') return json({ projects: await listProjects() });
    if (m === 'POST') {
      const text = await request.text();
      const body = text ? JSON.parse(text) : {};
      const scene = checkScene(body.scene || defaultScene(body.name));
      const pr = { id: newId(), scene, meta: { created: now(), updated: now() } };
      await putP(pr);
      return json(payload(pr));
    }
  }
  if (p === '/api/projects/upload' && m === 'POST') return upload(request);
  if (p === '/api/import/glb' || p === '/api/import/project' || /\/bundle$/.test(p)) {
    throw new HttpError(501, 'desktop_only', 'This works in the desktop app only.', 'Download StageAI from GitHub to open 3D scenes and room files.');
  }
  if ((r = p.match(/^\/api\/projects\/([0-9a-f]{32})(\/.*)?$/))) {
    const pid = r[1], rest = r[2] || '';
    if (!rest) {
      if (m === 'GET') return json(payload(await project(pid)));
      if (m === 'PUT') {
        const pr = await project(pid);
        const body = await request.json();
        pr.scene = checkScene(body.scene || body);
        pr.meta.updated = now();
        await putP(pr);
        return json({ ok: true, updated: pr.meta.updated });
      }
      if (m === 'DELETE') {
        await project(pid);
        await tx('projects', 'readwrite', (s) => req(s.delete(pid)));
        await deleteAssets(pid);
        return json({ ok: true });
      }
    }
    if (rest === '/job' && m === 'GET') { const pr = await project(pid); return json(pr.meta.job || { status: 'none' }); }
    if (rest === '/reconstruct' && m === 'POST') return reconstruct(pid, await request.json());
    if (rest === '/export' && m === 'POST') return exportGlb(pid, request);
    if ((r = rest.match(/^\/assets\/([^/]+)$/)) && m === 'GET') {
      const name = decodeURIComponent(r[1]);
      if (!ASSET_RE.test(name)) throw new HttpError(404, 'not_found', 'Asset not found.');
      const blob = await getA(pid, name);
      if (!blob) throw new HttpError(404, 'not_found', 'Asset not found.');
      return new Response(blob, { headers: { 'Content-Type': blob.type || 'application/octet-stream', 'Cache-Control': 'no-cache' } });
    }
  }
  throw new HttpError(404, 'not_found', 'Not found.');
}

function capabilities() {
  return {
    web: true, os: { system: 'Web browser', release: '', machine: '' }, python: '-', gpus: [], cuda_toolkit: null,
    apple_silicon: false, wsl: null, disk_free_gb: '-',
    worldbuilder: { present: false, commit: null, matches_pin: false, python: null, checkpoints: {}, vlm_url: '-' },
    guided_available: true, photo3d_available: false, import_available: false, ai_available: false,
    issues: [{ code: 'web_demo', message: 'This is the web demo: rooms are saved in this browser.',
      fix: 'AI room from a photo, full WorldBuilder AI and 3D scene import need the desktop app (github.com/bilaljaved942/StageAI).' }],
  };
}

let catalogCache = null;
async function catalog() {
  if (!catalogCache) {
    const r = await fetch('/catalog.json', { cache: 'no-cache' });
    catalogCache = r.ok ? (await r.json()).models : [];
  }
  return catalogCache;
}

async function listProjects() {
  const all = await allP();
  return all.map((p) => ({
    id: p.id, name: p.scene.name, provenance: p.scene.provenance, objects: p.scene.objects.length, room: p.scene.room,
    updated: p.meta.updated, thumbnail: p.meta.thumbnail || p.meta.prepared || p.scene.floor_texture || null,
  })).sort((a, b) => b.updated - a.updated);
}

// ------------------------------------------------------------------ photo upload + guided layout
const EXT = { '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp' };

async function upload(request) {
  const fd = await request.formData();
  const file = fd.get('file');
  if (!file || typeof file === 'string') throw new HttpError(400, 'missing_file', 'Choose a photo first.');
  const name = String(file.name || '').toLowerCase();
  const ext = name.includes('.') ? '.' + name.split('.').pop() : '';
  if (!EXT[ext]) throw new HttpError(400, 'unsupported_type', 'Unsupported file type. Please upload a JPG, PNG or WebP photo.');
  if (!file.size) throw new HttpError(400, 'empty_file', 'The file is empty.');
  if (file.size > MAX_UPLOAD) throw new HttpError(413, 'too_large', 'The photo is larger than 25 MB. Please export a smaller JPG.');
  let bmp;
  try { bmp = await createImageBitmap(file); } catch { throw new HttpError(400, 'not_an_image', 'This file is not a readable image.'); }
  const { width: w, height: h } = bmp;
  bmp.close();
  if (w * h > MAX_PIXELS) throw new HttpError(413, 'too_many_pixels', `The image is ${w}x${h}. The limit is 30 megapixels.`);
  if (Math.min(w, h) < MIN_SIDE) throw new HttpError(400, 'too_small', `The image is too small (${w}x${h}).`);
  const title = (String(fd.get('name') || '') || file.name.replace(/\.[^.]+$/, '') || 'New room').trim().slice(0, 120) || 'New room';
  const pid = newId();
  const original = `original${ext === '.jpeg' ? '.jpg' : ext}`;
  await putA(pid, original, new Blob([await file.arrayBuffer()], { type: EXT[ext] }));
  await putP({ id: pid, scene: defaultScene(title), meta: { created: now(), updated: now(), original, original_filename: file.name.slice(0, 200), original_size: [w, h] } });
  return json({ id: pid, original, width: w, height: h, format: EXT[ext] });
}

async function reconstruct(pid, body) {
  const pr = await project(pid);
  if (!pr.meta.original) throw new HttpError(400, 'missing_original', 'This project has no original photo.');
  if ((body.mode || 'guided') !== 'guided') {
    throw new HttpError(409, 'desktop_only', 'AI room from a photo needs the desktop app.', 'Use Guided layout here, or run StageAI on your computer.');
  }
  const corners = validateCorners(body.corners);
  const job = { id: newId(), project_id: pid, mode: 'guided', status: 'running', stage: 'preparing', progress: 0.15, message: 'Preparing photo', error: null, created: now(), updated: now() };
  try {
    const im = await prepareImage(await getA(pid, pr.meta.original), body.rotation || 0, body.crop || [0, 0, 1, 1]);
    const floor = projectFloor(im, corners);
    const wall = sampleWallColor(im, corners);
    const tag = newId(8);
    const prepared = `prepared-${tag}.jpg`, floorName = `floor-${tag}.png`;
    await putA(pid, prepared, await im.convertToBlob({ type: 'image/jpeg', quality: 0.92 }));
    await putA(pid, floorName, await floor.convertToBlob({ type: 'image/png' }));
    await putA(pid, 'thumbnail.png', await thumbnail(im));
    const room = body.room || {};
    const old = pr.scene;
    const keep = old.shell ? old.objects.filter((o) => !o.asset && o.group !== 'structure') : [];
    const notes = [...GUIDED_NOTES, room.source === 'user-measured' ? 'Room dimensions were measured by you.'
      : 'Room dimensions are estimates. Enter measured values if you know them.'];
    pr.scene = { ...defaultScene(body.name || old.name), room: { width: +room.width || 5, depth: +room.depth || 4, height: +room.height || 2.7, source: room.source || 'estimated' },
      room_type: body.room_type || 'living', floor_texture: floorName, wall_color: wall, objects: keep, camera: old.camera || {},
      settings: { ...(old.settings || {}), ceiling: body.ceiling !== false }, warnings: notes, provenance: 'guided-photo-projection' };
    const { name: _n, ...settings } = body;
    Object.assign(pr.meta, { prepared, thumbnail: 'thumbnail.png', reconstruct_settings: settings, updated: now() });
    Object.assign(job, { status: 'done', stage: 'done', progress: 1, message: 'Room ready', updated: now() });
    pr.meta.job = job;
    await putP(pr);
    await deleteAssets(pid, new Set([pr.meta.original, prepared, floorName, 'thumbnail.png']));
  } catch (e) {
    const err = e instanceof HttpError ? e : new HttpError(500, 'processing_failed', 'Could not process the photo.', 'Try another photo or crop.');
    Object.assign(job, { status: 'failed', stage: 'failed', error: { code: err.code, message: err.message, fix: err.fix }, updated: now() });
    pr.meta.job = job;
    await putP(pr);
  }
  return json(job);
}

function cross(o, a, b) { return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]); }
function segX(p1, p2, p3, p4) {
  const d1 = cross(p3, p4, p1), d2 = cross(p3, p4, p2), d3 = cross(p1, p2, p3), d4 = cross(p1, p2, p4);
  return d1 * d2 < 0 && d3 * d4 < 0;
}
function validateCorners(c) {
  const bad = (msg) => new HttpError(400, 'invalid_corners', msg);
  if (!Array.isArray(c) || c.length !== 4 || c.some((p) => !Array.isArray(p) || p.length !== 2)) throw bad('Place all four floor corners.');
  const pts = c.map(([x, y]) => [Number(x), Number(y)]);
  if (pts.some(([x, y]) => !Number.isFinite(x) || !Number.isFinite(y))) throw bad('Floor corners must be finite numbers.');
  if (pts.some(([x, y]) => x < 0 || x > 1 || y < 0 || y > 1)) throw bad('Floor corners must lie inside the photo.');
  if (segX(pts[0], pts[1], pts[2], pts[3]) || segX(pts[1], pts[2], pts[3], pts[0])) throw bad("The floor outline crosses itself. Drag the corners so the lines don't cross.");
  const cr = [0, 1, 2, 3].map((i) => cross(pts[i], pts[(i + 1) % 4], pts[(i + 2) % 4]));
  if (cr.every((v) => v < 0)) throw bad('The corners are mirrored. Order them 1 back-left, 2 back-right, 3 front-right, 4 front-left.');
  if (!cr.every((v) => v > 0)) throw bad('The floor outline must be convex (no inward corners).');
  let area = 0;
  for (let i = 0; i < 4; i++) area += pts[i][0] * pts[(i + 1) % 4][1] - pts[(i + 1) % 4][0] * pts[i][1];
  if (area / 2 < MIN_FLOOR_AREA) throw bad('The floor outline is too small. Spread the corners over the visible floor.');
  return pts;
}

// EXIF orientation (createImageBitmap), then clockwise rotation, then normalized crop, then size limit.
async function prepareImage(blob, rotation, crop) {
  const bmp = await createImageBitmap(blob);
  const rot = ((rotation % 360) + 360) % 360;
  const swap = rot === 90 || rot === 270;
  const rw = swap ? bmp.height : bmp.width, rh = swap ? bmp.width : bmp.height;
  const [l, t, r, b] = crop.map(Number);
  const box = [Math.round(l * rw), Math.round(t * rh), Math.round(r * rw), Math.round(b * rh)];
  const cw = box[2] - box[0], ch = box[3] - box[1];
  if (cw < MIN_CROP_PX || ch < MIN_CROP_PX) throw new HttpError(400, 'crop_too_small', `The cropped photo would be smaller than ${MIN_CROP_PX} pixels on a side.`);
  const s = Math.min(1, MAX_PREPARED_SIDE / Math.max(cw, ch));
  const out = new OffscreenCanvas(Math.round(cw * s), Math.round(ch * s));
  const ctx = out.getContext('2d');
  ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, out.width, out.height);
  ctx.imageSmoothingQuality = 'high';
  ctx.scale(s, s);
  ctx.translate(-box[0], -box[1]);
  ctx.translate(rw / 2, rh / 2);
  ctx.rotate((rot * Math.PI) / 180);
  ctx.drawImage(bmp, -bmp.width / 2, -bmp.height / 2);
  bmp.close();
  return out;
}

function solve8(A, b) {
  const n = 8, M = A.map((row, i) => [...row, b[i]]);
  for (let c = 0; c < n; c++) {
    let piv = c;
    for (let r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[piv][c])) piv = r;
    if (Math.abs(M[piv][c]) < 1e-12) throw new HttpError(400, 'invalid_corners', 'Could not compute the floor projection from these corners.');
    [M[c], M[piv]] = [M[piv], M[c]];
    for (let r = 0; r < n; r++) {
      if (r === c) continue;
      const f = M[r][c] / M[c][c];
      for (let k = c; k <= n; k++) M[r][k] -= f * M[c][k];
    }
  }
  return M.map((row, i) => row[n] / row[i]);
}

// Same homography as imaging.perspective_coeffs: output rectangle -> photo quadrilateral.
function projectFloor(im, cornersNorm, size = FLOOR_SIZE) {
  const w = im.width, h = im.height;
  const src = im.getContext('2d').getImageData(0, 0, w, h).data;
  const quad = cornersNorm.map(([x, y]) => [x * w, y * h]);
  const dst = [[0, 0], [size, 0], [size, size], [0, size]];
  const A = [], b = [];
  dst.forEach(([x, y], i) => {
    const [X, Y] = quad[i];
    A.push([x, y, 1, 0, 0, 0, -x * X, -y * X]); b.push(X);
    A.push([0, 0, 0, x, y, 1, -x * Y, -y * Y]); b.push(Y);
  });
  const [a0, a1, a2, a3, a4, a5, a6, a7] = solve8(A, b);
  const out = new OffscreenCanvas(size, size);
  const ctx = out.getContext('2d');
  const img = ctx.createImageData(size, size);
  const d = img.data;
  for (let y = 0; y < size; y++) {
    const yc = y + 0.5;
    for (let x = 0; x < size; x++) {
      const xc = x + 0.5;
      const den = a6 * xc + a7 * yc + 1;
      let X = (a0 * xc + a1 * yc + a2) / den - 0.5, Y = (a3 * xc + a4 * yc + a5) / den - 0.5;
      X = Math.min(w - 1, Math.max(0, X)); Y = Math.min(h - 1, Math.max(0, Y));
      const x0 = Math.floor(X), y0 = Math.floor(Y), x1 = Math.min(w - 1, x0 + 1), y1 = Math.min(h - 1, y0 + 1);
      const fx = X - x0, fy = Y - y0;
      const i00 = (y0 * w + x0) * 4, i10 = (y0 * w + x1) * 4, i01 = (y1 * w + x0) * 4, i11 = (y1 * w + x1) * 4;
      const o = (y * size + x) * 4;
      for (let k = 0; k < 3; k++) {
        const top = src[i00 + k] * (1 - fx) + src[i10 + k] * fx;
        const bot = src[i01 + k] * (1 - fx) + src[i11 + k] * fx;
        d[o + k] = top * (1 - fy) + bot * fy;
      }
      d[o + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  return out;
}

// Median colour of the band above the back floor edge, nudged toward a light neutral.
function sampleWallColor(im, c) {
  const w = im.width, h = im.height;
  const backY = Math.min(c[0][1], c[1][1]);
  let x0 = Math.max(0, Math.floor(Math.min(c[0][0], c[1][0]) * w)), x1 = Math.min(w, Math.floor(Math.max(c[0][0], c[1][0]) * w));
  let y0 = Math.floor(Math.max(0, backY - 0.35) * h), y1 = Math.floor(Math.max(backY - 0.02, 0.05) * h);
  if (x1 - x0 < 4 || y1 - y0 < 4) { x0 = 0; x1 = w; y0 = Math.floor(0.05 * h); y1 = Math.floor(0.3 * h); }
  y1 = Math.max(y1, y0 + 1);
  const px = im.getContext('2d').getImageData(x0, y0, x1 - x0, y1 - y0).data;
  const hist = [new Uint32Array(256), new Uint32Array(256), new Uint32Array(256)];
  for (let i = 0; i < px.length; i += 4) { hist[0][px[i]]++; hist[1][px[i + 1]]++; hist[2][px[i + 2]]++; }
  const n = px.length / 4;
  const med = hist.map((hh) => { let acc = 0; for (let v = 0; v < 256; v++) { acc += hh[v]; if (acc >= n / 2) return v; } return 228; });
  const mix = med.map((v, i) => Math.round(Math.max(0, Math.min(255, 0.7 * v + 0.3 * [232, 233, 230][i]))));
  return '#' + mix.map((v) => v.toString(16).padStart(2, '0')).join('');
}

async function thumbnail(im, size = 360) {
  const s = Math.min(1, size / Math.max(im.width, im.height));
  const t = new OffscreenCanvas(Math.max(1, Math.round(im.width * s)), Math.max(1, Math.round(im.height * s)));
  const ctx = t.getContext('2d');
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(im, 0, 0, t.width, t.height);
  return t.convertToBlob({ type: 'image/png' });
}

// ------------------------------------------------------------------ export
async function exportGlb(pid, request) {
  const pr = await project(pid);
  const buf = await request.arrayBuffer();
  const dv = new DataView(buf);
  if (buf.byteLength < 20 || dv.getUint32(0, true) !== 0x46546c67) throw new HttpError(400, 'invalid_glb', 'The exported file is not a valid GLB.');
  let meshes = 0;
  try {
    const len = dv.getUint32(12, true);
    const gltf = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 20, len)));
    meshes = (gltf.meshes || []).length;
  } catch { /* count stays 0 */ }
  const fname = (pr.scene.name || 'room').replace(/[^A-Za-z0-9_-]+/g, '_').replace(/^_+|_+$/g, '') || 'room';
  return new Response(buf, { headers: { 'Content-Type': 'model/gltf-binary', 'Content-Disposition': `attachment; filename="${fname}.glb"`,
    'X-StageAI-Meshes': String(meshes), 'Cache-Control': 'no-store' } });
}
