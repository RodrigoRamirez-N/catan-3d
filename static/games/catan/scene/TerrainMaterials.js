/**
 * Procedural PBR CanvasTexture & MeshStandardMaterial synthesizer for Catan 3D v2.
 * Zero external assets or CDN dependencies — deterministically generates seamlessly
 * tileable Albedo (map), Bump (bumpMap), and Roughness (roughnessMap) textures
 * plus a soft radial cloud/smoke puff texture, cached per quality tier ('epic' | 'balanced').
 */
import * as THREE from 'three';

const _cache = new Map();

// Fast deterministic periodic 2D hash -> [0, 1)
function hash2Periodic(ix, iy, period, seed) {
  const px = ((ix % period) + period) % period;
  const py = ((iy % period) + period) % period;
  let n = Math.imul(px, 374761393) + Math.imul(py, 668265263) + Math.imul(seed, 1442695041);
  n = (n ^ (n >>> 13)) | 0;
  n = Math.imul(n, 1274126177);
  return ((n ^ (n >>> 16)) >>> 0) / 4294967296;
}

function smoothstep(t) {
  return t * t * (3 - 2 * t);
}

// Seamlessly tileable 2D value noise on [0, 1) x [0, 1) with integer frequency `freq`
function tileNoise(u, v, freq, seed) {
  const x = u * freq;
  const y = v * freq;
  const ix = Math.floor(x);
  const iy = Math.floor(y);
  const fx = smoothstep(x - ix);
  const fy = smoothstep(y - iy);

  const a = hash2Periodic(ix, iy, freq, seed);
  const b = hash2Periodic(ix + 1, iy, freq, seed);
  const c = hash2Periodic(ix, iy + 1, freq, seed);
  const d = hash2Periodic(ix + 1, iy + 1, freq, seed);

  const top = a + (b - a) * fx;
  const bot = c + (d - c) * fx;
  return top + (bot - top) * fy;
}

// Seamless FBM (3-4 octaves)
function tileFbm(u, v, baseFreq, octaves, seed) {
  let sum = 0;
  let amp = 0.5;
  let norm = 0;
  let freq = baseFreq;
  for (let i = 0; i < octaves; i++) {
    sum += tileNoise(u, v, freq, seed + i * 31) * amp;
    norm += amp;
    amp *= 0.5;
    freq *= 2;
  }
  return sum / norm;
}

// Seamless ridged noise for sharp fractured rock / granite strata
function tileRidged(u, v, baseFreq, octaves, seed) {
  let sum = 0;
  let amp = 0.55;
  let norm = 0;
  let freq = baseFreq;
  for (let i = 0; i < octaves; i++) {
    const n = tileNoise(u, v, freq, seed + i * 47);
    const r = 1.0 - Math.abs(n * 2.0 - 1.0);
    sum += r * r * amp;
    norm += amp;
    amp *= 0.48;
    freq *= 2;
  }
  return sum / norm;
}

function clampByte(v) {
  return v < 0 ? 0 : v > 255 ? 255 : v | 0;
}

function lerp(a, b, t) {
  return a + (b - a) * t;
}

/**
 * Generates paired Albedo + Bump + Roughness CanvasTextures in a single pixel pass.
 * `pixelFn(u, v)` writes `{ r, g, b, h, rough }` into `out` (each in [0, 1]).
 */
function buildPbrTriple(size, repeatX, repeatY, pixelFn) {
  const cAlb = document.createElement('canvas');
  const cBmp = document.createElement('canvas');
  const cRgh = document.createElement('canvas');
  cAlb.width = cBmp.width = cRgh.width = size;
  cAlb.height = cBmp.height = cRgh.height = size;

  const ctxAlb = cAlb.getContext('2d');
  const ctxBmp = cBmp.getContext('2d');
  const ctxRgh = cRgh.getContext('2d');

  const imgAlb = ctxAlb.createImageData(size, size);
  const imgBmp = ctxBmp.createImageData(size, size);
  const imgRgh = ctxRgh.createImageData(size, size);

  const dAlb = imgAlb.data;
  const dBmp = imgBmp.data;
  const dRgh = imgRgh.data;

  const out = { r: 0, g: 0, b: 0, h: 0.5, rough: 0.85 };
  const inv = 1 / size;

  let idx = 0;
  for (let y = 0; y < size; y++) {
    const v = y * inv;
    for (let x = 0; x < size; x++) {
      const u = x * inv;
      pixelFn(u, v, out);

      dAlb[idx] = clampByte(out.r * 255);
      dAlb[idx + 1] = clampByte(out.g * 255);
      dAlb[idx + 2] = clampByte(out.b * 255);
      dAlb[idx + 3] = 255;

      const hb = clampByte(out.h * 255);
      dBmp[idx] = hb;
      dBmp[idx + 1] = hb;
      dBmp[idx + 2] = hb;
      dBmp[idx + 3] = 255;

      const rb = clampByte(out.rough * 255);
      dRgh[idx] = rb;
      dRgh[idx + 1] = rb;
      dRgh[idx + 2] = rb;
      dRgh[idx + 3] = 255;

      idx += 4;
    }
  }

  ctxAlb.putImageData(imgAlb, 0, 0);
  ctxBmp.putImageData(imgBmp, 0, 0);
  ctxRgh.putImageData(imgRgh, 0, 0);

  const setupTex = (canvas, isColor) => {
    const tex = new THREE.CanvasTexture(canvas);
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(repeatX, repeatY);
    tex.anisotropy = size >= 512 ? 8 : 4;
    if (isColor) tex.colorSpace = THREE.SRGBColorSpace;
    tex.needsUpdate = true;
    return tex;
  };

  return {
    map: setupTex(cAlb, true),
    bumpMap: setupTex(cBmp, false),
    roughnessMap: setupTex(cRgh, false),
  };
}

function createSoftMistTexture() {
  const size = 128;
  const c = document.createElement('canvas');
  c.width = c.height = size;
  const ctx = c.getContext('2d');
  const g = ctx.createRadialGradient(size * 0.5, size * 0.5, 4, size * 0.5, size * 0.5, size * 0.48);
  g.addColorStop(0, 'rgba(255, 255, 255, 0.88)');
  g.addColorStop(0.42, 'rgba(245, 248, 255, 0.46)');
  g.addColorStop(0.76, 'rgba(232, 240, 255, 0.14)');
  g.addColorStop(1, 'rgba(232, 240, 255, 0.0)');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, size, size);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function buildMaterialSet(quality) {
  const isEpic = quality !== 'balanced';
  const groundSize = isEpic ? 512 : 256;
  const propSize = isEpic ? 256 : 128;

  // 1. FOREST: Mossy woodland floor, rich damp humus loam & fallen pine needles
  // Note: Terrain ground materials use vertexColors: true, so albedo stays bright & rich
  // around mid-high luminance to multiply cleanly with altitude/slope vertex tinting.
  const forestMaps = buildPbrTriple(groundSize, 2.2, 2.2, (u, v, out) => {
    const macro = tileFbm(u, v, 6, 4, 11);
    const detail = tileFbm(u, v, 24, 3, 29);
    const needles = tileNoise((u + v) % 1, (v - u + 1) % 1, 48, 43);
    const mossMask = Math.max(0, Math.min(1, (macro - 0.36) * 2.4));

    // Damp loam vs lush emerald moss + warm pine-needle flecks
    let r = lerp(0.54, 0.48, mossMask) + (detail - 0.5) * 0.16;
    let g = lerp(0.46, 0.78, mossMask) + (detail - 0.5) * 0.18;
    let b = lerp(0.34, 0.42, mossMask) + (detail - 0.5) * 0.10;
    if (needles > 0.72) {
      const k = (needles - 0.72) * 2.2;
      r = lerp(r, 0.72, k * 0.55);
      g = lerp(g, 0.54, k * 0.55);
      b = lerp(b, 0.30, k * 0.55);
    }
    out.r = r;
    out.g = g;
    out.b = b;
    out.h = Math.max(0, Math.min(1, mossMask * 0.45 + detail * 0.4 + needles * 0.15));
    out.rough = lerp(0.76, 0.95, mossMask * 0.7 + detail * 0.3);
  });

  // 2. HILLS: Stratified terracotta clay quarry, ochre ledges & pebble grit
  const hillsMaps = buildPbrTriple(groundSize, 2.2, 2.2, (u, v, out) => {
    const warp = tileFbm(u, v, 6, 3, 61) * 0.18;
    const strata = Math.sin((v + warp) * Math.PI * 12) * 0.5 + 0.5;
    const grit = tileFbm(u, v, 24, 3, 79);
    const crack = tileRidged(u, v, 10, 3, 97);
    const fissure = crack > 0.82 ? (crack - 0.82) * 4.5 : 0;

    out.r = lerp(0.84, 1.0, strata) * (0.86 + grit * 0.24) - fissure * 0.32;
    out.g = lerp(0.56, 0.74, strata) * (0.84 + grit * 0.24) - fissure * 0.26;
    out.b = lerp(0.42, 0.54, strata) * (0.82 + grit * 0.22) - fissure * 0.20;
    out.h = Math.max(0, Math.min(1, strata * 0.42 + grit * 0.38 - fissure * 0.45 + 0.2));
    out.rough = Math.min(0.98, 0.80 + grit * 0.16 + fissure * 0.08);
  });

  // 3. PASTURE: Lush highland meadow turf with fine anisotropic grass blades & clover flecks
  const pastureMaps = buildPbrTriple(groundSize, 2.5, 2.5, (u, v, out) => {
    const patch = tileFbm(u, v, 6, 3, 113);
    const blades = tileNoise(u, (v + patch * 0.12) % 1, 48, 127);
    const micro = tileNoise(u, v, 32, 139);
    const clover = micro > 0.84 ? (micro - 0.84) * 4.2 : 0;

    out.r = lerp(0.60, 0.80, patch) + (blades - 0.5) * 0.14 + clover * 0.22;
    out.g = lerp(0.82, 0.98, patch) + (blades - 0.5) * 0.14 + clover * 0.16;
    out.b = lerp(0.42, 0.54, patch) + (blades - 0.5) * 0.09 + clover * 0.18;
    out.h = Math.max(0, Math.min(1, 0.32 + blades * 0.45 + patch * 0.23));
    out.rough = 0.82 + (1 - blades) * 0.14;
  });

  // 4. FIELDS: Plowed dark-loam agricultural furrows with sunlit golden stubble crests
  const fieldsMaps = buildPbrTriple(groundSize, 2.6, 2.6, (u, v, out) => {
    const warp = tileFbm(u, v, 4, 2, 151) * 0.045;
    const furrowPhase = (u + v * 0.25 + warp) * Math.PI * 24;
    const ridge = Math.sin(furrowPhase) * 0.5 + 0.5;
    const sharpRidge = Math.pow(ridge, 0.78);
    const soil = tileFbm(u, v, 20, 3, 167);
    const chaff = tileNoise(u, v, 48, 179);

    // Rich dark soil in furrow troughs, golden loam + straw stubble on crests
    out.r = lerp(0.48, 0.95, sharpRidge) * (0.86 + soil * 0.22) + (chaff > 0.82 ? 0.12 : 0);
    out.g = lerp(0.38, 0.82, sharpRidge) * (0.85 + soil * 0.22) + (chaff > 0.82 ? 0.10 : 0);
    out.b = lerp(0.24, 0.48, sharpRidge) * (0.84 + soil * 0.20);
    out.h = Math.max(0, Math.min(1, sharpRidge * 0.72 + soil * 0.22 + chaff * 0.06));
    out.rough = lerp(0.80, 0.95, 1 - sharpRidge * 0.45);
  });

  // 5. MOUNTAINS: Fractured alpine granite, slate strata clefts & sparkling mineral mica
  const mountainsMaps = buildPbrTriple(groundSize, 2.4, 2.4, (u, v, out) => {
    const ridged = tileRidged(u, v, 8, 4, 193);
    const micro = tileFbm(u, v, 24, 3, 211);
    const strata = Math.sin((v * 8 + ridged * 1.4) * Math.PI) * 0.5 + 0.5;
    const mica = tileNoise(u, v, 64, 223);
    const glint = mica > 0.91 ? 1.0 : 0.0;

    const shade = 0.50 + ridged * 0.38 + strata * 0.12 + (micro - 0.5) * 0.14;
    out.r = shade * 0.94 + glint * 0.22;
    out.g = shade * 0.97 + glint * 0.24;
    out.b = shade * 1.04 + glint * 0.28;
    out.h = Math.max(0, Math.min(1, ridged * 0.65 + micro * 0.25 + strata * 0.10));
    out.rough = glint > 0.5 ? 0.32 : Math.min(0.96, 0.76 + (1 - ridged) * 0.18);
  });

  // 6. DESERT: Wind-carved aeolian sand ripples & fine quartz grain shimmer
  const desertMaps = buildPbrTriple(groundSize, 2.6, 2.6, (u, v, out) => {
    const warp = tileFbm(u, v, 4, 3, 241) * 0.24;
    const ripple = Math.sin((u * 14 + v * 4 + warp * 5.0) * Math.PI * 2) * 0.5 + 0.5;
    const asym = Math.pow(ripple, 1.35);
    const grain = tileNoise(u, v, 64, 257);
    const shimmer = grain > 0.92 ? 1.0 : 0.0;

    out.r = lerp(0.84, 1.0, asym) + (grain - 0.5) * 0.06;
    out.g = lerp(0.70, 0.89, asym) + (grain - 0.5) * 0.05;
    out.b = lerp(0.46, 0.64, asym) + (grain - 0.5) * 0.04;
    out.h = Math.max(0, Math.min(1, asym * 0.78 + grain * 0.22));
    out.rough = shimmer > 0.5 ? 0.40 : lerp(0.84, 0.68, asym);
  });

  // 7. COASTAL CLIFF: Stratified basalt/limestone rock skirt dipping into the sea
  const cliffMaps = buildPbrTriple(groundSize, 3.0, 1.2, (u, v, out) => {
    const strata = Math.sin((v * 7 + tileFbm(u, v, 6, 3, 271) * 0.9) * Math.PI * 2) * 0.5 + 0.5;
    const cracks = tileRidged(u, v, 10, 3, 283);
    const grit = tileFbm(u, v, 24, 2, 293);
    const base = 0.28 + strata * 0.16 + grit * 0.14 - (cracks > 0.78 ? 0.16 : 0);

    out.r = base * 1.12;
    out.g = base * 1.00;
    out.b = base * 0.88;
    out.h = Math.max(0, Math.min(1, strata * 0.45 + grit * 0.35 + (1 - cracks) * 0.20));
    out.rough = 0.86 + (1 - strata) * 0.10;
  });

  // 8. BARK: Deeply furrowed coniferous & oak tree bark
  const barkMaps = buildPbrTriple(propSize, 1.5, 2.2, (u, v, out) => {
    const furrow = tileRidged((u * 2.0) % 1, v, 10, 3, 311);
    const fine = tileFbm(u, v, 20, 2, 317);
    const shade = 0.24 + furrow * 0.26 + fine * 0.12;
    out.r = shade * 1.15;
    out.g = shade * 0.82;
    out.b = shade * 0.54;
    out.h = Math.max(0, Math.min(1, furrow * 0.75 + fine * 0.25));
    out.rough = 0.92;
  });

  // 9. WOOD: Seasoned timber grain for scaffolding, windmills, barns, fences
  const woodMaps = buildPbrTriple(propSize, 1.5, 1.5, (u, v, out) => {
    const ring = Math.sin((u * 12 + tileFbm(u, v, 6, 2, 331) * 1.6) * Math.PI * 2) * 0.5 + 0.5;
    const fiber = tileNoise(u, v, 32, 337);
    out.r = lerp(0.46, 0.68, ring) + (fiber - 0.5) * 0.08;
    out.g = lerp(0.30, 0.48, ring) + (fiber - 0.5) * 0.06;
    out.b = lerp(0.16, 0.28, ring) + (fiber - 0.5) * 0.04;
    out.h = Math.max(0, Math.min(1, ring * 0.6 + fiber * 0.4));
    out.rough = 0.82 + (1 - ring) * 0.12;
  });

  // 10. STONE MASONRY: Fieldstone blocks with recessed mortar for walls, kilns, towers & ruins
  const stoneMaps = buildPbrTriple(propSize, 2.0, 2.0, (u, v, out) => {
    const rows = 8;
    const cols = 4;
    const row = Math.floor(v * rows);
    const shift = (row % 2) * 0.5;
    const fx = (u * cols + shift) % 1;
    const fy = (v * rows) % 1;
    const mortar = fx < 0.08 || fx > 0.92 || fy < 0.11 || fy > 0.89 ? 1.0 : 0.0;
    const blockTint = hash2Periodic(Math.floor(u * cols + shift), row, cols, 353);
    const grain = tileFbm(u, v, 16, 3, 359);

    const s = mortar > 0.5 ? 0.34 : 0.52 + blockTint * 0.24 + (grain - 0.5) * 0.14;
    out.r = s * 1.04;
    out.g = s * 1.00;
    out.b = s * 0.93;
    out.h = mortar > 0.5 ? 0.15 : 0.62 + grain * 0.32;
    out.rough = mortar > 0.5 ? 0.96 : 0.82 + grain * 0.12;
  });

  // 11. THATCH / ROOF SHINGLES: Golden layered straw & shingle texture
  const thatchMaps = buildPbrTriple(propSize, 2.0, 2.0, (u, v, out) => {
    const layer = (v * 10) % 1;
    const strand = tileNoise(u, v, 40, 373);
    const shade = 0.58 + layer * 0.22 + (strand - 0.5) * 0.16;
    out.r = shade * 1.05;
    out.g = shade * 0.84;
    out.b = shade * 0.46;
    out.h = Math.max(0, Math.min(1, layer * 0.55 + strand * 0.45));
    out.rough = 0.90;
  });

  // 12. ALPINE SNOW: Wind-sculpted snowpack with soft crystalline sparkle
  const snowMaps = buildPbrTriple(propSize, 2.0, 2.0, (u, v, out) => {
    const drift = tileFbm(u, v, 6, 3, 389);
    const sparkle = tileNoise(u, v, 48, 397);
    const glint = sparkle > 0.90 ? 1.0 : 0.0;
    out.r = 0.88 + drift * 0.11;
    out.g = 0.92 + drift * 0.08;
    out.b = 0.97 + drift * 0.03;
    out.h = Math.max(0, Math.min(1, drift * 0.8 + sparkle * 0.2));
    out.rough = glint > 0.5 ? 0.28 : 0.64 + (1 - drift) * 0.16;
  });

  const makeGroundMat = (maps, bumpScale) =>
    new THREE.MeshStandardMaterial({
      map: maps.map,
      bumpMap: maps.bumpMap,
      bumpScale,
      roughnessMap: maps.roughnessMap,
      roughness: 1.0,
      metalness: 0.04,
      vertexColors: true,
    });

  return {
    quality,
    ground: {
      forest: makeGroundMat(forestMaps, 0.095),
      hills: makeGroundMat(hillsMaps, 0.125),
      pasture: makeGroundMat(pastureMaps, 0.075),
      fields: makeGroundMat(fieldsMaps, 0.145),
      mountains: makeGroundMat(mountainsMaps, 0.155),
      desert: makeGroundMat(desertMaps, 0.115),
    },
    cliff: new THREE.MeshStandardMaterial({
      map: cliffMaps.map,
      bumpMap: cliffMaps.bumpMap,
      bumpScale: 0.16,
      roughnessMap: cliffMaps.roughnessMap,
      roughness: 1.0,
      metalness: 0.06,
      vertexColors: true,
    }),
    bark: new THREE.MeshStandardMaterial({
      map: barkMaps.map,
      bumpMap: barkMaps.bumpMap,
      bumpScale: 0.11,
      roughnessMap: barkMaps.roughnessMap,
      roughness: 0.95,
      metalness: 0.02,
    }),
    wood: new THREE.MeshStandardMaterial({
      map: woodMaps.map,
      bumpMap: woodMaps.bumpMap,
      bumpScale: 0.08,
      roughnessMap: woodMaps.roughnessMap,
      roughness: 0.88,
      metalness: 0.03,
    }),
    stone: new THREE.MeshStandardMaterial({
      map: stoneMaps.map,
      bumpMap: stoneMaps.bumpMap,
      bumpScale: 0.13,
      roughnessMap: stoneMaps.roughnessMap,
      roughness: 0.92,
      metalness: 0.05,
    }),
    sandstone: new THREE.MeshStandardMaterial({
      color: '#e5c694',
      map: stoneMaps.map,
      bumpMap: stoneMaps.bumpMap,
      bumpScale: 0.11,
      roughnessMap: stoneMaps.roughnessMap,
      roughness: 0.90,
      metalness: 0.03,
    }),
    kilnBrick: new THREE.MeshStandardMaterial({
      color: '#cf6b46',
      map: stoneMaps.map,
      bumpMap: stoneMaps.bumpMap,
      bumpScale: 0.10,
      roughnessMap: stoneMaps.roughnessMap,
      roughness: 0.88,
      metalness: 0.04,
    }),
    thatch: new THREE.MeshStandardMaterial({
      map: thatchMaps.map,
      bumpMap: thatchMaps.bumpMap,
      bumpScale: 0.09,
      roughnessMap: thatchMaps.roughnessMap,
      roughness: 0.92,
      metalness: 0.02,
    }),
    snow: new THREE.MeshStandardMaterial({
      map: snowMaps.map,
      bumpMap: snowMaps.bumpMap,
      bumpScale: 0.06,
      roughnessMap: snowMaps.roughnessMap,
      roughness: 0.72,
      metalness: 0.04,
    }),
    rockDark: new THREE.MeshStandardMaterial({
      color: '#6b7587',
      map: mountainsMaps.map,
      bumpMap: mountainsMaps.bumpMap,
      bumpScale: 0.15,
      roughnessMap: mountainsMaps.roughnessMap,
      roughness: 0.94,
      metalness: 0.08,
    }),
    rockClay: new THREE.MeshStandardMaterial({
      color: '#bd5a38',
      map: hillsMaps.map,
      bumpMap: hillsMaps.bumpMap,
      bumpScale: 0.13,
      roughnessMap: hillsMaps.roughnessMap,
      roughness: 0.90,
      metalness: 0.04,
    }),
    oreCrystal: new THREE.MeshStandardMaterial({
      color: '#7ed4ff',
      emissive: '#2c82c9',
      emissiveIntensity: 0.65,
      roughness: 0.18,
      metalness: 0.78,
    }),
    oreGold: new THREE.MeshStandardMaterial({
      color: '#f2c866',
      emissive: '#996414',
      emissiveIntensity: 0.35,
      roughness: 0.22,
      metalness: 0.84,
    }),
    softMistTex: createSoftMistTexture(),
  };
}

export function getTerrainMaterialSet(quality = 'epic') {
  const key = quality === 'balanced' ? 'balanced' : 'epic';
  if (!_cache.has(key)) {
    _cache.set(key, buildMaterialSet(key));
  }
  return _cache.get(key);
}

export function disposeTerrainMaterialCache() {
  const disposedMats = new Set();
  const disposedTex = new Set();
  const disposeMat = (mat) => {
    if (!mat || disposedMats.has(mat)) return;
    disposedMats.add(mat);
    for (const key of ['map', 'bumpMap', 'roughnessMap', 'emissiveMap']) {
      const tex = mat[key];
      if (tex && !disposedTex.has(tex)) {
        disposedTex.add(tex);
        tex.dispose?.();
      }
    }
    mat.dispose?.();
  };

  for (const set of _cache.values()) {
    if (set.ground) {
      Object.values(set.ground).forEach(disposeMat);
    }
    for (const val of Object.values(set)) {
      if (val?.isMaterial) {
        disposeMat(val);
      } else if (val?.isTexture && !disposedTex.has(val)) {
        disposedTex.add(val);
        val.dispose?.();
      }
    }
  }
  _cache.clear();
}
