// Ready-made furniture models (Poly Haven, CC0) downloaded by scripts/fetch_models.py.
// loadModel(id) loads and caches a model; buildModel() makes a placed copy that fits
// [w, h, d] exactly with a bottom-centre pivot, optionally recoloured.
import * as THREE from 'three';
import { GLTFLoader } from './vendor/GLTFLoader.js';

const loader = new GLTFLoader();
const cache = new Map();
const tinted = new Map();

export function loadModel(id) {
  if (!cache.has(id)) {
    const p = loader.loadAsync(`models/${id}/${id}.gltf`).then((gltf) => {
      const scene = gltf.scene;
      scene.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(scene);
      return { id, scene, box, size: box.getSize(new THREE.Vector3()) };
    });
    p.catch(() => cache.delete(id)); // allow a retry later
    cache.set(id, p);
  }
  return cache.get(id);
}

export function isLoaded(id) { return cache.has(id); }

export function buildModel(m, dims, tint) {
  const root = new THREE.Group();
  const fit = new THREE.Group();
  fit.name = 'Model';
  const inner = m.scene.clone(true); // shares geometry, materials and textures with the cache
  const c = m.box.getCenter(new THREE.Vector3());
  inner.position.copy(m.scene.position).sub(new THREE.Vector3(c.x, m.box.min.y, c.z));
  fit.add(inner);
  fit.scale.set(dims[0] / Math.max(1e-4, m.size.x), dims[1] / Math.max(1e-4, m.size.y), dims[2] / Math.max(1e-4, m.size.z));
  root.add(fit);
  inner.traverse((n) => { if (n.isMesh) { n.castShadow = true; n.receiveShadow = true; } });
  if (tint) applyTint(inner, tint, m.id);
  return root;
}

// The "main" material is the one covering the most triangles (fabric of a sofa, wood of a table).
function mainMaterial(root) {
  const count = new Map();
  root.traverse((n) => {
    if (!n.isMesh) return;
    const g = n.geometry;
    const tris = (g.index ? g.index.count : g.attributes.position.count) / 3;
    for (const mt of [].concat(n.material)) count.set(mt, (count.get(mt) || 0) + tris);
  });
  let best = null, max = -1;
  for (const [mt, n] of count) if (n > max) { best = mt; max = n; }
  return best;
}

function applyTint(root, hex, id) {
  const src = mainMaterial(root);
  if (!src) return;
  const key = `${id}|${src.uuid}|${hex}`;
  if (!tinted.has(key)) {
    const mt = src.clone();
    mt.name = `${src.name || 'Material'} (${hex})`;
    if (src.map?.image) {
      mt.map = recolorTexture(src.map, hex);
      mt.color.set('#ffffff');
    } else {
      mt.color.set(hex);
    }
    tinted.set(key, mt);
  }
  const mt = tinted.get(key);
  root.traverse((n) => {
    if (!n.isMesh) return;
    n.material = Array.isArray(n.material) ? n.material.map((x) => (x === src ? mt : x)) : (n.material === src ? mt : n.material);
  });
}

// Keep the texture's detail (grain, weave, shading) but move its average colour to `hex`.
function recolorTexture(map, hex) {
  const img = map.image;
  const w = img.width, h = img.height;
  const cv = document.createElement('canvas');
  cv.width = w; cv.height = h;
  const ctx = cv.getContext('2d', { willReadFrequently: true });
  ctx.drawImage(img, 0, 0, w, h);
  const data = ctx.getImageData(0, 0, w, h);
  const px = data.data;
  let sum = 0;
  for (let i = 0; i < px.length; i += 4) sum += 0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2];
  const mean = Math.max(1, sum / (px.length / 4));
  const n = parseInt(hex.slice(1), 16); // texture pixels are sRGB, so use the sRGB hex values directly
  const r0 = (n >> 16) & 255, g0 = (n >> 8) & 255, b0 = n & 255;
  for (let i = 0; i < px.length; i += 4) {
    const l = 0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2];
    const f = 0.45 + 0.55 * Math.min(1.8, l / mean); // keeps contrast, softened
    px[i] = Math.min(255, r0 * f); px[i + 1] = Math.min(255, g0 * f); px[i + 2] = Math.min(255, b0 * f);
  }
  ctx.putImageData(data, 0, 0);
  const tex = map.clone();
  tex.image = cv;
  tex.needsUpdate = true;
  return tex;
}
