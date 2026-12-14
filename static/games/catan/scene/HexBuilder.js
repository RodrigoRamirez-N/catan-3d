/**
 * Realistic 3D Sculpted Diorama Builder for all 6 Catan terrain hexes + floating
 * antique ivory-and-brass number medallions (v2 pure Three.js PBR edition).
 *
 * Each hex combines:
 *  - A custom subdivided radial hexagonal Heightfield Mesh (rings=7 epic / 4 balanced)
 *    with exact flush perimeter alignment, terrain-specific 3D relief, and smooth
 *    altitude/slope vertex colors modulated by procedural PBR maps (TerrainMaterials.js).
 *  - A stratified tapered coastal rock cliff skirt dipping cleanly into the ocean.
 *  - Rich multi-part realistic 3D terrain props planted directly onto the heightfield
 *    while preserving an unobstructed central basin (r <= 0.62) for the Number Medallion.
 */
import * as THREE from 'three';
import { getTerrainMaterialSet } from './TerrainMaterials.js';

const NUMBER_PIPS = {
  2: 1, 3: 2, 4: 3, 5: 4, 6: 5, 8: 5, 9: 4, 10: 3, 11: 2, 12: 1,
};

const CLIFF_TINT = {
  forest:    new THREE.Color('#6a6254'),
  hills:     new THREE.Color('#8e5842'),
  pasture:   new THREE.Color('#706856'),
  fields:    new THREE.Color('#826c4c'),
  mountains: new THREE.Color('#5a6270'),
  desert:    new THREE.Color('#a4845a'),
};

function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function clamp01(v) {
  return v < 0 ? 0 : v > 1 ? 1 : v;
}

function smoothstep(edge0, edge1, x) {
  const t = clamp01((x - edge0) / (edge1 - edge0));
  return t * t * (3 - 2 * t);
}

// Fast smooth 2D trigonometric pseudo-noise for deterministic heightfield sculpting
function surfNoise(x, z, seed) {
  const s1 = seed * 0.713;
  const s2 = seed * 1.371;
  const a = Math.sin(x * 1.9 + z * 1.3 + s1) * Math.cos(z * 2.1 - x * 0.9 + s2);
  const b = Math.sin(x * 3.7 - z * 2.8 + s2 * 1.4) * Math.cos(x * 2.4 + z * 3.3 - s1);
  const c = Math.sin(x * 6.5 + z * 5.9 + s1 * 2.1) * 0.5;
  return a * 0.52 + b * 0.32 + c * 0.16;
}

function hexCorner(idx, radius) {
  const rad = ((60 * idx - 30) * Math.PI) / 180;
  return { x: Math.cos(rad) * radius, z: Math.sin(rad) * radius };
}

// Normalized hex radius factor: 0 at center, 1.0 on exact outer pointy-hex perimeter
function hexPerimeterFraction(x, z, hexRadius) {
  const apothem = hexRadius * Math.cos(Math.PI / 6);
  let maxDot = 0;
  for (let i = 0; i < 3; i++) {
    const rad = (i * 60 * Math.PI) / 180;
    const d = Math.abs(x * Math.cos(rad) + z * Math.sin(rad));
    if (d > maxDot) maxDot = d;
  }
  return maxDot / apothem;
}

/**
 * Builds a subdivided radial hexagonal heightfield BufferGeometry with +Y upward winding,
 * seamless planar UVs, vertex colors, and outward computed normals.
 */
function createSculptedHexTopGeometry(hexRadius, rings, baseTopY, heightOffsetFn, colorFn) {
  const positions = [];
  const uvs = [];
  const colors = [];
  const indices = [];

  const ringStart = [0];
  const tmpColor = new THREE.Color();

  const pushVertex = (x, z, ringFrac) => {
    const r = Math.hypot(x, z);
    const dy = heightOffsetFn(x, z, r, ringFrac);
    const y = baseTopY + dy;
    positions.push(x, y, z);
    uvs.push(x / (hexRadius * 1.45) + 0.5, z / (hexRadius * 1.45) + 0.5);
    colorFn(x, z, r, dy, ringFrac, tmpColor);
    colors.push(tmpColor.r, tmpColor.g, tmpColor.b);
  };

  // Ring 0: center
  pushVertex(0, 0, 0);

  // Rings 1..rings
  const corners = [];
  for (let s = 0; s < 6; s++) corners.push(hexCorner(s, hexRadius));

  for (let k = 1; k <= rings; k++) {
    ringStart.push(positions.length / 3);
    const frac = k / rings;
    for (let s = 0; s < 6; s++) {
      const c0 = corners[s];
      const c1 = corners[(s + 1) % 6];
      for (let j = 0; j < k; j++) {
        const t = j / k;
        const x = (c0.x + (c1.x - c0.x) * t) * frac;
        const z = (c0.z + (c1.z - c0.z) * t) * frac;
        pushVertex(x, z, frac);
      }
    }
  }

  // Triangulate ring 0 -> ring 1 (winding: center, next, curr => +Y normal)
  const r1 = ringStart[1];
  for (let s = 0; s < 6; s++) {
    const a = r1 + s;
    const b = r1 + ((s + 1) % 6);
    indices.push(0, b, a);
  }

  // Triangulate ring k-1 -> ring k for k = 2..rings
  for (let k = 2; k <= rings; k++) {
    const prevStart = ringStart[k - 1];
    const currStart = ringStart[k];
    const prevCount = 6 * (k - 1);
    const currCount = 6 * k;

    for (let s = 0; s < 6; s++) {
      const prevBase = s * (k - 1);
      const currBase = s * k;
      for (let j = 0; j < k; j++) {
        const iCurr0 = currStart + ((currBase + j) % currCount);
        const iCurr1 = currStart + ((currBase + j + 1) % currCount);
        const iPrev0 = prevStart + ((prevBase + Math.min(j, k - 1)) % prevCount);
        indices.push(iPrev0, iCurr1, iCurr0);

        if (j < k - 1) {
          const iPrev1 = prevStart + ((prevBase + j + 1) % prevCount);
          indices.push(iPrev0, iPrev1, iCurr1);
        }
      }
    }
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geo.setIndex(indices);
  geo.computeVertexNormals();
  return geo;
}

/**
 * Builds a multi-band stratified coastal cliff skirt descending from the outer hex rim
 * cleanly below the ocean surface, with craggy micro-relief and wet sea-level darkening.
 */
function createSculptedCliffSkirt(hexRadius, topY, terrain, seed, isEpic) {
  const segsPerSide = isEpic ? 5 : 3;
  const totalPerRing = 6 * segsPerSide;
  const bands = [
    { y: topY,        rScale: 1.000, jag: 0.000, shade: 1.05, wet: 0.00 },
    { y: topY - 0.07, rScale: 1.022, jag: 0.014, shade: 0.96, wet: 0.00 },
    { y: 0.14,        rScale: 1.045, jag: 0.032, shade: 0.80, wet: 0.15 },
    { y: -0.08,       rScale: 1.068, jag: 0.024, shade: 0.54, wet: 0.55 },
    { y: -0.44,       rScale: 1.095, jag: 0.010, shade: 0.34, wet: 0.85 },
  ];

  const corners = [];
  for (let s = 0; s < 6; s++) corners.push(hexCorner(s, hexRadius));

  const baseTint = CLIFF_TINT[terrain] || CLIFF_TINT.desert;
  const wetColor = new THREE.Color('#213d4d');
  const tmpColor = new THREE.Color();

  const positions = [];
  const uvs = [];
  const colors = [];
  const indices = [];

  for (let b = 0; b < bands.length; b++) {
    const band = bands[b];
    const vCoord = b / (bands.length - 1);
    for (let i = 0; i <= totalPerRing; i++) {
      const wrapI = i % totalPerRing;
      const side = Math.floor(wrapI / segsPerSide);
      const t = (wrapI % segsPerSide) / segsPerSide;
      const c0 = corners[side];
      const c1 = corners[(side + 1) % 6];
      const bx = c0.x + (c1.x - c0.x) * t;
      const bz = c0.z + (c1.z - c0.z) * t;
      const crag = band.jag > 0 ? surfNoise(bx * 1.9, bz * 1.9 + b * 2.1, seed + 17) * band.jag : 0;
      const sc = band.rScale + crag;

      positions.push(bx * sc, band.y, bz * sc);
      uvs.push((i / totalPerRing) * 3.0, vCoord);

      tmpColor.copy(baseTint).multiplyScalar(band.shade);
      if (band.wet > 0) tmpColor.lerp(wetColor, band.wet * 0.45);
      colors.push(tmpColor.r, tmpColor.g, tmpColor.b);
    }
  }

  const stride = totalPerRing + 1;
  for (let b = 0; b < bands.length - 1; b++) {
    for (let i = 0; i < totalPerRing; i++) {
      const a = b * stride + i;
      const aNext = a + 1;
      const c = (b + 1) * stride + i;
      const cNext = c + 1;
      // Outward facing normal along hex perimeter
      indices.push(a, aNext, cNext);
      indices.push(a, cNext, c);
    }
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geo.setIndex(indices);
  geo.computeVertexNormals();
  return geo;
}

// ---------------------------------------------------------------------------
// Terrain Heightfield & Altitude/Slope Vertex-Color Definitions
// ---------------------------------------------------------------------------
function makeTerrainProfile(terrain, hexRadius, seed) {
  // Every profile guarantees dy === 0 on the outer perimeter (ringFrac >= 0.96)
  // and dy === 0 inside the central medallion basin (r <= 0.56).
  const reliefMask = (x, z, r, ringFrac) => {
    const centerClear = smoothstep(0.56, 0.96, r);
    const edgePin = 1.0 - smoothstep(0.84, 0.995, ringFrac);
    return centerClear * edgePin;
  };

  if (terrain === 'forest') {
    const springAngle = ((seed % 6) * Math.PI) / 3 + 0.35;
    const springX = Math.cos(springAngle) * (hexRadius * 0.56);
    const springZ = Math.sin(springAngle) * (hexRadius * 0.56);
    return {
      springX,
      springZ,
      springAngle,
      heightOffset(x, z, r, ringFrac) {
        const m = reliefMask(x, z, r, ringFrac);
        if (m <= 0.0001) return 0;
        const n = surfNoise(x * 0.72, z * 0.72, seed);
        const distSpring = Math.hypot(x - springX, z - springZ);
        const springDip = smoothstep(0.56, 0.16, distSpring) * 0.18;
        return m * (0.14 + n * 0.13 - springDip);
      },
      color(x, z, r, dy, ringFrac, out) {
        const moss = clamp01((dy + 0.04) * 3.2);
        out.setRGB(
          0.32 + moss * 0.12,
          0.48 + moss * 0.24,
          0.26 + moss * 0.08
        );
        if (dy < 0.0) {
          out.lerp(new THREE.Color('#27423a'), clamp01((-dy) * 9));
        }
        if (ringFrac > 0.88) out.multiplyScalar(0.92);
      },
    };
  }

  if (terrain === 'hills') {
    return {
      heightOffset(x, z, r, ringFrac) {
        const m = reliefMask(x, z, r, ringFrac);
        if (m <= 0.0001) return 0;
        const raw = 0.52 + surfNoise(x * 0.78, z * 0.78, seed) * 0.48;
        // Softly quantized quarry terraces
        const terraced = Math.floor(raw * 3.2) / 3.2 + smoothstep(0.25, 0.75, (raw * 3.2) % 1) / 3.2;
        return m * (0.08 + terraced * 0.30);
      },
      color(x, z, r, dy, ringFrac, out) {
        const elev = clamp01(dy / 0.34);
        // Deep sienna in quarry pit -> sunlit warm terracotta ochre on upper benches
        out.setRGB(
          0.74 + elev * 0.26,
          0.44 + elev * 0.22,
          0.29 + elev * 0.14
        );
        if (ringFrac > 0.88) out.multiplyScalar(0.90);
      },
    };
  }

  if (terrain === 'pasture') {
    return {
      heightOffset(x, z, r, ringFrac) {
        const m = reliefMask(x, z, r, ringFrac);
        if (m <= 0.0001) return 0;
        const knoll = Math.sin(x * 1.15 + seed) * Math.cos(z * 1.15 - seed * 0.5) * 0.5 + 0.5;
        const gentle = surfNoise(x * 0.65, z * 0.65, seed + 5) * 0.06;
        return m * (0.06 + knoll * 0.14 + gentle);
      },
      color(x, z, r, dy, ringFrac, out) {
        const sun = clamp01(dy / 0.20);
        // Lush highland emerald valleys -> golden-lime sunlit knolls
        out.setRGB(
          0.44 + sun * 0.24,
          0.66 + sun * 0.22,
          0.27 + sun * 0.09
        );
        // Subtle meadow trail near clearing
        const pathRing = Math.abs(r - 0.82);
        if (pathRing < 0.14) {
          out.lerp(new THREE.Color('#9c8958'), (1 - pathRing / 0.14) * 0.35);
        }
      },
    };
  }

  if (terrain === 'fields') {
    return {
      heightOffset(x, z, r, ringFrac) {
        const m = reliefMask(x, z, r, ringFrac);
        if (m <= 0.0001) return 0;
        const swell = 0.5 + 0.5 * Math.sin(x * 0.95 + z * 0.65 + seed);
        const microFurrow = Math.sin((x * 5.2 + z * 1.4)) * 0.014;
        return m * (0.04 + swell * 0.11 + microFurrow);
      },
      color(x, z, r, dy, ringFrac, out) {
        const elev = clamp01(dy / 0.16);
        // Rich dark agricultural loam -> warm sunlit golden wheat soil
        out.setRGB(
          0.74 + elev * 0.22,
          0.58 + elev * 0.20,
          0.28 + elev * 0.09
        );
        if (ringFrac > 0.88) out.multiplyScalar(0.92);
      },
    };
  }

  if (terrain === 'mountains') {
    return {
      heightOffset(x, z, r, ringFrac) {
        const m = reliefMask(x, z, r, ringFrac);
        if (m <= 0.0001) return 0;
        const n1 = surfNoise(x * 0.92, z * 0.92, seed);
        const ridge = 1.0 - Math.abs(Math.sin(x * 1.45 - z * 1.15 + seed));
        return m * (0.12 + ridge * 0.28 + n1 * 0.14);
      },
      color(x, z, r, dy, ringFrac, out) {
        const elev = clamp01(dy / 0.42);
        // Dark alpine basalt base -> weathered granite -> pale snowy frost high ridges
        if (elev < 0.65) {
          const t = elev / 0.65;
          out.setRGB(0.36 + t * 0.22, 0.40 + t * 0.23, 0.48 + t * 0.24);
        } else {
          const t = (elev - 0.65) / 0.35;
          out.setRGB(0.58 + t * 0.34, 0.63 + t * 0.31, 0.72 + t * 0.25);
        }
      },
    };
  }

  // DESERT: Wind-sculpted sinuous S-curve sand dunes + oasis hollow on one quadrant
  const oasisAngle = ((seed % 6) * Math.PI) / 3 + 0.5;
  const oasisCenterX = Math.cos(oasisAngle) * (hexRadius * 0.56);
  const oasisCenterZ = Math.sin(oasisAngle) * (hexRadius * 0.56);
  return {
    oasisCenterX,
    oasisCenterZ,
    oasisAngle,
    heightOffset(x, z, r, ringFrac) {
      const m = reliefMask(x, z, r, ringFrac);
      if (m <= 0.0001) return 0;
      const distOasis = Math.hypot(x - oasisCenterX, z - oasisCenterZ);
      const oasisDip = smoothstep(0.62, 0.18, distOasis) * 0.16;
      const warp = Math.sin(z * 1.35 + seed) * 0.55;
      const duneWave = 1.0 - Math.abs(Math.sin((x * 1.65 + warp) * 1.35 + seed));
      const duneH = Math.pow(duneWave, 1.35) * 0.34;
      return m * (duneH - oasisDip);
    },
    color(x, z, r, dy, ringFrac, out) {
      const distOasis = Math.hypot(x - oasisCenterX, z - oasisCenterZ);
      const dune = clamp01((dy + 0.06) / 0.36);
      // Burnt amber shadow troughs -> warm sunlit Sahara gold crests
      out.setRGB(
        0.72 + dune * 0.26,
        0.54 + dune * 0.26,
        0.30 + dune * 0.18
      );
      if (distOasis < 0.68) {
        const wet = smoothstep(0.68, 0.28, distOasis);
        out.lerp(new THREE.Color('#6b7b52'), wet * 0.45);
      }
    },
  };
}

// ---------------------------------------------------------------------------
// Ivory-and-Brass Number Medallion Texture
// ---------------------------------------------------------------------------
function createNumberTokenTexture(number) {
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 256;
  const ctx = canvas.getContext('2d');

  const grad = ctx.createRadialGradient(112, 102, 14, 128, 128, 124);
  grad.addColorStop(0, '#f8eed8');
  grad.addColorStop(0.76, '#e7d2a8');
  grad.addColorStop(1, '#c3a672');
  ctx.fillStyle = grad;
  ctx.beginPath();
  ctx.arc(128, 128, 124, 0, Math.PI * 2);
  ctx.fill();

  ctx.strokeStyle = '#8b6528';
  ctx.lineWidth = 8;
  ctx.beginPath();
  ctx.arc(128, 128, 112, 0, Math.PI * 2);
  ctx.stroke();

  const isHot = number === 6 || number === 8;
  ctx.fillStyle = isHot ? '#b4161e' : '#1b1208';
  ctx.font = `bold ${number >= 10 ? 104 : 114}px Georgia, serif`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(String(number), 128, 116);

  const pips = NUMBER_PIPS[number] || 0;
  const spacing = 22;
  const startX = 128 - ((pips - 1) * spacing) / 2;
  for (let i = 0; i < pips; i++) {
    ctx.beginPath();
    ctx.arc(startX + i * spacing, 192, isHot ? 7.5 : 6.5, 0, Math.PI * 2);
    ctx.fill();
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

const _tokenCache = new Map();
function getTokenTexture(num) {
  if (!_tokenCache.has(num)) {
    _tokenCache.set(num, createNumberTokenTexture(num));
  }
  return _tokenCache.get(num);
}

// ---------------------------------------------------------------------------
// Public Hex Tile Builder
// ---------------------------------------------------------------------------
export function buildHexTile(hexData, worldScale, quality = 'epic') {
  const isEpic = quality !== 'balanced';
  const seed = (hexData.id + 1) * 9187 + (hexData.number || 17) * 131;
  const rng = mulberry32(seed);
  const mats = getTerrainMaterialSet(quality);

  const group = new THREE.Group();
  group.position.set(hexData.x * worldScale, 0, hexData.z * worldScale);
  group.userData = { hexId: hexData.id, terrain: hexData.terrain, number: hexData.number };

  const hexRadius = worldScale * 0.985;
  const topY = 0.37;
  const rings = isEpic ? 7 : 4;
  const profile = makeTerrainProfile(hexData.terrain, hexRadius, seed % 997);

  // Helper returning exact sculpted surface Y at local (x, z)
  const surfaceY = (x, z) => {
    const r = Math.hypot(x, z);
    const rf = clamp01(hexPerimeterFraction(x, z, hexRadius));
    return topY + profile.heightOffset(x, z, r, rf);
  };

  // 1. Stratified Sculpted Coastal Rock Cliff Skirt
  const cliffGeo = createSculptedCliffSkirt(hexRadius, topY, hexData.terrain, seed % 997, isEpic);
  const cliffMesh = new THREE.Mesh(cliffGeo, mats.cliff);
  cliffMesh.receiveShadow = true;
  cliffMesh.castShadow = true;
  group.add(cliffMesh);

  // 2. Sculpted Radial Heightfield Top Mesh with Procedural PBR + Altitude/Slope Vertex Colors
  const topGeo = createSculptedHexTopGeometry(
    hexRadius,
    rings,
    topY,
    profile.heightOffset,
    profile.color
  );
  const groundMat = mats.ground[hexData.terrain] || mats.ground.desert;
  const topMesh = new THREE.Mesh(topGeo, groundMat);
  topMesh.receiveShadow = true;
  topMesh.castShadow = true;
  group.add(topMesh);

  // 3. Production Golden Perimeter Ring (elevated slightly on hex rim, hidden until hex produces!)
  const glowRingMat = new THREE.MeshBasicMaterial({
    color: '#ffd670',
    transparent: true,
    opacity: 0.0,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });
  const glowRingGeo = new THREE.RingGeometry(hexRadius * 0.86, hexRadius * 0.97, 6);
  glowRingGeo.rotateX(-Math.PI / 2);
  glowRingGeo.rotateY(Math.PI / 6);
  const glowRing = new THREE.Mesh(glowRingGeo, glowRingMat);
  glowRing.position.y = topY + 0.075;
  group.add(glowRing);

  // 4. High-Detail Realistic 3D Terrain Props planted onto the sculpted heightfield
  const animatables = [];
  const ctx = { group, topY, hexR: hexRadius, rng, mats, surfaceY, animatables, isEpic, profile };
  if (hexData.terrain === 'forest') {
    _decorateForest(ctx);
  } else if (hexData.terrain === 'hills') {
    _decorateHills(ctx);
  } else if (hexData.terrain === 'pasture') {
    _decoratePasture(ctx);
  } else if (hexData.terrain === 'fields') {
    _decorateFields(ctx);
  } else if (hexData.terrain === 'mountains') {
    _decorateMountains(ctx);
  } else {
    _decorateDesert(ctx);
  }

  // 5. Elevated Ivory-and-Brass Number Medallion (always crisp & unobstructed above basin!)
  let tokenGroup = null;
  let tokenHalo = null;
  let tokenFaceMat = null;
  const baseTokenY = hexData.terrain === 'mountains' ? topY + 0.44 : topY + 0.29;
  if (hexData.number !== null && hexData.number !== undefined) {
    tokenGroup = new THREE.Group();
    tokenGroup.position.set(0, baseTokenY, 0);

    const brassMat = new THREE.MeshStandardMaterial({
      color: '#cfa048',
      roughness: 0.28,
      metalness: 0.80,
    });
    const rim = new THREE.Mesh(new THREE.CylinderGeometry(0.56, 0.59, 0.12, 28), brassMat);
    rim.castShadow = true;
    rim.receiveShadow = true;
    tokenGroup.add(rim);

    tokenFaceMat = new THREE.MeshStandardMaterial({
      map: getTokenTexture(hexData.number),
      roughness: 0.84,
      metalness: 0.0,
      envMapIntensity: 0.20,
      emissive: new THREE.Color('#ffd37a'),
      emissiveIntensity: 0.0,
    });
    const face = new THREE.Mesh(new THREE.CircleGeometry(0.52, 28), tokenFaceMat);
    face.rotation.x = -Math.PI / 2;
    face.position.y = 0.064;
    tokenGroup.add(face);

    const stem = new THREE.Mesh(
      new THREE.CylinderGeometry(0.14, 0.24, baseTokenY - topY, 12),
      brassMat
    );
    stem.position.y = -(baseTokenY - topY) * 0.5;
    tokenGroup.add(stem);

    const haloMat = new THREE.MeshBasicMaterial({
      color: '#ffe082',
      transparent: true,
      opacity: 0.0,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      side: THREE.DoubleSide,
    });
    tokenHalo = new THREE.Mesh(new THREE.RingGeometry(0.57, 0.82, 28), haloMat);
    tokenHalo.rotation.x = -Math.PI / 2;
    tokenHalo.position.y = 0.05;
    tokenGroup.add(tokenHalo);

    group.add(tokenGroup);
  }

  const entry = {
    hexId: hexData.id,
    group,
    topY,
    baseY: 0,
    glowRing,
    tokenGroup,
    tokenHalo,
    tokenFaceMat,
    animatables,
    isRobberBlocked: false,
    setRobberBlocked(blocked) {
      entry.isRobberBlocked = !!blocked;
      if (tokenFaceMat) {
        tokenFaceMat.color.set(blocked ? '#7a7088' : '#ffffff');
      }
      if (tokenGroup) {
        tokenGroup.position.y = baseTokenY + (blocked ? -0.06 : 0);
      }
    },
  };
  return entry;
}

function _ringPoint(angle, minR, maxR, rng) {
  const r = minR + rng() * (maxR - minR);
  return { x: Math.cos(angle) * r, z: Math.sin(angle) * r };
}

// Displaces a geometry's vertices slightly using deterministic noise for organic rocks & crags
function jitterGeo(geo, ampX, ampY, ampZ, seed) {
  const pos = geo.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const y = pos.getY(i);
    const z = pos.getZ(i);
    const n1 = surfNoise(x * 3.1 + y * 2.3, z * 3.1 - y * 1.7, seed);
    const n2 = surfNoise(z * 4.2, x * 4.2 + y * 3.5, seed + 13);
    pos.setXYZ(i, x + n1 * ampX, y + n2 * ampY, z + (n1 - n2) * 0.5 * ampZ);
  }
  geo.computeVertexNormals();
  return geo;
}

// ---------------------------------------------------------------------------
// 1. FOREST — Layered Spruce/Pine + Broadleaf Oaks + Moss Boulders + Spring
// ---------------------------------------------------------------------------
function _decorateForest({ group, hexR, rng, mats, surfaceY, animatables, isEpic, profile }) {
  const pineMats = ['#163f22', '#1f522a', '#296331', '#1b4728'].map(
    (c) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.84, metalness: 0.02 })
  );
  const oakMats = ['#2c6930', '#3d7d34', '#528c38', '#688e33'].map(
    (c) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.80, metalness: 0.02 })
  );

  // Shimmering mossy woodland spring nestled cleanly in the carved hollow
  const sx = profile.springX;
  const sz = profile.springZ;
  const springPool = new THREE.Mesh(
    new THREE.CircleGeometry(0.34, 18),
    new THREE.MeshStandardMaterial({
      color: '#236e7a',
      emissive: '#0a2f38',
      emissiveIntensity: 0.18,
      roughness: 0.12,
      metalness: 0.28,
      transparent: true,
      opacity: 0.88,
    })
  );
  springPool.rotation.x = -Math.PI / 2;
  springPool.scale.set(1.25, 0.82, 1);
  springPool.position.set(sx, surfaceY(sx, sz) + 0.045, sz);
  group.add(springPool);

  // Moss-draped woodland boulders & fallen timber log
  const mossCapMat = new THREE.MeshStandardMaterial({ color: '#396d34', roughness: 0.92 });
  for (let i = 0; i < 4; i++) {
    const a = (i / 4) * Math.PI * 2 + rng() * 0.6;
    const pt = _ringPoint(a, 0.88, hexR * 0.70, rng);
    const sy = surfaceY(pt.x, pt.z);
    const bGeo = jitterGeo(new THREE.DodecahedronGeometry(0.18 + rng() * 0.11, 1), 0.04, 0.03, 0.04, 41 + i);
    const boulder = new THREE.Mesh(bGeo, mats.stone);
    boulder.scale.set(1.25, 0.68, 1.05);
    boulder.position.set(pt.x, sy + 0.06, pt.z);
    boulder.rotation.y = rng() * Math.PI;
    boulder.castShadow = true;
    boulder.receiveShadow = true;
    group.add(boulder);

    const moss = new THREE.Mesh(new THREE.SphereGeometry(0.14, 7, 5), mossCapMat);
    moss.scale.set(1.2, 0.25, 1.0);
    moss.position.set(pt.x, sy + 0.13, pt.z);
    group.add(moss);
  }

  // Fallen mossy log
  const logPt = _ringPoint(rng() * Math.PI * 2, 0.92, hexR * 0.62, rng);
  const log = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.068, 0.48, 7), mats.bark);
  log.rotation.z = Math.PI / 2;
  log.rotation.y = rng() * Math.PI;
  log.position.set(logPt.x, surfaceY(logPt.x, logPt.z) + 0.05, logPt.z);
  log.castShadow = true;
  group.add(log);

  // Mix of tall multi-tier conifers (spruce/pine) + branching broadleaf oaks
  const treeCount = isEpic ? 14 : 10;
  for (let i = 0; i < treeCount; i++) {
    const baseAngle = (i / treeCount) * Math.PI * 2 + (rng() - 0.5) * 0.26;
    const pt = _ringPoint(baseAngle, 0.90, hexR * 0.75, rng);
    // Keep trees out of the woodland spring water
    if (Math.hypot(pt.x - sx, pt.z - sz) < 0.42) continue;
    const sy = surfaceY(pt.x, pt.z);
    const scale = 0.78 + rng() * 0.52;
    const isOak = i % 4 === 1;

    const tree = new THREE.Group();
    tree.position.set(pt.x, sy - 0.03, pt.z);
    tree.scale.setScalar(scale);

    if (isOak) {
      // Branching broadleaf oak with flared trunk, Y-forks, and clustered organic leaf canopy
      const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.105, 0.42, 7), mats.bark);
      trunk.position.y = 0.20;
      trunk.castShadow = true;
      tree.add(trunk);

      for (let b = 0; b < 3; b++) {
        const ba = (b / 3) * Math.PI * 2 + rng() * 0.6;
        const limb = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.048, 0.24, 5), mats.bark);
        limb.position.set(Math.cos(ba) * 0.08, 0.40, Math.sin(ba) * 0.08);
        limb.rotation.z = -Math.cos(ba) * 0.52;
        limb.rotation.x = Math.sin(ba) * 0.52;
        tree.add(limb);
      }

      const canopyMat = oakMats[Math.floor(rng() * oakMats.length)];
      const puffs = [
        [0, 0.60, 0, 0.28],
        [0.18, 0.52, 0.08, 0.21],
        [-0.17, 0.54, 0.11, 0.22],
        [0.05, 0.51, -0.18, 0.20],
        [-0.08, 0.69, -0.05, 0.19],
      ];
      for (const [cx, cy, cz, cr] of puffs) {
        const boughGeo = jitterGeo(new THREE.IcosahedronGeometry(cr, 1), 0.03, 0.025, 0.03, i * 19 + cr * 100);
        const bough = new THREE.Mesh(boughGeo, canopyMat);
        bough.position.set(cx, cy, cz);
        bough.castShadow = true;
        bough.receiveShadow = true;
        tree.add(bough);
      }
    } else {
      // Tall layered alpine spruce with textured bark trunk & 4 irregular overhanging needle tiers
      const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.095, 0.36, 7), mats.bark);
      trunk.position.y = 0.17;
      trunk.castShadow = true;
      tree.add(trunk);

      const leafMat = pineMats[Math.floor(rng() * pineMats.length)];
      const tiers = 4;
      for (let t = 0; t < tiers; t++) {
        const rBot = 0.36 - t * 0.072;
        const h = 0.34 - t * 0.045;
        const coneGeo = jitterGeo(new THREE.ConeGeometry(rBot, h, 7), 0.025, 0.015, 0.025, i * 29 + t);
        const cone = new THREE.Mesh(coneGeo, leafMat);
        cone.position.y = 0.36 + t * 0.21;
        cone.rotation.y = rng() * Math.PI;
        cone.castShadow = true;
        cone.receiveShadow = true;
        tree.add(cone);
      }
    }

    group.add(tree);
    const phase = rng() * Math.PI * 2;
    const speed = 0.85 + rng() * 0.5;
    animatables.push((elapsed) => {
      tree.rotation.z = Math.sin(elapsed * speed + phase) * 0.022;
      tree.rotation.x = Math.cos(elapsed * speed * 0.7 + phase) * 0.014;
    });
  }
}

// ---------------------------------------------------------------------------
// 2. HILLS — Stratified Clay Quarry Cliffs + Timber Scaffolding + Smoking Brick Kiln
// ---------------------------------------------------------------------------
function _decorateHills({ group, hexR, rng, mats, surfaceY, animatables, isEpic }) {
  // Angular faceted terracotta mesa bluffs & quarry cliff slabs around the stepped terraces
  const cragCount = isEpic ? 6 : 5;
  for (let i = 0; i < cragCount; i++) {
    const a = (i / cragCount) * Math.PI * 2 + rng() * 0.32;
    const pt = _ringPoint(a, 1.06, hexR * 0.72, rng);
    const sy = surfaceY(pt.x, pt.z);
    const h = 0.38 + rng() * 0.34;
    const r = 0.32 + rng() * 0.16;

    const mesa = new THREE.Group();
    mesa.position.set(pt.x, sy - 0.04, pt.z);
    mesa.rotation.y = rng() * Math.PI * 2;

    // Tapered angular sandstone/clay mesa bluff (5-sided crag)
    const baseGeo = jitterGeo(new THREE.CylinderGeometry(r * 0.62, r * 1.12, h * 0.62, 5, 2), 0.055, 0.025, 0.055, 100 + i);
    const baseSlab = new THREE.Mesh(baseGeo, mats.rockClay);
    baseSlab.scale.set(1.25, 1.0, 0.82);
    baseSlab.position.y = h * 0.30;
    baseSlab.castShadow = true;
    baseSlab.receiveShadow = true;
    mesa.add(baseSlab);

    // Flat-topped stratified quarry ledge cap
    const capGeo = jitterGeo(new THREE.CylinderGeometry(r * 0.42, r * 0.66, h * 0.36, 5), 0.035, 0.015, 0.035, 140 + i);
    const capSlab = new THREE.Mesh(capGeo, mats.rockClay);
    capSlab.scale.set(1.18, 1.0, 0.78);
    capSlab.position.set(0.05, h * 0.72, -0.02);
    capSlab.rotation.y = 0.45;
    capSlab.castShadow = true;
    capSlab.receiveShadow = true;
    mesa.add(capSlab);

    // Small talus rock wedge beside the bluff
    const wedge = new THREE.Mesh(
      jitterGeo(new THREE.DodecahedronGeometry(0.11 + rng() * 0.05, 0), 0.02, 0.02, 0.02, 170 + i),
      mats.stone
    );
    wedge.scale.set(1.3, 0.6, 0.9);
    wedge.position.set(-r * 0.65, 0.06, 0.12);
    wedge.castShadow = true;
    mesa.add(wedge);

    group.add(mesa);
  }

  // Hand-built Masonry Brick Kiln with glowing firebox & rising soft smoke wisps
  const kilnA = rng() * Math.PI * 2;
  const kilnPt = _ringPoint(kilnA, 1.10, 1.24, rng);
  const kilnY = surfaceY(kilnPt.x, kilnPt.z);
  const kiln = new THREE.Group();
  kiln.position.set(kilnPt.x, kilnY - 0.02, kilnPt.z);
  kiln.rotation.y = -kilnA + Math.PI * 0.5;

  const basePlinth = new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.36, 0.14, 12), mats.stone);
  basePlinth.position.y = 0.07;
  basePlinth.castShadow = true;
  basePlinth.receiveShadow = true;
  kiln.add(basePlinth);

  const dome = new THREE.Mesh(
    new THREE.SphereGeometry(0.28, 12, 8, 0, Math.PI * 2, 0, Math.PI * 0.58),
    mats.kilnBrick
  );
  dome.position.y = 0.12;
  dome.castShadow = true;
  dome.receiveShadow = true;
  kiln.add(dome);

  const chimney = new THREE.Mesh(new THREE.CylinderGeometry(0.065, 0.095, 0.34, 8), mats.kilnBrick);
  chimney.position.set(0, 0.44, -0.04);
  chimney.castShadow = true;
  kiln.add(chimney);

  const emberMat = new THREE.MeshStandardMaterial({
    color: '#ff9638',
    emissive: '#ff5210',
    emissiveIntensity: 2.3,
    roughness: 0.35,
  });
  const firebox = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.12, 0.10), emberMat);
  firebox.position.set(0, 0.14, 0.25);
  kiln.add(firebox);

  // Soft rising smoke wisps from kiln chimney
  const wisps = [];
  for (let s = 0; s < 4; s++) {
    const smMat = new THREE.SpriteMaterial({
      map: mats.softMistTex,
      color: '#d8d0c8',
      transparent: true,
      opacity: 0.42,
      depthWrite: false,
    });
    const wisp = new THREE.Sprite(smMat);
    wisp.position.set(0, 0.62 + s * 0.18, -0.04);
    wisp.scale.setScalar(0.18 + s * 0.06);
    kiln.add(wisp);
    wisps.push({ sprite: wisp, mat: smMat, offset: s * 0.25 });
  }
  animatables.push((elapsed) => {
    for (const w of wisps) {
      const cycle = (elapsed * 0.34 + w.offset) % 1;
      w.sprite.position.y = 0.60 + cycle * 0.68;
      w.sprite.position.x = Math.sin(elapsed * 1.4 + w.offset * 8) * 0.09 * cycle;
      const sc = 0.14 + cycle * 0.34;
      w.sprite.scale.set(sc, sc, 1);
      w.mat.opacity = Math.sin(cycle * Math.PI) * 0.44;
    }
  });
  group.add(kiln);

  // Timber quarry scaffolding & neatly stacked fired terracotta brick pallets
  const brickMat = new THREE.MeshStandardMaterial({ color: '#c45430', roughness: 0.84 });
  const stackA = kilnA + 1.15;
  const stackPt = _ringPoint(stackA, 0.98, 1.24, rng);
  const stackY = surfaceY(stackPt.x, stackPt.z);

  const scaffold = new THREE.Group();
  scaffold.position.set(stackPt.x, stackY - 0.02, stackPt.z);
  scaffold.rotation.y = rng() * Math.PI;
  for (const px of [-0.18, 0.18]) {
    const post = new THREE.Mesh(new THREE.BoxGeometry(0.036, 0.36, 0.036), mats.wood);
    post.position.set(px, 0.18, -0.08);
    post.castShadow = true;
    scaffold.add(post);
  }
  const deck = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.035, 0.16), mats.wood);
  deck.position.set(0, 0.24, -0.08);
  deck.castShadow = true;
  scaffold.add(deck);

  // Neat 2-tier stack of terracotta bricks in front of scaffold
  for (let row = 0; row < 2; row++) {
    for (let col = 0; col < 3; col++) {
      const b = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.055, 0.065), brickMat);
      b.position.set(-0.12 + col * 0.12, 0.03 + row * 0.058, 0.11);
      b.castShadow = true;
      b.receiveShadow = true;
      scaffold.add(b);
    }
  }
  group.add(scaffold);

  // Dry hardy highland scrub bushes
  const scrubMat = new THREE.MeshStandardMaterial({ color: '#5b6c34', roughness: 0.9 });
  for (let i = 0; i < 4; i++) {
    const pt = _ringPoint(kilnA + 2.3 + i * 1.1, 0.92, hexR * 0.72, rng);
    const bush = new THREE.Mesh(new THREE.DodecahedronGeometry(0.095 + rng() * 0.04, 0), scrubMat);
    bush.scale.set(1.2, 0.72, 1.1);
    bush.position.set(pt.x, surfaceY(pt.x, pt.z) + 0.05, pt.z);
    bush.castShadow = true;
    group.add(bush);
  }
}

// ---------------------------------------------------------------------------
// 3. PASTURE — Dry-Stone Walls, Shepherd's Croft Barn, Wildflowers & Sculpted Sheep
// ---------------------------------------------------------------------------
function _decoratePasture({ group, hexR, rng, mats, surfaceY, animatables, isEpic }) {
  // Dry-stone boundary walls curving neatly along 2 outer meadow sectors
  const wallStart = rng() * Math.PI * 2;
  for (let seg = 0; seg < 6; seg++) {
    const a = wallStart + seg * 0.44;
    if (seg === 3) continue; // open shepherd's gate gap
    const r = hexR * 0.74;
    const x = Math.cos(a) * r;
    const z = Math.sin(a) * r;
    const sy = surfaceY(x, z);
    const wall = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.14, 0.11), mats.stone);
    wall.position.set(x, sy + 0.06, z);
    wall.rotation.y = -a + Math.PI / 2;
    wall.castShadow = true;
    wall.receiveShadow = true;
    group.add(wall);
  }

  // Timber rail fence segment opposite the stone wall
  const fenceStart = wallStart + Math.PI;
  for (let f = 0; f < 4; f++) {
    const a = fenceStart + f * 0.36;
    const r = hexR * 0.72;
    const x = Math.cos(a) * r;
    const z = Math.sin(a) * r;
    const sy = surfaceY(x, z);
    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.028, 0.18, 6), mats.wood);
    post.position.set(x, sy + 0.08, z);
    post.castShadow = true;
    group.add(post);

    if (f < 3) {
      const a2 = fenceStart + (f + 1) * 0.36;
      const mx = (x + Math.cos(a2) * r) * 0.5;
      const mz = (z + Math.sin(a2) * r) * 0.5;
      const msy = surfaceY(mx, mz);
      for (const ry of [0.06, 0.13]) {
        const rail = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.024, 0.024), mats.wood);
        rail.position.set(mx, msy + ry, mz);
        rail.rotation.y = -((a + a2) * 0.5) + Math.PI / 2;
        group.add(rail);
      }
    }
  }

  // Cozy Shepherd's Barn / Croft with stone base, timber door & thatched pitched roof
  const barnA = wallStart + 1.4;
  const barnPt = _ringPoint(barnA, 1.12, 1.28, rng);
  const barnY = surfaceY(barnPt.x, barnPt.z);
  const barn = new THREE.Group();
  barn.position.set(barnPt.x, barnY - 0.02, barnPt.z);
  barn.rotation.y = -barnA + Math.PI * 0.45;

  const walls = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.24, 0.32), mats.stone);
  walls.position.y = 0.12;
  walls.castShadow = true;
  walls.receiveShadow = true;
  barn.add(walls);

  const roof = new THREE.Mesh(new THREE.ConeGeometry(0.35, 0.22, 4), mats.thatch);
  roof.rotation.y = Math.PI / 4;
  roof.scale.set(1.12, 1, 0.88);
  roof.position.y = 0.34;
  roof.castShadow = true;
  barn.add(roof);

  const door = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.15, 0.03), mats.wood);
  door.position.set(0, 0.08, 0.16);
  barn.add(door);
  group.add(barn);

  // Leafy meadow oak/apple trees (2)
  const bushLeafMat = new THREE.MeshStandardMaterial({ color: '#458939', roughness: 0.80 });
  for (let i = 0; i < 2; i++) {
    const pt = _ringPoint(barnA + 2.4 + i * 1.9, 1.05, hexR * 0.72, rng);
    const sy = surfaceY(pt.x, pt.z);
    const tr = new THREE.Group();
    tr.position.set(pt.x, sy - 0.02, pt.z);
    const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.036, 0.055, 0.26, 6), mats.bark);
    trunk.position.y = 0.12;
    trunk.castShadow = true;
    tr.add(trunk);
    for (const [cx, cy, cz, cr] of [[0, 0.34, 0, 0.21], [0.12, 0.28, 0.07, 0.15], [-0.11, 0.30, -0.08, 0.16]]) {
      const crown = new THREE.Mesh(new THREE.IcosahedronGeometry(cr, 1), bushLeafMat);
      crown.position.set(cx, cy, cz);
      crown.castShadow = true;
      tr.add(crown);
    }
    group.add(tr);
  }

  // 5-6 Detailed Multi-Cluster Fluffy Wool Sheep grazing on the meadow
  const woolMat = new THREE.MeshStandardMaterial({ color: '#f8f4e8', roughness: 0.94 });
  const darkFaceMat = new THREE.MeshStandardMaterial({ color: '#2b2520', roughness: 0.86 });
  const sheepCount = isEpic ? 6 : 4;
  for (let i = 0; i < sheepCount; i++) {
    const a = barnA + 0.8 + (i / sheepCount) * Math.PI * 1.85;
    const pt = _ringPoint(a, 0.90, hexR * 0.66, rng);
    const sy = surfaceY(pt.x, pt.z);
    const sheep = new THREE.Group();
    sheep.position.set(pt.x, sy, pt.z);
    sheep.rotation.y = rng() * Math.PI * 2;
    sheep.scale.setScalar(0.85 + rng() * 0.28);

    // 4 slender legs
    for (const [lx, lz] of [[-0.045, -0.05], [0.045, -0.05], [-0.045, 0.055], [0.045, 0.055]]) {
      const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.014, 0.012, 0.09, 5), darkFaceMat);
      leg.position.set(lx, 0.045, lz);
      sheep.add(leg);
    }
    // Fluffy clustered wool fleece
    for (const [wx, wy, wz, wr] of [
      [0, 0.12, 0, 0.095],
      [0.055, 0.125, 0.02, 0.072],
      [-0.055, 0.12, -0.02, 0.074],
      [0, 0.135, -0.06, 0.070],
    ]) {
      const puff = new THREE.Mesh(new THREE.SphereGeometry(wr, 8, 6), woolMat);
      puff.position.set(wx, wy, wz);
      puff.castShadow = true;
      sheep.add(puff);
    }
    // Head + floppy ears
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.052, 7, 6), darkFaceMat);
    head.scale.set(0.85, 0.9, 1.25);
    head.position.set(0, 0.14, 0.125);
    sheep.add(head);
    for (const side of [-1, 1]) {
      const ear = new THREE.Mesh(new THREE.BoxGeometry(0.045, 0.018, 0.024), darkFaceMat);
      ear.position.set(side * 0.05, 0.15, 0.115);
      ear.rotation.z = -side * 0.4;
      sheep.add(ear);
    }

    group.add(sheep);
    const phase = rng() * Math.PI * 2;
    animatables.push((elapsed) => {
      head.position.y = 0.135 + Math.sin(elapsed * 1.8 + phase) * 0.018;
      sheep.position.y = sy + Math.abs(Math.sin(elapsed * 1.1 + phase)) * 0.008;
    });
  }

  // Wildflower clusters (yellow buttercups, white daisies, lavender sprigs)
  const flowerMats = ['#ffe26a', '#fff8ee', '#b594f0'].map(
    (c) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.72 })
  );
  const flowerCount = isEpic ? 18 : 10;
  for (let i = 0; i < flowerCount; i++) {
    const pt = _ringPoint(rng() * Math.PI * 2, 0.85, hexR * 0.75, rng);
    const fl = new THREE.Mesh(
      new THREE.SphereGeometry(0.032, 5, 4),
      flowerMats[i % flowerMats.length]
    );
    fl.position.set(pt.x, surfaceY(pt.x, pt.z) + 0.03, pt.z);
    group.add(fl);
  }
}

// ---------------------------------------------------------------------------
// 4. FIELDS — Instanced Swaying Wheat Field, Hay Bales & Stone/Timber Dutch Windmill
// ---------------------------------------------------------------------------
function _decorateFields({ group, hexR, rng, mats, surfaceY, animatables, isEpic }) {
  // Detailed Stone & Timber Dutch Windmill with rotating lattice canvas sails
  const millAngle = rng() * Math.PI * 2;
  const millPt = _ringPoint(millAngle, 1.14, 1.28, rng);
  const millY = surfaceY(millPt.x, millPt.z);

  const mill = new THREE.Group();
  mill.position.set(millPt.x, millY - 0.02, millPt.z);
  mill.rotation.y = -millAngle + Math.PI * 0.5;

  const plinth = new THREE.Mesh(new THREE.CylinderGeometry(0.27, 0.31, 0.10, 10), mats.stone);
  plinth.position.y = 0.05;
  plinth.castShadow = true;
  mill.add(plinth);

  const tower = new THREE.Mesh(new THREE.CylinderGeometry(0.17, 0.25, 0.62, 10), mats.stone);
  tower.position.y = 0.39;
  tower.castShadow = true;
  tower.receiveShadow = true;
  mill.add(tower);

  // Timber gallery ring
  const gallery = new THREE.Mesh(new THREE.CylinderGeometry(0.23, 0.23, 0.04, 10), mats.wood);
  gallery.position.y = 0.42;
  mill.add(gallery);

  const roof = new THREE.Mesh(new THREE.ConeGeometry(0.22, 0.26, 10), mats.thatch);
  roof.position.y = 0.82;
  roof.castShadow = true;
  mill.add(roof);

  // Rotating 4-sail timber + linen lattice hub
  const hub = new THREE.Group();
  hub.position.set(0, 0.64, 0.19);
  const axle = new THREE.Mesh(new THREE.CylinderGeometry(0.036, 0.036, 0.10, 8), mats.wood);
  axle.rotation.x = Math.PI / 2;
  hub.add(axle);

  const canvasMat = new THREE.MeshStandardMaterial({
    color: '#f8eed4',
    roughness: 0.78,
    side: THREE.DoubleSide,
  });
  for (let b = 0; b < 4; b++) {
    const armGroup = new THREE.Group();
    armGroup.rotation.z = (b * Math.PI) / 2;
    const spar = new THREE.Mesh(new THREE.BoxGeometry(0.026, 0.48, 0.022), mats.wood);
    spar.position.y = 0.24;
    spar.castShadow = true;
    armGroup.add(spar);

    const vane = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.36, 0.008), canvasMat);
    vane.position.set(0.06, 0.27, 0.01);
    vane.rotation.y = 0.18;
    vane.castShadow = true;
    armGroup.add(vane);
    hub.add(armGroup);
  }
  mill.add(hub);
  group.add(mill);

  // Rolled golden hay bales with dark twine bands
  const twineMat = new THREE.MeshStandardMaterial({ color: '#4d371e', roughness: 0.9 });
  for (let i = 0; i < 3; i++) {
    const pt = _ringPoint(millAngle + 1.05 + i * 0.42, 0.96, 1.32, rng);
    const sy = surfaceY(pt.x, pt.z);
    const bale = new THREE.Group();
    bale.position.set(pt.x, sy + 0.095, pt.z);
    bale.rotation.y = rng() * Math.PI;
    const roll = new THREE.Mesh(new THREE.CylinderGeometry(0.105, 0.105, 0.20, 10), mats.thatch);
    roll.rotation.z = Math.PI / 2;
    roll.castShadow = true;
    roll.receiveShadow = true;
    bale.add(roll);
    for (const bx of [-0.055, 0.055]) {
      const band = new THREE.Mesh(new THREE.TorusGeometry(0.106, 0.009, 5, 12), twineMat);
      band.rotation.y = Math.PI / 2;
      band.position.x = bx;
      bale.add(band);
    }
    group.add(bale);
  }

  // Dense swaying golden wheat field via single InstancedMesh (1 draw call!)
  const stalkCount = isEpic ? 175 : 95;
  const stalkGeo = new THREE.ConeGeometry(0.032, 0.34, 4);
  stalkGeo.translate(0, 0.17, 0);
  const stalkMat = new THREE.MeshStandardMaterial({
    color: '#efc54e',
    roughness: 0.78,
    metalness: 0.04,
  });
  const wheatMesh = new THREE.InstancedMesh(stalkGeo, stalkMat, stalkCount);
  wheatMesh.castShadow = false;
  wheatMesh.receiveShadow = true;

  const dummy = new THREE.Object3D();
  const baseData = [];
  const goldColor = new THREE.Color();
  let placed = 0;
  let attempts = 0;
  while (placed < stalkCount && attempts < stalkCount * 4) {
    attempts++;
    const a = rng() * Math.PI * 2;
    const pt = _ringPoint(a, 0.84, hexR * 0.79, rng);
    // Avoid overlapping windmill footprint
    if (Math.hypot(pt.x - millPt.x, pt.z - millPt.z) < 0.42) continue;
    const sy = surfaceY(pt.x, pt.z);
    const scY = 0.78 + rng() * 0.55;
    const scXZ = 0.85 + rng() * 0.40;
    const rotY = rng() * Math.PI;
    dummy.position.set(pt.x, sy - 0.01, pt.z);
    dummy.rotation.set(0, rotY, 0);
    dummy.scale.set(scXZ, scY, scXZ);
    dummy.updateMatrix();
    wheatMesh.setMatrixAt(placed, dummy.matrix);

    // Subtle natural golden-amber stalk color variation
    goldColor.setHSL(0.115 + (rng() - 0.5) * 0.028, 0.72, 0.52 + (rng() - 0.5) * 0.14);
    wheatMesh.setColorAt(placed, goldColor);
    baseData.push({ x: pt.x, y: sy - 0.01, z: pt.z, scXZ, scY, rotY });
    placed++;
  }
  wheatMesh.count = placed;
  wheatMesh.instanceMatrix.needsUpdate = true;
  if (wheatMesh.instanceColor) wheatMesh.instanceColor.needsUpdate = true;
  group.add(wheatMesh);

  // Smooth windmill spin + gentle travelling wind ripple across the wheat stalks
  const spinSpeed = 1.05 + rng() * 0.35;
  animatables.push((elapsed) => {
    hub.rotation.z = -elapsed * spinSpeed;
    // Animate wheat group sway lightly (zero per-frame matrix rebuild cost!)
    wheatMesh.rotation.z = Math.sin(elapsed * 1.9) * 0.025;
    wheatMesh.rotation.x = Math.cos(elapsed * 1.45) * 0.018;
  });
}

// ---------------------------------------------------------------------------
// 5. MOUNTAINS — Jagged Snow-Capped Alpine Peaks, Mine Portal, Ore Crystals & Mist
// ---------------------------------------------------------------------------
function _decorateMountains({ group, hexR, rng, mats, surfaceY, animatables, isEpic }) {
  const peakCount = isEpic ? 6 : 5;
  for (let i = 0; i < peakCount; i++) {
    const a = (i / peakCount) * Math.PI * 2 + (rng() - 0.5) * 0.32;
    const pt = _ringPoint(a, 1.08, hexR * 0.70, rng);
    const sy = surfaceY(pt.x, pt.z);
    const h = 1.05 + rng() * 0.75;
    const r = 0.44 + rng() * 0.24;

    const peakGroup = new THREE.Group();
    peakGroup.position.set(pt.x, sy - 0.10, pt.z);
    peakGroup.rotation.y = rng() * Math.PI * 2;

    // Jagged multi-faceted granite spire
    const spireGeo = jitterGeo(new THREE.ConeGeometry(r, h, 6, 3), 0.065, 0.05, 0.065, 200 + i * 17);
    const spire = new THREE.Mesh(spireGeo, mats.rockDark);
    spire.position.y = h * 0.5;
    spire.castShadow = true;
    spire.receiveShadow = true;
    peakGroup.add(spire);

    // Secondary rocky buttress spur hugging main spire
    const spurGeo = jitterGeo(new THREE.ConeGeometry(r * 0.62, h * 0.58, 5, 2), 0.04, 0.03, 0.04, 240 + i);
    const spur = new THREE.Mesh(spurGeo, mats.rockDark);
    spur.position.set(r * 0.36, h * 0.26, 0.08);
    spur.rotation.z = -0.18;
    spur.castShadow = true;
    spur.receiveShadow = true;
    peakGroup.add(spur);

    // Faceted snowpack cap clinging to upper alpine peak
    const snowH = h * 0.40;
    const snowGeo = jitterGeo(new THREE.ConeGeometry(r * 0.44, snowH, 6, 2), 0.025, 0.02, 0.025, 280 + i);
    const snow = new THREE.Mesh(snowGeo, mats.snow);
    snow.position.y = h - snowH * 0.48 + 0.02;
    snow.castShadow = true;
    snow.receiveShadow = true;
    peakGroup.add(snow);

    group.add(peakGroup);

    // Glistening crystalline cobalt-ore & gold veins embedded in lower rock clefts
    if (i % 2 === 0) {
      const crystalMat = i % 4 === 0 ? mats.oreCrystal : mats.oreGold;
      const cluster = new THREE.Group();
      const vx = pt.x * 0.80;
      const vz = pt.z * 0.80;
      cluster.position.set(vx, surfaceY(vx, vz) + 0.05, vz);
      for (let c = 0; c < 3; c++) {
        const prism = new THREE.Mesh(new THREE.OctahedronGeometry(0.075 + c * 0.015, 0), crystalMat);
        prism.scale.set(0.65, 1.55, 0.65);
        prism.position.set((c - 1) * 0.06, 0.05 + (c % 2) * 0.03, (c - 1) * 0.04);
        prism.rotation.set((rng() - 0.5) * 0.6, rng() * Math.PI, (rng() - 0.5) * 0.7);
        cluster.add(prism);
      }
      group.add(cluster);
    }
  }

  // Timber mine-shaft entrance nestled into the foothills
  const mineA = rng() * Math.PI * 2;
  const minePt = _ringPoint(mineA, 1.00, 1.16, rng);
  const mineY = surfaceY(minePt.x, minePt.z);
  const mine = new THREE.Group();
  mine.position.set(minePt.x, mineY - 0.02, minePt.z);
  mine.rotation.y = -mineA + Math.PI * 0.5;
  const darkVoid = new THREE.Mesh(
    new THREE.BoxGeometry(0.18, 0.20, 0.12),
    new THREE.MeshBasicMaterial({ color: '#0d0b10' })
  );
  darkVoid.position.set(0, 0.10, -0.02);
  mine.add(darkVoid);
  for (const px of [-0.10, 0.10]) {
    const beam = new THREE.Mesh(new THREE.BoxGeometry(0.04, 0.24, 0.06), mats.wood);
    beam.position.set(px, 0.12, 0.03);
    beam.castShadow = true;
    mine.add(beam);
  }
  const lintel = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.045, 0.07), mats.wood);
  lintel.position.set(0, 0.24, 0.03);
  lintel.castShadow = true;
  mine.add(lintel);
  group.add(mine);

  // Scree & angular talus boulders around the mountain base
  for (let i = 0; i < 6; i++) {
    const pt = _ringPoint(rng() * Math.PI * 2, 0.88, hexR * 0.76, rng);
    const rock = new THREE.Mesh(
      jitterGeo(new THREE.DodecahedronGeometry(0.09 + rng() * 0.06, 0), 0.02, 0.02, 0.02, 310 + i),
      mats.rockDark
    );
    rock.scale.set(1.2, 0.65, 1.0);
    rock.position.set(pt.x, surfaceY(pt.x, pt.z) + 0.03, pt.z);
    rock.castShadow = true;
    group.add(rock);
  }

  // Soft translucent alpine mist wisps drifting past the high ridges (no hard spheres!)
  const mistGroup = new THREE.Group();
  mistGroup.position.y = 1.30;
  for (let i = 0; i < 3; i++) {
    const a = (i / 3) * Math.PI * 2;
    const spMat = new THREE.SpriteMaterial({
      map: mats.softMistTex,
      color: '#e8f2ff',
      transparent: true,
      opacity: 0.34,
      depthWrite: false,
    });
    const sp = new THREE.Sprite(spMat);
    sp.position.set(Math.cos(a) * 1.15, (i % 2) * 0.14, Math.sin(a) * 1.15);
    sp.scale.set(1.05, 0.44, 1);
    mistGroup.add(sp);
  }
  group.add(mistGroup);
  animatables.push((elapsed) => {
    mistGroup.rotation.y = elapsed * 0.11;
  });
}

// ---------------------------------------------------------------------------
// 6. DESERT — Sinuous Sand Dunes, Sandstone Ruins, Turquoise Oasis & Curved Date Palms
// ---------------------------------------------------------------------------
function _decorateDesert({ group, hexR, rng, mats, surfaceY, animatables, profile, isEpic }) {
  const ox = profile.oasisCenterX;
  const oz = profile.oasisCenterZ;
  const oBaseY = surfaceY(ox, oz);

  // Turquoise shimmering desert oasis nestled inside the carved dune basin
  const oasisPool = new THREE.Mesh(
    new THREE.CircleGeometry(0.42, 20),
    new THREE.MeshStandardMaterial({
      color: '#20a5a8',
      emissive: '#0c4e56',
      emissiveIntensity: 0.22,
      roughness: 0.12,
      metalness: 0.24,
    })
  );
  oasisPool.rotation.x = -Math.PI / 2;
  oasisPool.scale.set(1.18, 0.86, 1);
  oasisPool.position.set(ox, oBaseY + 0.055, oz);
  group.add(oasisPool);

  // Reed grass tufts hugging the oasis shore
  const reedMat = new THREE.MeshStandardMaterial({ color: '#4c7c3b', roughness: 0.85 });
  for (let i = 0; i < 6; i++) {
    const ra = (i / 6) * Math.PI * 2 + rng() * 0.4;
    const rx = ox + Math.cos(ra) * 0.42;
    const rz = oz + Math.sin(ra) * 0.36;
    const tuft = new THREE.Mesh(new THREE.ConeGeometry(0.045, 0.16, 5), reedMat);
    tuft.position.set(rx, surfaceY(rx, rz) + 0.07, rz);
    group.add(tuft);
  }

  // 3 Gracefully curved date palms framing the oasis with arched swaying fronds
  const frondMat = new THREE.MeshStandardMaterial({
    color: '#347435',
    roughness: 0.72,
    side: THREE.DoubleSide,
  });
  const coconutMat = new THREE.MeshStandardMaterial({ color: '#5c3c1e', roughness: 0.85 });
  const palmCount = isEpic ? 3 : 2;
  for (let p = 0; p < palmCount; p++) {
    const pa = profile.oasisAngle + (p - 1) * 0.95;
    const px = ox + Math.cos(pa) * 0.44;
    const pz = oz + Math.sin(pa) * 0.40;
    const py = surfaceY(px, pz);

    const palm = new THREE.Group();
    palm.position.set(px, py - 0.02, pz);
    palm.rotation.y = pa + Math.PI;
    const lean = 0.20 + rng() * 0.14;
    const segs = 5;
    let curY = 0;
    let curZ = 0;
    for (let s = 0; s < segs; s++) {
      const seg = new THREE.Mesh(
        new THREE.CylinderGeometry(0.044 - s * 0.004, 0.054 - s * 0.004, 0.16, 6),
        mats.bark
      );
      seg.position.set(0, curY + 0.075, curZ);
      seg.rotation.x = lean * (s * 0.45);
      seg.castShadow = true;
      palm.add(seg);
      curY += 0.145;
      curZ += Math.sin(lean * s * 0.45) * 0.13;
    }

    const crown = new THREE.Group();
    crown.position.set(0, curY + 0.02, curZ);
    // Date/coconut cluster under fronds
    for (let c = 0; c < 3; c++) {
      const ca = (c / 3) * Math.PI * 2;
      const nut = new THREE.Mesh(new THREE.SphereGeometry(0.032, 6, 5), coconutMat);
      nut.position.set(Math.cos(ca) * 0.04, -0.02, Math.sin(ca) * 0.04);
      crown.add(nut);
    }
    // 7 arched two-segment palm fronds
    for (let f = 0; f < 7; f++) {
      const fa = (f / 7) * Math.PI * 2 + rng() * 0.25;
      const frond = new THREE.Group();
      frond.rotation.y = fa;
      const inner = new THREE.Mesh(new THREE.BoxGeometry(0.075, 0.012, 0.24), frondMat);
      inner.position.set(0, 0.03, 0.12);
      inner.rotation.x = -0.22;
      inner.castShadow = true;
      frond.add(inner);

      const outer = new THREE.Mesh(new THREE.ConeGeometry(0.045, 0.26, 4), frondMat);
      outer.rotation.x = Math.PI / 2 + 0.42;
      outer.scale.set(1.2, 1, 0.22);
      outer.position.set(0, 0.01, 0.33);
      outer.castShadow = true;
      frond.add(outer);
      crown.add(frond);
    }
    palm.add(crown);
    group.add(palm);

    const phase = rng() * Math.PI * 2;
    animatables.push((elapsed) => {
      crown.rotation.z = Math.sin(elapsed * 1.45 + phase) * 0.055;
      crown.rotation.x = Math.cos(elapsed * 1.1 + phase) * 0.04;
    });
  }

  // Weathered Ancient Fluted Sandstone Ruins (broken columns, lintel & half-buried obelisk)
  const ruinA = profile.oasisAngle + Math.PI * 0.85;
  const ruinPt = _ringPoint(ruinA, 1.06, 1.32, rng);
  const ruinY = surfaceY(ruinPt.x, ruinPt.z);
  const ruins = new THREE.Group();
  ruins.position.set(ruinPt.x, ruinY - 0.02, ruinPt.z);
  ruins.rotation.y = rng() * Math.PI;

  const col1 = new THREE.Mesh(new THREE.CylinderGeometry(0.068, 0.078, 0.46, 9), mats.sandstone);
  col1.position.set(-0.16, 0.22, 0);
  col1.castShadow = true;
  col1.receiveShadow = true;
  ruins.add(col1);

  const col2 = new THREE.Mesh(new THREE.CylinderGeometry(0.068, 0.078, 0.42, 9), mats.sandstone);
  col2.position.set(0.16, 0.20, 0);
  col2.castShadow = true;
  col2.receiveShadow = true;
  ruins.add(col2);

  const archBeam = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.085, 0.14), mats.sandstone);
  archBeam.position.set(0, 0.44, 0);
  archBeam.rotation.z = -0.08;
  archBeam.castShadow = true;
  ruins.add(archBeam);

  const fallen = new THREE.Mesh(new THREE.CylinderGeometry(0.065, 0.072, 0.34, 9), mats.sandstone);
  fallen.rotation.z = Math.PI / 2 - 0.15;
  fallen.rotation.y = 0.55;
  fallen.position.set(0.06, 0.06, 0.22);
  fallen.castShadow = true;
  ruins.add(fallen);
  group.add(ruins);

  // Wind-eroded sandstone desert outcrops
  for (let i = 0; i < 3; i++) {
    const a = profile.oasisAngle - 1.15 - i * 0.72;
    const pt = _ringPoint(a, 0.98, hexR * 0.72, rng);
    const sy = surfaceY(pt.x, pt.z);
    const rock = new THREE.Mesh(
      jitterGeo(new THREE.DodecahedronGeometry(0.16 + rng() * 0.08, 1), 0.04, 0.02, 0.04, 410 + i),
      mats.sandstone
    );
    rock.scale.set(1.4, 0.52, 1.0);
    rock.position.set(pt.x, sy + 0.06, pt.z);
    rock.castShadow = true;
    rock.receiveShadow = true;
    group.add(rock);
  }
}
