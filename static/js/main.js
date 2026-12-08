/**
 * Main client bootstrap: wires 3D diorama scene, pieces, Dice3D, AnimationQueue,
 * procedural Web Audio, WebSocket session/auto-reconnect, Lobby, HUD, and Modals.
 */
import { CatanScene } from './scene/CatanScene.js';
import { PiecesBuilder } from './scene/PiecesBuilder.js';
import { Dice3D } from './scene/Dice3D.js';
import { AnimationQueue } from './scene/Animations.js';
import { SoundFX } from './audio.js';
import { LobbyUI } from './ui/LobbyUI.js';
import { HudUI } from './ui/HudUI.js';
import { ModalsUI } from './ui/ModalsUI.js';

const SESSION_KEY = 'catan_session_v1';

class CatanApp {
  constructor() {
    this.session = null; // { room_code, player_id, player_token }
    this.ws = null;
    this.reconnectTimer = null;
    this.reconnectDelay = 900;

    this.roomState = null;
    this.gameState = null;
    this.guidesVisible = true;
    this.victoryShown = false;
    this._inHistoryRoom = false;
    this.hoverTipEl = document.getElementById('board-hover-tip');

    this.audio = new SoundFX();

    // Initialize 3D collector's diorama immediately behind Lobby
    const canvas = document.getElementById('catan-canvas');
    this.sceneCtrl = new CatanScene(canvas, {
      onTargetClick: (hit) => this._onBoardTargetClick(hit),
      onTargetHover: (hit, cx, cy) => this._renderHoverTip(hit, cx, cy, false),
      onTargetSelect: (hit) => this._renderHoverTip(hit, 0, 0, true),
    });
    this.piecesCtrl = new PiecesBuilder(this.sceneCtrl.scene);
    this.diceCtrl = new Dice3D(this.sceneCtrl.scene);
    this.animQueue = new AnimationQueue(
      this.sceneCtrl,
      this.piecesCtrl,
      this.diceCtrl,
      this.audio,
      {
        onResourcePulse: (resId) => this.hud.pulseResourceCard(resId),
        onAwardBanner: (payload) => this.hud.showAwardBanner(payload, this.gameState),
        onVictoryBanner: () => {
          if (!this.victoryShown && this.roomState && this.gameState) {
            this.victoryShown = true;
            setTimeout(() => this.modals.openVictory(this.roomState, this.gameState, this.session?.player_id), 950);
          }
        },
      }
    );
    this.sceneCtrl.attachControllers(this.piecesCtrl, this.diceCtrl, this.animQueue);

    // Initialize UI controllers
    this.lobby = new LobbyUI(document.getElementById('lobby-overlay'), {
      onCreateSolo: (payload) => this._createRoom(payload),
      onCreateMulti: (payload) => this._createRoom(payload),
      onJoinRoom: (code, name) => this._joinRoom(code, name),
      onConfigure: (cfg) => this._send({ type: 'configure_room', ...cfg }),
      onSetSeatBot: (seatIndex, isBot, difficulty) =>
        this._send({ type: 'set_seat_bot', seat_index: seatIndex, is_bot: isBot, difficulty }),
      onStartGame: () => this._send({ type: 'start_game' }),
      onLeaveRoom: () => this._leaveRoom(),
      onToast: (msg, isError = false) => this.toast(msg, isError),
    });

    this.hud = new HudUI({
      onRollDice: () => { this.audio.play('click'); this._send({ type: 'roll_dice' }); },
      onToggleGuides: () => this._toggleGuides(),
      onBuyDevCard: () => { this.audio.play('click'); this._send({ type: 'buy_dev_card' }); },
      onOpenTrade: () => { this.audio.play('click'); this.modals.openTrade(this.gameState, this.session?.player_id); },
      onEndTurn: () => { this.audio.play('click'); this._hideHoverTip(); this._send({ type: 'end_turn' }); },
      onPlayDevCard: (kind) => this._handlePlayDevCard(kind),
      onCancelTrade: () => this._send({ type: 'cancel_trade' }),
      onConfirmTrade: (offerId, partnerId, useCounter) =>
        this._send({ type: 'confirm_trade', offer_id: offerId, partner_id: partnerId, use_counter: useCounter }),
      onRespondTrade: (offerId, action) =>
        this._send({ type: 'respond_trade', offer_id: offerId, action }),
      onOpenCounteroffer: (offer) => this.modals.openCounteroffer(this.gameState, offer),
      onCameraPreset: (p) => { this.audio.play('click'); this.sceneCtrl.setCameraPreset(p); },
      onToggleQuality: () => this._toggleQuality(),
      onToggleMute: () => {
        const muted = this.audio.toggleMute();
        this.hud.setFlags({ muted });
        this._refreshUI();
      },
      onOpenCosts: () => this.modals.openCosts(),
      onOpenHostControls: () => this.modals.openHostControls(this.roomState),
      onResumeRoom: () => this._send({ type: 'resume_room' }),
      onLeaveRoom: () => this._requestLeaveRoom(),
    });

    this.modals = new ModalsUI(document.getElementById('modal-root'), {
      onDiscard: (cards) => this._send({ type: 'discard_cards', cards }),
      onSteal: (victimId) => this._send({ type: 'steal_card', victim_id: victimId }),
      onBankTrade: (giveRes, recvRes, count) =>
        this._send({ type: 'bank_trade', give_resource: giveRes, receive_resource: recvRes, count }),
      onProposeTrade: (give, want, targetIds) =>
        this._send({ type: 'propose_trade', give, want, target_ids: targetIds }),
      onSendCounteroffer: (offerId, counterGive, counterWant) =>
        this._send({ type: 'respond_trade', offer_id: offerId, action: 'counter', counter_give: counterGive, counter_want: counterWant }),
      onYearOfPlenty: (res1, res2) => this._send({ type: 'play_year_of_plenty', res1, res2 }),
      onMonopoly: (resource) => this._send({ type: 'play_monopoly', resource }),
      onPauseRoom: () => this._send({ type: 'pause_room' }),
      onResumeRoom: () => this._send({ type: 'resume_room' }),
      onSetTempBot: (playerId, enabled) => this._send({ type: 'set_temp_bot', player_id: playerId, enabled }),
      onRematch: () => { this.victoryShown = false; this.sceneCtrl.stopVictoryOrbit(); this._send({ type: 'rematch' }); },
      onLeaveRoom: () => this._leaveRoom(),
    });

    this.hud.setFlags({ quality: this.sceneCtrl.quality, muted: this.audio.muted });
    window.addEventListener('popstate', () => this._onBrowserBack());
    this._boot();
  }

  async _boot() {
    const params = new URLSearchParams(window.location.search);
    const urlRoom = (params.get('room') || '').trim().toUpperCase();
    const savedRaw = localStorage.getItem(SESSION_KEY);

    // Fetch server LAN IP so invite URLs work across Wi-Fi even when host opens localhost
    fetch('/api/server-info')
      .then((res) => (res.ok ? res.json() : null))
      .then((info) => {
        if (info?.lan_ip) {
          this.lobby.setLanIp(info.lan_ip);
          if (this.roomState && !this.gameState) {
            this.lobby.renderWaitingRoom(this.roomState, this.session?.player_id);
          }
        }
      })
      .catch(() => {});

    // Paint lobby immediately if no saved session & not opening a direct invite
    if (!savedRaw && !urlRoom) {
      this.lobby.renderLanding();
    }

    // Load live 3D classic diorama immediately behind the lobby (non-blocking for landing UX)
    fetch('/api/preview-board')
      .then((res) => (res.ok ? res.json() : null))
      .then((board) => {
        if (board && !this.gameState) {
          this.sceneCtrl.loadBoard(board);
        }
      })
      .catch(() => {});

    // Dedicated Direct Invite screen when opening /?room=ISLA-XXXX
    if (urlRoom) {
      if (savedRaw) {
        try {
          const saved = JSON.parse(savedRaw);
          if (saved.room_code === urlRoom) {
            const check = await fetch(`/api/rooms/${encodeURIComponent(urlRoom)}`);
            if (check.ok) {
              this.session = saved;
              this._pushRoomHistory(urlRoom);
              this._connectWS();
              return;
            }
          }
        } catch {
          // Fall through to invite card
        }
      }
      try {
        const res = await fetch(`/api/rooms/${encodeURIComponent(urlRoom)}`);
        if (res.ok) {
          const summary = await res.json();
          this.lobby.renderInviteJoin(summary, urlRoom);
        } else {
          this.lobby.renderInviteJoin(null, urlRoom, `No se encontró la sala ${urlRoom}.`);
        }
      } catch {
        this.lobby.renderInviteJoin(null, urlRoom, 'No se pudo consultar la sala en el servidor.');
      }
      return;
    }

    // Attempt auto-reconnect if a saved session exists
    if (savedRaw) {
      try {
        const saved = JSON.parse(savedRaw);
        const check = await fetch(`/api/rooms/${encodeURIComponent(saved.room_code)}`);
        if (check.ok) {
          this.session = saved;
          this._pushRoomHistory(saved.room_code);
          this._connectWS();
          return;
        }
      } catch {
        // Fall through to landing
      }
      localStorage.removeItem(SESSION_KEY);
      this.lobby.renderLanding();
    }
  }

  _pushRoomHistory(code) {
    if (!this._inHistoryRoom) {
      window.history.pushState({ catanView: 'room', code }, '', window.location.pathname);
      this._inHistoryRoom = true;
    }
  }

  _onBrowserBack() {
    if (this.modals.currentModal) {
      if (this.modals.dismissible) {
        this.modals.close();
      }
      if (this.session) {
        this._inHistoryRoom = false;
        this._pushRoomHistory(this.session.room_code);
      }
      return;
    }
    if (!this.session) {
      this._inHistoryRoom = false;
      this.lobby.renderLanding();
      return;
    }
    if (!this.gameState || this.gameState.phase === 'GAME_OVER') {
      this._inHistoryRoom = false;
      this._leaveRoom();
      return;
    }
    this._inHistoryRoom = false;
    this._pushRoomHistory(this.session.room_code);
    this.modals.openConfirmLeave(() => this._leaveRoom());
  }

  _requestLeaveRoom() {
    if (this.gameState && this.gameState.phase !== 'GAME_OVER') {
      this.modals.openConfirmLeave(() => this._leaveRoom());
    } else {
      this._leaveRoom();
    }
  }

  toast(message, isError = false) {
    const root = document.getElementById('toast-root');
    const el = document.createElement('div');
    el.className = `toast-msg ${isError ? 'error' : ''}`;
    el.textContent = message;
    root.appendChild(el);
    setTimeout(() => el.remove(), 3000);
  }

  async _createRoom(payload) {
    this.audio.play('click');
    try {
      const res = await fetch('/api/rooms', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) {
        this.toast(data.detail?.message || 'Error al crear sala', true);
        return;
      }
      this._saveSession({
        room_code: data.room_code,
        player_id: data.player_id,
        player_token: data.player_token,
      });
      this._pushRoomHistory(data.room_code);
      this._connectWS();
    } catch {
      this.toast('No se pudo conectar con el servidor', true);
    }
  }

  async _joinRoom(code, name) {
    this.audio.play('click');
    try {
      const res = await fetch(`/api/rooms/${encodeURIComponent(code)}/join`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name }),
      });
      const data = await res.json();
      if (!res.ok) {
        this.toast(data.detail?.message || 'No se pudo unir a la sala', true);
        return;
      }
      this._saveSession({
        room_code: data.room_code,
        player_id: data.player_id,
        player_token: data.player_token,
      });
      this._pushRoomHistory(data.room_code);
      this._connectWS();
    } catch {
      this.toast('No se pudo conectar con el servidor', true);
    }
  }

  _saveSession(sess) {
    this.session = sess;
    localStorage.setItem(SESSION_KEY, JSON.stringify(sess));
  }

  _leaveRoom() {
    clearTimeout(this.reconnectTimer);
    const leavingWaitingRoom = Boolean(this.roomState && !this.gameState);
    if (this.ws) {
      if (leavingWaitingRoom && this.ws.readyState === WebSocket.OPEN) {
        try {
          this.ws.send(JSON.stringify({ type: 'leave_room' }));
        } catch {
          // Ignore send failures on closing
        }
      }
      this.ws.onclose = null;
      this.ws.close();
      this.ws = null;
    }
    this.session = null;
    this.roomState = null;
    this.gameState = null;
    this.guidesVisible = true;
    this.hud.setGuidesVisible(true);
    this._hideHoverTip();
    this.victoryShown = false;
    this._inHistoryRoom = false;
    this.animQueue.clear();
    this.sceneCtrl.stopVictoryOrbit();
    this.sceneCtrl.clearInteractiveTargets();
    this.piecesCtrl.clearAll();
    this.hud.resetLog();
    localStorage.removeItem(SESSION_KEY);
    if (window.location.search) {
      window.history.replaceState({}, '', '/');
    }
    this.lobby.prefillCode = '';
    this.modals.close();
    this.hud.hide();
    this.lobby.renderLanding();
    fetch('/api/preview-board')
      .then((res) => (res.ok ? res.json() : null))
      .then((board) => {
        if (board && !this.gameState) {
          this.sceneCtrl.loadBoard(board);
        }
      })
      .catch(() => {});
  }

  _connectWS() {
    if (!this.session) return;
    clearTimeout(this.reconnectTimer);
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
    const url = `${proto}://${window.location.host}/ws/${encodeURIComponent(this.session.room_code)}?token=${encodeURIComponent(this.session.player_token)}`;

    const ws = new WebSocket(url);
    this.ws = ws;

    ws.onopen = () => {
      this.reconnectDelay = 900;
    };

    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === 'error') {
        this.toast(msg.message || 'Acción inválida', true);
        return;
      }
      if (msg.type === 'state_snapshot') {
        this._onStateSnapshot(msg);
      }
    };

    ws.onclose = (ev) => {
      if (ev.code === 4000) {
        // Superseded by another browser tab: halt auto-reconnect without wiping localStorage
        clearTimeout(this.reconnectTimer);
        this.reconnectTimer = null;
        this.toast('Esta partida se abrió en otra pestaña. Recarga para retomarla aquí.');
        return;
      }
      if (ev.code === 4001 || ev.code === 4004) {
        this.toast('La sesión expiró o la sala ya no existe', true);
        this._leaveRoom();
        return;
      }
      if (this.session) {
        this.reconnectTimer = setTimeout(() => {
          this.reconnectDelay = Math.min(5000, this.reconnectDelay * 1.4);
          this._connectWS();
        }, this.reconnectDelay);
      }
    };
  }

  _send(payload) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(payload));
    }
  }

  _onStateSnapshot(msg) {
    const prevPhase = this.gameState?.phase || null;
    this.roomState = msg.room;
    this.gameState = msg.game;
    const events = msg.events || [];

    if (!this.gameState) {
      this.hud.hide();
      this.modals.close();
      this.lobby.renderWaitingRoom(this.roomState, this.session?.player_id);
      return;
    }

    const isFreshMatch =
      events.some((e) => e.type === 'game_started') ||
      (prevPhase === 'GAME_OVER' && this.gameState.phase.startsWith('SETUP_'));
    if (isFreshMatch) {
      this.hud.resetLog();
      this.guidesVisible = true;
      this.hud.setGuidesVisible(true);
      this.sceneCtrl.stopVictoryOrbit();
      this.victoryShown = false;
    }

    this.lobby.hide();
    if (this.gameState.phase !== 'GAME_OVER') {
      this.victoryShown = false;
    }

    // Sync 3D scene & enqueue synchronized cinematic animations
    this.sceneCtrl.syncState(this.gameState);
    this.animQueue.setContext(this.session?.player_id, this.gameState);
    if (events.length > 0) {
      this.hud.appendEvents(events, this.gameState);
      this.animQueue.enqueue(events);
    }

    this._refreshUI();
    this._syncInteractiveTargets();
    this._syncAutomaticModals();
  }

  _refreshUI() {
    if (this.roomState && this.gameState) {
      this.hud.render(this.roomState, this.gameState, this.session?.player_id);
    }
  }

  _myColorHex() {
    const me = this.gameState?.players.find((p) => p.id === this.session?.player_id);
    return me ? me.color_hex : '#ffd56b';
  }

  _syncInteractiveTargets() {
    this._hideHoverTip();
    const g = this.gameState;
    const priv = g?.private_self;
    if (!g || !priv || this.roomState?.paused || g.current_player_id !== this.session?.player_id) {
      this.sceneCtrl.clearInteractiveTargets();
      return;
    }
    const targets = priv.legal_targets || {};
    const myColor = this._myColorHex();

    if (g.phase === 'SETUP_SETTLEMENT_1' || g.phase === 'SETUP_SETTLEMENT_2') {
      this.sceneCtrl.setInteractiveTargets('settlement', targets.settlement_vertices, myColor);
    } else if (g.phase === 'SETUP_ROAD_1' || g.phase === 'SETUP_ROAD_2' || g.phase === 'ROAD_BUILDING') {
      this.sceneCtrl.setInteractiveTargets('road', targets.road_edges, myColor);
    } else if (g.phase === 'MOVE_ROBBER') {
      this.sceneCtrl.setInteractiveTargets('robber', targets.robber_hexes, '#b84dff');
    } else if (g.phase === 'MAIN' && this.guidesVisible) {
      this.sceneCtrl.setMultiInteractiveTargets(
        {
          road: targets.road_edges || [],
          settlement: targets.settlement_vertices || [],
          city: targets.city_vertices || [],
        },
        myColor
      );
    } else {
      this.sceneCtrl.clearInteractiveTargets();
    }
  }

  _syncAutomaticModals() {
    const g = this.gameState;
    const priv = g?.private_self;
    if (!g || !priv) return;

    if (g.phase === 'DISCARD' && priv.must_discard > 0 && !this.roomState?.paused) {
      if (this.modals.currentModal !== 'discard') {
        this.modals.openDiscard(g);
      }
      return;
    } else if (this.modals.currentModal === 'discard') {
      this.modals.close();
    }

    if (g.phase === 'STEAL' && g.current_player_id === this.session?.player_id && !this.roomState?.paused) {
      if (this.modals.currentModal !== 'steal') {
        this.modals.openSteal(g);
      }
      return;
    } else if (this.modals.currentModal === 'steal') {
      this.modals.close();
    }

    if (g.phase === 'GAME_OVER' && !this.victoryShown) {
      this.victoryShown = true;
      this.modals.openVictory(this.roomState, g, this.session?.player_id);
    }
  }

  _toggleGuides() {
    this.audio.play('click');
    this.guidesVisible = !this.guidesVisible;
    this.hud.setGuidesVisible(this.guidesVisible);
    this._refreshUI();
    this._syncInteractiveTargets();
  }

  _hideHoverTip() {
    if (!this.hoverTipEl) return;
    this.hoverTipEl.classList.add('hidden');
    this.hoverTipEl.classList.remove('touch-pinned');
    this.hoverTipEl.innerHTML = '';
  }

  _describeTarget(hit) {
    const phase = this.gameState?.phase || '';
    const isFree = phase.startsWith('SETUP_') || phase === 'ROAD_BUILDING';
    if (hit.targetMode === 'road') {
      return {
        label: '🛣️ Construir Camino',
        cost: isFree ? 'Gratis' : '1🌲 1🧱',
      };
    }
    if (hit.targetMode === 'settlement') {
      return {
        label: '🏠 Construir Poblado',
        cost: isFree ? 'Gratis' : '1🌲 1🧱 1🐑 1🌾',
      };
    }
    if (hit.targetMode === 'city') {
      return {
        label: '🏰 Mejorar a Ciudad',
        cost: '2🌾 3⛏',
      };
    }
    if (hit.targetMode === 'robber') {
      return {
        label: '🥷 Mover Ladrón aquí',
        cost: '',
      };
    }
    return null;
  }

  _renderHoverTip(hit, clientX, clientY, isTouch) {
    if (!this.hoverTipEl) return;
    if (!hit) {
      if (!isTouch && this.hoverTipEl.classList.contains('touch-pinned')) return;
      this._hideHoverTip();
      return;
    }
    const info = this._describeTarget(hit);
    if (!info) {
      this._hideHoverTip();
      return;
    }
    const costHtml = info.cost ? ` · <span style="color:#ffd87a;">${info.cost}</span>` : '';
    if (isTouch) {
      this.hoverTipEl.classList.remove('hidden');
      this.hoverTipEl.classList.add('touch-pinned');
      this.hoverTipEl.style.left = '';
      this.hoverTipEl.style.top = '';
      this.hoverTipEl.innerHTML = `
        <span>${info.label}${costHtml}</span>
        <button id="btn-confirm-touch-build" class="btn btn-primary btn-icon" style="padding:4px 10px;">✓ Confirmar</button>
      `;
      const btn = this.hoverTipEl.querySelector('#btn-confirm-touch-build');
      if (btn) {
        btn.addEventListener('click', (e) => {
          e.stopPropagation();
          this.sceneCtrl.handlePointerSelectOrConfirm(hit, 'mouse');
        });
      }
      return;
    }
    this.hoverTipEl.classList.remove('hidden', 'touch-pinned');
    this.hoverTipEl.innerHTML = `${info.label}${costHtml}`;
    const pad = 16;
    const w = this.hoverTipEl.offsetWidth || 210;
    const h = this.hoverTipEl.offsetHeight || 34;
    const left = Math.min(window.innerWidth - w - 10, Math.max(10, clientX + pad));
    const top = Math.min(window.innerHeight - h - 10, Math.max(10, clientY - h - 8));
    this.hoverTipEl.style.left = `${left}px`;
    this.hoverTipEl.style.top = `${top}px`;
  }

  _toggleQuality() {
    const next = this.sceneCtrl.quality === 'epic' ? 'balanced' : 'epic';
    this.sceneCtrl.setQuality(next);
    this.hud.setFlags({ quality: next });
    this._refreshUI();
    this.toast(`Calidad gráfica: ${next === 'epic' ? 'Épico (Bloom + Sombras HD)' : 'Equilibrado'}`);
  }

  _handlePlayDevCard(kind) {
    this.audio.play('click');
    if (kind === 'knight') {
      this._send({ type: 'play_knight' });
    } else if (kind === 'road_building') {
      this._send({ type: 'play_road_building' });
    } else if (kind === 'year_of_plenty') {
      this.modals.openYearOfPlenty(this.gameState);
    } else if (kind === 'monopoly') {
      this.modals.openMonopoly();
    }
  }

  _onBoardTargetClick(hit) {
    const g = this.gameState;
    if (!g || !hit) return;
    this.audio.play('click');
    this._hideHoverTip();

    if (g.phase === 'SETUP_SETTLEMENT_1' || g.phase === 'SETUP_SETTLEMENT_2') {
      this._send({ type: 'place_setup_settlement', vertex_id: hit.id });
    } else if (g.phase === 'SETUP_ROAD_1' || g.phase === 'SETUP_ROAD_2') {
      this._send({ type: 'place_setup_road', edge_id: hit.id });
    } else if (g.phase === 'ROAD_BUILDING') {
      this._send({ type: 'place_free_road', edge_id: hit.id });
    } else if (g.phase === 'MOVE_ROBBER') {
      this._send({ type: 'move_robber', hex_id: hit.id });
    } else if (g.phase === 'MAIN') {
      if (hit.targetMode === 'road') {
        this._send({ type: 'build_road', edge_id: hit.id });
      } else if (hit.targetMode === 'settlement') {
        this._send({ type: 'build_settlement', vertex_id: hit.id });
      } else if (hit.targetMode === 'city') {
        this._send({ type: 'build_city', vertex_id: hit.id });
      }
      this.sceneCtrl.clearInteractiveTargets();
    }
  }
}

window.__catanApp = new CatanApp();
