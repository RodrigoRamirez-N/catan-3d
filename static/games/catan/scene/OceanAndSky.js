/**
 * Custom GLSL animated ocean with coastal foam around all 19 hexes,
 * twilight-gold atmospheric sky dome, drifting clouds, golden motes,
 * and 9 sculpted wooden piers + bobbing 3D harbor sailboats.
 */
import * as THREE from 'three';

const HARBOR_META = {
  '3:1':   { label: '3:1', sub: 'CUALQUIERA', bg: '#f6ebd2', accent: '#c9973e', icon: '⚓' },
  'wood':  { label: '2:1', sub: 'MADERA',     bg: '#e8f5e5', accent: '#2f7a3e', icon: '🌲' },
  'brick': { label: '2:1', sub: 'LADRILLO',   bg: '#fbe8e1', accent: '#b9482a', icon: '🧱' },
  'sheep': { label: '2:1', sub: 'LANA',       bg: '#f1f9e6', accent: '#6fa43a', icon: '🐑' },
  'wheat': { label: '2:1', sub: 'TRIGO',      bg: '#fdf6dc', accent: '#d19a1d', icon: '🌾' },
  'ore':   { label: '2:1', sub: 'MINERAL',    bg: '#e7edf7', accent: '#4d6078', icon: '⛏' },
};

function createSailTexture(kind) {
  const meta = HARBOR_META[kind] || HARBOR_META['3:1'];
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 256;
  const ctx = canvas.getContext('2d');

  // Warm parchment sail background with stitched border
  const grad = ctx.createLinearGradient(0, 0, 256, 256);
  grad.addColorStop(0, meta.bg);
  grad.addColorStop(1, '#dfd0b0');
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 256, 256);

  ctx.strokeStyle = meta.accent;
  ctx.lineWidth = 14;
  ctx.strokeRect(10, 10, 236, 236);

  // Subtle heraldic top ribbon
  ctx.fillStyle = meta.accent;
  ctx.fillRect(10, 10, 236, 48);
  ctx.fillStyle = '#fff9ec';
  ctx.font = 'bold 26px Georgia, serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(meta.sub, 128, 35);

  // Big crisp ratio badge
  ctx.fillStyle = '#24180d';
  ctx.font = 'bold 76px Georgia, serif';
  ctx.fillText(meta.label, 128, 122);

  // Emblem icon below
  ctx.font = '56px sans-serif';
  ctx.fillText(meta.icon, 128, 198);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

export class OceanAndSky {
  constructor(scene, boardData, worldScale) {
    this.scene = scene;
    this.worldScale = worldScale;
    this.group = new THREE.Group();
    this.scene.add(this.group);

    this.oceanUniforms = null;
    this.clouds = [];
    this.boats = [];
    this.motes = null;
    this.moteBaseY = null;

    this._buildSkyDome();
    this._buildOcean(boardData);
    this._buildClouds();
    this._buildGoldenMotes();
    this._buildHarbors(boardData);
  }

  _buildSkyDome() {
    const skyGeo = new THREE.SphereGeometry(95, 32, 20);
    const skyMat = new THREE.ShaderMaterial({
      side: THREE.BackSide,
      depthWrite: false,
      uniforms: {
        uTopColor:     { value: new THREE.Color('#0c1730') },
        uMidColor:     { value: new THREE.Color('#1f3459') },
        uHorizonColor: { value: new THREE.Color('#c77d48') },
        uSunDir:       { value: new THREE.Vector3(0.62, 0.28, -0.73).normalize() },
      },
      vertexShader: `
        varying vec3 vWorldPos;
        void main() {
          vec4 wp = modelMatrix * vec4(position, 1.0);
          vWorldPos = wp.xyz;
          gl_Position = projectionMatrix * viewMatrix * wp;
        }
      `,
      fragmentShader: `
        uniform vec3 uTopColor;
        uniform vec3 uMidColor;
        uniform vec3 uHorizonColor;
        uniform vec3 uSunDir;
        varying vec3 vWorldPos;
        void main() {
          vec3 dir = normalize(vWorldPos);
          float h = clamp(dir.y, 0.0, 1.0);
          vec3 col = mix(uHorizonColor, uMidColor, smoothstep(0.0, 0.28, h));
          col = mix(col, uTopColor, smoothstep(0.22, 0.85, h));
          float sunDot = max(dot(dir, uSunDir), 0.0);
          col += vec3(1.0, 0.72, 0.36) * pow(sunDot, 14.0) * 0.55;
          col += vec3(1.0, 0.92, 0.74) * pow(sunDot, 180.0) * 1.1;
          gl_FragColor = vec4(col, 1.0);
        }
      `,
    });
    const sky = new THREE.Mesh(skyGeo, skyMat);
    this.group.add(sky);
  }

  _buildOcean(boardData) {
    const hexCenters = [];
    for (let i = 0; i < 19; i++) {
      const h = boardData.hexes[i];
      hexCenters.push(new THREE.Vector2(h.x * this.worldScale, h.z * this.worldScale));
    }

    this.oceanUniforms = {
      uTime:       { value: 0 },
      uHexCenters: { value: hexCenters },
      uHexRadius:  { value: this.worldScale * 0.94 },
      uSunDir:     { value: new THREE.Vector3(0.62, 0.48, -0.62).normalize() },
      uShallowCol: { value: new THREE.Color('#27a8b5') },
      uMidCol:     { value: new THREE.Color('#0f527d') },
      uDeepCol:    { value: new THREE.Color('#081f3d') },
      uFoamCol:    { value: new THREE.Color('#edf7ff') },
    };

    const geo = new THREE.CircleGeometry(72, 128);
    geo.rotateX(-Math.PI / 2);

    const mat = new THREE.ShaderMaterial({
      uniforms: this.oceanUniforms,
      vertexShader: `
        uniform float uTime;
        varying vec3 vWorldPos;
        void main() {
          vec3 pos = position;
          float w1 = sin(pos.x * 0.42 + uTime * 1.35) * 0.045;
          float w2 = cos(pos.z * 0.51 - uTime * 1.05) * 0.038;
          float w3 = sin((pos.x + pos.z) * 0.28 + uTime * 0.85) * 0.03;
          pos.y += w1 + w2 + w3;
          vec4 wp = modelMatrix * vec4(pos, 1.0);
          vWorldPos = wp.xyz;
          gl_Position = projectionMatrix * viewMatrix * wp;
        }
      `,
      fragmentShader: `
        uniform float uTime;
        uniform vec2 uHexCenters[19];
        uniform float uHexRadius;
        uniform vec3 uSunDir;
        uniform vec3 uShallowCol;
        uniform vec3 uMidCol;
        uniform vec3 uDeepCol;
        uniform vec3 uFoamCol;
        varying vec3 vWorldPos;

        float hash21(vec2 p) {
          p = fract(p * vec2(123.34, 456.21));
          p += dot(p, p + 45.32);
          return fract(p.x * p.y);
        }

        float vnoise(vec2 p) {
          vec2 i = floor(p);
          vec2 f = fract(p);
          f = f * f * (3.0 - 2.0 * f);
          float a = hash21(i);
          float b = hash21(i + vec2(1.0, 0.0));
          float c = hash21(i + vec2(0.0, 1.0));
          float d = hash21(i + vec2(1.0, 1.0));
          return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
        }

        float fbm2(vec2 p) {
          float v = 0.62 * vnoise(p);
          p = mat2(0.8, 0.6, -0.6, 0.8) * p * 2.05 + vec2(17.1, 31.7);
          v += 0.38 * vnoise(p);
          return v;
        }

        float sdHexagon(vec2 p, float r) {
          const vec3 k = vec3(-0.866025404, 0.5, 0.577350269);
          p = abs(p);
          p -= 2.0 * min(dot(k.xy, p), 0.0) * k.xy;
          p -= vec2(clamp(p.x, -k.z * r, k.z * r), r);
          return length(p) * sign(p.y);
        }

        void main() {
          vec2 xz = vWorldPos.xz;
          float minDist = 100.0;
          for (int i = 0; i < 19; i++) {
            vec2 rel = xz - uHexCenters[i];
            float d = sdHexagon(vec2(rel.y, rel.x), uHexRadius * 0.88);
            minDist = min(minDist, d);
          }

          // Fast organic wave field (2-octave FBM + 3 non-orthogonal wave directions, analytic normal)
          vec2 p1 = xz * 0.34 + vec2(uTime * 0.22, uTime * 0.14);
          float hC = fbm2(p1);
          float a1 = dot(xz, vec2(0.76, 0.65)) * 0.85 + uTime * 1.45;
          float a2 = dot(xz, vec2(-0.52, 0.85)) * 1.18 - uTime * 1.15;
          float a3 = dot(xz, vec2(0.92, -0.39)) * 0.62 + uTime * 0.92;
          vec2 grad =
            vec2(0.76, 0.65) * cos(a1) * 0.065 +
            vec2(-0.52, 0.85) * cos(a2) * 0.055 +
            vec2(0.92, -0.39) * cos(a3) * 0.05 +
            vec2(hC - 0.5, fbm2(p1 + vec2(4.2, 1.7)) - 0.5) * 0.24;
          vec3 N = normalize(vec3(grad.x, 1.0, grad.y));

          // Depth color gradient from turquoise shallows to deep twilight sapphire sea
          float shallowMask = 1.0 - smoothstep(0.0, 3.8, minDist);
          float radialDeep = smoothstep(9.0, 46.0, length(xz));
          vec3 col = mix(uMidCol, uDeepCol, radialDeep);
          col = mix(col, uShallowCol, shallowMask * 0.88);

          // Organic subtle sunlit turquoise swells
          col += vec3(0.04, 0.13, 0.16) * smoothstep(0.45, 0.82, hC) * (1.0 - radialDeep * 0.65);

          // Coastal lapping white foam hugging the exact 19-hex shoreline
          float ripple = sin(minDist * 5.6 - uTime * 2.6 + hC * 4.2);
          float innerFoam = smoothstep(0.52, 0.0, minDist) * 0.92;
          float bandFoam = smoothstep(0.48, 0.94, ripple) * smoothstep(1.85, 0.05, minDist) * 0.68;
          float foam = clamp(innerFoam + bandFoam, 0.0, 1.0);
          col = mix(col, uFoamCol, foam * 0.82);

          // Golden-hour sparkling specular sun path & cool horizon Fresnel
          vec3 V = normalize(cameraPosition - vWorldPos);
          vec3 H = normalize(uSunDir + V);
          float spec = pow(max(dot(N, H), 0.0), 84.0);
          float broadSpec = pow(max(dot(N, H), 0.0), 16.0);
          float fresnel = pow(1.0 - max(dot(N, V), 0.0), 3.2);
          col += vec3(1.0, 0.86, 0.56) * spec * 1.15;
          col += vec3(0.85, 0.56, 0.32) * broadSpec * 0.16;
          col += vec3(0.24, 0.38, 0.60) * fresnel * 0.28;

          // Smooth horizon atmospheric blend
          float fogFactor = smoothstep(26.0, 68.0, length(xz));
          col = mix(col, vec3(0.09, 0.15, 0.27), fogFactor * 0.9);

          gl_FragColor = vec4(col, 1.0);
        }
      `,
    });

    const ocean = new THREE.Mesh(geo, mat);
    ocean.position.y = -0.18;
    ocean.receiveShadow = true;
    this.group.add(ocean);
  }

  _buildClouds() {
    const cloudMat = new THREE.MeshStandardMaterial({
      color: '#fff4e3',
      emissive: '#4d3524',
      emissiveIntensity: 0.18,
      roughness: 0.95,
      transparent: true,
      opacity: 0.36,
      depthWrite: false,
    });
    const puffGeo = new THREE.DodecahedronGeometry(1.0, 1);

    for (let i = 0; i < 10; i++) {
      const g = new THREE.Group();
      const puffs = 3 + (i % 3);
      for (let j = 0; j < puffs; j++) {
        const m = new THREE.Mesh(puffGeo, cloudMat);
        m.position.set((j - 1) * 1.5, (j % 2) * 0.28, ((j * 7) % 3 - 1) * 0.6);
        m.scale.set(1.6 + (j % 2) * 0.6, 0.55, 1.15);
        g.add(m);
      }
      const angle = (i / 10) * Math.PI * 2;
      const radius = 19 + (i % 3) * 5.5;
      const height = 8.2 + (i % 4) * 1.4;
      g.position.set(Math.cos(angle) * radius, height, Math.sin(angle) * radius);
      this.group.add(g);
      this.clouds.push({
        group: g,
        angle,
        radius,
        height,
        speed: 0.015 + (i % 3) * 0.006,
      });
    }
  }

  _buildGoldenMotes() {
    const count = 90;
    const positions = new Float32Array(count * 3);
    this.moteBaseY = new Float32Array(count);
    for (let i = 0; i < count; i++) {
      const r = Math.sqrt(Math.random()) * 13.5;
      const a = Math.random() * Math.PI * 2;
      const y = 0.8 + Math.random() * 4.2;
      positions[i * 3] = Math.cos(a) * r;
      positions[i * 3 + 1] = y;
      positions[i * 3 + 2] = Math.sin(a) * r;
      this.moteBaseY[i] = y;
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    const mat = new THREE.PointsMaterial({
      color: '#ffdf8c',
      size: 0.14,
      transparent: true,
      opacity: 0.55,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    this.motes = new THREE.Points(geo, mat);
    this.group.add(this.motes);
  }

  _buildHarbors(boardData) {
    const woodMat = new THREE.MeshStandardMaterial({
      color: '#6b4528',
      roughness: 0.85,
      metalness: 0.05,
    });
    const hullMat = new THREE.MeshStandardMaterial({
      color: '#5a341c',
      roughness: 0.72,
      metalness: 0.08,
    });
    const trimMat = new THREE.MeshStandardMaterial({
      color: '#d4a650',
      roughness: 0.4,
      metalness: 0.55,
    });
    const lanternMat = new THREE.MeshStandardMaterial({
      color: '#ffe08a',
      emissive: '#ffb84d',
      emissiveIntensity: 1.8,
    });

    const postGeo = new THREE.CylinderGeometry(0.055, 0.065, 0.65, 6);
    const plankGeo = new THREE.BoxGeometry(0.16, 0.06, 1.0);

    for (const harbor of boardData.harbors) {
      const v1 = boardData.vertices[harbor.v1];
      const v2 = boardData.vertices[harbor.v2];
      const hx = harbor.x * this.worldScale;
      const hz = harbor.z * this.worldScale;
      const harborPos = new THREE.Vector3(hx, -0.05, hz);

      // Twin handcrafted wooden piers connecting both harbor vertices toward the boat
      for (const v of [v1, v2]) {
        const start = new THREE.Vector3(v.x * this.worldScale, 0.24, v.z * this.worldScale);
        const target = start.clone().lerp(harborPos, 0.58);
        target.y = 0.06;
        const dir = target.clone().sub(start);
        const len = dir.length();
        const mid = start.clone().add(target).multiplyScalar(0.5);

        const pier = new THREE.Mesh(plankGeo, woodMat);
        pier.scale.set(1.2, 1.0, len);
        pier.position.copy(mid);
        pier.lookAt(target);
        pier.castShadow = true;
        pier.receiveShadow = true;
        this.group.add(pier);

        const post = new THREE.Mesh(postGeo, woodMat);
        post.position.set(target.x, -0.04, target.z);
        post.castShadow = true;
        this.group.add(post);
      }

      // 3D Miniature Sailboat with readable painted sail
      const boat = new THREE.Group();
      boat.position.set(hx, -0.06, hz);
      // Orient boat broadside nicely toward center/viewer
      boat.rotation.y = -harbor.angle + Math.PI * 0.5;

      // Hull
      const hullGeo = new THREE.CylinderGeometry(0.46, 0.28, 0.34, 8);
      hullGeo.scale(1.35, 1.0, 0.68);
      const hull = new THREE.Mesh(hullGeo, hullMat);
      hull.position.y = 0.06;
      hull.castShadow = true;
      boat.add(hull);

      // Brass deck trim
      const deck = new THREE.Mesh(
        new THREE.CylinderGeometry(0.42, 0.42, 0.05, 8).scale(1.28, 1.0, 0.62),
        trimMat
      );
      deck.position.y = 0.23;
      boat.add(deck);

      // Mast
      const mast = new THREE.Mesh(
        new THREE.CylinderGeometry(0.035, 0.045, 1.48, 8),
        woodMat
      );
      mast.position.y = 0.92;
      mast.castShadow = true;
      boat.add(mast);

      // Two back-to-back FrontSide sails so harbor text NEVER appears mirrored from any angle!
      const sailTex = createSailTexture(harbor.kind);
      const sailMat = new THREE.MeshStandardMaterial({
        map: sailTex,
        emissiveMap: sailTex,
        emissive: new THREE.Color('#fff5e0'),
        emissiveIntensity: 0.24,
        roughness: 0.62,
        metalness: 0.04,
        side: THREE.FrontSide,
      });
      const sailGeo = new THREE.PlaneGeometry(1.12, 1.06);
      const sailFront = new THREE.Mesh(sailGeo, sailMat);
      sailFront.position.set(0, 1.04, 0.068);
      sailFront.castShadow = true;
      const sailBack = new THREE.Mesh(sailGeo, sailMat);
      sailBack.position.set(0, 1.04, 0.048);
      sailBack.rotation.y = Math.PI;
      sailBack.castShadow = true;
      boat.add(sailFront, sailBack);

      // Tiny warm glowing bow lantern (catches bloom!)
      const lantern = new THREE.Mesh(new THREE.SphereGeometry(0.075, 8, 8), lanternMat);
      lantern.position.set(0.56, 0.34, 0);
      boat.add(lantern);

      this.group.add(boat);
      this.boats.push({
        group: boat,
        baseY: -0.06,
        phase: harbor.id * 0.95,
      });
    }
  }

  update(elapsed) {
    if (this.oceanUniforms) {
      this.oceanUniforms.uTime.value = elapsed;
    }
    for (const c of this.clouds) {
      c.angle += c.speed * 0.016;
      c.group.position.x = Math.cos(c.angle) * c.radius;
      c.group.position.z = Math.sin(c.angle) * c.radius;
      c.group.position.y = c.height + Math.sin(elapsed * 0.4 + c.angle) * 0.25;
      c.group.lookAt(0, c.height, 0);
    }
    for (const b of this.boats) {
      b.group.position.y = b.baseY + Math.sin(elapsed * 1.85 + b.phase) * 0.065;
      b.group.rotation.z = Math.sin(elapsed * 1.45 + b.phase) * 0.075;
      b.group.rotation.x = Math.cos(elapsed * 1.2 + b.phase) * 0.045;
    }
    if (this.motes) {
      const pos = this.motes.geometry.attributes.position;
      for (let i = 0; i < pos.count; i++) {
        pos.setY(i, this.moteBaseY[i] + Math.sin(elapsed * 0.9 + i * 1.7) * 0.35);
      }
      pos.needsUpdate = true;
      this.motes.rotation.y = elapsed * 0.015;
    }
  }

  dispose() {
    const disposedGeos = new Set();
    const disposedMats = new Set();
    const disposedTex = new Set();
    this.group.traverse((obj) => {
      if (obj.geometry && !disposedGeos.has(obj.geometry)) {
        disposedGeos.add(obj.geometry);
        obj.geometry.dispose?.();
      }
      const mats = Array.isArray(obj.material) ? obj.material : obj.material ? [obj.material] : [];
      for (const m of mats) {
        if (!m || disposedMats.has(m)) continue;
        disposedMats.add(m);
        for (const k of ['map', 'emissiveMap', 'bumpMap', 'roughnessMap']) {
          const t = m[k];
          if (t && !disposedTex.has(t)) {
            disposedTex.add(t);
            t.dispose?.();
          }
        }
        m.dispose?.();
      }
    });
    this.clouds = [];
    this.boats = [];
    this.motes = null;
    this.oceanUniforms = null;
    this.scene.remove(this.group);
  }
}
