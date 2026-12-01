// Procedural furniture library. Every builder returns a THREE.Group whose
// bounding box is [-w/2, w/2] x [0, h] x [-d/2, d/2] (bottom-centre pivot,
// front facing +Z), built from separate named parts with sensible materials.
import * as THREE from 'three';

const WOOD_DARK = '#5a3f2c';
const METAL = '#2d3436';

export const CATEGORIES = ['All', 'Seating', 'Tables', 'Bedroom', 'Storage', 'Lighting', 'Decor', 'Appliances', 'Markers'];

export const LIBRARY = [
  { kind: 'sofa', name: 'Sofa', category: 'Seating', group: 'furniture', dims: [2.1, 0.85, 0.92], color: '#7d8a86' },
  { kind: 'chair', name: 'Lounge chair', category: 'Seating', group: 'furniture', dims: [0.75, 0.92, 0.78], color: '#c2aa89' },
  { kind: 'coffee_table', name: 'Coffee table', category: 'Tables', group: 'furniture', dims: [1.1, 0.42, 0.6], color: '#a0744f' },
  { kind: 'bed', name: 'Double bed', category: 'Bedroom', group: 'furniture', dims: [1.65, 1.05, 2.15], color: '#8d9b94' },
  { kind: 'desk', name: 'Writing desk', category: 'Tables', group: 'furniture', dims: [1.3, 0.75, 0.65], color: '#9c6b45' },
  { kind: 'wardrobe', name: 'Wardrobe', category: 'Storage', group: 'furniture', dims: [1.2, 2.1, 0.6], color: '#b89b7a' },
  { kind: 'sideboard', name: 'Sideboard', category: 'Storage', group: 'furniture', dims: [1.6, 0.8, 0.45], color: '#7a563b' },
  { kind: 'bookshelf', name: 'Bookshelf', category: 'Storage', group: 'furniture', dims: [0.9, 1.9, 0.32], color: '#a27c57' },
  { kind: 'floor_lamp', name: 'Floor lamp', category: 'Lighting', group: 'decor', dims: [0.45, 1.65, 0.45], color: '#e6dcc6' },
  { kind: 'rug', name: 'Area rug', category: 'Decor', group: 'decor', dims: [2.4, 0.012, 1.7], color: '#9a8670' },
  { kind: 'plant', name: 'Potted plant', category: 'Decor', group: 'decor', dims: [0.55, 1.2, 0.55], color: '#b5653d' },
  { kind: 'vase', name: 'Ceramic vase', category: 'Decor', group: 'decor', dims: [0.22, 0.38, 0.22], color: '#d8cbb8' },
  { kind: 'door', name: 'Door marker', category: 'Markers', group: 'marker', dims: [0.9, 2.05, 0.08], color: '#e9e4da',
    note: 'Marker only: does not cut a hole in the wall.' },
  { kind: 'window', name: 'Window marker', category: 'Markers', group: 'marker', dims: [1.2, 1.2, 0.08], color: '#f2f1ec',
    elevation: 0.9, note: 'Marker only: does not cut a hole in the wall.' },
];

export const BY_KIND = Object.fromEntries(LIBRARY.map((a) => [a.kind, a]));

export function mat(color, roughness = 0.75, metalness = 0, extra = {}) {
  return new THREE.MeshStandardMaterial({ color, roughness, metalness, ...extra });
}

export function shade(hex, f) {
  const c = new THREE.Color(hex);
  const hsl = {}; c.getHSL(hsl);
  c.setHSL(hsl.h, hsl.s, Math.min(1, Math.max(0, hsl.l * f)));
  return '#' + c.getHexString();
}

export function box(g, name, w, h, d, x, y, z, material, rounded = 0) {
  const geom = rounded > 0 ? roundedBox(w, h, d, rounded) : new THREE.BoxGeometry(w, h, d);
  const m = new THREE.Mesh(geom, material);
  m.name = name;
  m.position.set(x, y + h / 2, z);
  g.add(m);
  return m;
}

export function cyl(g, name, rTop, rBot, h, x, y, z, material, seg = 20, open = false) {
  const m = new THREE.Mesh(new THREE.CylinderGeometry(rTop, rBot, h, seg, 1, open), material);
  m.name = name;
  m.position.set(x, y + h / 2, z);
  g.add(m);
  return m;
}

// Rounded box: extruded rounded rectangle with a bevel, centred on origin.
export function roundedBox(w, h, d, r) {
  r = Math.max(0.002, Math.min(r, w / 2 - 0.001, h / 2 - 0.001, d / 2 - 0.001));
  const s = new THREE.Shape();
  const x0 = -w / 2 + r, x1 = w / 2 - r, y0 = -h / 2 + r, y1 = h / 2 - r;
  s.moveTo(x0, -h / 2);
  s.lineTo(x1, -h / 2); s.quadraticCurveTo(w / 2, -h / 2, w / 2, y0);
  s.lineTo(w / 2, y1); s.quadraticCurveTo(w / 2, h / 2, x1, h / 2);
  s.lineTo(x0, h / 2); s.quadraticCurveTo(-w / 2, h / 2, -w / 2, y1);
  s.lineTo(-w / 2, y0); s.quadraticCurveTo(-w / 2, -h / 2, x0, -h / 2);
  const depth = Math.max(0.001, d - 2 * r);
  const geo = new THREE.ExtrudeGeometry(s, { depth, bevelEnabled: true, bevelThickness: r, bevelSize: 0,
    bevelSegments: 3, curveSegments: 4 });
  geo.translate(0, 0, -depth / 2);
  geo.computeVertexNormals();
  return geo;
}

function legs(g, w, d, h, r, inset, material, name = 'Leg') {
  const xs = [-w / 2 + inset, w / 2 - inset], zs = [-d / 2 + inset, d / 2 - inset];
  let i = 0;
  for (const x of xs) for (const z of zs) cyl(g, `${name} ${++i}`, r, r * 0.8, h, x, 0, z, material, 12);
}

const BUILDERS = {
  sofa(g, w, h, d, c) {
    const fabric = mat(c, 0.95), cushion = mat(shade(c, 1.08), 0.95), wood = mat(WOOD_DARK, 0.6);
    const legH = 0.1 * h, arm = Math.min(0.2, 0.11 * w), backT = Math.min(0.24, 0.24 * d);
    legs(g, w, d, legH, 0.025, 0.07, wood);
    box(g, 'Base', w, 0.24 * h, d, 0, legH, 0, fabric, 0.02);
    box(g, 'Arm left', arm, 0.68 * h - legH, d, -w / 2 + arm / 2, legH, 0, fabric, 0.04);
    box(g, 'Arm right', arm, 0.68 * h - legH, d, w / 2 - arm / 2, legH, 0, fabric, 0.04);
    box(g, 'Back', w - 2 * arm + 0.02, h - legH, backT, 0, legH, -d / 2 + backT / 2, fabric, 0.04);
    const n = w > 1.7 ? 3 : 2, inner = w - 2 * arm, cw = inner / n;
    for (let i = 0; i < n; i++) {
      const x = -inner / 2 + cw * (i + 0.5);
      box(g, `Seat cushion ${i + 1}`, cw - 0.015, 0.16 * h, d - backT - 0.02, x, legH + 0.24 * h, backT / 2, cushion, 0.05);
      box(g, `Back cushion ${i + 1}`, cw - 0.02, 0.42 * h, 0.14 * d, x, legH + 0.4 * h, -d / 2 + backT + 0.07 * d, cushion, 0.05);
    }
  },
  chair(g, w, h, d, c) {
    const fabric = mat(c, 0.95), wood = mat('#8a6446', 0.55);
    const seatY = 0.36 * h, armW = 0.07 * w;
    for (const [x, z] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) {
      const leg = cyl(g, 'Leg', 0.018, 0.013, seatY, x * (w / 2 - 0.06), 0, z * (d / 2 - 0.06), wood, 10);
      leg.rotation.set(z * 0.08, 0, -x * 0.08);
    }
    box(g, 'Seat frame', w - 0.02, 0.05 * h, d - 0.02, 0, seatY - 0.02, 0, wood, 0.01);
    box(g, 'Seat cushion', w - 2 * armW - 0.03, 0.13 * h, d - 0.12, 0, seatY + 0.03 * h, 0.04, fabric, 0.04);
    const back = box(g, 'Backrest', w - 2 * armW - 0.03, h - seatY - 0.04, 0.12 * d, 0, seatY + 0.02, -d / 2 + 0.08 * d, fabric, 0.04);
    back.rotation.x = -0.12;
    box(g, 'Arm left', armW, 0.03, d - 0.08, -w / 2 + armW / 2, seatY + 0.26 * h, 0, wood, 0.01);
    box(g, 'Arm right', armW, 0.03, d - 0.08, w / 2 - armW / 2, seatY + 0.26 * h, 0, wood, 0.01);
    box(g, 'Arm post left', 0.03, 0.26 * h, 0.03, -w / 2 + armW / 2, seatY, d / 2 - 0.08, wood);
    box(g, 'Arm post right', 0.03, 0.26 * h, 0.03, w / 2 - armW / 2, seatY, d / 2 - 0.08, wood);
  },
  coffee_table(g, w, h, d, c) {
    const wood = mat(c, 0.5), dark = mat(shade(c, 0.7), 0.55);
    box(g, 'Top', w, 0.07 * h + 0.02, d, 0, h - (0.07 * h + 0.02), 0, wood, 0.012);
    legs(g, w, d, h - 0.05, 0.022, 0.08, dark);
    box(g, 'Lower shelf', w - 0.18, 0.025, d - 0.16, 0, 0.12 * h, 0, wood, 0.006);
  },
  bed(g, w, h, d, c) {
    const frame = mat('#8a6446', 0.55), linen = mat('#efebe4', 0.95), cover = mat(c, 0.95), pillow = mat('#f6f3ee', 0.95);
    const baseH = 0.3 * h, matH = 0.2 * h, headT = 0.07;
    legs(g, w, d, 0.1 * h, 0.03, 0.08, mat(WOOD_DARK, 0.6));
    box(g, 'Frame', w, baseH - 0.1 * h, d - headT, 0, 0.1 * h, headT / 2, frame, 0.015);
    box(g, 'Headboard', w, h, headT, 0, 0, -d / 2 + headT / 2, mat(shade(c, 0.85), 0.9), 0.025);
    box(g, 'Mattress', w - 0.06, matH, d - headT - 0.05, 0, baseH, headT / 2, linen, 0.05);
    box(g, 'Duvet', w - 0.03, 0.05, (d - headT) * 0.62, 0, baseH + matH - 0.01, d / 2 - (d - headT) * 0.31 - 0.02, cover, 0.02);
    const pw = (w - 0.2) / 2;
    for (const s of [-1, 1]) {
      box(g, s < 0 ? 'Pillow left' : 'Pillow right', pw, 0.12, 0.38, s * (pw / 2 + 0.04), baseH + matH - 0.02,
        -d / 2 + headT + 0.27, pillow, 0.05);
    }
  },
  desk(g, w, h, d, c) {
    const wood = mat(c, 0.5), metal = mat(METAL, 0.4, 0.6);
    const topT = 0.035;
    box(g, 'Top', w, topT, d, 0, h - topT, 0, wood, 0.008);
    legs(g, w, d, h - topT, 0.018, 0.05, metal);
    const dw = Math.min(0.42, w * 0.33);
    box(g, 'Drawer unit', dw, 0.16, d - 0.1, w / 2 - dw / 2 - 0.06, h - topT - 0.16, 0, wood, 0.006);
    box(g, 'Drawer handle', 0.12, 0.015, 0.02, w / 2 - dw / 2 - 0.06, h - topT - 0.09, d / 2 - 0.045, metal);
    box(g, 'Modesty panel', w - 0.14, 0.25, 0.018, 0, h - topT - 0.27, -d / 2 + 0.06, wood);
  },
  wardrobe(g, w, h, d, c) {
    const body = mat(c, 0.6), door = mat(shade(c, 1.07), 0.55), metal = mat('#b8b2a6', 0.3, 0.8);
    box(g, 'Plinth', w - 0.04, 0.08, d - 0.04, 0, 0, -0.01, mat(shade(c, 0.6), 0.7));
    box(g, 'Carcass', w, h - 0.08, d - 0.02, 0, 0.08, -0.01, body, 0.006);
    const dw = (w - 0.03) / 2;
    for (const s of [-1, 1]) {
      box(g, s < 0 ? 'Door left' : 'Door right', dw - 0.006, h - 0.13, 0.02, s * (dw / 2 + 0.004), 0.1, d / 2 - 0.01, door, 0.004);
      cyl(g, s < 0 ? 'Handle left' : 'Handle right', 0.008, 0.008, 0.22, s * 0.05, h * 0.48, d / 2 + 0.012, metal, 8);
    }
  },
  sideboard(g, w, h, d, c) {
    const body = mat(c, 0.55), front = mat(shade(c, 1.12), 0.5), metal = mat('#c9b27c', 0.3, 0.8);
    const legH = 0.16 * h;
    legs(g, w, d, legH, 0.016, 0.06, mat(METAL, 0.5, 0.5));
    box(g, 'Carcass', w, h - legH, d - 0.02, 0, legH, -0.01, body, 0.01);
    const n = 3, fw = (w - 0.04) / n;
    for (let i = 0; i < n; i++) {
      const x = -w / 2 + 0.02 + fw * (i + 0.5);
      box(g, `Door ${i + 1}`, fw - 0.01, h - legH - 0.05, 0.02, x, legH + 0.025, d / 2 - 0.01, front, 0.004);
      box(g, `Handle ${i + 1}`, 0.1, 0.012, 0.015, x, h - 0.13, d / 2 + 0.008, metal);
    }
  },
  bookshelf(g, w, h, d, c) {
    const wood = mat(c, 0.6), back = mat(shade(c, 0.75), 0.7);
    const t = 0.025;
    box(g, 'Side left', t, h, d, -w / 2 + t / 2, 0, 0, wood);
    box(g, 'Side right', t, h, d, w / 2 - t / 2, 0, 0, wood);
    box(g, 'Back panel', w - 2 * t, h, 0.01, 0, 0, -d / 2 + 0.005, back);
    const shelves = 5, gap = (h - t) / shelves;
    const bookColors = ['#8b3a3a', '#3f5a74', '#c8a24a', '#476b4b', '#e0d6c2', '#6b4c7a'];
    let k = 0;
    for (let i = 0; i <= shelves; i++) {
      box(g, `Shelf ${i + 1}`, w - 2 * t, t, d - 0.01, 0, i * gap, 0.005, wood);
      if (i < shelves && i % 2 === 0) {
        let x = -w / 2 + t + 0.02;
        while (x < w / 2 - t - 0.25) {
          const bw = 0.03 + ((k * 7) % 4) * 0.008, bh = Math.min(gap - 0.04, 0.2 + ((k * 5) % 3) * 0.03);
          box(g, `Book ${k + 1}`, bw, bh, d * 0.7, x + bw / 2, i * gap + t, 0.01, mat(bookColors[k % 6], 0.8));
          x += bw + 0.004; k++;
        }
      }
    }
  },
  floor_lamp(g, w, h, d, c) {
    const metal = mat('#2b2b2b', 0.35, 0.7), shadeMat = mat(c, 0.9, 0, { side: THREE.DoubleSide, emissive: new THREE.Color(c), emissiveIntensity: 0.25 });
    cyl(g, 'Base', w * 0.4, w * 0.45, 0.03, 0, 0, 0, metal, 28);
    cyl(g, 'Pole', 0.012, 0.012, h - 0.33, 0, 0.03, 0, metal, 10);
    cyl(g, 'Shade', w * 0.36, w / 2, 0.33, 0, h - 0.33, 0, shadeMat, 32, true);
    const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.045, 16, 12),
      new THREE.MeshStandardMaterial({ color: '#fff6dc', emissive: '#ffe9b0', emissiveIntensity: 1.2 }));
    bulb.name = 'Bulb'; bulb.position.set(0, h - 0.2, 0); g.add(bulb);
  },
  rug(g, w, h, d, c) {
    box(g, 'Rug border', w, h * 0.9, d, 0, 0, 0, mat(shade(c, 1.25), 1));
    box(g, 'Rug field', w - 0.16, h, d - 0.16, 0, 0, 0, mat(c, 1));
  },
  plant(g, w, h, d, c) {
    const pot = mat(c, 0.85), leaf = mat('#4f7a4a', 0.8), leaf2 = mat('#6a9a5b', 0.8), stem = mat('#5d6b3a', 0.8);
    const potH = 0.32 * h, r = Math.min(w, d) / 2;
    cyl(g, 'Pot', r * 0.62, r * 0.48, potH, 0, 0, 0, pot, 24);
    cyl(g, 'Soil', r * 0.58, r * 0.58, 0.01, 0, potH - 0.02, 0, mat('#3b2a20', 1), 24);
    const n = 9;
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2 + (i % 2) * 0.3, tilt = 0.25 + (i % 3) * 0.15;
      const len = (h - potH) * (0.55 + (i % 3) * 0.12);
      const s = cyl(g, `Stem ${i + 1}`, 0.006, 0.008, len, 0, potH, 0, stem, 6);
      s.geometry.translate(0, 0, 0); s.position.y = potH; s.geometry.translate(0, len / 2, 0);
      s.rotation.set(Math.cos(a) * tilt, 0, -Math.sin(a) * tilt);
      const tip = new THREE.Vector3(0, len, 0).applyEuler(s.rotation);
      const l = new THREE.Mesh(new THREE.SphereGeometry(1, 14, 10), i % 2 ? leaf : leaf2);
      l.name = `Leaf ${i + 1}`;
      const ls = Math.min(r * 0.55, 0.16);
      l.scale.set(ls * 0.55, ls * 1.25, ls * 0.18);
      l.position.set(tip.x, potH + tip.y - ls * 0.6, tip.z);
      l.rotation.set(Math.cos(a) * (tilt + 0.3), a, -Math.sin(a) * (tilt + 0.3));
      g.add(l);
    }
  },
  vase(g, w, h, d, c) {
    const r = Math.min(w, d) / 2, pts = [];
    const prof = [[0, 0], [0.55, 0], [0.75, 0.08], [0.98, 0.35], [0.9, 0.6], [0.5, 0.82], [0.45, 0.95], [0.55, 1]];
    for (const [x, y] of prof) pts.push(new THREE.Vector2(Math.max(0.001, x * r), y * h));
    const m = new THREE.Mesh(new THREE.LatheGeometry(pts, 36), mat(c, 0.35, 0, { side: THREE.DoubleSide }));
    m.name = 'Vase body'; g.add(m);
  },
  door(g, w, h, d, c) {
    const frame = mat('#f4f1ea', 0.6), panel = mat(c, 0.55), metal = mat('#a9a9a9', 0.3, 0.8);
    const f = 0.06;
    box(g, 'Frame left', f, h, d, -w / 2 + f / 2, 0, 0, frame);
    box(g, 'Frame right', f, h, d, w / 2 - f / 2, 0, 0, frame);
    box(g, 'Frame top', w, f, d, 0, h - f, 0, frame);
    box(g, 'Door panel', w - 2 * f - 0.006, h - f - 0.01, d * 0.5, 0, 0.005, 0, panel, 0.004);
    cyl(g, 'Door handle', 0.01, 0.01, 0.12, w / 2 - f - 0.08, 1.0, d * 0.3, metal, 8).rotation.z = Math.PI / 2;
  },
  window(g, w, h, d, c) {
    const frame = mat(c, 0.6), glass = mat('#bfe2f5', 0.05, 0.1, { transparent: true, opacity: 0.35, depthWrite: false });
    const f = 0.05;
    box(g, 'Frame bottom', w, f, d, 0, 0, 0, frame);
    box(g, 'Frame top', w, f, d, 0, h - f, 0, frame);
    box(g, 'Frame left', f, h, d, -w / 2 + f / 2, 0, 0, frame);
    box(g, 'Frame right', f, h, d, w / 2 - f / 2, 0, 0, frame);
    box(g, 'Mullion', 0.03, h - 2 * f, d * 0.6, 0, f, 0, frame);
    box(g, 'Glass', w - 2 * f, h - 2 * f, 0.008, 0, f, 0, glass);
    box(g, 'Sill', w + 0.08, 0.025, d + 0.08, 0, -0.025, 0.03, frame);
  },
};

// Fit a group exactly into [w,h,d] with a bottom-centre pivot (guards against
// parts that poke out, e.g. tilted backrests or leaves).
export function fit(g, w, h, d) {
  const b = new THREE.Box3().setFromObject(g);
  if (b.isEmpty()) return g;
  const size = b.getSize(new THREE.Vector3());
  const inner = new THREE.Group();
  while (g.children.length) inner.add(g.children[0]);
  inner.scale.set(w / Math.max(size.x, 1e-4), h / Math.max(size.y, 1e-4), d / Math.max(size.z, 1e-4));
  const c = b.getCenter(new THREE.Vector3());
  inner.position.set(-c.x * inner.scale.x, -b.min.y * inner.scale.y, -c.z * inner.scale.z);
  inner.name = 'Parts';
  g.add(inner);
  return g;
}

export function buildFurniture(kind, dims, color) {
  const spec = BY_KIND[kind];
  const g = new THREE.Group();
  const [w, h, d] = dims;
  (BUILDERS[kind] || BUILDERS.coffee_table)(g, w, h, d, color || spec?.color || '#a0744f');
  g.traverse((o) => { if (o.isMesh) { o.castShadow = kind !== 'rug'; o.receiveShadow = true; } });
  return fit(g, w, h, d);
}

// Local 3D thumbnails rendered with a small offscreen renderer.
let thumbRenderer = null;
const thumbCache = new Map();
export function renderThumb(key, build) {
  if (thumbCache.has(key)) return thumbCache.get(key);
  if (!thumbRenderer) {
    thumbRenderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
    thumbRenderer.setPixelRatio(1);
    thumbRenderer.setSize(192, 144, false);
    thumbRenderer.outputColorSpace = THREE.SRGBColorSpace;
  }
  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight('#ffffff', '#55625b', 2.2));
  const sun = new THREE.DirectionalLight('#ffffff', 2.0); sun.position.set(2, 4, 3); scene.add(sun);
  const obj = build();
  scene.add(obj);
  const sphere = new THREE.Box3().setFromObject(obj).getBoundingSphere(new THREE.Sphere());
  const cam = new THREE.PerspectiveCamera(32, 192 / 144, 0.01, 100);
  const dir = new THREE.Vector3(0.9, 0.65, 1.25).normalize();
  cam.position.copy(sphere.center).addScaledVector(dir, sphere.radius / Math.sin((32 * Math.PI) / 360) * 1.05);
  cam.lookAt(sphere.center);
  thumbRenderer.setClearColor(0x000000, 0);
  thumbRenderer.render(scene, cam);
  const url = thumbRenderer.domElement.toDataURL('image/png');
  obj.traverse((o) => { if (o.isMesh) { o.geometry.dispose(); for (const m of [].concat(o.material)) m.dispose(); } });
  thumbCache.set(key, url);
  return url;
}

export function thumbnail(kind) {
  const spec = BY_KIND[kind];
  return renderThumb('kind:' + kind, () => buildFurniture(kind, spec.dims, spec.color));
}
