/**
 * Procedural Web Audio API sound effects synthesizer — zero external audio files.
 */
export class SoundFX {
  constructor() {
    this.ctx = null;
    this.muted = localStorage.getItem('catan_muted') === 'true';
  }

  _ensureCtx() {
    if (this.muted) return null;
    if (!this.ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      this.ctx = new AC();
    }
    if (this.ctx.state === 'suspended') {
      this.ctx.resume().catch(() => {});
    }
    return this.ctx;
  }

  setMuted(muted) {
    this.muted = !!muted;
    localStorage.setItem('catan_muted', String(this.muted));
  }

  toggleMute() {
    this.setMuted(!this.muted);
    return this.muted;
  }

  play(name) {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const now = ctx.currentTime;

    switch (name) {
      case 'dice': {
        // Wooden tactile dice clatter sequence
        const hits = [0, 0.09, 0.19, 0.31, 0.44, 0.56];
        hits.forEach((offset, idx) => {
          this._tone(ctx, now + offset, 260 + idx * 35 + Math.random() * 80, 0.06, 'triangle', 0.14 * (1 - idx * 0.1));
        });
        break;
      }
      case 'wood_build': {
        this._tone(ctx, now, 130, 0.16, 'triangle', 0.25, 72);
        this._tone(ctx, now + 0.05, 340, 0.09, 'sine', 0.12, 220);
        break;
      }
      case 'city_upgrade': {
        // Majestic forge chord + bell shimmer
        this._tone(ctx, now, 146.8, 0.35, 'triangle', 0.22, 110);
        this._tone(ctx, now + 0.08, 440, 0.45, 'sine', 0.16);
        this._tone(ctx, now + 0.16, 554.4, 0.45, 'sine', 0.15);
        this._tone(ctx, now + 0.24, 659.3, 0.55, 'sine', 0.18);
        break;
      }
      case 'resource_gain': {
        // Bright ascending harp arpeggio
        [523.25, 659.25, 783.99, 1046.5].forEach((freq, i) => {
          this._tone(ctx, now + i * 0.055, freq, 0.26, 'sine', 0.12);
        });
        break;
      }
      case 'robber': {
        // Ominous low-register descent
        this._tone(ctx, now, 138, 0.45, 'sawtooth', 0.13, 62);
        this._tone(ctx, now + 0.08, 104, 0.52, 'triangle', 0.16, 52);
        break;
      }
      case 'card': {
        this._tone(ctx, now, 420, 0.11, 'sine', 0.11, 680);
        break;
      }
      case 'trade': {
        this._tone(ctx, now, 880, 0.14, 'sine', 0.12);
        this._tone(ctx, now + 0.09, 1174.6, 0.24, 'sine', 0.14);
        break;
      }
      case 'award': {
        [392, 493.88, 587.33, 783.99].forEach((freq, i) => {
          this._tone(ctx, now + i * 0.09, freq, 0.42, 'triangle', 0.16);
        });
        break;
      }
      case 'victory': {
        [523.25, 659.25, 783.99, 1046.5, 1318.5].forEach((freq, i) => {
          this._tone(ctx, now + i * 0.11, freq, 0.65, 'triangle', 0.18);
        });
        break;
      }
      case 'click': {
        this._tone(ctx, now, 540, 0.05, 'sine', 0.07, 460);
        break;
      }
      default:
        break;
    }
  }

  _tone(ctx, startTime, freq, duration, type, peakGain, endFreq = null) {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, startTime);
    if (endFreq !== null) {
      osc.frequency.exponentialRampToValueAtTime(Math.max(20, endFreq), startTime + duration);
    }
    gain.gain.setValueAtTime(0.0001, startTime);
    gain.gain.exponentialRampToValueAtTime(peakGain, startTime + 0.015);
    gain.gain.exponentialRampToValueAtTime(0.0001, startTime + duration);

    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(startTime);
    osc.stop(startTime + duration + 0.02);
  }

  dispose() {
    if (this.ctx && this.ctx.state !== 'closed') {
      this.ctx.close().catch(() => {});
    }
    this.ctx = null;
  }
}
