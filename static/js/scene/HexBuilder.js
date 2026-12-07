/**
 * Procedural 3D diorama builder for all 6 Catan terrain hexes + floating
 * antique ivory-and-brass number medallions.
 *
 * Every hex keeps a clear central basin so the elevated number medallion
 * remains 100% legible from any angle while rich 3D terrain rings the tile.
 */
import * as THREE from 'three';

const NUMBER_PIPS = {
  2: 1, 3: 2, 4: 3, 5: 4, 6: 5, 8: 5, 9: 4, 10: 3, 11: 2, 12: 1,
};

const TERRAIN_PALETTE = {
  forest:    { top: '#2f5d34', rim: '#4f3a27', cliff: '#3b2c20' },
  hills:     { top: '#b55635', rim: '#7b3e28', cliff: '#5c2f1f' },
  pasture:   { top: '#68a642', rim: '#4f6e33', cliff: '#493c2a' },
  fields:    { top: '#d4a63a', rim: '#8f6c2c', cliff: '#5b4528' },
  mountains: { top: '#59616e', rim: '#3f4652', cliff: '#2e333c' },
  desert:    { top: '#dcb572', rim: '#a8814a', cliff: '#705532' },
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

function createPointyHexShape(radius) {
  const shape = new THREE.Shape();
  for (let i = 0; i < 6; i++) {
    const deg = 60 * i - 30;
    const rad = (deg * Math.PI) / 180;
    const x = Math.cos(rad) * radius;
    const y = Math.sin(rad) * radius;
    if (i === 0) shape.moveTo(x, y);
    else shape.lineTo(x, y);
  }
  shape.closePath();
  return shape;
}

function createNumberTokenTexture(number) {
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 256;
  const ctx = canvas.getContext('2d');

  // Antique parchment/ivory medallion face
  const grad = ctx.createRadialGradient(112, 102, 14, 128, 128, 124);
  grad.addColorStop(0, '#fffaf0');
  grad.addColorStop(0.78, '#efe1c4');
  grad.addColorStop(1, '#d1ba8e');
  ctx.fillStyle = grad;
  ctx.beginPath();
  ctx.arc(128, 128, 124, 0, Math.PI * 2);
  ctx.fill();

  // Inner antique brass filigree ring
  ctx.strokeStyle = '#9c7838';
  ctx.lineWidth = 7;
  ctx.beginPath();
  ctx.arc(128, 128, 112, 0, Math.PI * 2);
  ctx.stroke();

  const isHot = number === 6 || number === 8;
  ctx.fillStyle = isHot ? '#b81d24' : '#261a0e';
  ctx.font = `bold ${number >= 10 ? 102 : 112}px Georgia, serif`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(String(number), 128, 116);

  // Probability pips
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

// Shared cached geometries for speed
const _tokenCache = new Map();
function getTokenTexture(num) {
  if (!_tokenCache.has(num)) {
    _tokenCache.set(num, createNumberTokenTexture(num));
  }
  return _tokenCache.get(num);
}

export function buildHexTile(hexData, worldScale) {
  const rng = mulberry32((hexData.id + 1) * 9187 + (hexData.number || 17) * 131);
  const pal = TERRAIN_PALETTE[hexData.terrain] || TERRAIN_PALETTE.desert;

  const group = new THREE.Group();
  group.position.set(hexData.x * worldScale, 0, hexData.z * worldScale);
  group.userData = { hexId: hexData.id, terrain: hexData.terrain, number: hexData.number };

  const hexRadius = worldScale * 0.968;
  const topY = 0.36;

  // 1. Sculpted stone/wood cliff plinth dipping into the ocean
  const cliffShape = createPointyHexShape(hexRadius * 1.015);
  const cliffGeo = new THREE.ExtrudeGeometry(cliffShape, {
    depth: 0.62,
    bevelEnabled: true,
    bevelSegments: 2,
    steps: 1,
    bevelSize: 0.04,
    bevelThickness: 0.04,
  });
  cliffGeo.rotateX(Math.PI / 2);
  const cliffMat = new THREE.MeshStandardMaterial({
    color: pal.cliff,
    roughness: 0.92,
    metalness: 0.06,
  });
  const cliffMesh = new THREE.Mesh(cliffGeo, cliffMat);
  cliffMesh.position.y = 0.24;
  cliffMesh.receiveShadow = true;
  cliffMesh.castShadow = true;
  group.add(cliffMesh);

  // 2. Chamfered top terrain plateau (carved collector's tile bevel)
  const topShape = createPointyHexShape(hexRadius * 0.96);
  const topGeo = new THREE.ExtrudeGeometry(topShape, {
    depth: 0.14,
    bevelEnabled: true,
    bevelSegments: 2,
    steps: 1,
    bevelSize: 0.055,
    bevelThickness: 0.055,
  });
  topGeo.rotateX(Math.PI / 2);
  const topMat = new THREE.MeshStandardMaterial({
    color: pal.top,
    roughness: 0.85,
    metalness: 0.04,
  });
  const topMesh = new THREE.Mesh(topGeo, topMat);
  topMesh.position.y = topY;
  topMesh.receiveShadow = true;
  topMesh.castShadow = true;
  group.add(topMesh);

  // 3. Subtle golden-brass perimeter highlight ring (hidden until hex produces!)
  const ringPts = [];
  for (let i = 0; i <= 6; i++) {
    const rad = ((60 * i - 30) * Math.PI) / 180;
    ringPts.push(new THREE.Vector3(Math.cos(rad) * hexRadius * 0.96, topY + 0.09, Math.sin(rad) * hexRadius * 0.96));
  }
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
  glowRing.position.y = topY + 0.07;
  group.add(glowRing);

  // 4. Sculpted 3D terrain diorama details arranged cleanly around center clearing
  const animatables = [];
  if (hexData.terrain === 'forest') {
    _decorateForest(group, topY, hexRadius, rng, animatables);
  } else if (hexData.terrain === 'hills') {
    _decorateHills(group, topY, hexRadius, rng, animatables);
  } else if (hexData.terrain === 'pasture') {
    _decoratePasture(group, topY, hexRadius, rng, animatables);
  } else if (hexData.terrain === 'fields') {
    _decorateFields(group, topY, hexRadius, rng, animatables);
  } else if (hexData.terrain === 'mountains') {
    _decorateMountains(group, topY, hexRadius, rng, animatables);
  } else {
    _decorateDesert(group, topY, hexRadius, rng, animatables);
  }

  // 5. Elevated Ivory-and-Brass Number Medallion (always crisp & unobstructed!)
  let tokenGroup = null;
  let tokenHalo = null;
  let tokenFaceMat = null;
  if (hexData.number !== null && hexData.number !== undefined) {
    tokenGroup = new THREE.Group();
    const tokenY = hexData.terrain === 'mountains' ? topY + 0.44 : topY + 0.28;
    tokenGroup.position.set(0, tokenY, 0);

    // Antique brass rim cylinder
    const brassMat = new THREE.MeshStandardMaterial({
      color: '#c79a44',
      roughness: 0.34,
      metalness: 0.72,
    });
    const rim = new THREE.Mesh(
      new THREE.CylinderGeometry(0.56, 0.59, 0.12, 28),
      brassMat
    );
    rim.castShadow = true;
    rim.receiveShadow = true;
    tokenGroup.add(rim);

    // Ivory painted top disc
    tokenFaceMat = new THREE.MeshStandardMaterial({
      map: getTokenTexture(hexData.number),
      roughness: 0.48,
      metalness: 0.05,
      emissive: new THREE.Color('#ffd37a'),
      emissiveIntensity: 0.0,
    });
    const face = new THREE.Mesh(
      new THREE.CircleGeometry(0.52, 28),
      tokenFaceMat
    );
    face.rotation.x = -Math.PI / 2;
    face.position.y = 0.064;
    tokenGroup.add(face);

    // Subtle pedestal pillar under elevated token so it looks mounted like a tabletop relic
    const stem = new THREE.Mesh(
      new THREE.CylinderGeometry(0.14, 0.24, tokenY - topY, 12),
      brassMat
    );
    stem.position.y = -(tokenY - topY) * 0.5;
    tokenGroup.add(stem);

    // Production halo disc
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

  return {
    hexId: hexData.id,
    group,
    topY,
    baseY: 0,
    glowRing,
    tokenGroup,
    tokenHalo,
    tokenFaceMat,
    animatables,
    setRobberBlocked(blocked) {
      if (tokenFaceMat) {
        tokenFaceMat.color.set(blocked ? '#7a7088' : '#ffffff');
      }
      if (tokenGroup) {
        tokenGroup.position.y =
          (hexData.terrain === 'mountains' ? topY + 0.44 : topY + 0.28) +
          (blocked ? -0.06 : 0);
      }
    },
  };
}

function _ringPoint(angle, minR, maxR, rng) {
  const r = minR + rng() * (maxR - minR);
  return { x: Math.cos(angle) * r, z: Math.sin(angle) * r };
}

function _decorateForest(group, topY, hexR, rng, animatables) {
  const trunkMat = new THREE.MeshStandardMaterial({ color: '#4d321c', roughness: 0.92 });
  const leafTones = ['#1e4d26', '#28602f', '#346e36', '#1b3f22'];
  const leafMats = leafTones.map(
    (c) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.82 })
  );

  // Mossy mounds under the trees
  const moundMat = new THREE.MeshStandardMaterial({ color: '#274d2a', roughness: 0.9 });
  for (let i = 0; i < 4; i++) {
    const a = (i / 4) * Math.PI * 2 + rng() * 0.5;
    const pt = _ringPoint(a, 0.85, hexR * 0.58, rng);
    const mound = new THREE.Mesh(new THREE.SphereGeometry(0.45 + rng() * 0.2, 8, 6), moundMat);
    mound.scale.set(1.2, 0.3, 1.2);
    mound.position.set(pt.x, topY + 0.02, pt.z);
    mound.receiveShadow = true;
    group.add(mound);
  }

  // 13 layered pine/cypress trees ringing the central clearing
  const treeCount = 13;
  for (let i = 0; i < treeCount; i++) {
    const baseAngle = (i / treeCount) * Math.PI * 2 + (rng() - 0.5) * 0.28;
    const pt = _ringPoint(baseAngle, 0.84, hexR * 0.72, rng);
    const scale = 0.78 + rng() * 0.52;
    const tree = new THREE.Group();
    tree.position.set(pt.x, topY + 0.04, pt.z);

    const trunk = new THREE.Mesh(
      new THREE.CylinderGeometry(0.045 * scale, 0.075 * scale, 0.28 * scale, 6),
      trunkMat
    );
    trunk.position.y = 0.14 * scale;
    trunk.castShadow = true;
    tree.add(trunk);

    const mat = leafMats[i % leafMats.length];
    const tiers = [
      { r: 0.28, h: 0.42, y: 0.38 },
      { r: 0.22, h: 0.38, y: 0.62 },
      { r: 0.14, h: 0.30, y: 0.84 },
    ];
    for (const t of tiers) {
      const cone = new THREE.Mesh(
        new THREE.ConeGeometry(t.r * scale, t.h * scale, 7),
        mat
      );
      cone.position.y = t.y * scale;
      cone.castShadow = true;
      cone.receiveShadow = true;
      tree.add(cone);
    }

    group.add(tree);
    const phase = rng() * Math.PI * 2;
    animatables.push((elapsed) => {
      tree.rotation.z = Math.sin(elapsed * 1.45 + phase) * 0.045;
      tree.rotation.x = Math.cos(elapsed * 1.15 + phase) * 0.03;
    });
  }
}

function _decorateHills(group, topY, hexR, rng, animatables) {
  const clayMats = [
    new THREE.MeshStandardMaterial({ color: '#c45b36', roughness: 0.84 }),
    new THREE.MeshStandardMaterial({ color: '#a14326', roughness: 0.88 }),
    new THREE.MeshStandardMaterial({ color: '#d47448', roughness: 0.82 }),
  ];

  // Terraced stepped clay quarry hills around perimeter
  for (let i = 0; i < 6; i++) {
    const a = (i / 6) * Math.PI * 2 + 0.25 + (rng() - 0.5) * 0.25;
    const pt = _ringPoint(a, 0.92, hexR * 0.66, rng);
    const tiers = 2 + (i % 2);
    for (let t = 0; t < tiers; t++) {
      const r = (0.46 - t * 0.12) * (0.9 + rng() * 0.2);
      const h = 0.20 + t * 0.05;
      const step = new THREE.Mesh(
        new THREE.CylinderGeometry(r * 0.78, r, h, 7),
        clayMats[(i + t) % clayMats.length]
      );
      step.position.set(pt.x, topY + 0.08 + t * 0.17, pt.z);
      step.rotation.y = rng() * Math.PI;
      step.castShadow = true;
      step.receiveShadow = true;
      group.add(step);
    }
  }

  // Artisan brick kiln with glowing warm ember core (catches bloom!)
  const kilnAngle = rng() * Math.PI * 2;
  const kpt = _ringPoint(kilnAngle, 1.0, 1.22, rng);
  const kiln = new THREE.Group();
  kiln.position.set(kpt.x, topY + 0.04, kpt.z);

  const brickMat = new THREE.MeshStandardMaterial({ color: '#8f3220', roughness: 0.82 });
  const dome = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.30, 0.38, 8), brickMat);
  dome.position.y = 0.19;
  dome.castShadow = true;
  kiln.add(dome);

  const chimney = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.11, 0.28, 7), brickMat);
  chimney.position.y = 0.48;
  chimney.castShadow = true;
  kiln.add(chimney);

  const emberMat = new THREE.MeshStandardMaterial({
    color: '#ff9640',
    emissive: '#ff5e1a',
    emissiveIntensity: 2.2,
  });
  const hearth = new THREE.Mesh(new THREE.SphereGeometry(0.11, 8, 8), emberMat);
  hearth.position.set(0.20, 0.14, 0);
  kiln.add(hearth);
  group.add(kiln);

  const phase = rng() * 6.28;
  animatables.push((elapsed) => {
    emberMat.emissiveIntensity = 1.85 + Math.sin(elapsed * 4.5 + phase) * 0.55;
  });
}

function _decoratePasture(group, topY, hexR, rng, animatables) {
  const hillMat = new THREE.MeshStandardMaterial({ color: '#78b84c', roughness: 0.88 });
  const fenceMat = new THREE.MeshStandardMaterial({ color: '#7a5230', roughness: 0.9 });
  const woolMat = new THREE.MeshStandardMaterial({ color: '#f6f2e8', roughness: 0.92 });
  const faceMat = new THREE.MeshStandardMaterial({ color: '#332c28', roughness: 0.85 });

  // Soft rolling meadow knolls
  for (let i = 0; i < 4; i++) {
    const a = (i / 4) * Math.PI * 2 + 0.4;
    const pt = _ringPoint(a, 0.95, hexR * 0.62, rng);
    const knoll = new THREE.Mesh(new THREE.SphereGeometry(0.55, 10, 7), hillMat);
    knoll.scale.set(1.25, 0.28, 1.1);
    knoll.position.set(pt.x, topY + 0.02, pt.z);
    knoll.receiveShadow = true;
    group.add(knoll);
  }

  // Rustic wooden paddock fence arc
  for (let i = 0; i < 4; i++) {
    const a = i * 0.36 + 0.6;
    const r = hexR * 0.72;
    const post = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.22, 0.05), fenceMat);
    post.position.set(Math.cos(a) * r, topY + 0.14, Math.sin(a) * r);
    post.castShadow = true;
    group.add(post);
    if (i < 3) {
      const a2 = (i + 1) * 0.36 + 0.6;
      const midX = ((Math.cos(a) + Math.cos(a2)) * r) / 2;
      const midZ = ((Math.sin(a) + Math.sin(a2)) * r) / 2;
      const rail = new THREE.Mesh(new THREE.BoxGeometry(0.035, 0.04, 0.56), fenceMat);
      rail.position.set(midX, topY + 0.18, midZ);
      rail.lookAt(Math.cos(a2) * r, topY + 0.18, Math.sin(a2) * r);
      group.add(rail);
    }
  }

  // 5 adorable animated miniature 3D sheep
  for (let i = 0; i < 5; i++) {
    const a = (i / 5) * Math.PI * 2 + rng() * 0.4;
    const pt = _ringPoint(a, 0.88, hexR * 0.66, rng);
    const sheep = new THREE.Group();
    sheep.position.set(pt.x, topY + 0.13, pt.z);
    sheep.rotation.y = rng() * Math.PI * 2;

    const body = new THREE.Mesh(new THREE.SphereGeometry(0.14, 8, 7), woolMat);
    body.scale.set(1.25, 0.95, 0.95);
    body.castShadow = true;
    sheep.add(body);

    const puff = new THREE.Mesh(new THREE.SphereGeometry(0.10, 7, 6), woolMat);
    puff.position.set(-0.08, 0.05, 0.03);
    sheep.add(puff);

    const head = new THREE.Mesh(new THREE.SphereGeometry(0.075, 7, 6), faceMat);
    head.position.set(0.17, 0.04, 0);
    sheep.add(head);

    group.add(sheep);
    const baseY = topY + 0.13;
    const baseRot = sheep.rotation.y;
    const phase = rng() * Math.PI * 2;
    animatables.push((elapsed) => {
      const hop = Math.max(0, Math.sin(elapsed * 2.1 + phase));
      sheep.position.y = baseY + hop * hop * 0.055;
      sheep.rotation.y = baseRot + Math.sin(elapsed * 0.55 + phase) * 0.35;
    });
  }
}

function _decorateFields(group, topY, hexR, rng, animatables) {
  // Dense instanced golden wheat stalks rippling in wind waves!
  const stalkCount = 86;
  const stalkGeo = new THREE.ConeGeometry(0.045, 0.38, 5);
  stalkGeo.translate(0, 0.19, 0);
  const stalkMat = new THREE.MeshStandardMaterial({
    color: '#efc448',
    emissive: '#6e4e10',
    emissiveIntensity: 0.12,
    roughness: 0.72,
  });
  const inst = new THREE.InstancedMesh(stalkGeo, stalkMat, stalkCount);
  inst.castShadow = false;
  inst.receiveShadow = true;

  const baseData = [];
  const dummy = new THREE.Object3D();
  for (let i = 0; i < stalkCount; i++) {
    const a = rng() * Math.PI * 2;
    const pt = _ringPoint(a, 0.76, hexR * 0.76, rng);
    const sc = 0.8 + rng() * 0.55;
    baseData.push({ x: pt.x, z: pt.z, sc, ph: pt.x * 1.4 + pt.z * 1.1 });
    dummy.position.set(pt.x, topY + 0.02, pt.z);
    dummy.scale.set(sc, sc, sc);
    dummy.updateMatrix();
    inst.setMatrixAt(i, dummy.matrix);
  }
  inst.instanceMatrix.needsUpdate = true;
  group.add(inst);

  animatables.push((elapsed) => {
    for (let i = 0; i < stalkCount; i++) {
      const d = baseData[i];
      dummy.position.set(d.x, topY + 0.02, d.z);
      dummy.rotation.set(
        Math.sin(elapsed * 2.3 + d.ph) * 0.16,
        0,
        Math.cos(elapsed * 1.9 + d.ph) * 0.12
      );
      dummy.scale.set(d.sc, d.sc, d.sc);
      dummy.updateMatrix();
      inst.setMatrixAt(i, dummy.matrix);
    }
    inst.instanceMatrix.needsUpdate = true;
  });

  // Handcrafted miniature wooden windmill with spinning sails!
  const wmAngle = rng() * Math.PI * 2;
  const wpt = _ringPoint(wmAngle, 1.06, 1.24, rng);
  const wm = new THREE.Group();
  wm.position.set(wpt.x, topY + 0.04, wpt.z);
  wm.rotation.y = wmAngle + Math.PI * 0.4;

  const towerMat = new THREE.MeshStandardMaterial({ color: '#c8b294', roughness: 0.82 });
  const roofMat = new THREE.MeshStandardMaterial({ color: '#7d3a24', roughness: 0.78 });
  const sailMat = new THREE.MeshStandardMaterial({ color: '#f7edd5', roughness: 0.7 });

  const tower = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.22, 0.58, 8), towerMat);
  tower.position.y = 0.29;
  tower.castShadow = true;
  wm.add(tower);

  const roof = new THREE.Mesh(new THREE.ConeGeometry(0.18, 0.22, 8), roofMat);
  roof.position.y = 0.68;
  roof.castShadow = true;
  wm.add(roof);

  const hub = new THREE.Group();
  hub.position.set(0, 0.52, 0.17);
  for (let s = 0; s < 4; s++) {
    const blade = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.42, 0.02), sailMat);
    blade.position.y = 0.21;
    const arm = new THREE.Group();
    arm.rotation.z = (s * Math.PI) / 2;
    arm.add(blade);
    hub.add(arm);
  }
  wm.add(hub);
  group.add(wm);

  animatables.push((elapsed) => {
    hub.rotation.z = -elapsed * 1.15;
  });
}

function _decorateMountains(group, topY, hexR, rng, animatables) {
  const rockMat = new THREE.MeshStandardMaterial({
    color: '#4e5563',
    roughness: 0.88,
    metalness: 0.14,
    flatShading: true,
  });
  const snowMat = new THREE.MeshStandardMaterial({
    color: '#f2f6ff',
    roughness: 0.55,
    metalness: 0.05,
    flatShading: true,
  });
  const oreMat = new THREE.MeshStandardMaterial({
    color: '#a8d8ff',
    emissive: '#6dbdff',
    emissiveIntensity: 1.65,
    roughness: 0.22,
    metalness: 0.85,
  });

  // 5 dramatic snow-capped alpine peaks ringing the hex (center open for medallion!)
  const peakCount = 5;
  for (let i = 0; i < peakCount; i++) {
    const a = (i / peakCount) * Math.PI * 2 + 0.3 + (rng() - 0.5) * 0.22;
    const pt = _ringPoint(a, 0.96, hexR * 0.66, rng);
    const h = 0.82 + rng() * 0.52;
    const r = 0.44 + rng() * 0.18;

    const peakGroup = new THREE.Group();
    peakGroup.position.set(pt.x, topY + 0.04, pt.z);
    peakGroup.rotation.y = rng() * Math.PI * 2;

    const body = new THREE.Mesh(new THREE.ConeGeometry(r, h, 6), rockMat);
    body.position.y = h * 0.5;
    body.castShadow = true;
    body.receiveShadow = true;
    peakGroup.add(body);

    const cap = new THREE.Mesh(new THREE.ConeGeometry(r * 0.42, h * 0.42, 6), snowMat);
    cap.position.y = h * 0.81;
    cap.castShadow = true;
    peakGroup.add(cap);

    // Glowing metallic ore crystal cluster protruding from cliff face (bloom!)
    if (i % 2 === 0) {
      const vein = new THREE.Mesh(new THREE.OctahedronGeometry(0.11, 0), oreMat);
      vein.position.set(r * 0.56, h * 0.34, 0.05);
      vein.rotation.set(0.4, 0.5, 0.6);
      peakGroup.add(vein);
    }

    group.add(peakGroup);
  }

  // Subtle epic swirling alpine mist ring drifting around summits
  const mistMat = new THREE.MeshBasicMaterial({
    color: '#cde3ff',
    transparent: true,
    opacity: 0.16,
    side: THREE.DoubleSide,
    depthWrite: false,
  });
  const mistRing = new THREE.Mesh(new THREE.RingGeometry(0.82, 1.52, 24), mistMat);
  mistRing.rotation.x = -Math.PI / 2;
  mistRing.position.y = topY + 0.72;
  group.add(mistRing);

  const phase = rng() * 6.28;
  animatables.push((elapsed) => {
    mistRing.rotation.z = elapsed * 0.18 + phase;
    mistRing.position.y = topY + 0.70 + Math.sin(elapsed * 0.9 + phase) * 0.06;
    oreMat.emissiveIntensity = 1.45 + Math.sin(elapsed * 2.4 + phase) * 0.35;
  });
}

function _decorateDesert(group, topY, hexR, rng, animatables) {
  const duneMat = new THREE.MeshStandardMaterial({ color: '#e2bd78', roughness: 0.92 });
  const ruinMat = new THREE.MeshStandardMaterial({ color: '#b59467', roughness: 0.9 });
  const cactusMat = new THREE.MeshStandardMaterial({ color: '#3b7340', roughness: 0.85 });

  // Sculpted windswept dunes
  for (let i = 0; i < 4; i++) {
    const a = (i / 4) * Math.PI * 2 + 0.5;
    const pt = _ringPoint(a, 0.92, hexR * 0.64, rng);
    const dune = new THREE.Mesh(new THREE.SphereGeometry(0.54, 10, 6), duneMat);
    dune.scale.set(1.45, 0.24, 0.85);
    dune.position.set(pt.x, topY + 0.02, pt.z);
    dune.rotation.y = a + 0.8;
    dune.receiveShadow = true;
    group.add(dune);
  }

  // Ancient weathered desert sandstone arch
  const arch = new THREE.Group();
  arch.position.set(1.02, topY + 0.04, -0.58);
  arch.rotation.y = 0.6;
  const p1 = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.42, 0.14), ruinMat);
  p1.position.set(-0.18, 0.21, 0);
  p1.castShadow = true;
  const p2 = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.36, 0.14), ruinMat);
  p2.position.set(0.18, 0.18, 0);
  p2.castShadow = true;
  const lintel = new THREE.Mesh(new THREE.BoxGeometry(0.52, 0.10, 0.16), ruinMat);
  lintel.position.set(0, 0.42, 0);
  lintel.rotation.z = -0.06;
  lintel.castShadow = true;
  arch.add(p1, p2, lintel);
  group.add(arch);

  // Small desert cactus
  const cactus = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.065, 0.34, 6), cactusMat);
  cactus.position.set(-1.05, topY + 0.2, 0.62);
  cactus.castShadow = true;
  group.add(cactus);

  // Subtle shimmering heat dust particle ring
  const dustMat = new THREE.PointsMaterial({
    color: '#ffe0a6',
    size: 0.09,
    transparent: true,
    opacity: 0.42,
    depthWrite: false,
  });
  const pts = new Float32Array(18 * 3);
  for (let i = 0; i < 18; i++) {
    const a = rng() * Math.PI * 2;
    const r = 0.4 + rng() * 1.1;
    pts[i * 3] = Math.cos(a) * r;
    pts[i * 3 + 1] = topY + 0.25 + rng() * 0.55;
    pts[i * 3 + 2] = Math.sin(a) * r;
  }
  const dustGeo = new THREE.BufferGeometry();
  dustGeo.setAttribute('position', new THREE.BufferAttribute(pts, 3));
  const dust = new THREE.Points(dustGeo, dustMat);
  group.add(dust);
  animatables.push((elapsed) => {
    dust.rotation.y = elapsed * 0.22;
  });
}
