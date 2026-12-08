/**
 * Tactile 3D collector's miniatures for Roads, Settlements, Cities, and
 * Obsidian Robber sentinel, plus pulsing golden placement beacons and
 * translucent 3D hover ghost previews.
 */
import * as THREE from 'three';
import { WORLD_SCALE } from './CatanScene.js';

const SURFACE_Y = 0.42;

export class PiecesBuilder {
  constructor(scene) {
    this.scene = scene;
    this.boardData = null;

    this.piecesGroup = new THREE.Group();
    this.targetsGroup = new THREE.Group();
    this.ghostGroup = new THREE.Group();
    this.scene.add(this.piecesGroup);
    this.scene.add(this.targetsGroup);
    this.scene.add(this.ghostGroup);

    // Placed meshes keyed by vertex/edge id
    this.settlementMeshes = new Map(); // vertexId -> { mesh, kind, playerId }
    this.roadMeshes = new Map();       // edgeId -> { mesh, playerId }
    this.robberGroup = null;
    this.robberAura = null;
    this.robberHexId = null;

    // Interactive targets (supports simultaneous road + settlement + city + robber!)
    this.targetColliders = [];
    this.targetVisuals = new Map(); // "${mode}:${id}" -> { mode, id, group, ring, orb, angle, basePos }
    this.hoveredKey = null;
    this.selectedKey = null;
    this.hoverColor = '#ffd56b';
    this.ghostMesh = null;

    // Suppresses instant snap while AnimationQueue owns a piece's intro
    this.animatingRobber = false;
  }

  initForBoard(boardData) {
    this.boardData = boardData;
    this.clearAll();
    this._buildRobber();
    if (typeof boardData.desert_hex_id === 'number') {
      this.placeRobberImmediate(boardData.desert_hex_id);
    }
  }

  clearAll() {
    while (this.piecesGroup.children.length > 0) {
      this.piecesGroup.remove(this.piecesGroup.children[0]);
    }
    this.settlementMeshes.clear();
    this.roadMeshes.clear();
    this.robberGroup = null;
    this.robberAura = null;
    this.clearTargets();
  }

  _buildRobber() {
    const g = new THREE.Group();

    const obsidianMat = new THREE.MeshStandardMaterial({
      color: '#1b1624',
      roughness: 0.35,
      metalness: 0.65,
    });
    const trimMat = new THREE.MeshStandardMaterial({
      color: '#b88f3d',
      roughness: 0.35,
      metalness: 0.78,
    });
    const eyeMat = new THREE.MeshStandardMaterial({
      color: '#ff477e',
      emissive: '#d624ff',
      emissiveIntensity: 2.5,
    });

    // Sculpted pedestal base
    const base = new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.38, 0.14, 14), trimMat);
    base.position.y = 0.07;
    base.castShadow = true;
    g.add(base);

    // Sweeping obsidian cloak body
    const cloak = new THREE.Mesh(new THREE.ConeGeometry(0.30, 0.92, 12), obsidianMat);
    cloak.position.y = 0.56;
    cloak.castShadow = true;
    g.add(cloak);

    // Shoulder mantle collar
    const collar = new THREE.Mesh(new THREE.TorusGeometry(0.18, 0.045, 8, 16), trimMat);
    collar.rotation.x = Math.PI / 2;
    collar.position.y = 0.88;
    g.add(collar);

    // Hooded cowl head
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.17, 12, 10), obsidianMat);
    head.position.y = 1.04;
    head.castShadow = true;
    g.add(head);

    // Sinister glowing eyes
    const eyeL = new THREE.Mesh(new THREE.SphereGeometry(0.032, 6, 6), eyeMat);
    eyeL.position.set(-0.055, 1.04, 0.145);
    const eyeR = new THREE.Mesh(new THREE.SphereGeometry(0.032, 6, 6), eyeMat);
    eyeR.position.set(0.055, 1.04, 0.145);
    g.add(eyeL, eyeR);

    // Swirling dark-violet shadow aura ring on the ground
    const auraMat = new THREE.MeshBasicMaterial({
      color: '#9b3dff',
      transparent: true,
      opacity: 0.52,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    const aura = new THREE.Mesh(new THREE.RingGeometry(0.46, 0.72, 24), auraMat);
    aura.rotation.x = -Math.PI / 2;
    aura.position.y = 0.08;
    g.add(aura);

    this.robberGroup = g;
    this.robberAura = aura;
    this.piecesGroup.add(g);
  }

  getRobberSpot(hexId) {
    const hx = this.boardData.hexes[hexId];
    const base = new THREE.Vector3(hx.x * WORLD_SCALE, SURFACE_Y, hx.z * WORLD_SCALE);
    if (hx.terrain !== 'desert') {
      // Offset gracefully beside the number medallion so the number remains readable!
      base.x += 0.62;
      base.z += 0.36;
    }
    if (hx.terrain === 'mountains') {
      base.y += 0.12;
    }
    return base;
  }

  placeRobberImmediate(hexId) {
    if (!this.robberGroup || !this.boardData) return;
    this.robberHexId = hexId;
    this.robberGroup.position.copy(this.getRobberSpot(hexId));
  }

  createPieceMesh(kind, colorHex, isGhost = false) {
    const opacity = isGhost ? 0.55 : 1.0;
    const transparent = isGhost;

    const mainMat = new THREE.MeshStandardMaterial({
      color: colorHex,
      emissive: isGhost ? colorHex : '#000000',
      emissiveIntensity: isGhost ? 0.55 : 0.0,
      roughness: 0.45,
      metalness: 0.18,
      transparent,
      opacity,
    });
    const stoneMat = new THREE.MeshStandardMaterial({
      color: '#d8ceb8',
      roughness: 0.78,
      metalness: 0.06,
      transparent,
      opacity,
    });
    const trimMat = new THREE.MeshStandardMaterial({
      color: '#d9b15f',
      roughness: 0.38,
      metalness: 0.62,
      transparent,
      opacity,
    });
    const winMat = new THREE.MeshStandardMaterial({
      color: '#ffe89c',
      emissive: '#ffb84d',
      emissiveIntensity: isGhost ? 0.5 : 1.85,
      transparent,
      opacity,
    });

    const g = new THREE.Group();

    if (kind === 'road') {
      // Sculpted heraldic cobblestone causeway
      const body = new THREE.Mesh(new THREE.BoxGeometry(1.48, 0.14, 0.25), mainMat);
      body.position.y = 0.07;
      body.castShadow = !isGhost;
      body.receiveShadow = !isGhost;
      g.add(body);

      const trim = new THREE.Mesh(new THREE.BoxGeometry(1.36, 0.05, 0.10), trimMat);
      trim.position.y = 0.15;
      g.add(trim);
      return g;
    }

    if (kind === 'settlement') {
      // Stone foundation + warm timber cottage + vivid gabled roof + glowing windows
      const plinth = new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.36, 0.10, 8), stoneMat);
      plinth.position.y = 0.05;
      plinth.castShadow = !isGhost;
      g.add(plinth);

      const walls = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.30, 0.36), stoneMat);
      walls.position.y = 0.24;
      walls.castShadow = !isGhost;
      walls.receiveShadow = !isGhost;
      g.add(walls);

      // Pitched triangular prism roof in player color
      const roof = new THREE.Mesh(new THREE.ConeGeometry(0.36, 0.28, 4), mainMat);
      roof.rotation.y = Math.PI / 4;
      roof.position.y = 0.52;
      roof.castShadow = !isGhost;
      g.add(roof);

      // Miniature chimney
      const chim = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.18, 0.08), mainMat);
      chim.position.set(0.11, 0.54, -0.06);
      g.add(chim);

      // Warm glowing windows on front & back
      const win1 = new THREE.Mesh(new THREE.BoxGeometry(0.10, 0.10, 0.38), winMat);
      win1.position.set(0, 0.23, 0);
      const win2 = new THREE.Mesh(new THREE.BoxGeometry(0.44, 0.10, 0.10), winMat);
      win2.position.set(0, 0.23, 0);
      g.add(win1, win2);

      return g;
    }

    if (kind === 'city') {
      // Multi-tower fortified citadel with glowing beacon & heraldic banner
      const plinth = new THREE.Mesh(new THREE.CylinderGeometry(0.46, 0.52, 0.12, 10), stoneMat);
      plinth.position.y = 0.06;
      plinth.castShadow = !isGhost;
      g.add(plinth);

      // Main keep body
      const keep = new THREE.Mesh(new THREE.BoxGeometry(0.56, 0.44, 0.44), stoneMat);
      keep.position.set(-0.04, 0.32, 0);
      keep.castShadow = !isGhost;
      g.add(keep);

      // Keep heraldic roof
      const keepRoof = new THREE.Mesh(new THREE.ConeGeometry(0.44, 0.30, 4), mainMat);
      keepRoof.rotation.y = Math.PI / 4;
      keepRoof.position.set(-0.04, 0.68, 0);
      keepRoof.castShadow = !isGhost;
      g.add(keepRoof);

      // Tall citadel watchtower
      const tower = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.22, 0.78, 8), stoneMat);
      tower.position.set(0.24, 0.49, 0.08);
      tower.castShadow = !isGhost;
      g.add(tower);

      const spire = new THREE.Mesh(new THREE.ConeGeometry(0.23, 0.34, 8), mainMat);
      spire.position.set(0.24, 1.04, 0.08);
      spire.castShadow = !isGhost;
      g.add(spire);

      // Smaller secondary bastion
      const bastion = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.16, 0.52, 8), stoneMat);
      bastion.position.set(-0.28, 0.36, -0.14);
      bastion.castShadow = !isGhost;
      g.add(bastion);

      const bCap = new THREE.Mesh(new THREE.ConeGeometry(0.18, 0.22, 8), mainMat);
      bCap.position.set(-0.28, 0.72, -0.14);
      g.add(bCap);

      // Glowing golden beacon atop main spire + warm windows
      const beacon = new THREE.Mesh(new THREE.SphereGeometry(0.075, 8, 8), winMat);
      beacon.position.set(0.24, 1.24, 0.08);
      g.add(beacon);

      const win = new THREE.Mesh(new THREE.BoxGeometry(0.58, 0.11, 0.14), winMat);
      win.position.set(-0.04, 0.32, 0);
      g.add(win);

      // Gold heraldic crown ring
      const crown = new THREE.Mesh(new THREE.TorusGeometry(0.19, 0.025, 6, 14), trimMat);
      crown.rotation.x = Math.PI / 2;
      crown.position.set(0.24, 0.87, 0.08);
      g.add(crown);

      return g;
    }

    return g;
  }

  _colorForPlayer(gameView, playerId) {
    const p = gameView.players.find((pl) => pl.id === playerId);
    return p ? p.color_hex : '#d63b3b';
  }

  syncPieces(gameView) {
    if (!this.boardData || !gameView) return;

    // 1. Sync Settlements & Cities (including removing stale meshes on rematch/new game)
    const vOwners = gameView.vertex_owners || {};
    for (const [vid, existing] of Array.from(this.settlementMeshes.entries())) {
      if (!Object.prototype.hasOwnProperty.call(vOwners, String(vid))) {
        this.piecesGroup.remove(existing.mesh);
        this.settlementMeshes.delete(vid);
      }
    }
    for (const [vidStr, info] of Object.entries(vOwners)) {
      const vid = Number(vidStr);
      const existing = this.settlementMeshes.get(vid);
      if (existing && existing.kind === info.kind && existing.playerId === info.player_id) {
        continue;
      }
      if (existing) {
        this.piecesGroup.remove(existing.mesh);
      }
      const v = this.boardData.vertices[vid];
      const colorHex = this._colorForPlayer(gameView, info.player_id);
      const mesh = this.createPieceMesh(info.kind, colorHex, false);
      mesh.position.set(v.x * WORLD_SCALE, SURFACE_Y, v.z * WORLD_SCALE);
      mesh.rotation.y = (vid * 1.17) % (Math.PI * 2);
      this.piecesGroup.add(mesh);
      this.settlementMeshes.set(vid, { mesh, kind: info.kind, playerId: info.player_id });
    }

    // 2. Sync Roads (including removing stale meshes on rematch/new game)
    const eOwners = gameView.edge_owners || {};
    for (const [eid, existing] of Array.from(this.roadMeshes.entries())) {
      if (!Object.prototype.hasOwnProperty.call(eOwners, String(eid))) {
        this.piecesGroup.remove(existing.mesh);
        this.roadMeshes.delete(eid);
      }
    }
    for (const [eidStr, pid] of Object.entries(eOwners)) {
      const eid = Number(eidStr);
      const existing = this.roadMeshes.get(eid);
      if (existing && existing.playerId === pid) continue;
      if (existing) {
        this.piecesGroup.remove(existing.mesh);
      }
      const e = this.boardData.edges[eid];
      const colorHex = this._colorForPlayer(gameView, pid);
      const mesh = this.createPieceMesh('road', colorHex, false);
      mesh.position.set(e.x * WORLD_SCALE, SURFACE_Y, e.z * WORLD_SCALE);
      mesh.rotation.y = -e.angle;
      this.piecesGroup.add(mesh);
      this.roadMeshes.set(eid, { mesh, playerId: pid });
    }

    // 3. Sync Robber (unless currently swooping via AnimationQueue)
    if (!this.animatingRobber && typeof gameView.robber_hex === 'number') {
      if (this.robberHexId !== gameView.robber_hex) {
        this.placeRobberImmediate(gameView.robber_hex);
      }
    }
  }

  getVertexMesh(vid) {
    const entry = this.settlementMeshes.get(vid);
    return entry ? entry.mesh : null;
  }

  getRoadMesh(eid) {
    const entry = this.roadMeshes.get(eid);
    return entry ? entry.mesh : null;
  }

  // ------------------------------------------------------------------
  // Interactive Pulsing Placement Targets (Simultaneous Multi-Type) + 3D Ghost
  // ------------------------------------------------------------------
  showTargets(mode, ids, colorHex = '#ffd56b') {
    const groups = {};
    if (mode && ids && ids.length) groups[mode] = ids;
    this.showMultiTargets(groups, colorHex);
  }

  showMultiTargets(groups, colorHex = '#ffd56b') {
    this.clearTargets();
    if (!this.boardData || !groups) return;
    this.hoverColor = colorHex;

    const invMat = new THREE.MeshBasicMaterial({ visible: false });
    const settleRingMat = new THREE.MeshBasicMaterial({
      color: '#5cf29c',
      transparent: true,
      opacity: 0.9,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    const settleOrbMat = new THREE.MeshStandardMaterial({
      color: '#9bffc4',
      emissive: '#34d97b',
      emissiveIntensity: 1.9,
      roughness: 0.25,
    });
    const cityRingMat = new THREE.MeshBasicMaterial({
      color: '#66ccff',
      transparent: true,
      opacity: 0.92,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    const cityOrbMat = new THREE.MeshStandardMaterial({
      color: '#bfe8ff',
      emissive: '#3ea8ff',
      emissiveIntensity: 2.1,
      roughness: 0.2,
    });
    const roadBarMat = new THREE.MeshStandardMaterial({
      color: '#ffe89c',
      emissive: '#ffb838',
      emissiveIntensity: 1.55,
      roughness: 0.3,
      transparent: true,
      opacity: 0.86,
    });
    const robberRingMat = new THREE.MeshBasicMaterial({
      color: '#c952ff',
      transparent: true,
      opacity: 0.84,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
      depthWrite: false,
    });

    const addGroup = (mode, ids) => {
      if (!ids || ids.length === 0) return;
      for (const id of ids) {
        const key = `${mode}:${id}`;
        const wrap = new THREE.Group();
        let collider = null;

        if (mode === 'settlement') {
          const v = this.boardData.vertices[id];
          wrap.position.set(v.x * WORLD_SCALE, SURFACE_Y + 0.08, v.z * WORLD_SCALE);

          const ring = new THREE.Mesh(new THREE.RingGeometry(0.24, 0.43, 22), settleRingMat.clone());
          ring.rotation.x = -Math.PI / 2;
          wrap.add(ring);

          const orb = new THREE.Mesh(new THREE.OctahedronGeometry(0.16, 0), settleOrbMat);
          orb.position.y = 0.44;
          wrap.add(orb);

          collider = new THREE.Mesh(new THREE.SphereGeometry(0.56, 8, 8), invMat);
          collider.position.y = 0.28;
          collider.userData = { targetMode: 'settlement', id };
          wrap.add(collider);

          this.targetVisuals.set(key, {
            mode,
            id,
            group: wrap,
            ring,
            orb,
            orbBaseY: 0.44,
            basePos: wrap.position.clone(),
          });
        } else if (mode === 'city') {
          const v = this.boardData.vertices[id];
          wrap.position.set(v.x * WORLD_SCALE, SURFACE_Y + 0.1, v.z * WORLD_SCALE);

          // Elevated sapphire-gold halo encircling existing cottage
          const ring = new THREE.Mesh(new THREE.RingGeometry(0.42, 0.62, 24), cityRingMat.clone());
          ring.rotation.x = -Math.PI / 2;
          ring.position.y = 0.04;
          wrap.add(ring);

          const orb = new THREE.Mesh(new THREE.OctahedronGeometry(0.19, 0), cityOrbMat);
          orb.scale.set(0.95, 1.35, 0.95);
          orb.position.y = 0.96;
          wrap.add(orb);

          collider = new THREE.Mesh(new THREE.SphereGeometry(0.64, 8, 8), invMat);
          collider.position.y = 0.36;
          collider.userData = { targetMode: 'city', id };
          wrap.add(collider);

          this.targetVisuals.set(key, {
            mode,
            id,
            group: wrap,
            ring,
            orb,
            orbBaseY: 0.96,
            basePos: wrap.position.clone(),
          });
        } else if (mode === 'road') {
          const e = this.boardData.edges[id];
          wrap.position.set(e.x * WORLD_SCALE, SURFACE_Y + 0.07, e.z * WORLD_SCALE);
          wrap.rotation.y = -e.angle;

          // Shorter bar (1.08) keeps clear separation from adjacent vertex markers
          const bar = new THREE.Mesh(new THREE.BoxGeometry(1.08, 0.08, 0.24), roadBarMat);
          bar.position.y = 0.05;
          wrap.add(bar);

          collider = new THREE.Mesh(new THREE.BoxGeometry(1.16, 0.48, 0.56), invMat);
          collider.position.y = 0.16;
          collider.userData = { targetMode: 'road', id };
          wrap.add(collider);

          this.targetVisuals.set(key, {
            mode,
            id,
            group: wrap,
            ring: bar,
            orb: null,
            angle: -e.angle,
            basePos: wrap.position.clone(),
          });
        } else if (mode === 'robber') {
          const hx = this.boardData.hexes[id];
          wrap.position.set(hx.x * WORLD_SCALE, SURFACE_Y + 0.14, hx.z * WORLD_SCALE);

          const ring = new THREE.Mesh(
            new THREE.RingGeometry(WORLD_SCALE * 0.68, WORLD_SCALE * 0.84, 6),
            robberRingMat.clone()
          );
          ring.rotation.x = -Math.PI / 2;
          ring.rotation.y = Math.PI / 6;
          wrap.add(ring);

          collider = new THREE.Mesh(
            new THREE.CylinderGeometry(WORLD_SCALE * 0.82, WORLD_SCALE * 0.82, 0.8, 6),
            invMat
          );
          collider.position.y = 0.3;
          collider.userData = { targetMode: 'robber', id };
          wrap.add(collider);

          this.targetVisuals.set(key, {
            mode,
            id,
            group: wrap,
            ring,
            orb: null,
            basePos: wrap.position.clone(),
          });
        }

        if (collider) {
          this.targetColliders.push(collider);
          this.targetsGroup.add(wrap);
        }
      }
    };

    addGroup('settlement', groups.settlement);
    addGroup('city', groups.city);
    addGroup('road', groups.road);
    addGroup('robber', groups.robber);
    this.targetsGroup.updateMatrixWorld(true);
  }

  _disposeGroupChildren(group) {
    const disposedMats = new Set();
    while (group.children.length > 0) {
      const child = group.children[0];
      group.remove(child);
      child.traverse((obj) => {
        if (obj.geometry) obj.geometry.dispose();
        const mats = Array.isArray(obj.material) ? obj.material : obj.material ? [obj.material] : [];
        for (const m of mats) {
          if (m && !disposedMats.has(m)) {
            disposedMats.add(m);
            m.dispose();
          }
        }
      });
    }
  }

  _renderGhostForKey(key) {
    this._disposeGroupChildren(this.ghostGroup);
    this.ghostMesh = null;
    if (!key || !this.targetVisuals.has(key)) return;
    const vis = this.targetVisuals.get(key);

    if (vis.mode === 'settlement' || vis.mode === 'city') {
      const ghost = this.createPieceMesh(vis.mode, this.hoverColor, true);
      ghost.position.copy(vis.basePos);
      ghost.position.y = SURFACE_Y;
      this.ghostGroup.add(ghost);
      this.ghostMesh = ghost;
    } else if (vis.mode === 'road') {
      const ghost = this.createPieceMesh('road', this.hoverColor, true);
      ghost.position.copy(vis.basePos);
      ghost.position.y = SURFACE_Y;
      ghost.rotation.y = vis.angle;
      this.ghostGroup.add(ghost);
      this.ghostMesh = ghost;
    }
  }

  setHoveredTarget(hit) {
    const key = hit ? `${hit.targetMode}:${hit.id}` : null;
    if (this.hoveredKey === key) return;
    this.hoveredKey = key;
    this._renderGhostForKey(this.hoveredKey || this.selectedKey);
  }

  setSelectedTarget(hit) {
    const key = hit ? `${hit.targetMode}:${hit.id}` : null;
    this.selectedKey = key;
    this._renderGhostForKey(this.selectedKey || this.hoveredKey);
  }

  clearTargets() {
    this.hoveredKey = null;
    this.selectedKey = null;
    this.targetColliders = [];
    this.targetVisuals.clear();
    this._disposeGroupChildren(this.targetsGroup);
    this._disposeGroupChildren(this.ghostGroup);
    this.ghostMesh = null;
  }

  hasActiveTargets() {
    return this.targetColliders.length > 0;
  }

  getTargetColliders() {
    return this.targetColliders;
  }

  update(elapsed) {
    if (this.robberAura) {
      this.robberAura.rotation.z = -elapsed * 1.4;
      const sc = 1.0 + Math.sin(elapsed * 2.8) * 0.08;
      this.robberAura.scale.set(sc, sc, 1);
    }

    for (const [key, vis] of this.targetVisuals.entries()) {
      const isFocused = key === this.hoveredKey || key === this.selectedKey;
      const pulse = 1.0 + Math.sin(elapsed * 4.2 + vis.id * 0.5) * 0.14;
      if (vis.ring) {
        const s = isFocused ? 1.26 : pulse;
        vis.ring.scale.set(s, s, 1);
      }
      if (vis.orb) {
        vis.orb.rotation.y = elapsed * 2.5;
        vis.orb.position.y = (vis.orbBaseY || 0.44) + Math.sin(elapsed * 3.8 + vis.id) * 0.11;
      }
    }
  }
}
