/**
 * Main Three.js WebGL scene controller: ACESFilmic renderer, UnrealBloomPass,
 * golden-hour + twilight-rim cinematic lighting, smooth OrbitControls + presets,
 * Epic/Balanced quality toggle, raycaster picking, and 60fps loop.
 */
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

import { OceanAndSky } from './OceanAndSky.js';
import { buildHexTile } from './HexBuilder.js';
import { disposeTerrainMaterialCache } from './TerrainMaterials.js';

export const WORLD_SCALE = 2.35;

export class CatanScene {
  constructor(canvas, callbacks = {}) {
    this.canvas = canvas;
    this.callbacks = callbacks; // { onTargetClick, onTargetHover }
    this.quality = 'epic'; // 'epic' | 'balanced'
    this._disposed = false;

    this.scene = new THREE.Scene();
    this.scene.fog = new THREE.FogExp2('#132038', 0.0115);

    const w = window.innerWidth;
    const h = window.innerHeight;
    this.camera = new THREE.PerspectiveCamera(44, w / h, 0.2, 220);
    this.camera.position.set(0, 18.5, 19.5);

    this.renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: true,
      powerPreference: 'high-performance',
    });
    this.renderer.setSize(w, h);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.10;

    // Post-processing: RenderPass -> selective UnrealBloomPass -> OutputPass
    this.composer = new EffectComposer(this.renderer);
    this.renderPass = new RenderPass(this.scene, this.camera);
    this.composer.addPass(this.renderPass);
    this.bloomPass = new UnrealBloomPass(new THREE.Vector2(w, h), 0.30, 0.44, 0.86);
    this.composer.addPass(this.bloomPass);
    this.outputPass = new OutputPass();
    this.composer.addPass(this.outputPass);

    // Smooth collector's tabletop OrbitControls
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.075;
    this.controls.target.set(0, 0.25, 0);
    this.controls.minDistance = 8.5;
    this.controls.maxDistance = 36;
    this.controls.minPolarAngle = 0.16;
    this.controls.maxPolarAngle = Math.PI * 0.445;

    this._setupEnvironment();
    this._setupLights();

    this.boardGroup = new THREE.Group();
    this.scene.add(this.boardGroup);
    this.oceanAndSky = null;
    this.hexEntries = new Map();
    this.boardData = null;

    // Plug-in controllers wired in Task 8 (PiecesBuilder, Dice3D, AnimationQueue)
    this.piecesCtrl = null;
    this.diceCtrl = null;
    this.animQueue = null;

    // Camera preset lerping
    this._camLerp = null;
    this._celebrating = false;

    // Picking & touch distinction (drag vs tap)
    this.raycaster = new THREE.Raycaster();
    this.pointer = new THREE.Vector2();
    this._downPos = null;
    this._bindEvents();

    this.clock = new THREE.Clock();
    this._raf = null;
    this._startLoop();
  }

  _setupEnvironment() {
    // Procedural golden-hour + twilight HDRI environment via PMREMGenerator
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    pmrem.compileEquirectangularShader();

    const envScene = new THREE.Scene();
    const domeGeo = new THREE.SphereGeometry(40, 24, 16);
    const domeMat = new THREE.ShaderMaterial({
      side: THREE.BackSide,
      uniforms: {
        uSunDir: { value: new THREE.Vector3(16, 22, -14).normalize() },
      },
      vertexShader: `
        varying vec3 vDir;
        void main() {
          vDir = normalize(position);
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }
      `,
      fragmentShader: `
        uniform vec3 uSunDir;
        varying vec3 vDir;
        void main() {
          vec3 d = normalize(vDir);
          float h = clamp(d.y * 0.5 + 0.5, 0.0, 1.0);
          vec3 seaFloor = vec3(0.08, 0.17, 0.26);
          vec3 horizon  = vec3(0.32, 0.46, 0.62);
          vec3 zenith   = vec3(0.09, 0.18, 0.36);
          vec3 col = h < 0.5
            ? mix(seaFloor, horizon, smoothstep(0.0, 0.5, h))
            : mix(horizon, zenith, smoothstep(0.5, 1.0, h));

          float sunDot = max(dot(d, uSunDir), 0.0);
          col += vec3(1.5, 0.98, 0.54) * pow(sunDot, 10.0) * 0.95;
          col += vec3(2.4, 1.95, 1.25) * pow(sunDot, 96.0);

          float rimDot = max(dot(d, normalize(vec3(-0.7, 0.35, 0.7))), 0.0);
          col += vec3(0.28, 0.52, 0.88) * pow(rimDot, 5.0) * 0.45;
          gl_FragColor = vec4(col, 1.0);
        }
      `,
    });
    const dome = new THREE.Mesh(domeGeo, domeMat);
    envScene.add(dome);

    this._envRT = pmrem.fromScene(envScene, 0.035);
    this.scene.environment = this._envRT.texture;
    this.scene.environmentIntensity = 0.72;

    domeGeo.dispose();
    domeMat.dispose();
    pmrem.dispose();
  }

  _setupLights() {
    // Twilight sky + warm ground bounce fill
    const hemi = new THREE.HemisphereLight('#a6cbff', '#573b24', 0.82);
    this.scene.add(hemi);

    // Golden-hour epic directional sun casting soft miniature shadows
    this.sunLight = new THREE.DirectionalLight('#ffdfa6', 2.45);
    this.sunLight.position.set(16, 22, -14);
    this.sunLight.castShadow = true;
    this.sunLight.shadow.mapSize.set(2048, 2048);
    this.sunLight.shadow.camera.near = 2;
    this.sunLight.shadow.camera.far = 60;
    const d = 15.5;
    this.sunLight.shadow.camera.left = -d;
    this.sunLight.shadow.camera.right = d;
    this.sunLight.shadow.camera.top = d;
    this.sunLight.shadow.camera.bottom = -d;
    this.sunLight.shadow.bias = -0.0004;
    this.sunLight.shadow.normalBias = 0.03;
    this.scene.add(this.sunLight);

    // Cool sapphire epic rim light carving crisp silhouettes on peaks & castles
    const rim = new THREE.DirectionalLight('#78b4ff', 1.05);
    rim.position.set(-15, 9, 16);
    this.scene.add(rim);

    // Subtle warm tabletop centerpiece glow
    const centerGlow = new THREE.PointLight('#ffbe6a', 0.58, 22);
    centerGlow.position.set(0, 5.5, 0);
    this.scene.add(centerGlow);
  }

  attachControllers(piecesCtrl, diceCtrl, animQueue) {
    this.piecesCtrl = piecesCtrl;
    this.diceCtrl = diceCtrl;
    this.animQueue = animQueue;
  }

  worldPos(x, z, y = 0.42) {
    return new THREE.Vector3(x * WORLD_SCALE, y, z * WORLD_SCALE);
  }

  projectToScreen(vec3) {
    const p = vec3.clone().project(this.camera);
    return {
      x: (p.x * 0.5 + 0.5) * window.innerWidth,
      y: (-p.y * 0.5 + 0.5) * window.innerHeight,
      visible: p.z < 1,
    };
  }

  loadBoard(boardData) {
    // Clear prior ocean cleanly; _buildHexTiles disposes & replaces boardGroup geometries
    if (this.oceanAndSky) {
      this.oceanAndSky.dispose();
      this.oceanAndSky = null;
    }
    this.hexEntries.clear();
    this.boardData = boardData;

    this.oceanAndSky = new OceanAndSky(this.scene, boardData, WORLD_SCALE);
    this._buildHexTiles();

    if (this.piecesCtrl) {
      this.piecesCtrl.initForBoard(boardData);
    }
  }

  _buildHexTiles() {
    const blockedIds = new Set();
    for (const [hid, entry] of this.hexEntries.entries()) {
      if (entry.isRobberBlocked) blockedIds.add(hid);
    }
    while (this.boardGroup.children.length > 0) {
      const child = this.boardGroup.children[0];
      this.boardGroup.remove(child);
      child.traverse((obj) => {
        if (obj.geometry && !obj.userData?.sharedGeo) obj.geometry.dispose();
      });
    }
    this.hexEntries.clear();
    if (!this.boardData) return;
    for (const hx of this.boardData.hexes) {
      const entry = buildHexTile(hx, WORLD_SCALE, this.quality);
      if (blockedIds.has(hx.id)) entry.setRobberBlocked(true);
      this.boardGroup.add(entry.group);
      this.hexEntries.set(hx.id, entry);
    }
  }

  syncState(gameView) {
    if (!gameView || !gameView.board) return;
    if (!this.boardData || this._boardChanged(gameView.board)) {
      this.loadBoard(gameView.board);
    }
    for (const [hid, entry] of this.hexEntries.entries()) {
      entry.setRobberBlocked(hid === gameView.robber_hex);
    }
    if (this.piecesCtrl) {
      this.piecesCtrl.syncPieces(gameView);
    }
  }

  _boardChanged(newBoard) {
    if (!this.boardData) return true;
    for (let i = 0; i < 19; i++) {
      const a = this.boardData.hexes[i];
      const b = newBoard.hexes[i];
      if (!a || !b || a.terrain !== b.terrain || a.number !== b.number) return true;
    }
    const oldHarbors = this.boardData.harbors || [];
    const newHarbors = newBoard.harbors || [];
    if (oldHarbors.length !== newHarbors.length) return true;
    for (let i = 0; i < newHarbors.length; i++) {
      if (
        oldHarbors[i].kind !== newHarbors[i].kind ||
        oldHarbors[i].edge_id !== newHarbors[i].edge_id
      ) {
        return true;
      }
    }
    return false;
  }

  getHexEntry(hexId) {
    return this.hexEntries.get(hexId) || null;
  }

  setQuality(mode) {
    const next = mode === 'balanced' ? 'balanced' : 'epic';
    const changed = next !== this.quality;
    this.quality = next;
    const pr = this.quality === 'epic' ? Math.min(window.devicePixelRatio || 1, 2) : 1;
    this.renderer.setPixelRatio(pr);
    this.bloomPass.enabled = this.quality === 'epic';
    const s = this.quality === 'epic' ? 2048 : 1024;
    if (this.sunLight.shadow.mapSize.x !== s) {
      this.sunLight.shadow.mapSize.set(s, s);
      if (this.sunLight.shadow.map) {
        this.sunLight.shadow.map.dispose();
        this.sunLight.shadow.map = null;
      }
    }
    if (changed && this.boardData) {
      this._buildHexTiles();
    }
    this._onResize();
  }

  setCameraPreset(preset) {
    this._celebrating = false;
    let pos, tgt;
    if (preset === 'top') {
      pos = new THREE.Vector3(0, 26.5, 3.2);
      tgt = new THREE.Vector3(0, 0.25, 0);
    } else if (preset === 'iso') {
      pos = new THREE.Vector3(14.5, 16.0, 15.5);
      tgt = new THREE.Vector3(0, 0.25, 0);
    } else {
      pos = new THREE.Vector3(0, 18.5, 19.5);
      tgt = new THREE.Vector3(0, 0.25, 0);
    }
    this._camLerp = {
      startPos: this.camera.position.clone(),
      endPos: pos,
      startTgt: this.controls.target.clone(),
      endTgt: tgt,
      t: 0,
      dur: 0.72,
    };
  }

  startVictoryOrbit() {
    this._celebrating = true;
  }

  stopVictoryOrbit() {
    this._celebrating = false;
  }

  setInteractiveTargets(mode, ids, colorHex) {
    this._selectedTouchHit = null;
    if (this.piecesCtrl) {
      this.piecesCtrl.showTargets(mode, ids, colorHex);
    }
  }

  setMultiInteractiveTargets(groups, colorHex) {
    this._selectedTouchHit = null;
    if (this.piecesCtrl) {
      this.piecesCtrl.showMultiTargets(groups, colorHex);
    }
  }

  clearInteractiveTargets() {
    this._selectedTouchHit = null;
    if (this.piecesCtrl) {
      this.piecesCtrl.clearTargets();
    }
  }

  _bindEvents() {
    this._activePointers = new Set();

    this._boundResize = () => this._onResize();
    window.addEventListener('resize', this._boundResize);

    this._boundPointerDown = (e) => {
      this._activePointers.add(e.pointerId);
      this._camLerp = null;
      this._celebrating = false;

      // Ignore secondary/middle mouse clicks and multi-touch pinch gestures for board taps
      if (this._activePointers.size > 1 || (e.pointerType !== 'touch' && e.button !== 0)) {
        this._downPos = null;
        return;
      }
      this._downPos = {
        x: e.clientX,
        y: e.clientY,
        pointerType: e.pointerType,
        pointerId: e.pointerId,
        button: e.button,
      };
    };

    this._boundPointerMove = (e) => {
      if (e.pointerType === 'touch') return;
      // Pause hover picking while dragging or holding any mouse button (orbit/pan/zoom)
      if (this._downPos || (e.buttons && e.buttons !== 0)) {
        if (this.piecesCtrl) this.piecesCtrl.setHoveredTarget(null);
        if (this.callbacks.onTargetHover) this.callbacks.onTargetHover(null, e.clientX, e.clientY);
        return;
      }
      if (!this.piecesCtrl || !this.piecesCtrl.hasActiveTargets()) {
        this.canvas.style.cursor = 'grab';
        if (this.callbacks.onTargetHover) this.callbacks.onTargetHover(null, e.clientX, e.clientY);
        return;
      }
      const hit = this._pickTarget(e.clientX, e.clientY);
      this.piecesCtrl.setHoveredTarget(hit);
      this.canvas.style.cursor = hit ? 'pointer' : 'grab';
      if (this.callbacks.onTargetHover) {
        this.callbacks.onTargetHover(hit, e.clientX, e.clientY);
      }
    };

    this._boundPointerLeave = () => {
      if (this.piecesCtrl) this.piecesCtrl.setHoveredTarget(null);
      if (this.callbacks.onTargetHover) this.callbacks.onTargetHover(null, 0, 0);
    };

    this._boundPointerCancel = (e) => {
      this._activePointers.delete(e.pointerId);
      if (this._downPos?.pointerId === e.pointerId) {
        this._downPos = null;
      }
    };

    this._boundPointerUp = (e) => {
      this._activePointers.delete(e.pointerId);
      const down = this._downPos;
      if (!down || down.pointerId !== e.pointerId) return;
      this._downPos = null;

      const pType = e.pointerType || down.pointerType || 'mouse';
      if (pType !== 'touch' && e.button !== 0) return;
      const dist = Math.hypot(e.clientX - down.x, e.clientY - down.y);
      if (dist > 8) return; // Was an orbit drag, not a tap/click
      if (!this.piecesCtrl || !this.piecesCtrl.hasActiveTargets()) return;
      const hit = this._pickTarget(e.clientX, e.clientY);
      this.handlePointerSelectOrConfirm(hit, pType);
    };

    this.canvas.addEventListener('pointerdown', this._boundPointerDown);
    this.canvas.addEventListener('pointermove', this._boundPointerMove);
    this.canvas.addEventListener('pointerleave', this._boundPointerLeave);
    this.canvas.addEventListener('pointercancel', this._boundPointerCancel);
    this.canvas.addEventListener('pointerup', this._boundPointerUp);
  }

  handlePointerSelectOrConfirm(hit, pointerType = 'mouse') {
    if (!hit) {
      if (this._selectedTouchHit) {
        this._selectedTouchHit = null;
        this.piecesCtrl?.setSelectedTarget(null);
        this.callbacks.onTargetSelect?.(null);
      }
      return;
    }

    const isBuildable = hit.targetMode === 'road' || hit.targetMode === 'settlement' || hit.targetMode === 'city';
    if (pointerType === 'touch' && isBuildable) {
      const prev = this._selectedTouchHit;
      if (prev && prev.targetMode === hit.targetMode && prev.id === hit.id) {
        this._selectedTouchHit = null;
        this.piecesCtrl?.setSelectedTarget(null);
        this.callbacks.onTargetSelect?.(null);
        this.callbacks.onTargetClick?.(hit);
      } else {
        this._selectedTouchHit = hit;
        this.piecesCtrl?.setSelectedTarget(hit);
        this.callbacks.onTargetSelect?.(hit);
      }
      return;
    }

    this._selectedTouchHit = null;
    this.piecesCtrl?.setSelectedTarget(null);
    this.callbacks.onTargetClick?.(hit);
  }

  _pickTarget(clientX, clientY) {
    const rect = this.canvas.getBoundingClientRect();
    this.pointer.x = ((clientX - rect.left) / rect.width) * 2 - 1;
    this.pointer.y = -((clientY - rect.top) / rect.height) * 2 + 1;
    this.raycaster.setFromCamera(this.pointer, this.camera);
    const meshes = this.piecesCtrl.getTargetColliders();
    const hits = this.raycaster.intersectObjects(meshes, false);
    if (hits.length === 0) return null;

    // Strict priority: vertex targets (settlement / city) beat road edges when both intersect
    const vertexHit = hits.find(
      (h) => h.object.userData.targetMode === 'settlement' || h.object.userData.targetMode === 'city'
    );
    if (vertexHit) return vertexHit.object.userData;
    return hits[0].object.userData; // { targetMode, id }
  }

  _onResize() {
    if (this._disposed) return;
    const w = Math.max(1, window.innerWidth);
    const h = Math.max(1, window.innerHeight);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
    this.composer.setSize(w, h);
    this.bloomPass.setSize(w, h);
  }

  _startLoop() {
    const tick = () => {
      if (this._disposed) return;
      this._raf = requestAnimationFrame(tick);
      if (document.hidden) return;
      const dt = Math.min(this.clock.getDelta(), 0.05);
      const elapsed = this.clock.elapsedTime;

      // Camera preset glide
      if (this._camLerp) {
        this._camLerp.t += dt / this._camLerp.dur;
        const k = Math.min(1, this._camLerp.t);
        const ease = 1 - Math.pow(1 - k, 3);
        this.camera.position.lerpVectors(this._camLerp.startPos, this._camLerp.endPos, ease);
        this.controls.target.lerpVectors(this._camLerp.startTgt, this._camLerp.endTgt, ease);
        if (k >= 1) this._camLerp = null;
      } else if (this._celebrating) {
        const a = elapsed * 0.25;
        this.camera.position.x = Math.sin(a) * 19;
        this.camera.position.z = Math.cos(a) * 19;
        this.camera.position.y = 14.5 + Math.sin(elapsed * 0.6) * 1.2;
      }

      this.controls.update();

      if (this.oceanAndSky) {
        this.oceanAndSky.update(elapsed, dt);
      }
      for (const entry of this.hexEntries.values()) {
        for (const fn of entry.animatables) {
          fn(elapsed, dt);
        }
      }
      if (this.piecesCtrl) {
        this.piecesCtrl.update(elapsed, dt);
      }
      if (this.diceCtrl) {
        this.diceCtrl.update(dt);
      }
      if (this.animQueue) {
        this.animQueue.update(dt, elapsed);
      }

      if (this.quality === 'epic') {
        this.composer.render();
      } else {
        this.renderer.render(this.scene, this.camera);
      }
    };
    tick();
  }

  dispose() {
    if (this._disposed) return;
    this._disposed = true;
    if (this._raf !== null) {
      cancelAnimationFrame(this._raf);
      this._raf = null;
    }

    if (this._boundResize) {
      window.removeEventListener('resize', this._boundResize);
    }
    if (this.canvas) {
      if (this._boundPointerDown) this.canvas.removeEventListener('pointerdown', this._boundPointerDown);
      if (this._boundPointerMove) this.canvas.removeEventListener('pointermove', this._boundPointerMove);
      if (this._boundPointerUp) this.canvas.removeEventListener('pointerup', this._boundPointerUp);
      if (this._boundPointerLeave) this.canvas.removeEventListener('pointerleave', this._boundPointerLeave);
      if (this._boundPointerCancel) this.canvas.removeEventListener('pointercancel', this._boundPointerCancel);
    }
    this._activePointers?.clear();

    if (this.oceanAndSky) {
      this.oceanAndSky.dispose();
      this.oceanAndSky = null;
    }

    this.controls?.dispose?.();
    for (const pass of this.composer?.passes || []) {
      pass.dispose?.();
    }
    this.renderPass = null;
    this.bloomPass = null;
    this.outputPass = null;
    this.composer?.dispose?.();

    const disposedGeos = new Set();
    const disposedMats = new Set();
    const disposedTex = new Set();
    const texKeys = [
      'map',
      'alphaMap',
      'aoMap',
      'bumpMap',
      'displacementMap',
      'emissiveMap',
      'envMap',
      'lightMap',
      'metalnessMap',
      'normalMap',
      'roughnessMap',
      'specularMap',
    ];

    const disposeMaterial = (mat) => {
      if (!mat || disposedMats.has(mat)) return;
      disposedMats.add(mat);
      for (const key of texKeys) {
        const tex = mat[key];
        if (tex && !disposedTex.has(tex)) {
          disposedTex.add(tex);
          tex.dispose?.();
        }
      }
      if (mat.uniforms) {
        for (const u of Object.values(mat.uniforms)) {
          if (u?.value?.isTexture && !disposedTex.has(u.value)) {
            disposedTex.add(u.value);
            u.value.dispose?.();
          }
        }
      }
      mat.dispose?.();
    };

    this.scene?.traverse((obj) => {
      if (obj.geometry && !disposedGeos.has(obj.geometry)) {
        disposedGeos.add(obj.geometry);
        obj.geometry.dispose?.();
      }
      if (Array.isArray(obj.material)) {
        obj.material.forEach(disposeMaterial);
      } else if (obj.material) {
        disposeMaterial(obj.material);
      }
    });

    if (this.scene?.environment) {
      this.scene.environment.dispose?.();
      this.scene.environment = null;
    }
    if (this._envRT) {
      this._envRT.dispose?.();
      this._envRT = null;
    }
    if (this.sunLight?.shadow?.map) {
      this.sunLight.shadow.map.dispose();
      this.sunLight.shadow.map = null;
    }

    disposeTerrainMaterialCache();
    this.hexEntries.clear();
    this.boardData = null;
    this.piecesCtrl = null;
    this.diceCtrl = null;
    this.animQueue = null;

    this.renderer?.dispose?.();
  }
}
