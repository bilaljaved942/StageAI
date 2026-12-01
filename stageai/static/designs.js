// Builds AI-designed furniture from a parametric spec (see stageai/designer.py).
// The model chooses type, size, colours and options; this code makes the
// geometry, so every piece is well-formed. Output fits [w,h,d] exactly with a
// bottom-centre pivot, front facing +Z.
import * as THREE from 'three';
import { box, cyl, fit, shade, buildFurniture, renderThumb } from './furniture.js';

const PRESET = {
  wood: { roughness: 0.55, metalness: 0 }, fabric: { roughness: 0.95, metalness: 0 },
  leather: { roughness: 0.45, metalness: 0 }, metal: { roughness: 0.35, metalness: 0.35 },
  glass: { roughness: 0.05, metalness: 0.1, transparent: true, opacity: 0.38 }, stone: { roughness: 0.6, metalness: 0 },
  plastic: { roughness: 0.4, metalness: 0 }, ceramic: { roughness: 0.25, metalness: 0 },
};

function material(color, kind = 'wood', extra = {}) {
  const p = PRESET[kind] || PRESET.wood;
  return new THREE.MeshStandardMaterial({ color, ...p, depthWrite: !p.transparent, ...extra });
}

function isDarkNeutral(hex) {
  const c = new THREE.Color(hex), hsl = {};
  c.getHSL(hsl);
  return hsl.s < 0.2 && hsl.l < 0.45;
}

// Four legs / pedestal / trestle / plinth / star base, filling y in [0, h].
function base(g, style, w, d, h, m, opts = {}) {
  const r = opts.r || Math.max(0.015, Math.min(w, d) * 0.03);
  const inset = opts.inset ?? Math.max(r * 2, 0.05);
  if (h <= 0.001 || style === 'none') return;
  if (style === 'pedestal') {
    const pr = Math.max(0.03, Math.min(w, d) * 0.06);
    cyl(g, 'Pedestal', pr, pr * 1.15, h - 0.03, 0, 0.03, 0, m, 24);
    cyl(g, 'Foot', Math.min(w, d) * 0.28, Math.min(w, d) * 0.3, 0.03, 0, 0, 0, m, 32);
  } else if (style === 'trestle') {
    for (const s of [-1, 1]) {
      const x = s * (w / 2 - inset - 0.03);
      box(g, s < 0 ? 'Trestle left' : 'Trestle right', 0.06, h - 0.04, Math.max(0.1, d * 0.55), x, 0.04, 0, m);
      box(g, s < 0 ? 'Foot left' : 'Foot right', 0.08, 0.04, d * 0.8, x, 0, 0, m);
    }
    box(g, 'Stretcher', Math.max(0.05, w - 2 * inset - 0.12), 0.05, 0.05, 0, h * 0.25, 0, m);
  } else if (style === 'plinth') {
    box(g, 'Plinth', w - 0.04, h, d - 0.04, 0, 0, 0, m);
  } else if (style === 'star') {
    const armL = Math.min(w, d) * 0.45;
    cyl(g, 'Gas column', 0.025, 0.03, h - 0.06, 0, 0.06, 0, material('#2b2b2b', 'metal'), 16);
    for (let i = 0; i < 5; i++) {
      const a = (i / 5) * Math.PI * 2;
      const arm = box(g, `Base arm ${i + 1}`, armL, 0.035, 0.05, Math.cos(a) * armL / 2, 0.035, Math.sin(a) * armL / 2, m);
      arm.rotation.y = -a;
      const wheel = new THREE.Mesh(new THREE.SphereGeometry(0.025, 12, 8), material('#1d1d1d', 'plastic'));
      wheel.name = `Caster ${i + 1}`; wheel.position.set(Math.cos(a) * armL, 0.025, Math.sin(a) * armL); g.add(wheel);
    }
  } else {
    const xs = [-w / 2 + inset, w / 2 - inset], zs = [-d / 2 + inset, d / 2 - inset];
    let i = 0;
    for (const x of xs) for (const z of zs) cyl(g, `Leg ${++i}`, r, r * 0.75, h, x, 0, z, m, 12);
  }
}

function top(g, shape, w, d, t, y, m) {
  if (shape === 'round' || shape === 'oval') {
    const c = cyl(g, 'Top', w / 2, w / 2, t, 0, y, 0, m, 48);
    c.scale.z = d / w;
    return c;
  }
  return box(g, 'Top', w, t, d, 0, y, 0, m, Math.min(0.012, t / 3));
}

const B = {
  table(g, w, h, d, C, o, M) {
    const t = Math.min(0.05, Math.max(0.025, h * 0.05));
    top(g, o.top_shape, w, d, t, h - t, M.main);
    const round = o.top_shape !== 'rect';
    const legW = round ? w * 0.72 : w, legD = round ? d * 0.72 : d;
    base(g, o.legs === 'plinth' ? 'pedestal' : o.legs, legW, legD, h - t, M.sec, { inset: round ? 0.05 : 0.07 });
  },
  desk(g, w, h, d, C, o, M) {
    const t = 0.035;
    box(g, 'Top', w, t, d, 0, h - t, 0, M.main, 0.006);
    if (o.legs === 'plinth') {
      box(g, 'Side left', 0.03, h - t, d - 0.02, -w / 2 + 0.015, 0, 0, M.main);
      box(g, 'Side right', 0.03, h - t, d - 0.02, w / 2 - 0.015, 0, 0, M.main);
    } else base(g, o.legs === 'pedestal' ? 'four' : o.legs, w, d, h - t, M.sec, { r: 0.018, inset: 0.05 });
    const n = Math.min(4, o.drawers);
    if (n > 0) {
      const dw = Math.min(0.42, w * 0.33), dh = Math.min(0.14, (h - t - 0.1) / n);
      const x = w / 2 - dw / 2 - 0.06;
      box(g, 'Drawer unit', dw, dh * n, d - 0.08, x, h - t - dh * n, -0.02, M.main, 0.004);
      for (let i = 0; i < n; i++) {
        box(g, `Drawer ${i + 1}`, dw - 0.02, dh - 0.012, 0.015, x, h - t - dh * (i + 1) + 0.006, d / 2 - 0.05, M.main, 0.003);
        box(g, `Handle ${i + 1}`, 0.1, 0.012, 0.018, x, h - t - dh * (i + 0.5), d / 2 - 0.035, M.acc);
      }
    }
  },
  chair(g, w, h, d, C, o, M) {
    const seatH = h > 0.6 ? Math.min(0.46, h * 0.5) : h * 0.6;
    const lounge = o.upholstered && w >= 0.68;
    if (lounge) { // armchair: upholstered body on short legs
      const legH = 0.1;
      base(g, o.legs === 'star' ? 'star' : 'four', w, d, legH, M.sec, { inset: 0.06 });
      const armW = o.arms ? Math.min(0.16, w * 0.17) : 0;
      box(g, 'Base', w, seatH - legH - 0.12, d, 0, legH, 0, M.main, 0.03);
      box(g, 'Seat cushion', w - 2 * armW - 0.02, 0.14, d - 0.2, 0, seatH - 0.14, 0.08, M.cushion, 0.05);
      if (o.back) box(g, 'Back', w - 2 * armW, h - legH, 0.2, 0, legH, -d / 2 + 0.1, M.main, 0.05);
      if (o.arms) for (const s of [-1, 1]) box(g, s < 0 ? 'Arm left' : 'Arm right', armW, seatH + 0.12 - legH, d, s * (w / 2 - armW / 2), legH, 0, M.main, 0.04);
      return;
    }
    const seatT = o.upholstered ? 0.08 : 0.035;
    base(g, o.legs === 'star' ? 'star' : (o.legs === 'none' ? 'four' : o.legs), w, d, seatH - seatT, M.sec, { r: 0.016, inset: 0.035 });
    box(g, 'Seat', w, seatT, d, 0, seatH - seatT, 0, o.upholstered ? M.main : M.sec === M.main ? M.main : M.main, o.upholstered ? 0.025 : 0.006);
    if (o.back) {
      const bh = h - seatH;
      if (o.upholstered) box(g, 'Backrest', w - 0.02, bh, 0.06, 0, seatH, -d / 2 + 0.04, M.main, 0.02);
      else {
        for (const s of [-1, 1]) box(g, 'Back post', 0.03, bh, 0.03, s * (w / 2 - 0.035), seatH, -d / 2 + 0.035, M.sec);
        box(g, 'Back rail', w - 0.04, Math.min(0.14, bh * 0.35), 0.025, 0, h - Math.min(0.14, bh * 0.35), -d / 2 + 0.035, M.main, 0.005);
        box(g, 'Back slat', w - 0.1, 0.04, 0.02, 0, seatH + bh * 0.35, -d / 2 + 0.035, M.main);
      }
    }
    if (o.arms) {
      for (const s of [-1, 1]) {
        box(g, 'Armrest', 0.05, 0.03, d * 0.75, s * (w / 2 - 0.025), seatH + 0.2, 0, M.sec, 0.008);
        box(g, 'Arm post', 0.025, 0.2, 0.025, s * (w / 2 - 0.025), seatH, d * 0.3, M.sec);
      }
    }
  },
  stool(g, w, h, d, C, o, M) {
    if (o.legs === 'none' || (o.upholstered && h < 0.5 && o.legs !== 'four')) { // pouf / ottoman
      if (o.top_shape === 'rect') box(g, 'Body', w, h, d, 0, 0, 0, M.main, Math.min(0.06, h / 4));
      else { const c = cyl(g, 'Body', w / 2, w / 2, h, 0, 0, 0, M.main, 40); c.scale.z = d / w; }
      return;
    }
    const t = o.upholstered ? 0.08 : 0.04;
    top(g, o.top_shape, w, d, t, h - t, M.main);
    base(g, o.legs, w * 0.85, d * 0.85, h - t, M.sec, { r: 0.015, inset: 0.04 });
  },
  bench(g, w, h, d, C, o, M) {
    const seatH = o.back ? Math.min(0.45, h * 0.55) : h;
    const t = o.upholstered ? 0.08 : 0.045;
    base(g, o.legs, w, d, seatH - t, M.sec, { r: 0.02, inset: 0.06 });
    const n = o.upholstered ? Math.max(1, o.seats) : 1;
    for (let i = 0; i < n; i++) {
      const cw = w / n;
      box(g, n > 1 ? `Seat ${i + 1}` : 'Seat', cw - (n > 1 ? 0.01 : 0), t, d, -w / 2 + cw * (i + 0.5), seatH - t, 0, M.main, o.upholstered ? 0.025 : 0.008);
    }
    if (o.back) box(g, 'Backrest', w, h - seatH, 0.05, 0, seatH, -d / 2 + 0.03, M.main, 0.01);
  },
  sofa(g, w, h, d, C, o, M) {
    const legH = o.legs === 'none' || o.legs === 'plinth' ? 0 : 0.1 * h;
    base(g, o.legs === 'star' ? 'four' : o.legs, w, d, legH, M.sec, { r: 0.022, inset: 0.07 });
    const arm = o.arms ? Math.min(0.2, 0.11 * w) : 0, backT = Math.min(0.24, 0.24 * d);
    box(g, 'Base', w, 0.24 * h, d, 0, legH, 0, M.main, 0.02);
    if (o.arms) for (const s of [-1, 1]) box(g, s < 0 ? 'Arm left' : 'Arm right', arm, 0.68 * h - legH, d, s * (w / 2 - arm / 2), legH, 0, M.main, 0.04);
    if (o.back) box(g, 'Back', w - 2 * arm, h - legH, backT, 0, legH, -d / 2 + backT / 2, M.main, 0.04);
    const n = Math.max(1, o.seats), inner = w - 2 * arm, cw = inner / n;
    for (let i = 0; i < n; i++) {
      const x = -inner / 2 + cw * (i + 0.5);
      box(g, `Seat cushion ${i + 1}`, cw - 0.015, 0.16 * h, d - backT - 0.02, x, legH + 0.24 * h, backT / 2, M.cushion, 0.05);
      if (o.back) box(g, `Back cushion ${i + 1}`, cw - 0.02, 0.42 * h, 0.14 * d, x, legH + 0.4 * h, -d / 2 + backT + 0.07 * d, M.cushion, 0.05);
    }
  },
  bed(g, w, h, d, C, o, M) {
    const headT = o.headboard ? 0.07 : 0;
    const baseH = 0.3 * Math.min(h, 1.1), matH = 0.2 * Math.min(h, 1.1);
    base(g, o.legs === 'plinth' ? 'plinth' : 'four', w, d - headT, 0.1, M.sec, { r: 0.03, inset: 0.08 });
    box(g, 'Frame', w, baseH - 0.1, d - headT, 0, 0.1, headT / 2, M.sec, 0.015);
    if (o.headboard) box(g, 'Headboard', w, h, headT, 0, 0, -d / 2 + headT / 2, M.main, 0.025);
    box(g, 'Mattress', w - 0.06, matH, d - headT - 0.05, 0, baseH, headT / 2, material('#efebe4', 'fabric'), 0.05);
    box(g, 'Duvet', w - 0.03, 0.05, (d - headT) * 0.62, 0, baseH + matH - 0.01, d / 2 - (d - headT) * 0.31 - 0.02, M.cushion, 0.02);
    const n = o.pillows, pw = n ? (w - 0.12) / n : 0;
    for (let i = 0; i < n; i++) box(g, `Pillow ${i + 1}`, pw - 0.03, 0.12, 0.38, -w / 2 + 0.06 + pw * (i + 0.5), baseH + matH - 0.02, -d / 2 + headT + 0.27, material('#f6f3ee', 'fabric'), 0.05);
  },
  cabinet(g, w, h, d, C, o, M) {
    const tall = h > 1.4;
    const legH = o.legs === 'none' ? 0 : o.legs === 'plinth' ? 0.08 : Math.min(0.18, h * 0.15);
    base(g, o.legs === 'star' ? 'four' : o.legs, w, d, legH, M.sec, { r: 0.016, inset: 0.05 });
    const bodyH = h - legH;
    box(g, 'Carcass', w, bodyH, d - 0.02, 0, legH, -0.01, M.main, 0.008);
    const front = material(shade(C.main, 1.08), PRESETkey(M.main));
    const fz = d / 2 - 0.01, inner = bodyH - 0.04;
    let drawers = o.drawers, doors = o.doors;
    if (!drawers && !doors && !o.shelves) doors = tall ? 2 : 2;
    if (!drawers && !doors) { // open unit
      const n = Math.max(1, o.shelves);
      for (let i = 1; i < n; i++) box(g, `Shelf ${i}`, w - 0.04, 0.02, d - 0.05, 0, legH + (bodyH * i) / n, 0, M.main);
      box(g, 'Open front', w - 0.04, bodyH - 0.04, 0.005, 0, legH + 0.02, -d / 2 + 0.02, material(shade(C.main, 0.8), 'wood'));
      return;
    }
    const drawerZone = doors ? Math.min(inner * 0.35, drawers * 0.18) : inner;
    const cols = !doors && drawers >= 6 && w >= 1 ? 2 : 1;
    const rows = drawers ? Math.ceil(drawers / cols) : 0;
    for (let c = 0; c < cols; c++) {
      for (let r = 0; r < rows; r++) {
        if (c * rows + r >= drawers) break;
        const dh = drawerZone / rows, dw = (w - 0.03) / cols;
        const x = -w / 2 + 0.015 + dw * (c + 0.5), y = legH + bodyH - 0.02 - dh * (r + 1);
        box(g, `Drawer ${c * rows + r + 1}`, dw - 0.01, dh - 0.012, 0.02, x, y + 0.006, fz, front, 0.004);
        box(g, `Handle ${c * rows + r + 1}`, Math.min(0.14, dw * 0.3), 0.014, 0.02, x, y + dh / 2, fz + 0.018, M.acc);
      }
    }
    if (doors) {
      const zone = inner - drawerZone - (drawers ? 0.01 : 0), dw = (w - 0.03) / doors;
      for (let i = 0; i < doors; i++) {
        const x = -w / 2 + 0.015 + dw * (i + 0.5);
        box(g, `Door ${i + 1}`, dw - 0.008, zone, 0.02, x, legH + 0.02, fz, front, 0.004);
        const hx = doors === 1 ? x + dw / 2 - 0.06 : x + (i % 2 ? -1 : 1) * (dw / 2 - 0.05);
        box(g, `Handle ${drawers + i + 1}`, 0.016, Math.min(0.22, zone * 0.25), 0.02, hx, legH + 0.02 + zone * (tall ? 0.45 : 0.6), fz + 0.018, M.acc);
      }
    }
  },
  shelf(g, w, h, d, C, o, M) {
    const t = 0.025, n = Math.max(1, o.shelves);
    box(g, 'Side left', t, h, d, -w / 2 + t / 2, 0, 0, M.main);
    box(g, 'Side right', t, h, d, w / 2 - t / 2, 0, 0, M.main);
    box(g, 'Back panel', w - 2 * t, h, 0.01, 0, 0, -d / 2 + 0.005, material(shade(C.main, 0.8), 'wood'));
    const gap = (h - t) / n;
    const bookColors = [C.accent, '#3f5a74', '#8b3a3a', '#476b4b', '#e0d6c2', '#6b4c7a'];
    let k = 0;
    for (let i = 0; i <= n; i++) {
      box(g, `Shelf ${i + 1}`, w - 2 * t, t, d - 0.01, 0, i * gap, 0.005, M.main);
      if (o.books && i < n && i % 2 === 0 && gap > 0.15) {
        let x = -w / 2 + t + 0.02;
        while (x < w / 2 - t - 0.25) {
          const bw = 0.03 + ((k * 7) % 4) * 0.008, bh = Math.min(gap - 0.04, 0.2 + ((k * 5) % 3) * 0.03);
          box(g, `Book ${k + 1}`, bw, bh, d * 0.7, x + bw / 2, i * gap + t, 0.01, material(bookColors[k % 6], 'fabric'));
          x += bw + 0.004; k++;
        }
      }
    }
  },
  lamp(g, w, h, d, C, o, M) {
    // main = shade, secondary = pole and base, accent = metal trim (rims, collars, finial)
    const shadeMat = material(C.main, 'fabric', { side: THREE.DoubleSide, emissive: new THREE.Color(C.main), emissiveIntensity: 0.25 });
    const ring = (name, r, y, tube = 0.006) => {
      const m = new THREE.Mesh(new THREE.TorusGeometry(r, tube, 8, 48), M.acc);
      m.name = name; m.rotation.x = Math.PI / 2; m.position.y = y; g.add(m); return m;
    };
    const table = h < 0.9;
    const sh = Math.min(table ? 0.32 : 0.38, h * (table ? 0.4 : 0.24));
    const shadeY = h - sh;
    if (table) {
      const bodyH = (shadeY - 0.06) * 0.85;
      cyl(g, 'Foot', w * 0.2, w * 0.22, 0.02, 0, 0, 0, M.acc, 32);
      const body = new THREE.Mesh(new THREE.SphereGeometry(1, 32, 24), M.sec);
      body.name = 'Lamp body'; body.scale.set(w * 0.28, bodyH / 2, w * 0.28); body.position.y = 0.02 + bodyH / 2; g.add(body);
      cyl(g, 'Neck', 0.012, 0.018, shadeY - 0.02 - bodyH + sh * 0.3, 0, 0.02 + bodyH, 0, M.acc, 16);
    } else {
      const br = Math.min(w * 0.38, 0.2);
      cyl(g, 'Base', br, br * 1.05, 0.025, 0, 0, 0, M.sec, 40);
      cyl(g, 'Base dome', br * 0.55, br * 0.95, 0.02, 0, 0.025, 0, M.sec, 40);
      ring('Base trim', br * 1.02, 0.025, 0.005);
      const poleH = shadeY + sh * 0.3 - 0.045;
      cyl(g, 'Pole', 0.011, 0.014, poleH, 0, 0.045, 0, M.sec, 16);
      for (const [name, f] of [['Lower collar', 0.12], ['Middle collar', 0.55]]) cyl(g, name, 0.02, 0.02, 0.03, 0, 0.045 + poleH * f, 0, M.acc, 20);
      cyl(g, 'Shade holder', 0.022, 0.016, 0.05, 0, shadeY + sh * 0.3 - 0.05, 0, M.acc, 20);
    }
    const bulb = new THREE.Mesh(new THREE.SphereGeometry(Math.min(0.045, w * 0.09), 16, 12),
      new THREE.MeshStandardMaterial({ color: '#fff7e0', emissive: new THREE.Color('#ffe2a8'), emissiveIntensity: 1.6 }));
    bulb.name = 'Bulb'; bulb.position.y = shadeY + sh * 0.42; g.add(bulb);
    if (o.shade === 'globe') {
      const gr = Math.min(w, sh * 1.3) / 2;
      const s = new THREE.Mesh(new THREE.SphereGeometry(gr, 32, 24),
        material('#fff6dc', 'glass', { emissive: new THREE.Color('#ffe9b0'), emissiveIntensity: 0.9, opacity: 0.8 }));
      s.name = 'Globe shade'; s.position.y = h - gr; g.add(s);
      ring('Globe collar', gr * 0.35, h - 2 * gr + gr * 0.06, 0.008);
    } else {
      const rTop = o.shade === 'cone' ? w * 0.16 : w * 0.4, rBot = w / 2 - 0.008;
      cyl(g, o.shade === 'cone' ? 'Cone shade' : 'Drum shade', rTop, rBot, sh, 0, shadeY, 0, shadeMat, 48, true);
      ring('Shade bottom rim', rBot, shadeY);
      ring('Shade top rim', rTop, h);
      const fin = new THREE.Mesh(new THREE.SphereGeometry(0.018, 16, 12), M.acc);
      fin.name = 'Finial'; fin.position.y = h - 0.018 + 0.012; fin.scale.y = 0.7; g.add(fin);
    }
  },
  plant(g, w, h, d, C) {
    const p = buildFurniture('plant', [w, h, d], C.main);
    g.add(p);
  },
  rug(g, w, h, d, C, o) {
    const round = o.top_shape === 'round' || o.top_shape === 'oval';
    const lay = (name, sw, sd, y, color) => {
      const m = material(color, 'fabric');
      if (round) { const c = cyl(g, name, sw / 2, sw / 2, h, 0, y, 0, m, 64); c.scale.z = sd / sw; return c; }
      return box(g, name, sw, h, sd, 0, y, 0, m);
    };
    if (o.pattern === 'plain') { lay('Rug', w, d, 0, C.main); return; }
    lay('Rug border', w, d, 0, o.pattern === 'border' ? C.secondary : C.main);
    if (o.pattern === 'border') { lay('Rug field', w - 0.2, d - 0.2, 0.0005, C.main); return; }
    const n = 7;
    for (let i = 0; i < n; i += 2) box(g, `Stripe ${i + 1}`, (w / n) * 0.9, h, d * (round ? 0.6 : 0.98), -w / 2 + (w / n) * (i + 0.5), 0.0005, 0, material(C.secondary, 'fabric'));
  },
  mirror(g, w, h, d, C, o, M) {
    const f = Math.min(0.06, w * 0.08);
    box(g, 'Frame', w, h, d * 0.6, 0, 0, -d * 0.2, M.sec, 0.01);
    box(g, 'Mirror glass', w - 2 * f, h - 2 * f, d * 0.5, 0, f, 0.02 * d, new THREE.MeshStandardMaterial({ color: '#dfe8ea', metalness: 0.95, roughness: 0.04 }));
  },
  custom(g, w, h, d, C, o, M, spec) {
    for (const p of spec.parts || []) {
      const [sx, sy, sz] = p.size, m = material(p.color, p.material);
      let mesh;
      if (p.shape === 'cylinder') { mesh = new THREE.Mesh(new THREE.CylinderGeometry(0.5, 0.5, 1, 28), m); }
      else if (p.shape === 'cone') { mesh = new THREE.Mesh(new THREE.ConeGeometry(0.5, 1, 28), m); }
      else if (p.shape === 'sphere') { mesh = new THREE.Mesh(new THREE.SphereGeometry(0.5, 24, 16), m); }
      else { mesh = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), m); }
      mesh.scale.set(sx, sy, sz);
      mesh.position.fromArray(p.position);
      mesh.rotation.set(...p.rotation.map((v) => (v * Math.PI) / 180));
      mesh.name = p.name;
      g.add(mesh);
    }
  },
};

function PRESETkey(m) { return m.userData.kind || 'wood'; }

export function buildDesign(spec, dims, colorOverride) {
  const [w, h, d] = dims || [spec.width, spec.height, spec.depth];
  const C = { ...spec.colors, main: colorOverride || spec.colors.main };
  const secKind = spec.material === 'metal' || isDarkNeutral(C.secondary) && ['metal', 'glass', 'stone'].includes(spec.material) ? 'metal'
    : ['fabric', 'leather'].includes(spec.material) ? 'wood' : spec.material === 'glass' ? 'metal' : spec.material;
  const M = {
    main: material(C.main, spec.material), sec: material(C.secondary, secKind),
    acc: material(C.accent, 'metal'), cushion: material(shade(C.main, 1.07), spec.material === 'leather' ? 'leather' : 'fabric'),
  };
  M.main.userData.kind = spec.material;
  const g = new THREE.Group();
  const builder = B[spec.type] || B.custom;
  // Build at the spec's own size, then fit() scales to the object's dimensions.
  builder(g, spec.width, spec.height, spec.depth, C, spec.options, M, spec);
  if (!g.children.length) box(g, 'Body', spec.width, spec.height, spec.depth, 0, 0, 0, M.main);
  g.traverse((m) => { if (m.isMesh) { m.castShadow = spec.type !== 'rug'; m.receiveShadow = true; } });
  return fit(g, w, h, d);
}

export function designThumbnail(spec) {
  return renderThumb('design:' + JSON.stringify(spec), () => buildDesign(spec));
}

export const DESIGN_GROUP = { plant: 'decor', rug: 'decor', lamp: 'decor', mirror: 'decor' };
