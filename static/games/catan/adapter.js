/**
 * Catán 3D GameAdapter: bridges the Platform Shell adapter contract
 * ({ mount, onState, unmount }) with the Three.js 3D scene, HUD, Modals, and Web Audio.
 */
import { CatanScene } from './scene/CatanScene.js';
import { PiecesBuilder } from './scene/PiecesBuilder.js';
import { Dice3D } from './scene/Dice3D.js';
import { AnimationQueue } from './scene/Animations.js';
import { SoundFX } from './audio.js';
import { HudUI } from './ui/HudUI.js';
import { ModalsUI } from './ui/ModalsUI.js';

class CatanAdapter {
  constructor() {
    this.containerEl = null;
    this.context = null;
    this.session = null;
    this.selfId = null;

    this.roomState = null;
    this.gameState = null;
    this.eloSummary = null;
    this.guidesVisible = true;
    this.victoryShown = false;
    this._victoryTimer = null;
    this._unmounted = false;

    this.hoverTipEl = null;
    this.audio = null;
    this.sceneCtrl = null;
    this.piecesCtrl = null;
    this.diceCtrl = null;
    this.animQueue = null;
    this.hud = null;
    this.modals = null;
  }

  mount(containerEl, context) {
    this.containerEl = containerEl;
    this.context = context;
    this.selfId = context?.playerId || null;
    this.session = {
      room_code: context?.roomCode || null,
      player_id: this.selfId,
    };
    this._unmounted = false;
    this.roomState = null;
    this.gameState = null;
    this.eloSummary = null;
    this.guidesVisible = true;
    this.victoryShown = false;

    containerEl.innerHTML = `
      <div class="catan-view">
        <div id="canvas-wrap">
          <canvas id="catan-canvas"></canvas>
          <div id="floating-labels"></div>
          <div id="board-hover-tip" class="board-hover-tip hidden"></div>
        </div>

        <div id="hud-root" class="hud-root hidden">
          <header id="hud-top" class="hud-top"></header>
          <div class="hud-banners">
            <div id="paused-banner" class="paused-banner hidden"></div>
            <div id="abort-banner" class="abort-banner hidden"></div>
          </div>
          <div id="award-banner" class="award-banner hidden"></div>
          <aside id="floating-trades" class="floating-trades"></aside>
          <div class="hud-left-rail">
            <aside id="hud-log-drawer" class="hud-log-drawer collapsed"></aside>
            <aside id="hud-stats-drawer" class="hud-stats-drawer collapsed"></aside>
          </div>
          <footer id="hud-bottom" class="hud-bottom"></footer>
        </div>

        <div id="modal-root" class="modal-root hidden"></div>
      </div>
    `;

    const canvas = containerEl.querySelector('#catan-canvas');
    const labelsEl = containerEl.querySelector('#floating-labels');
    const modalRoot = containerEl.querySelector('#modal-root');
    this.hoverTipEl = containerEl.querySelector('#board-hover-tip');

    this.audio = new SoundFX();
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
        labelContainer: labelsEl,
        onResourcePulse: (resId) => this.hud?.pulseResourceCard(resId),
        onAwardBanner: (payload) => this.hud?.showAwardBanner(payload, this.gameState),
        onVictoryBanner: () => {
          if (!this._unmounted && !this.victoryShown && this.roomState && this.gameState) {
            this.victoryShown = true;
            clearTimeout(this._victoryTimer);
            this._victoryTimer = setTimeout(() => {
              if (this._unmounted || !this.roomState || !this.gameState) return;
              this.modals?.openVictory(
                this.roomState,
                this.gameState,
                this._viewerId(),
                this.eloSummary
              );
            }, 950);
          }
        },
      }
    );
    this.sceneCtrl.attachControllers(this.piecesCtrl, this.diceCtrl, this.animQueue);

    this.hud = new HudUI(
      {
        onRollDice: () => {
          this.audio?.play('click');
          this._sendAction({ type: 'roll_dice' });
        },
        onToggleGuides: () => this._toggleGuides(),
        onBuyDevCard: () => {
          this.audio?.play('click');
          this._sendAction({ type: 'buy_dev_card' });
        },
        onOpenTrade: () => {
          this.audio?.play('click');
          this.modals?.openTrade(this.gameState, this._viewerId());
        },
        onEndTurn: () => {
          this.audio?.play('click');
          this._hideHoverTip();
          this._sendAction({ type: 'end_turn' });
        },
        onPlayDevCard: (kind) => this._handlePlayDevCard(kind),
        onCancelTrade: () => this._sendAction({ type: 'cancel_trade' }),
        onConfirmTrade: (offerId, partnerId, useCounter) =>
          this._sendAction({
            type: 'confirm_trade',
            offer_id: offerId,
            partner_id: partnerId,
            use_counter: useCounter,
          }),
        onRespondTrade: (offerId, action) =>
          this._sendAction({ type: 'respond_trade', offer_id: offerId, action }),
        onOpenCounteroffer: (offer) => this.modals?.openCounteroffer(this.gameState, offer),
        onCameraPreset: (p) => {
          this.audio?.play('click');
          this.sceneCtrl?.setCameraPreset(p);
        },
        onToggleQuality: () => this._toggleQuality(),
        onToggleMute: () => {
          if (!this.audio) return;
          const muted = this.audio.toggleMute();
          this.hud?.setFlags({ muted });
          this._refreshUI();
        },
        onOpenCosts: () => this.modals?.openCosts(),
        onOpenHostControls: () => this.modals?.openHostControls(this.roomState, this.gameState),
        onResumeRoom: () => this._sendControl({ type: 'resume_room' }),
        onVoteAbort: (vote) => this._sendControl({ type: 'vote_abort', vote }),
        onLeaveRoom: () => this._requestLeaveRoom(),
      },
      containerEl
    );

    this.modals = new ModalsUI(modalRoot, {
      onDiscard: (cards) => this._sendAction({ type: 'discard_cards', cards }),
      onSteal: (victimId) => this._sendAction({ type: 'steal_card', victim_id: victimId }),
      onBankTrade: (giveRes, recvRes, count) =>
        this._sendAction({
          type: 'bank_trade',
          give_resource: giveRes,
          receive_resource: recvRes,
          count,
        }),
      onProposeTrade: (give, want, targetIds) =>
        this._sendAction({ type: 'propose_trade', give, want, target_ids: targetIds }),
      onSendCounteroffer: (offerId, counterGive, counterWant) =>
        this._sendAction({
          type: 'respond_trade',
          offer_id: offerId,
          action: 'counter',
          counter_give: counterGive,
          counter_want: counterWant,
        }),
      onYearOfPlenty: (res1, res2) =>
        this._sendAction({ type: 'play_year_of_plenty', res1, res2 }),
      onMonopoly: (resource) => this._sendAction({ type: 'play_monopoly', resource }),
      onPauseRoom: () => this._sendControl({ type: 'pause_room' }),
      onResumeRoom: () => this._sendControl({ type: 'resume_room' }),
      onSetTempBot: (playerId, enabled) =>
        this._sendControl({ type: 'set_temp_bot', player_id: playerId, enabled }),
      onRematch: () => {
        this.victoryShown = false;
        clearTimeout(this._victoryTimer);
        this.sceneCtrl?.stopVictoryOrbit();
        this._sendControl({ type: 'rematch' });
      },
      onLeaveRoom: () => this._sendControl({ type: 'leave_room' }),
    });

    this.hud.setFlags({ quality: this.sceneCtrl.quality, muted: this.audio.muted });
    window.__catanApp = this;
  }

  onState(room, game, events = [], eloSummary = null) {
    if (this._unmounted || !game) return;
    const prevPhase = this.gameState?.phase || null;

    this.roomState = room;
    this.gameState = game;
    this.eloSummary = eloSummary || null;

    const viewerId = game?.private_self?.player_id || this.context?.playerId || null;
    this.selfId = viewerId;
    if (this.session) {
      this.session.room_code = room?.code || this.session.room_code;
      this.session.player_id = viewerId;
    }

    const evList = Array.isArray(events) ? events : [];
    const isFreshMatch =
      evList.some((e) => e.type === 'game_started') ||
      (prevPhase === 'GAME_OVER' && typeof game.phase === 'string' && game.phase.startsWith('SETUP_'));

    if (isFreshMatch) {
      clearTimeout(this._victoryTimer);
      this.victoryShown = false;
      this.guidesVisible = true;
      this.hud?.setGuidesVisible(true);
      this.hud?.resetLog();
      this.animQueue?.clear();
      this.sceneCtrl?.stopVictoryOrbit();
      if (this.modals?.currentModal === 'victory') {
        this.modals.close();
      }
    }

    if (game.phase !== 'GAME_OVER') {
      this.victoryShown = false;
    }

    this.sceneCtrl.syncState(game);
    this.animQueue.setContext(viewerId, game);
    if (evList.length > 0) {
      this.hud.appendEvents(evList, game);
      this.animQueue.enqueue(evList);
    }

    this._refreshUI();
    this._syncInteractiveTargets();
    this._syncAutomaticModals();
  }

  unmount() {
    if (this._unmounted) return;
    this._unmounted = true;
    clearTimeout(this._victoryTimer);
    this._victoryTimer = null;

    this.modals?.close();
    this.animQueue?.clear();
    this.piecesCtrl?.clearAll();
    this.hud?.dispose();
    this.audio?.dispose();
    this.sceneCtrl?.dispose();

    if (window.__catanApp === this) {
      delete window.__catanApp;
    }
    if (this.containerEl) {
      this.containerEl.innerHTML = '';
    }

    this.containerEl = null;
    this.hoverTipEl = null;
    this.context = null;
    this.session = null;
    this.roomState = null;
    this.gameState = null;
    this.eloSummary = null;
    this.hud = null;
    this.modals = null;
    this.animQueue = null;
    this.diceCtrl = null;
    this.piecesCtrl = null;
    this.sceneCtrl = null;
    this.audio = null;
  }

  _viewerId() {
    return this.gameState?.private_self?.player_id || this.selfId || this.context?.playerId || null;
  }

  _sendAction(payload) {
    return this.context?.sendAction ? this.context.sendAction(payload) : false;
  }

  _sendControl(payload) {
    return this.context?.sendRoomControl ? this.context.sendRoomControl(payload) : false;
  }

  _refreshUI() {
    if (this.roomState && this.gameState && this.hud) {
      this.hud.render(this.roomState, this.gameState, this._viewerId());
    }
  }

  _myColorHex() {
    const vid = this._viewerId();
    const me = this.gameState?.players?.find((p) => p.id === vid);
    return me ? me.color_hex : '#ffd56b';
  }

  _syncInteractiveTargets() {
    this._hideHoverTip();
    const g = this.gameState;
    const priv = g?.private_self;
    if (!g || !priv || this.roomState?.paused || g.current_player_id !== this._viewerId()) {
      this.sceneCtrl?.clearInteractiveTargets();
      return;
    }
    const targets = priv.legal_targets || {};
    const myColor = this._myColorHex();

    if (g.phase === 'SETUP_SETTLEMENT_1' || g.phase === 'SETUP_SETTLEMENT_2') {
      this.sceneCtrl.setInteractiveTargets('settlement', targets.settlement_vertices, myColor);
    } else if (
      g.phase === 'SETUP_ROAD_1' ||
      g.phase === 'SETUP_ROAD_2' ||
      g.phase === 'ROAD_BUILDING'
    ) {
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
    if (!g || !priv || !this.modals) return;
    const viewerId = this._viewerId();

    if (g.phase === 'DISCARD' && priv.must_discard > 0 && !this.roomState?.paused) {
      if (this.modals.currentModal !== 'discard') {
        this.modals.openDiscard(g);
      }
      return;
    } else if (this.modals.currentModal === 'discard') {
      this.modals.close();
    }

    if (g.phase === 'STEAL' && g.current_player_id === viewerId && !this.roomState?.paused) {
      if (this.modals.currentModal !== 'steal') {
        this.modals.openSteal(g);
      }
      return;
    } else if (this.modals.currentModal === 'steal') {
      this.modals.close();
    }

    if (g.phase === 'GAME_OVER' && !this.victoryShown) {
      this.victoryShown = true;
      this.modals.openVictory(this.roomState, g, viewerId, this.eloSummary);
      return;
    }

    if (this.modals.currentModal === 'confirm_leave' && g.phase !== 'GAME_OVER') {
      this._openConfirmLeaveModal();
    }
  }

  _openConfirmLeaveModal() {
    this.modals?.openConfirmLeave(this.roomState, this._viewerId(), {
      onLeaveTemp: () => this.context?.leaveMatch?.(),
      onAbandonMatch: () => this._sendControl({ type: 'abandon_match' }),
      onVoteAbort: (vote) => this._sendControl({ type: 'vote_abort', vote }),
    });
  }

  _requestLeaveRoom() {
    if (this.gameState && this.gameState.phase !== 'GAME_OVER') {
      this._openConfirmLeaveModal();
    } else {
      this._sendControl({ type: 'leave_room' });
    }
  }

  _toggleGuides() {
    this.audio?.play('click');
    this.guidesVisible = !this.guidesVisible;
    this.hud?.setGuidesVisible(this.guidesVisible);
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
          this.sceneCtrl?.handlePointerSelectOrConfirm(hit, 'mouse');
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
    if (!this.sceneCtrl) return;
    const next = this.sceneCtrl.quality === 'epic' ? 'balanced' : 'epic';
    this.sceneCtrl.setQuality(next);
    this.hud?.setFlags({ quality: next });
    this._refreshUI();
    this.context?.toast?.(
      `Calidad gráfica: ${next === 'epic' ? 'Épico (Bloom + Sombras HD)' : 'Equilibrado'}`
    );
  }

  _handlePlayDevCard(kind) {
    this.audio?.play('click');
    if (kind === 'knight') {
      this._sendAction({ type: 'play_knight' });
    } else if (kind === 'road_building') {
      this._sendAction({ type: 'play_road_building' });
    } else if (kind === 'year_of_plenty') {
      this.modals?.openYearOfPlenty(this.gameState);
    } else if (kind === 'monopoly') {
      this.modals?.openMonopoly();
    }
  }

  _onBoardTargetClick(hit) {
    const g = this.gameState;
    if (!g || !hit) return;
    this.audio?.play('click');
    this._hideHoverTip();

    if (g.phase === 'SETUP_SETTLEMENT_1' || g.phase === 'SETUP_SETTLEMENT_2') {
      this._sendAction({ type: 'place_setup_settlement', vertex_id: hit.id });
    } else if (g.phase === 'SETUP_ROAD_1' || g.phase === 'SETUP_ROAD_2') {
      this._sendAction({ type: 'place_setup_road', edge_id: hit.id });
    } else if (g.phase === 'ROAD_BUILDING') {
      this._sendAction({ type: 'place_free_road', edge_id: hit.id });
    } else if (g.phase === 'MOVE_ROBBER') {
      this._sendAction({ type: 'move_robber', hex_id: hit.id });
    } else if (g.phase === 'MAIN') {
      if (hit.targetMode === 'road') {
        this._sendAction({ type: 'build_road', edge_id: hit.id });
      } else if (hit.targetMode === 'settlement') {
        this._sendAction({ type: 'build_settlement', vertex_id: hit.id });
      } else if (hit.targetMode === 'city') {
        this._sendAction({ type: 'build_city', vertex_id: hit.id });
      }
      this.sceneCtrl?.clearInteractiveTargets();
    }
  }
}

export function createGameAdapter() {
  return new CatanAdapter();
}
