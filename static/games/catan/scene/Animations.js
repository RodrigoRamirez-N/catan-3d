/**
 * Ordered cinematic AnimationQueue choreographing server game events in 3D:
 * - 3D Dice toss
 * - Hex lift + golden light pillar + arcing luminous 3D resource orbs + floating +N labels
 * - Road snap-down with dust burst
 * - Settlement drop-bounce + glowing window ignition
 * - City epic golden rune circle + vertical forge light surge + fortress rise + embers
 * - Robber dark-violet shadow vortex swoop + impact shockwave
 * - Shadow steal-arc, Longest Road / Largest Army fanfare, Victory fireworks
 */
import * as THREE from 'three';
import { WORLD_SCALE } from './CatanScene.js';

const RESOURCE_META = {
  wood:  { color: '#38c76a', label: 'Madera',   icon: '🌲' },
  brick: { color: '#f26b3a', label: 'Ladrillo', icon: '🧱' },
  sheep: { color: '#b4f06c', label: 'Lana',     icon: '🐑' },
  wheat: { color: '#ffd24c', label: 'Trigo',    icon: '🌾' },
  ore:   { color: '#8ac8ff', label: 'Mineral',  icon: '⛏' },
};

function createSoftBeamMaterial(colorHex) {
  return new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    side: THREE.DoubleSide,
    uniforms: {
      uColor: { value: new THREE.Color(colorHex) },
      uOpacity: { value: 0.0 },
    },
    vertexShader: `
      varying vec2 vUv;
      void main() {
        vUv = uv;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: `
      uniform vec3 uColor;
      uniform float uOpacity;
      varying vec2 vUv;
      void main() {
        float fadeTop = pow(1.0 - vUv.y, 1.85);
        float fadeBot = smoothstep(0.0, 0.12, vUv.y);
        float a = fadeTop * fadeBot * uOpacity;
        gl_FragColor = vec4(uColor, a);
      }
    `,
  });
}

export class AnimationQueue {
  constructor(sceneCtrl, piecesCtrl, diceCtrl, audioCtrl, hudCallbacks = {}) {
    this.sceneCtrl = sceneCtrl;
    this.piecesCtrl = piecesCtrl;
    this.diceCtrl = diceCtrl;
    this.audio = audioCtrl;
    this.hud = hudCallbacks; // { onResourcePulse, onAwardBanner, onVictoryBanner }

    this.fxGroup = new THREE.Group();
    this.sceneCtrl.scene.add(this.fxGroup);
    this.labelContainer = hudCallbacks.labelContainer || document.getElementById('floating-labels');

    this.queue = [];
    this.processing = false;
    this.effects = []; // Active frame-driven 3D FX objects
    this._waitResolvers = new Map();
    this._drainToken = 0;
    this.viewerId = null;
    this.lastGameView = null;
  }

  setContext(viewerId, gameView) {
    this.viewerId = viewerId;
    this.lastGameView = gameView;
  }

  clear() {
    this._drainToken += 1;
    this.queue = [];
    this.processing = false;
    for (const [timerId, resolve] of this._waitResolvers.entries()) {
      clearTimeout(timerId);
      resolve();
    }
    this._waitResolvers.clear();
    if (this.diceCtrl && this.diceCtrl.cancel) {
      this.diceCtrl.cancel();
    }
    for (const fx of this.effects) {
      try {
        if (fx.cleanup) fx.cleanup();
      } catch {
        // Ignore cleanup errors on leave
      }
    }
    this.effects = [];
    while (this.fxGroup.children.length > 0) {
      this.fxGroup.remove(this.fxGroup.children[0]);
    }
    if (this.labelContainer) {
      this.labelContainer.innerHTML = '';
    }
  }

  enqueue(events) {
    if (!events || events.length === 0) return;
    for (const ev of events) {
      this.queue.push(ev);
    }
    if (!this.processing) {
      this._drain();
    }
  }

  async _drain() {
    const token = this._drainToken;
    this.processing = true;
    while (this.queue.length > 0 && token === this._drainToken) {
      const ev = this.queue.shift();
      // Gently speed up if several events queued during rapid bot play
      const speed = this.queue.length > 4 ? 1.45 : 1.0;
      try {
        await this._playEvent(ev, speed);
      } catch (err) {
        console.warn('Animation event warning:', err);
      }
      if (token !== this._drainToken) break;
    }
    if (token === this._drainToken) {
      this.processing = false;
    }
  }

  async _playEvent(ev, speed) {
    const p = ev.payload || {};
    switch (ev.type) {
      case 'dice_rolled':
        if (this.audio) this.audio.play('dice');
        await this.diceCtrl.roll(p.d1, p.d2, speed);
        if (p.total === 7 && this.audio) this.audio.play('robber');
        break;

      case 'resources_produced':
        await this._animResourcesProduced(p, speed);
        break;

      case 'road_built':
        if (this.audio) this.audio.play('wood_build');
        await this._animRoadBuilt(p, speed);
        break;

      case 'settlement_built':
        if (this.audio) this.audio.play('wood_build');
        await this._animSettlementBuilt(p, speed);
        break;

      case 'city_built':
        if (this.audio) this.audio.play('city_upgrade');
        await this._animCityBuilt(p, speed);
        break;

      case 'robber_moved':
        if (this.audio) this.audio.play('robber');
        await this._animRobberMoved(p, speed);
        break;

      case 'resource_stolen':
        if (this.audio) this.audio.play('card');
        this._spawnStealArc(p);
        await this._wait(360 / speed);
        break;

      case 'dev_card_bought':
      case 'dev_card_played':
        if (this.audio) this.audio.play('card');
        break;

      case 'bank_trade':
      case 'trade_completed':
        if (this.audio) this.audio.play('trade');
        break;

      case 'award_changed':
        if (p.new_holder) {
          if (this.audio) this.audio.play('award');
          this._spawnCelebrationSparks(new THREE.Vector3(0, 2.5, 0), 36, '#ffd966');
          if (this.hud.onAwardBanner) this.hud.onAwardBanner(p);
          await this._wait(650 / speed);
        }
        break;

      case 'game_won':
        if (this.audio) this.audio.play('victory');
        this.sceneCtrl.startVictoryOrbit();
        for (let i = 0; i < 4; i++) {
          const a = (i / 4) * Math.PI * 2;
          this._spawnCelebrationSparks(
            new THREE.Vector3(Math.cos(a) * 4.5, 3.2 + i * 0.4, Math.sin(a) * 4.5),
            44,
            i % 2 === 0 ? '#ffdd66' : '#ff8c42'
          );
        }
        if (this.hud.onVictoryBanner) this.hud.onVictoryBanner(p);
        break;

      default:
        break;
    }
  }

  _wait(ms) {
    return new Promise((resolve) => {
      let timerId = null;
      const done = () => {
        if (timerId !== null) {
          this._waitResolvers.delete(timerId);
        }
        resolve();
      };
      timerId = setTimeout(done, ms);
      this._waitResolvers.set(timerId, done);
    });
  }

  _spawnFloatingLabel(worldPos, text, colorHex) {
    if (!this.labelContainer) return;
    const screen = this.sceneCtrl.projectToScreen(worldPos);
    if (!screen.visible) return;
    const el = document.createElement('div');
    el.className = 'floating-res-label';
    el.textContent = text;
    el.style.left = `${screen.x}px`;
    el.style.top = `${screen.y}px`;
    el.style.setProperty('--res-color', colorHex);
    this.labelContainer.appendChild(el);
    setTimeout(() => el.remove(), 1450);
  }

  // ------------------------------------------------------------------
  // 1. Resource Production Spectacle (Hex Lift + Golden Pillar + Arcing Orbs)
  // ------------------------------------------------------------------
  async _animResourcesProduced(payload, speed) {
    const payouts = payload.payouts || [];
    if (payouts.length === 0 || !this.sceneCtrl.boardData) return;

    if (this.audio) this.audio.play('resource_gain');

    const activatedHexIds = [...new Set(payouts.map((x) => x.hex_id))];
    const hexDur = 1.05 / speed;

    // Elevate & illuminate every activated hex + launch a golden light pillar
    for (const hid of activatedHexIds) {
      const entry = this.sceneCtrl.getHexEntry(hid);
      if (!entry) continue;
      const hx = this.sceneCtrl.boardData.hexes[hid];
      const center = this.sceneCtrl.worldPos(hx.x, hx.z, 0.48);

      // Vertical soft-fading golden aura pillar (no hard top edge!)
      const pillarMat = createSoftBeamMaterial('#ffdf78');
      const pillar = new THREE.Mesh(
        new THREE.CylinderGeometry(WORLD_SCALE * 0.56, WORLD_SCALE * 0.88, 3.6, 6, 1, true),
        pillarMat
      );
      pillar.rotation.y = Math.PI / 6;
      pillar.position.set(center.x, 2.05, center.z);
      this.fxGroup.add(pillar);

      this.effects.push({
        t: 0,
        dur: hexDur,
        update: (u) => {
          const lift = Math.sin(u * Math.PI);
          entry.group.position.y = entry.baseY + lift * 0.34;
          entry.glowRing.material.opacity = lift * 0.92;
          if (entry.tokenHalo) {
            entry.tokenHalo.material.opacity = lift * 0.95;
            const s = 1 + lift * 0.35;
            entry.tokenHalo.scale.set(s, s, 1);
          }
          if (entry.tokenFaceMat) {
            entry.tokenFaceMat.emissiveIntensity = lift * 0.7;
          }
          pillarMat.uniforms.uOpacity.value = lift * 0.58;
          pillar.scale.set(1 + u * 0.12, 0.75 + lift * 0.45, 1 + u * 0.12);
        },
        cleanup: () => {
          entry.group.position.y = entry.baseY;
          entry.glowRing.material.opacity = 0;
          if (entry.tokenHalo) entry.tokenHalo.material.opacity = 0;
          if (entry.tokenFaceMat) entry.tokenFaceMat.emissiveIntensity = 0;
          this.fxGroup.remove(pillar);
          pillar.geometry.dispose();
          pillarMat.dispose();
        },
      });
    }

    // Launch glowing 3D resource crystals arcing from hex center to each recipient building
    const orbDur = 0.78 / speed;
    let orbIdx = 0;
    for (const item of payouts) {
      const hx = this.sceneCtrl.boardData.hexes[item.hex_id];
      const v = this.sceneCtrl.boardData.vertices[item.vertex_id];
      const meta = RESOURCE_META[item.resource] || RESOURCE_META.wheat;
      const start = this.sceneCtrl.worldPos(hx.x, hx.z, 1.15);
      const end = this.sceneCtrl.worldPos(v.x, v.z, 1.08);
      const count = item.amount || 1;

      for (let k = 0; k < count; k++) {
        const delay = (orbIdx * 0.065) / speed;
        orbIdx++;

        const orbMat = new THREE.MeshStandardMaterial({
          color: meta.color,
          emissive: meta.color,
          emissiveIntensity: 2.3,
          roughness: 0.2,
          metalness: 0.3,
        });
        const orb = new THREE.Mesh(new THREE.OctahedronGeometry(0.24, 0), orbMat);
        orb.visible = false;
        this.fxGroup.add(orb);

        // Sparkle halo around crystal
        const haloMat = new THREE.MeshBasicMaterial({
          color: meta.color,
          transparent: true,
          opacity: 0.55,
          blending: THREE.AdditiveBlending,
          depthWrite: false,
        });
        const halo = new THREE.Mesh(new THREE.SphereGeometry(0.36, 8, 8), haloMat);
        orb.add(halo);

        const isLastForItem = k === count - 1;
        this.effects.push({
          t: -delay,
          dur: orbDur,
          update: (u) => {
            if (u < 0) return;
            orb.visible = true;
            const ease = 1 - Math.pow(1 - u, 2);
            orb.position.lerpVectors(start, end, ease);
            orb.position.y += Math.sin(u * Math.PI) * (2.4 + k * 0.45);
            orb.rotation.y += 0.18;
            orb.rotation.x += 0.12;
            const sc = u < 0.85 ? 1.0 : (1 - u) / 0.15;
            orb.scale.setScalar(Math.max(0.05, sc));
          },
          cleanup: () => {
            this.fxGroup.remove(orb);
            orb.geometry.dispose();
            orbMat.dispose();
            halo.geometry.dispose();
            haloMat.dispose();
            this._spawnBurst(end, meta.color, 10);
            if (isLastForItem) {
              this._spawnFloatingLabel(
                end.clone().add(new THREE.Vector3(0, 0.7, 0)),
                `+${count} ${meta.icon} ${meta.label}`,
                meta.color
              );
              if (item.player_id === this.viewerId && this.hud.onResourcePulse) {
                this.hud.onResourcePulse(item.resource, count);
              }
            }
          },
        });
      }
    }

    await this._wait(Math.min(1250, (760 + orbIdx * 55) / speed));
  }

  // ------------------------------------------------------------------
  // 2. Road Snap-Down + Dust Puff
  // ------------------------------------------------------------------
  async _animRoadBuilt(payload, speed) {
    const mesh = this.piecesCtrl.getRoadMesh(payload.edge_id);
    if (!mesh) return;
    const targetY = mesh.position.y;
    const dur = 0.42 / speed;
    this._spawnDustRing(new THREE.Vector3(mesh.position.x, targetY + 0.05, mesh.position.z), '#e8cfa0', 0.85);
    this.effects.push({
      t: 0,
      dur,
      update: (u) => {
        const drop = 1 - Math.pow(1 - u, 3);
        mesh.position.y = targetY + (1 - drop) * 0.95;
        const sc = 0.25 + 0.75 * Math.min(1, u * 1.4);
        mesh.scale.set(sc, sc, sc);
      },
      cleanup: () => {
        mesh.position.y = targetY;
        mesh.scale.set(1, 1, 1);
      },
    });
    await this._wait(300 / speed);
  }

  // ------------------------------------------------------------------
  // 3. Settlement Elastic Drop-Bounce + Dust Ring
  // ------------------------------------------------------------------
  async _animSettlementBuilt(payload, speed) {
    const mesh = this.piecesCtrl.getVertexMesh(payload.vertex_id);
    if (!mesh) return;
    const targetY = mesh.position.y;
    const dur = 0.56 / speed;
    let burstDone = false;

    this.effects.push({
      t: 0,
      dur,
      update: (u) => {
        if (u < 0.55) {
          const k = u / 0.55;
          mesh.position.y = targetY + (1 - k * k) * 2.5;
          mesh.scale.set(0.85 + 0.15 * k, 1.18 - 0.18 * k, 0.85 + 0.15 * k);
        } else {
          if (!burstDone) {
            burstDone = true;
            this._spawnDustRing(
              new THREE.Vector3(mesh.position.x, targetY + 0.04, mesh.position.z),
              '#f2d699',
              1.15
            );
            this._spawnBurst(
              new THREE.Vector3(mesh.position.x, targetY + 0.35, mesh.position.z),
              '#ffd875',
              12
            );
          }
          const k = (u - 0.55) / 0.45;
          const squash = Math.sin(k * Math.PI * 2) * (1 - k) * 0.22;
          mesh.position.y = targetY;
          mesh.scale.set(1 + squash, 1 - squash, 1 + squash);
        }
      },
      cleanup: () => {
        mesh.position.y = targetY;
        mesh.scale.set(1, 1, 1);
      },
    });
    await this._wait(420 / speed);
  }

  // ------------------------------------------------------------------
  // 4. City Epic Upgrade (Golden Rune Circle + Light Beam + Fortress Rise)
  // ------------------------------------------------------------------
  async _animCityBuilt(payload, speed) {
    const mesh = this.piecesCtrl.getVertexMesh(payload.vertex_id);
    if (!mesh) return;
    const pos = mesh.position.clone();
    const dur = 0.92 / speed;

    const beamMat = createSoftBeamMaterial('#ffdf78');
    const beam = new THREE.Mesh(new THREE.CylinderGeometry(0.45, 0.72, 5.2, 16, 1, true), beamMat);
    beam.position.set(pos.x, pos.y + 2.6, pos.z);
    this.fxGroup.add(beam);

    const runeMat = new THREE.MeshBasicMaterial({
      color: '#ffca4b',
      transparent: true,
      opacity: 0.9,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    const rune = new THREE.Mesh(new THREE.RingGeometry(0.62, 0.92, 24), runeMat);
    rune.rotation.x = -Math.PI / 2;
    rune.position.set(pos.x, pos.y + 0.08, pos.z);
    this.fxGroup.add(rune);

    this._spawnCelebrationSparks(pos.clone().add(new THREE.Vector3(0, 0.5, 0)), 26, '#ffd257');

    this.effects.push({
      t: 0,
      dur,
      update: (u) => {
        const rise = 1 - Math.pow(1 - Math.min(1, u * 1.25), 3);
        mesh.scale.set(0.65 + 0.35 * rise, Math.max(0.05, rise), 0.65 + 0.35 * rise);
        beamMat.uniforms.uOpacity.value = Math.sin(u * Math.PI) * 0.85;
        beam.rotation.y = u * 4.0;
        rune.rotation.z = -u * 5.0;
        runeMat.opacity = Math.sin(u * Math.PI) * 0.95;
        const rs = 0.8 + u * 0.7;
        rune.scale.set(rs, rs, 1);
      },
      cleanup: () => {
        mesh.scale.set(1, 1, 1);
        this.fxGroup.remove(beam, rune);
        beam.geometry.dispose();
        beamMat.dispose();
        rune.geometry.dispose();
        runeMat.dispose();
      },
    });
    await this._wait(680 / speed);
  }

  // ------------------------------------------------------------------
  // 5. Robber Shadow Vortex Swoop
  // ------------------------------------------------------------------
  async _animRobberMoved(payload, speed) {
    const robber = this.piecesCtrl.robberGroup;
    if (!robber || !this.sceneCtrl.boardData) return;
    const fromPos = this.piecesCtrl.getRobberSpot(payload.from_hex);
    const toPos = this.piecesCtrl.getRobberSpot(payload.to_hex);
    this.piecesCtrl.animatingRobber = true;
    const dur = 0.72 / speed;

    return new Promise((resolve) => {
      this.effects.push({
        t: 0,
        dur,
        update: (u) => {
          const ease = u < 0.5 ? 2 * u * u : 1 - Math.pow(-2 * u + 2, 2) / 2;
          robber.position.lerpVectors(fromPos, toPos, ease);
          robber.position.y += Math.sin(u * Math.PI) * 4.2;
          robber.rotation.y = u * Math.PI * 4;
        },
        cleanup: () => {
          robber.position.copy(toPos);
          robber.rotation.y = 0;
          this.piecesCtrl.robberHexId = payload.to_hex;
          this.piecesCtrl.animatingRobber = false;
          this._spawnDustRing(toPos.clone().add(new THREE.Vector3(0, 0.08, 0)), '#b84dff', 1.85);
          this._spawnBurst(toPos.clone().add(new THREE.Vector3(0, 0.6, 0)), '#b84dff', 18);
          resolve();
        },
      });
    });
  }

  _spawnStealArc(payload) {
    if (!this.lastGameView || !this.sceneCtrl.boardData) return;
    const vOwners = this.lastGameView.vertex_owners || {};
    let fromV = null;
    let toV = null;
    for (const [vidStr, info] of Object.entries(vOwners)) {
      if (info.player_id === payload.victim_id && fromV === null) fromV = Number(vidStr);
      if (info.player_id === payload.thief_id && toV === null) toV = Number(vidStr);
    }
    if (fromV === null || toV === null) return;
    const v1 = this.sceneCtrl.boardData.vertices[fromV];
    const v2 = this.sceneCtrl.boardData.vertices[toV];
    const start = this.sceneCtrl.worldPos(v1.x, v1.z, 1.1);
    const end = this.sceneCtrl.worldPos(v2.x, v2.z, 1.1);

    const mat = new THREE.MeshStandardMaterial({
      color: '#c76bff',
      emissive: '#a42eff',
      emissiveIntensity: 2.4,
    });
    const wisp = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.40, 0.06), mat);
    this.fxGroup.add(wisp);
    this.effects.push({
      t: 0,
      dur: 0.65,
      update: (u) => {
        wisp.position.lerpVectors(start, end, u);
        wisp.position.y += Math.sin(u * Math.PI) * 3.0;
        wisp.rotation.y += 0.25;
      },
      cleanup: () => {
        this.fxGroup.remove(wisp);
        wisp.geometry.dispose();
        mat.dispose();
        this._spawnBurst(end, '#c76bff', 12);
      },
    });
  }

  // ------------------------------------------------------------------
  // Reusable Particle & Shockwave Primitives
  // ------------------------------------------------------------------
  _spawnDustRing(pos, colorHex, maxScale = 1.2) {
    const mat = new THREE.MeshBasicMaterial({
      color: colorHex,
      transparent: true,
      opacity: 0.85,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    const ring = new THREE.Mesh(new THREE.RingGeometry(0.25, 0.55, 24), mat);
    ring.rotation.x = -Math.PI / 2;
    ring.position.copy(pos);
    this.fxGroup.add(ring);

    this.effects.push({
      t: 0,
      dur: 0.52,
      update: (u) => {
        const s = 0.4 + u * maxScale * 2.1;
        ring.scale.set(s, s, 1);
        mat.opacity = (1 - u) * 0.82;
      },
      cleanup: () => {
        this.fxGroup.remove(ring);
        ring.geometry.dispose();
        mat.dispose();
      },
    });
  }

  _spawnBurst(pos, colorHex, count = 12) {
    const velocities = [];
    const positions = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      positions[i * 3] = pos.x;
      positions[i * 3 + 1] = pos.y;
      positions[i * 3 + 2] = pos.z;
      const a = Math.random() * Math.PI * 2;
      const spd = 1.2 + Math.random() * 2.2;
      velocities.push(new THREE.Vector3(Math.cos(a) * spd, 1.8 + Math.random() * 2.4, Math.sin(a) * spd));
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    const mat = new THREE.PointsMaterial({
      color: colorHex,
      size: 0.24,
      transparent: true,
      opacity: 0.95,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    const pts = new THREE.Points(geo, mat);
    this.fxGroup.add(pts);

    this.effects.push({
      t: 0,
      dur: 0.65,
      update: (u, dt) => {
        const attr = geo.attributes.position;
        for (let i = 0; i < count; i++) {
          velocities[i].y -= 6.5 * dt;
          attr.setXYZ(
            i,
            attr.getX(i) + velocities[i].x * dt,
            attr.getY(i) + velocities[i].y * dt,
            attr.getZ(i) + velocities[i].z * dt
          );
        }
        attr.needsUpdate = true;
        mat.opacity = Math.max(0, 1 - u);
      },
      cleanup: () => {
        this.fxGroup.remove(pts);
        geo.dispose();
        mat.dispose();
      },
    });
  }

  _spawnCelebrationSparks(pos, count, colorHex) {
    this._spawnBurst(pos, colorHex, count);
  }

  update(dt) {
    for (let i = this.effects.length - 1; i >= 0; i--) {
      const fx = this.effects[i];
      fx.t += dt;
      if (fx.t < 0) continue;
      const u = Math.min(1, fx.t / fx.dur);
      fx.update(u, dt);
      if (fx.t >= fx.dur) {
        if (fx.cleanup) fx.cleanup();
        this.effects.splice(i, 1);
      }
    }
  }
}
