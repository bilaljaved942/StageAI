// "New room from a photo" dialog: pick/drop, rotate, crop, place four floor
// corners, choose room settings and processing mode, then run the job.
// Order matches the backend: EXIF orientation -> clockwise rotation -> crop.
import { api, assetUrl } from './api.js';

const PREVIEW_MAX = 2000;
const LABELS = ['Back-left', 'Back-right', 'Front-right', 'Front-left'];
const DEFAULT_CORNERS = [[0.25, 0.55], [0.75, 0.55], [0.95, 0.95], [0.05, 0.95]];
const ACCEPT = ['jpg', 'jpeg', 'png', 'webp'];
const $ = (id) => document.getElementById(id);

function cross(o, a, b) { return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]); }

export function checkCorners(c) {
  const cr = c.map((_, i) => cross(c[i], c[(i + 1) % 4], c[(i + 2) % 4]));
  if (cr.every((v) => v < 0)) return 'Corners are mirrored: go 1 back-left, 2 back-right, 3 front-right, 4 front-left.';
  if (!cr.every((v) => v > 0)) return 'The outline must be convex and must not cross itself.';
  let area = 0;
  for (let i = 0; i < 4; i++) area += c[i][0] * c[(i + 1) % 4][1] - c[(i + 1) % 4][0] * c[i][1];
  if (area / 2 < 0.01) return 'The outline is too small. Spread the corners over the visible floor.';
  return null;
}

// Homography from the unit square to a quad (for the preview grid).
function homography(q) {
  const src = [[0, 0], [1, 0], [1, 1], [0, 1]];
  const A = [], b = [];
  for (let i = 0; i < 4; i++) {
    const [x, y] = src[i], [X, Y] = q[i];
    A.push([x, y, 1, 0, 0, 0, -x * X, -y * X]); b.push(X);
    A.push([0, 0, 0, x, y, 1, -x * Y, -y * Y]); b.push(Y);
  }
  for (let i = 0; i < 8; i++) { // Gaussian elimination with partial pivoting
    let p = i;
    for (let r = i + 1; r < 8; r++) if (Math.abs(A[r][i]) > Math.abs(A[p][i])) p = r;
    [A[i], A[p]] = [A[p], A[i]]; [b[i], b[p]] = [b[p], b[i]];
    if (Math.abs(A[i][i]) < 1e-12) return null;
    for (let r = i + 1; r < 8; r++) {
      const f = A[r][i] / A[i][i];
      for (let c = i; c < 8; c++) A[r][c] -= f * A[i][c];
      b[r] -= f * b[i];
    }
  }
  const h = new Array(8);
  for (let i = 7; i >= 0; i--) {
    let s = b[i];
    for (let c = i + 1; c < 8; c++) s -= A[i][c] * h[c];
    h[i] = s / A[i][i];
  }
  return (u, v) => { const w = h[6] * u + h[7] * v + 1; return [(h[0] * u + h[1] * v + h[2]) / w, (h[3] * u + h[4] * v + h[5]) / w]; };
}

export class PhotoDialog {
  constructor({ onDone, getCapabilities, toast }) {
    this.onDone = onDone;
    this.getCapabilities = getCapabilities;
    this.toast = toast;
    this.dlg = $('photoDialog');
    this.canvas = $('stageCanvas');
    this.svg = $('stageSvg');
    this.step = 'crop';
    this.reset();
    this.bind();
  }

  reset() {
    this.file = null;
    this.bitmap = null;
    this.projectId = null;
    this.uploadedFor = null;
    this.rotation = 0;
    this.crop = [0, 0, 1, 1];
    this.corners = null; // in rotated-image normalized coords
    this.busy = false;
  }

  bind() {
    const input = $('photoInput');
    input.addEventListener('change', () => { if (input.files[0]) this.useFile(input.files[0]); input.value = ''; });
    const dz = $('dropZone');
    for (const ev of ['dragenter', 'dragover']) dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add('drag'); });
    for (const ev of ['dragleave', 'drop']) dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove('drag'); });
    dz.addEventListener('drop', (e) => { const f = e.dataTransfer.files[0]; if (f) this.useFile(f); });
    $('stageWrap').addEventListener('drop', (e) => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) this.useFile(f); });
    $('stageWrap').addEventListener('dragover', (e) => e.preventDefault());
    for (const b of this.dlg.querySelectorAll('[data-step]')) b.addEventListener('click', () => this.setStep(b.dataset.step));
    $('rotateBtn').addEventListener('click', () => this.rotate());
    $('resetCropBtn').addEventListener('click', () => { this.crop = [0, 0, 1, 1]; this.draw(); });
    $('resetCornersBtn').addEventListener('click', () => { this.corners = null; this.ensureCorners(); this.draw(); });
    $('changePhotoBtn').addEventListener('click', () => $('photoInput').click());
    $('processBtn').addEventListener('click', () => this.process());
    $('cancelPhotoBtn').addEventListener('click', () => this.close());
    this.dlg.addEventListener('cancel', (e) => { if (this.busy) e.preventDefault(); });
    for (const r of this.dlg.querySelectorAll('input[name="pmode"]')) r.addEventListener('change', () => this.updateMode());
    new ResizeObserver(() => this.draw()).observe($('stageWrap'));
    this.svg.addEventListener('pointerdown', (e) => this.onDown(e));
    this.svg.addEventListener('pointermove', (e) => this.onMove(e));
    this.svg.addEventListener('pointerup', (e) => this.onUp(e));
    this.svg.addEventListener('pointercancel', (e) => this.onUp(e));
  }

  async open(opts = {}) {
    this.reset();
    this.setError(null);
    this.setProgress(null);
    $('photoName').value = opts.name || '';
    $('roomType').value = opts.settings?.room_type || 'living';
    const room = opts.settings?.room || { width: 5, depth: 4, height: 2.7, source: 'estimated' };
    $('roomW').value = room.width; $('roomD').value = room.depth; $('roomH').value = room.height;
    $('roomMeasured').checked = room.source === 'user-measured';
    $('roomCeiling').checked = opts.settings?.ceiling !== false;
    $('aiQuality').value = opts.settings?.quality || 'medium';
    this.dlg.querySelector(`input[name="pmode"][value="${this.p3dOk() ? 'photo3d' : 'guided'}"]`).checked = true;
    $('photoTitle').textContent = opts.projectId ? 'Process the original photo again' : 'New room from a photo';
    this.updateMode();
    this.showStage(false);
    this.dlg.showModal();
    if (opts.projectId) {
      this.projectId = opts.projectId;
      this.uploadedFor = 'existing';
      try {
        const r = await api.blob(assetUrl(opts.projectId, opts.original));
        await this.loadImage(await r.blob());
        const s = opts.settings;
        if (s) {
          this.rotation = s.rotation || 0;
          this.crop = s.crop || [0, 0, 1, 1];
          if (s.corners) this.corners = s.corners.map(([x, y]) => this.cropToImage(x, y));
          if (s.mode === 'worldbuilder' && this.capOk()) this.dlg.querySelector('input[value="worldbuilder"]').checked = true;
          if (s.mode === 'guided') this.dlg.querySelector('input[value="guided"]').checked = true;
        }
        this.updateMode();
        this.setStep(s?.corners ? 'corners' : 'crop');
      } catch (e) {
        this.setError({ message: `Could not load the original photo: ${e.message}` });
      }
    }
  }

  close() { if (!this.busy) this.dlg.close(); }

  capOk() { return !!this.getCapabilities()?.ai_available; }

  p3dOk() { return !!this.getCapabilities()?.photo3d_available; }

  updateMode() {
    const cap = this.getCapabilities();
    const aiRadio = this.dlg.querySelector('input[value="worldbuilder"]');
    const ok = this.capOk();
    aiRadio.disabled = !ok;
    const issues = $('aiIssues');
    issues.innerHTML = '';
    if (!ok) {
      const list = cap?.issues || [];
      const li = document.createElement('li');
      li.textContent = !cap ? 'Checking this computer…' : list.length
        ? 'Not available on this computer.'
        : 'Not available here.';
      issues.append(li);
      if (aiRadio.checked) this.dlg.querySelector('input[value="guided"]').checked = true;
    }
    const p3dRadio = this.dlg.querySelector('input[value="photo3d"]');
    const p3d = this.p3dOk();
    p3dRadio.disabled = !p3d;
    $('p3dIssues').innerHTML = p3d ? '' : `<li>${cap?.web ? 'Needs the desktop app.' : cap ? 'Install the AI room models (requirements-photo3d.txt).' : 'Checking this computer…'}</li>`;
    if (!p3d && p3dRadio.checked) this.dlg.querySelector('input[value="guided"]').checked = true;
    const ai = aiRadio.checked;
    const auto = p3dRadio.checked;
    $('aiQualityRow').hidden = !ai;
    $('guidedNote').hidden = ai || auto;
    $('ceilingRow').hidden = ai;
    // the AI room measures width/depth itself; only a known ceiling height is useful
    $('sizeGrid').querySelectorAll('label')[0].hidden = auto;
    $('sizeGrid').querySelectorAll('label')[1].hidden = auto;
    $('sizeTitle').textContent = auto ? 'Ceiling height (optional)' : 'Room size (metres)';
    $('roomMeasured').parentElement.lastChild.textContent = auto ? ' I measured the height' : ' I measured these';
    this.dlg.querySelector('[data-step="corners"]').hidden = ai || auto;
    if ((ai || auto) && this.step === 'corners') this.setStep('crop');
    $('processBtn').textContent = ai ? 'Reconstruct with AI' : 'Build 3D room';
    this.validate();
  }

  // ---------------------------------------------------------------- image
  async useFile(file) {
    if (this.busy) return;
    const ext = (file.name.split('.').pop() || '').toLowerCase();
    if (!ACCEPT.includes(ext)) { this.setError({ message: 'Please choose a JPG, PNG or WebP photo.' }); return; }
    if (file.size > 25 * 1024 * 1024) { this.setError({ message: 'The photo is larger than 25 MB.' }); return; }
    this.setError(null);
    this.file = file;
    this.projectId = null;
    this.uploadedFor = null;
    this.rotation = 0; this.crop = [0, 0, 1, 1]; this.corners = null;
    if (!$('photoName').value) $('photoName').value = file.name.replace(/\.[^.]+$/, '').slice(0, 120);
    try {
      await this.loadImage(file);
      this.setStep('crop');
    } catch {
      this.file = null;
      this.showStage(false);
      this.setError({ message: 'This file could not be opened as an image. It may be damaged.' });
    }
  }

  async loadImage(blob) {
    const bmp = await createImageBitmap(blob, { imageOrientation: 'from-image' });
    const s = Math.min(1, PREVIEW_MAX / Math.max(bmp.width, bmp.height));
    const c = document.createElement('canvas');
    c.width = Math.round(bmp.width * s); c.height = Math.round(bmp.height * s);
    c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
    bmp.close?.();
    this.bitmap = c;
    this.showStage(true);
    this.draw();
  }

  showStage(on) {
    $('dropZone').hidden = on;
    $('stageWrap').hidden = !on;
    $('stageTools').hidden = !on;
    this.validate();
  }

  rotated() {
    const src = this.bitmap, r = this.rotation;
    if (this._rot?.r === r && this._rot.src === src) return this._rot.c;
    const c = document.createElement('canvas');
    const swap = r % 180 !== 0;
    c.width = swap ? src.height : src.width; c.height = swap ? src.width : src.height;
    const g = c.getContext('2d');
    g.translate(c.width / 2, c.height / 2);
    g.rotate((r * Math.PI) / 180);
    g.drawImage(src, -src.width / 2, -src.height / 2);
    this._rot = { r, src, c };
    return c;
  }

  rotate() {
    if (!this.bitmap) return;
    this.rotation = (this.rotation + 90) % 360;
    const [l, t, r, b] = this.crop;
    this.crop = [1 - b, l, 1 - t, r]; // the crop box turns with the photo
    this.corners = null;
    this.draw();
  }

  cropToImage(x, y) { const [l, t, r, b] = this.crop; return [l + x * (r - l), t + y * (b - t)]; }
  imageToCrop(x, y) { const [l, t, r, b] = this.crop; return [(x - l) / (r - l), (y - t) / (b - t)]; }

  ensureCorners() {
    if (!this.corners) this.corners = DEFAULT_CORNERS.map(([x, y]) => this.cropToImage(x, y));
    const [l, t, r, b] = this.crop;
    this.corners = this.corners.map(([x, y]) => [Math.min(r, Math.max(l, x)), Math.min(b, Math.max(t, y))]);
  }

  setStep(step) {
    this.step = step;
    for (const b of this.dlg.querySelectorAll('[data-step]')) b.setAttribute('aria-selected', String(b.dataset.step === step));
    $('cropTools').hidden = step !== 'crop';
    $('cornerTools').hidden = step !== 'corners';
    $('stageHint').textContent = step === 'crop'
      ? 'Drag the box or its corners to crop. Use Rotate if the photo is sideways.'
      : 'Drag the 4 dots onto the floor corners. 1–2 at the back, 3–4 at the front.';
    if (step === 'corners') this.ensureCorners();
    this.draw();
  }

  // Display geometry: which image region is shown and where.
  view() {
    const img = this.rotated();
    const wrap = $('stageWrap');
    const [l, t, r, b] = this.step === 'corners' ? this.crop : [0, 0, 1, 1];
    const sw = (r - l) * img.width, sh = (b - t) * img.height;
    const s = Math.min((wrap.clientWidth - 24) / sw, (wrap.clientHeight - 24) / sh);
    return { img, l, t, r, b, sw, sh, w: Math.max(1, Math.round(sw * s)), h: Math.max(1, Math.round(sh * s)) };
  }

  draw() {
    if (!this.bitmap || $('stageWrap').hidden) return;
    const v = this.view();
    const dpr = window.devicePixelRatio || 1;
    const cv = this.canvas;
    cv.width = Math.round(v.w * dpr); cv.height = Math.round(v.h * dpr);
    cv.style.width = v.w + 'px'; cv.style.height = v.h + 'px';
    this.svg.setAttribute('width', v.w); this.svg.setAttribute('height', v.h);
    this.svg.setAttribute('viewBox', `0 0 ${v.w} ${v.h}`);
    const g = cv.getContext('2d');
    g.drawImage(v.img, v.l * v.img.width, v.t * v.img.height, v.sw, v.sh, 0, 0, cv.width, cv.height);
    this.svg.innerHTML = this.step === 'crop' ? this.cropSvg(v) : this.cornerSvg(v);
    this.validate();
  }

  cropSvg(v) {
    const [l, t, r, b] = this.crop.map((x, i) => x * (i % 2 ? v.h : v.w));
    const hs = [[l, t, 'nw'], [r, t, 'ne'], [r, b, 'se'], [l, b, 'sw']];
    return `<path class="crop-shade" fill-rule="evenodd" d="M0 0H${v.w}V${v.h}H0Z M${l} ${t}V${b}H${r}V${t}Z"/>
      <rect class="crop-box" data-h="move" x="${l}" y="${t}" width="${r - l}" height="${b - t}"/>
      ${[1, 2].map((i) => `<line class="crop-third" x1="${l + ((r - l) * i) / 3}" y1="${t}" x2="${l + ((r - l) * i) / 3}" y2="${b}"/>
      <line class="crop-third" x1="${l}" y1="${t + ((b - t) * i) / 3}" x2="${r}" y2="${t + ((b - t) * i) / 3}"/>`).join('')}
      ${hs.map(([x, y, h]) => `<rect class="crop-handle" data-h="${h}" x="${x - 9}" y="${y - 9}" width="18" height="18" rx="4"/>`).join('')}`;
  }

  cornerSvg(v) {
    const pts = this.corners.map(([x, y]) => { const [u, w] = this.imageToCrop(x, y); return [u * v.w, w * v.h]; });
    const bad = checkCorners(this.corners.map(([x, y]) => this.imageToCrop(x, y)));
    let grid = '';
    const H = !bad && homography(pts);
    if (H) {
      for (let i = 1; i < 6; i++) {
        const a = H(i / 6, 0), b2 = H(i / 6, 1), c = H(0, i / 6), d = H(1, i / 6);
        grid += `<line class="floor-grid" x1="${a[0]}" y1="${a[1]}" x2="${b2[0]}" y2="${b2[1]}"/><line class="floor-grid" x1="${c[0]}" y1="${c[1]}" x2="${d[0]}" y2="${d[1]}"/>`;
      }
    }
    const poly = pts.map((p) => p.join(',')).join(' ');
    return `<polygon class="floor-poly ${bad ? 'bad' : ''}" points="${poly}"/>${grid}
      <line class="back-edge" x1="${pts[0][0]}" y1="${pts[0][1]}" x2="${pts[1][0]}" y2="${pts[1][1]}"/>
      ${pts.map(([x, y], i) => `<g class="corner" data-h="c${i}" transform="translate(${x},${y})" role="slider" aria-label="${LABELS[i]} floor corner">
        <circle r="15" class="corner-hit"/><circle r="11" class="corner-dot"/><text dy="4">${i + 1}</text>
        <text class="corner-label" x="${x > v.w * 0.7 ? -16 : 16}" y="-14" text-anchor="${x > v.w * 0.7 ? 'end' : 'start'}">${LABELS[i]}</text></g>`).join('')}`;
  }

  local(e) {
    const r = this.svg.getBoundingClientRect();
    return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height];
  }

  onDown(e) {
    const h = e.target.closest('[data-h]')?.dataset.h;
    if (!h || this.busy) return;
    e.preventDefault();
    this.svg.setPointerCapture(e.pointerId);
    this.drag = { h, start: this.local(e), crop: [...this.crop] };
  }

  onMove(e) {
    if (!this.drag) return;
    const [x, y] = this.local(e).map((v) => Math.min(1, Math.max(0, v)));
    const d = this.drag;
    if (d.h.startsWith('c')) {
      this.corners[+d.h.slice(1)] = this.cropToImage(x, y);
    } else if (d.h === 'move') {
      const [sx, sy] = d.start, [l, t, r, b] = d.crop;
      const dx = Math.min(1 - r, Math.max(-l, x - sx)), dy = Math.min(1 - b, Math.max(-t, y - sy));
      this.crop = [l + dx, t + dy, r + dx, b + dy];
    } else {
      let [l, t, r, b] = this.crop;
      if (d.h.includes('w')) l = Math.min(x, r - 0.1);
      if (d.h.includes('e')) r = Math.max(x, l + 0.1);
      if (d.h.includes('n')) t = Math.min(y, b - 0.1);
      if (d.h.includes('s')) b = Math.max(y, t + 0.1);
      this.crop = [l, t, r, b];
    }
    this.draw();
  }

  onUp(e) {
    if (!this.drag) return;
    try { this.svg.releasePointerCapture(e.pointerId); } catch { /* */ }
    this.drag = null;
    if (this.corners) this.ensureCorners();
    this.draw();
  }

  // ---------------------------------------------------------------- settings
  mode() { return this.dlg.querySelector('input[name="pmode"]:checked').value; }

  readRoom() {
    const num = (id) => parseFloat($(id).value);
    const room = { width: num('roomW'), depth: num('roomD'), height: num('roomH'),
      source: $('roomMeasured').checked ? 'user-measured' : 'estimated' };
    if (![room.width, room.depth].every((v) => v >= 1 && v <= 50)) return { error: 'Width and depth must be between 1 and 50 m.' };
    if (!(room.height >= 1.8 && room.height <= 10)) return { error: 'Height must be between 1.8 and 10 m.' };
    return { room };
  }

  validate() {
    let msg = null;
    if (!this.bitmap) msg = 'Choose a photo to start.';
    else if (this.mode() === 'guided') {
      if (!this.corners) msg = 'Next: open step 2 and place the floor corners.';
      else msg = checkCorners(this.corners.map(([x, y]) => this.imageToCrop(x, y)));
    }
    const r = this.readRoom();
    if (!msg && r.error) msg = r.error;
    $('processBtn').disabled = !!msg || this.busy;
    $('validationMsg').textContent = msg || 'Ready.';
    $('validationMsg').classList.toggle('ok', !msg);
    return !msg;
  }

  setProgress(p) {
    const box = $('progressBox');
    box.hidden = !p;
    if (!p) return;
    $('progressBar').style.width = `${Math.round(p.progress * 100)}%`;
    $('progressBar').parentElement.setAttribute('aria-valuenow', String(Math.round(p.progress * 100)));
    $('progressText').textContent = p.message || p.stage || '';
  }

  setError(err) {
    const box = $('photoError');
    box.hidden = !err;
    if (!err) return;
    $('photoErrorMsg').textContent = err.message;
    $('photoErrorFix').textContent = err.fix || '';
  }

  setBusy(b) {
    this.busy = b;
    for (const el of this.dlg.querySelectorAll('input, select, button:not(.always)')) {
      if (el.id !== 'cancelPhotoBtn') el.disabled = b;
    }
    if (!b) this.updateMode();
    this.dlg.classList.toggle('busy', b);
  }

  async process() {
    if (!this.validate()) return;
    const mode = this.mode();
    const { room } = this.readRoom();
    const name = $('photoName').value.trim() || 'New room';
    this.setError(null);
    this.setBusy(true);
    this.setProgress({ progress: 0.02, message: 'Uploading photo…' });
    try {
      if (!this.projectId) {
        const fd = new FormData();
        fd.append('file', this.file, this.file.name);
        fd.append('name', name);
        const up = await api.form('/api/projects/upload', fd);
        this.projectId = up.id;
      }
      const body = { mode, rotation: this.rotation, crop: this.crop.map((v) => +v.toFixed(5)), room,
        room_type: $('roomType').value, ceiling: $('roomCeiling').checked, quality: $('aiQuality').value, name,
        corners: mode === 'guided' ? this.corners.map(([x, y]) => this.imageToCrop(x, y).map((v) => +Math.min(1, Math.max(0, v)).toFixed(5))) : null };
      await api.json('POST', `/api/projects/${this.projectId}/reconstruct`, body);
      const job = await this.poll();
      if (job.status !== 'done') throw Object.assign(new Error(job.error?.message || 'Processing failed.'), { fix: job.error?.fix });
      this.setBusy(false);
      this.dlg.close();
      this.onDone(this.projectId, mode);
    } catch (e) {
      this.setBusy(false);
      this.setProgress(null);
      this.setError({ message: e.message, fix: e.fix || (this.projectId ? 'Your photo was kept. Adjust the settings and try again.' : '') });
    }
  }

  async poll() {
    for (;;) {
      const job = await api.get(`/api/projects/${this.projectId}/job`);
      this.setProgress(job);
      if (['done', 'failed', 'interrupted'].includes(job.status)) return job;
      await new Promise((r) => setTimeout(r, job.mode === 'worldbuilder' ? 2000 : job.mode === 'photo3d' ? 800 : 400));
    }
  }
}
