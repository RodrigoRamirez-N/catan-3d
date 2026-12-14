/**
 * Physics-arc animated 3D ivory-and-gold dice that launch, tumble, bounce,
 * and deterministically settle face-up displaying the exact server-rolled (d1, d2).
 */
import * as THREE from 'three';

// BoxGeometry material order: 0:+X(1), 1:-X(6), 2:+Y(2), 3:-Y(5), 4:+Z(3), 5:-Z(4)
const FACE_VALUES = [1, 6, 2, 5, 3, 4];

// Exact Euler rotations bringing each value face straight UP (+Y)
const VALUE_TO_EULER = {
  1: new THREE.Euler(0, 0, Math.PI / 2),
  6: new THREE.Euler(0, 0, -Math.PI / 2),
  2: new THREE.Euler(0, 0, 0),
  5: new THREE.Euler(Math.PI, 0, 0),
  3: new THREE.Euler(-Math.PI / 2, 0, 0),
  4: new THREE.Euler(Math.PI / 2, 0, 0),
};

const PIP_LAYOUTS = {
  1: [[0.5, 0.5]],
  2: [[0.27, 0.27], [0.73, 0.73]],
  3: [[0.25, 0.25], [0.5, 0.5], [0.75, 0.75]],
  4: [[0.27, 0.27], [0.73, 0.27], [0.27, 0.73], [0.73, 0.73]],
  5: [[0.25, 0.25], [0.75, 0.25], [0.5, 0.5], [0.25, 0.75], [0.75, 0.75]],
  6: [[0.27, 0.23], [0.73, 0.23], [0.27, 0.5], [0.73, 0.5], [0.27, 0.77], [0.73, 0.77]],
};

function createDieFaceTexture(val) {
  const canvas = document.createElement('canvas');
  canvas.width = 192;
  canvas.height = 192;
  const ctx = canvas.getContext('2d');

  // Warm carved ivory face
  const grad = ctx.createRadialGradient(78, 74, 10, 96, 96, 128);
  grad.addColorStop(0, '#fffdf7');
  grad.addColorStop(0.82, '#efe3c6');
  grad.addColorStop(1, '#d3bc8e');
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 192, 192);

  // Antique brass frame border
  ctx.strokeStyle = '#b98f3c';
  ctx.lineWidth = 12;
  ctx.strokeRect(8, 8, 176, 176);

  // Pips (crimson ace, deep walnut others)
  ctx.fillStyle = val === 1 ? '#b81d24' : '#24170c';
  for (const [px, py] of PIP_LAYOUTS[val]) {
    ctx.beginPath();
    ctx.arc(px * 192, py * 192, val === 1 ? 22 : 16, 0, Math.PI * 2);
    ctx.fill();
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

export class Dice3D {
  constructor(scene) {
    this.scene = scene;
    this.group = new THREE.Group();
    this.group.visible = false;
    this.scene.add(this.group);

    const materials = FACE_VALUES.map(
      (v) =>
        new THREE.MeshStandardMaterial({
          map: createDieFaceTexture(v),
          roughness: 0.38,
          metalness: 0.14,
        })
    );
    const dieGeo = new THREE.BoxGeometry(1.12, 1.12, 1.12);

    this.die1 = new THREE.Mesh(dieGeo, materials);
    this.die2 = new THREE.Mesh(dieGeo, materials);
    this.die1.castShadow = true;
    this.die2.castShadow = true;

    // Impact shockwave ring beneath dice
    this.ringMat = new THREE.MeshBasicMaterial({
      color: '#ffd670',
      transparent: true,
      opacity: 0,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    this.ring = new THREE.Mesh(new THREE.RingGeometry(0.9, 1.45, 32), this.ringMat);
    this.ring.rotation.x = -Math.PI / 2;
    this.ring.position.y = 2.05;

    this.group.add(this.die1, this.die2, this.ring);
    this._active = null;
  }

  cancel() {
    if (this._active && this._active.resolve) {
      const done = this._active.resolve;
      this._active = null;
      this.group.visible = false;
      this.ringMat.opacity = 0;
      done();
    } else {
      this._active = null;
      this.group.visible = false;
      this.ringMat.opacity = 0;
    }
  }

  roll(d1, d2, speedMult = 1.0) {
    return new Promise((resolve) => {
      if (this._active && this._active.resolve) {
        this._active.resolve();
      }
      this.group.visible = true;
      const isSeven = d1 + d2 === 7;
      this.ringMat.color.set(isSeven ? '#d633ff' : '#ffd873');

      const makeTarget = (val, extraY) => {
        const base = VALUE_TO_EULER[val] || VALUE_TO_EULER[1];
        // Apply yaw in world Y cleanly via quaternion composition
        const qBase = new THREE.Quaternion().setFromEuler(base);
        const qYaw = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), extraY);
        return qYaw.multiply(qBase);
      };

      this._active = {
        t: 0,
        flightDur: 0.72 / speedMult,
        holdDur: 0.65 / speedMult,
        fadeDur: 0.28 / speedMult,
        isSeven,
        start1: new THREE.Vector3(-4.2, 7.6, -3.5),
        end1: new THREE.Vector3(-0.88, 2.65, 0.12),
        start2: new THREE.Vector3(4.2, 8.1, -3.1),
        end2: new THREE.Vector3(0.88, 2.65, -0.14),
        q1End: makeTarget(d1, 0.22),
        q2End: makeTarget(d2, -0.28),
        spin1: new THREE.Vector3(14, 11, 13),
        spin2: new THREE.Vector3(-12, 13, 15),
        resolve,
      };
    });
  }

  update(dt) {
    const a = this._active;
    if (!a) return;
    a.t += dt;

    const totalFlight = a.flightDur;
    const totalHold = totalFlight + a.holdDur;
    const totalAll = totalHold + a.fadeDur;

    if (a.t <= totalFlight) {
      const u = a.t / totalFlight;
      const easeOut = 1 - Math.pow(1 - u, 2.4);

      // Two crisp elastic gravity bounces on Y
      let bounce = 0;
      if (u < 0.58) {
        const k = u / 0.58;
        bounce = (1 - k * k) * 4.6;
      } else if (u < 0.84) {
        const k = (u - 0.58) / 0.26;
        bounce = Math.sin(k * Math.PI) * 1.45;
      } else {
        const k = (u - 0.84) / 0.16;
        bounce = Math.sin(k * Math.PI) * 0.35;
      }

      this.die1.position.lerpVectors(a.start1, a.end1, easeOut);
      this.die1.position.y = a.end1.y + bounce;
      this.die2.position.lerpVectors(a.start2, a.end2, easeOut);
      this.die2.position.y = a.end2.y + bounce * 1.08;

      this.die1.scale.setScalar(1);
      this.die2.scale.setScalar(1);

      // Smoothly converge spinning quaternion into exact target face
      const rem = Math.pow(1 - u, 2.1);
      const qSpin1 = new THREE.Quaternion().setFromEuler(
        new THREE.Euler(a.spin1.x * rem, a.spin1.y * rem, a.spin1.z * rem)
      );
      const qSpin2 = new THREE.Quaternion().setFromEuler(
        new THREE.Euler(a.spin2.x * rem, a.spin2.y * rem, a.spin2.z * rem)
      );
      this.die1.quaternion.copy(a.q1End).multiply(qSpin1);
      this.die2.quaternion.copy(a.q2End).multiply(qSpin2);

      this.ringMat.opacity = 0;
    } else if (a.t <= totalHold) {
      const h = (a.t - totalFlight) / a.holdDur;
      this.die1.position.copy(a.end1);
      this.die2.position.copy(a.end2);
      this.die1.quaternion.copy(a.q1End);
      this.die2.quaternion.copy(a.q2End);

      // Expanding glowing impact ring!
      const s = 0.8 + h * 3.4;
      this.ring.scale.set(s, s, 1);
      this.ringMat.opacity = (1 - h) * 0.85;
    } else if (a.t <= totalAll) {
      const f = (a.t - totalHold) / a.fadeDur;
      const sc = Math.max(0.01, 1 - f);
      this.die1.scale.setScalar(sc);
      this.die2.scale.setScalar(sc);
      this.die1.position.y = a.end1.y + f * 0.8;
      this.die2.position.y = a.end2.y + f * 0.8;
      this.ringMat.opacity = 0;
    } else {
      this.group.visible = false;
      const done = a.resolve;
      this._active = null;
      if (done) done();
    }
  }
}
