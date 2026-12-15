/**
 * In-Game HUD controller: Top turn/scoreboard bar, Bottom private hand + dev cards + actions,
 * Collapsible event log drawer, and Always-Visible Floating Incoming Trade Stack (with 12s bot timer).
 */
const RESOURCES = [
  { id: 'wood',  label: 'Madera',   icon: '🌲', color: '#38c76a' },
  { id: 'brick', label: 'Ladrillo', icon: '🧱', color: '#e8683a' },
  { id: 'sheep', label: 'Lana',     icon: '🐑', color: '#a5df58' },
  { id: 'wheat', label: 'Trigo',    icon: '🌾', color: '#f0c446' },
  { id: 'ore',   label: 'Mineral',  icon: '⛏',  color: '#7ebbf0' },
];

const RES_BY_ID = Object.fromEntries(RESOURCES.map((r) => [r.id, r]));

const DEV_LABELS_ES = {
  knight: 'Caballero',
  road_building: 'Construcción de Carreteras',
  year_of_plenty: 'Año de Abundancia',
  monopoly: 'Monopolio',
  victory_point: 'Punto de Victoria',
};

function esc(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function formatBundle(bundle) {
  return Object.entries(bundle || {})
    .filter(([, v]) => v > 0)
    .map(([r, v]) => `${v}${RES_BY_ID[r]?.icon || ''} ${RES_BY_ID[r]?.label || r}`)
    .join(', ');
}

function phaseText(game, selfId) {
  const cur = game.players.find((p) => p.id === game.current_player_id);
  const isMe = game.current_player_id === selfId;
  const who = isMe ? 'Tu turno' : `Turno de ${cur ? cur.name : ''}`;

  switch (game.phase) {
    case 'SETUP_SETTLEMENT_1':
      return { title: `${who} · Despliegue 1`, sub: isMe ? 'Elige un vértice dorado para tu 1.er Poblado' : 'Colocando 1.er Poblado...' };
    case 'SETUP_ROAD_1':
      return { title: `${who} · Despliegue 1`, sub: isMe ? 'Coloca un Camino junto a tu poblado' : 'Colocando 1.er Camino...' };
    case 'SETUP_SETTLEMENT_2':
      return { title: `${who} · Despliegue 2`, sub: isMe ? 'Elige tu 2.º Poblado (¡recibirás recursos iniciales!)' : 'Colocando 2.º Poblado...' };
    case 'SETUP_ROAD_2':
      return { title: `${who} · Despliegue 2`, sub: isMe ? 'Coloca tu 2.º Camino inicial' : 'Colocando 2.º Camino...' };
    case 'PRE_ROLL':
      return { title: `${who} · Turno ${game.turn_number}`, sub: isMe ? 'Tira los dados o juega una carta de desarrollo' : 'Preparando tirada de dados...' };
    case 'DISCARD':
      return { title: '¡Salió un 7! · Descarte', sub: 'Quienes tengan más de 7 cartas deben descartar la mitad' };
    case 'MOVE_ROBBER':
      return { title: `${who} · Mover Ladrón`, sub: isMe ? 'Haz clic en un nuevo hexágono para bloquearlo' : 'Moviendo al Ladrón...' };
    case 'STEAL':
      return { title: `${who} · Robar Carta`, sub: isMe ? 'Elige a qué rival adyacente robarle 1 carta' : 'Eligiendo víctima...' };
    case 'ROAD_BUILDING':
      return { title: `${who} · Carreteras Gratis`, sub: isMe ? `Coloca ${game.free_roads_remaining} camino(s) gratis en el tablero` : 'Construyendo carreteras gratis...' };
    case 'MAIN':
      return { title: `${who} · Turno ${game.turn_number}`, sub: isMe ? 'Haz clic directo en los marcadores del tablero para construir, comercia o termina turno' : 'Decidiendo construcciones y comercio...' };
    case 'GAME_OVER': {
      const win = game.players.find((p) => p.id === game.winner_id);
      return { title: `🏆 ¡Victoria de ${win ? win.name : ''}!`, sub: 'Partida finalizada (10+ Puntos de Victoria)' };
    }
    default:
      return { title: who, sub: game.phase };
  }
}

export class HudUI {
  constructor(callbacks, rootContainer = document) {
    const q = (sel) => rootContainer.querySelector(sel);
    this.rootContainer = rootContainer;
    this.cb = callbacks;
    this.root = q('#hud-root');
    this.topEl = q('#hud-top');
    this.bottomEl = q('#hud-bottom');
    this.pausedEl = q('#paused-banner');
    this.abortEl = q('#abort-banner');
    this.awardEl = q('#award-banner');
    this.tradesEl = q('#floating-trades');
    this.logEl = q('#hud-log-drawer');
    this.statsEl = q('#hud-stats-drawer');

    this.logCollapsed = true;
    this.statsCollapsed = true;
    this.logEntries = [];
    this._lastDiceStats = null;
    this._lastRollTotal = null;
    this.guidesVisible = true;
    this.quality = 'epic';
    this.muted = false;
    this._tradeTimerInterval = null;
    this._awardTimer = null;
  }

  dispose() {
    clearInterval(this._tradeTimerInterval);
    this._tradeTimerInterval = null;
    clearTimeout(this._awardTimer);
    this._awardTimer = null;
  }

  show() {
    this.root.classList.remove('hidden');
  }

  hide() {
    this.root.classList.add('hidden');
  }

  setGuidesVisible(visible) {
    this.guidesVisible = !!visible;
  }

  setFlags({ quality, muted }) {
    if (quality) this.quality = quality;
    if (typeof muted === 'boolean') this.muted = muted;
  }

  resetLog() {
    this.logEntries = [];
    this._lastDiceStats = null;
    this._lastRollTotal = null;
    this.statsCollapsed = true;
    this._renderLog();
    this._renderDiceStats();
  }

  appendEvents(events, gameView) {
    if (!events || !gameView) return;
    const nameOf = (pid) => gameView.players.find((p) => p.id === pid)?.name || pid;
    for (const ev of events) {
      const p = ev.payload || {};
      let line = null;
      if (ev.type === 'dice_rolled') line = `🎲 ${nameOf(p.player_id)} sacó ${p.d1} + ${p.d2} = ${p.total}`;
      else if (ev.type === 'resources_produced' && Array.isArray(p.shortages) && p.shortages.length > 0) {
        const names = p.shortages.map((r) => RES_BY_ID[r]?.label || r).join(', ');
        line = `⚠️ Escasez en la banca: sin reparto de ${names}`;
      }
      else if (ev.type === 'settlement_built') line = `🏠 ${nameOf(p.player_id)} construyó un Poblado`;
      else if (ev.type === 'city_built') line = `🏰 ${nameOf(p.player_id)} mejoró a Ciudad`;
      else if (ev.type === 'road_built') line = `🛣️ ${nameOf(p.player_id)} construyó un Camino`;
      else if (ev.type === 'robber_moved') line = `🥷 ${nameOf(p.player_id)} movió el Ladrón`;
      else if (ev.type === 'resource_stolen') line = `⚡ ${nameOf(p.thief_id)} robó 1 carta a ${nameOf(p.victim_id)}`;
      else if (ev.type === 'dev_card_bought') line = `🃏 ${nameOf(p.player_id)} compró carta de Desarrollo`;
      else if (ev.type === 'dev_card_played') line = `✨ ${nameOf(p.player_id)} jugó ${DEV_LABELS_ES[p.kind] || p.kind}`;
      else if (ev.type === 'bank_trade') line = `⚓ ${nameOf(p.player_id)} cambió ${p.give_amount} ${RES_BY_ID[p.give_resource]?.label} por ${p.receive_amount} ${RES_BY_ID[p.receive_resource]?.label}`;
      else if (ev.type === 'trade_completed') line = `🤝 Trato cerrado entre ${nameOf(p.proposer_id)} y ${nameOf(p.partner_id)}`;
      else if (ev.type === 'award_changed' && p.new_holder) {
        const label = p.award === 'longest_road' ? 'Ruta Comercial más Larga' : 'Gran Ejército de Caballería';
        line = `🏅 ${nameOf(p.new_holder)} obtuvo ${label} (+2 PV)`;
      } else if (ev.type === 'game_won') line = `🏆 ¡${nameOf(p.winner_id)} ganó con ${p.total_vp} PV!`;

      if (line) {
        this.logEntries.unshift(line);
        if (this.logEntries.length > 60) this.logEntries.pop();
      }
    }
    this._renderLog();
  }

  pulseResourceCard(resId) {
    const el = this.bottomEl.querySelector(`[data-res-card="${resId}"]`);
    if (!el) return;
    el.classList.remove('pulse');
    void el.offsetWidth;
    el.classList.add('pulse');
  }

  showAwardBanner(payload, gameView) {
    const name = gameView?.players.find((p) => p.id === payload.new_holder)?.name || '';
    const title = payload.award === 'longest_road'
      ? '🛣️ RUTA COMERCIAL MÁS LARGA (+2 PV)'
      : '⚔️ GRAN EJÉRCITO DE CABALLERÍA (+2 PV)';
    this.awardEl.innerHTML = `<div>${title}</div><div style="font-size:0.86rem;color:#ffe6a8;margin-top:3px;">${esc(name)}</div>`;
    this.awardEl.classList.remove('hidden');
    clearTimeout(this._awardTimer);
    this._awardTimer = setTimeout(() => this.awardEl.classList.add('hidden'), 3200);
  }

  render(room, game, selfId) {
    this.show();
    this._lastDiceStats = game.dice_stats || null;
    this._lastRollTotal = game.last_dice ? game.last_dice[0] + game.last_dice[1] : null;
    this._renderTop(room, game, selfId);
    this._renderPaused(room, selfId);
    this._renderAbortBanner(room, game, selfId);
    this._renderFloatingTrades(game, selfId);
    this._renderLog();
    this._renderDiceStats();
    this._renderBottom(room, game, selfId);
  }

  _renderTop(room, game, selfId) {
    const info = phaseText(game, selfId);
    const isMe = game.current_player_id === selfId && game.phase !== 'GAME_OVER';
    const isHost = room.host_id === selfId;
    const diceHtml = game.last_dice
      ? `<span class="dice-chip" data-testid="last-dice">🎲 ${game.last_dice[0]} + ${game.last_dice[1]} = ${game.last_dice[0] + game.last_dice[1]}</span>`
      : '';

    const playersHtml = game.players
      .map((p) => {
        const active = p.id === game.current_player_id && game.phase !== 'GAME_OVER';
        const offline = !p.is_bot && !p.connected;
        const vpDisp = p.id === selfId && typeof p.total_vp === 'number' && p.total_vp > p.visible_vp
          ? `${p.visible_vp}(${p.total_vp})`
          : `${p.visible_vp}`;
        const rBuilt = 15 - (p.roads_left ?? 15);
        const sBuilt = 5 - (p.settlements_left ?? 5);
        const cBuilt = 4 - (p.cities_left ?? 4);
        const pieceTip = `Piezas: Caminos ${rBuilt}/15 · Poblados ${sBuilt}/5 · Ciudades ${cBuilt}/4`;
        return `
          <div class="panel player-pill ${active ? 'active' : ''} ${offline ? 'offline' : ''}" data-testid="player-pill-${esc(p.id)}" title="${esc(pieceTip)}">
            <span class="color-swatch" style="background:${esc(p.color_hex)};"></span>
            <div>
              <div style="font-weight:700;display:flex;align-items:center;gap:4px;">
                ${esc(p.name)}${p.is_bot ? ' 🤖' : ''}${p.temp_bot_takeover ? ' (IA)' : ''}${offline ? ' ⚠' : ''}
              </div>
              <div class="player-stats">
                <span class="player-vp" title="Puntos de Victoria">★${vpDisp}</span>
                <span title="Cartas de recurso">🃏${p.resource_count}</span>
                <span title="Cartas de desarrollo">📜${p.dev_card_count}</span>
                <span title="Caballeros jugados">⚔${p.played_knights}${p.has_largest_army ? '🏅' : ''}</span>
                <span title="Ruta más larga">🛣${p.longest_road_length}${p.has_longest_road ? '🏅' : ''}</span>
              </div>
            </div>
          </div>
        `;
      })
      .join('');

    this.topEl.innerHTML = `
      <div class="panel turn-pill ${isMe ? 'my-turn' : ''}" data-testid="turn-banner">
        <div>
          <div class="turn-phase-title">${esc(info.title)}</div>
          <div class="turn-phase-sub">${esc(info.sub)}</div>
        </div>
        ${diceHtml}
      </div>

      <div class="scoreboard">${playersHtml}</div>

      <div class="panel top-tools" style="padding:5px 8px;">
        <span class="hud-mode-badge ${room.is_ranked ? 'ranked' : 'casual'}" data-testid="hud-mode-badge">
          ${room.is_ranked ? '🏆 Ranked' : '🎮 Casual'}
        </span>
        <button class="btn btn-icon" data-cam="iso" title="Vista Isométrica">🎥 Iso</button>
        <button class="btn btn-icon" data-cam="top" title="Vista Cenital Táctica">🗺 Cenital</button>
        <button class="btn btn-icon" data-cam="reset" title="Centrar Isla">⌖</button>
        <button class="btn btn-icon" id="btn-quality" title="Calidad gráfica">${this.quality === 'epic' ? '✨ Épico' : '⚡ Equil.'}</button>
        <button class="btn btn-icon" id="btn-mute" title="Sonido">${this.muted ? '🔇' : '🔊'}</button>
        <button class="btn btn-icon" id="btn-costs" title="Costos y reglas">📖</button>
        ${isHost ? `<button class="btn btn-icon" id="btn-host-ctrl" title="Control de sala / pausa">⚙️</button>` : ''}
        <button class="btn btn-icon btn-danger" id="btn-exit-game" data-testid="btn-exit-game" title="Opciones de salida">🚪 Salir</button>
      </div>
    `;

    this.topEl.querySelectorAll('[data-cam]').forEach((b) =>
      b.addEventListener('click', () => this.cb.onCameraPreset(b.dataset.cam))
    );
    this.topEl.querySelector('#btn-quality').addEventListener('click', () => this.cb.onToggleQuality());
    this.topEl.querySelector('#btn-mute').addEventListener('click', () => this.cb.onToggleMute());
    this.topEl.querySelector('#btn-costs').addEventListener('click', () => this.cb.onOpenCosts());
    const hostBtn = this.topEl.querySelector('#btn-host-ctrl');
    if (hostBtn) hostBtn.addEventListener('click', () => this.cb.onOpenHostControls());
    this.topEl.querySelector('#btn-exit-game').addEventListener('click', () => this.cb.onLeaveRoom());
  }

  _renderPaused(room, selfId) {
    if (!room.paused) {
      this.pausedEl.classList.add('hidden');
      return;
    }
    const isHost = room.host_id === selfId;
    this.pausedEl.classList.remove('hidden');
    this.pausedEl.innerHTML = `
      <span>⏸ Partida pausada por el anfitrión</span>
      ${isHost ? `<button id="btn-resume-inline" class="btn btn-primary btn-icon">▶ Reanudar</button>` : ''}
    `;
    const btn = this.pausedEl.querySelector('#btn-resume-inline');
    if (btn) btn.addEventListener('click', () => this.cb.onResumeRoom());
  }

  _renderAbortBanner(room, game, selfId) {
    if (!this.abortEl) return;
    const votes = Array.isArray(room?.abort_votes) ? room.abort_votes : [];
    const show = Boolean(
      room?.is_ranked &&
        room?.mode === 'multiplayer' &&
        game?.phase !== 'GAME_OVER' &&
        votes.length > 0
    );
    if (!show) {
      this.abortEl.classList.add('hidden');
      this.abortEl.innerHTML = '';
      return;
    }
    const humanCount =
      Number(
        room.human_count ??
          (room.seats || []).filter((s) => s.player_id && !s.is_bot).length
      ) || 2;
    const alreadyVoted = votes.includes(selfId);
    const voterNames = votes
      .map((pid) => game.players.find((p) => p.id === pid)?.name || pid)
      .join(', ');
    this.abortEl.classList.remove('hidden');
    this.abortEl.innerHTML = `
      <span>⚠️ Cancelación Ranked solicitada (${votes.length}/${humanCount}${voterNames ? ` · ${esc(voterNames)}` : ''})</span>
      <button id="btn-banner-vote-abort" data-testid="btn-banner-vote-abort" class="btn btn-icon ${alreadyVoted ? '' : 'btn-danger'}">
        ${alreadyVoted ? 'Retirar voto' : 'Votar cancelar'}
      </button>
    `;
    const btn = this.abortEl.querySelector('#btn-banner-vote-abort');
    if (btn) btn.addEventListener('click', () => this.cb.onVoteAbort?.(!alreadyVoted));
  }

  _renderFloatingTrades(game, selfId) {
    clearInterval(this._tradeTimerInterval);
    const offer = game.active_trade_offer;
    if (!offer) {
      this.tradesEl.innerHTML = '';
      return;
    }

    const nameOf = (pid) => game.players.find((p) => p.id === pid)?.name || pid;
    const isProposer = offer.proposer_id === selfId;
    const isTargeted = !isProposer && (offer.target_ids === null || offer.target_ids.includes(selfId));

    if (!isProposer && !isTargeted) {
      this.tradesEl.innerHTML = '';
      return;
    }

    const timerHtml = offer.expires_at
      ? `<div class="trade-timer-track"><div class="trade-timer-fill" id="bot-trade-bar" style="width:100%;"></div></div>`
      : '';

    if (isProposer) {
      const respRows = game.players
        .filter((p) => p.id !== selfId && (offer.target_ids === null || offer.target_ids.includes(p.id)))
        .map((p) => {
          const st = offer.responses[p.id];
          const co = offer.counteroffers?.[p.id];
          if (st === 'accept') {
            return `<div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;">
              <span>✅ ${esc(p.name)} aceptó</span>
              <button class="btn btn-success btn-icon" data-confirm-trade="${esc(p.id)}">Cerrar Trato</button>
            </div>`;
          }
          if (st === 'counter' && co) {
            return `<div style="margin-top:6px;padding:6px 8px;border-radius:8px;background:rgba(255,255,255,0.06);">
              <div style="font-size:0.78rem;">🔄 <strong>${esc(p.name)}</strong> contraoferta: te da ${esc(formatBundle(co.give))} por ${esc(formatBundle(co.want))}</div>
              <div style="margin-top:5px;">
                <button class="btn btn-primary btn-icon" data-confirm-counter="${esc(p.id)}" ${co.can_afford ? '' : 'disabled'}>
                  ${co.can_afford ? 'Aceptar Contraoferta' : 'Sin cartas suficientes'}
                </button>
              </div>
            </div>`;
          }
          if (st === 'reject') {
            return `<div class="seat-meta" style="margin-top:4px;">❌ ${esc(p.name)} rechazó</div>`;
          }
          return `<div class="seat-meta" style="margin-top:4px;">⏳ Esperando a ${esc(p.name)}...</div>`;
        })
        .join('');

      this.tradesEl.innerHTML = `
        <div class="panel trade-toast" data-testid="floating-trade-card">
          <div class="trade-toast-head">
            <span>🤝 Tu oferta de comercio</span>
            <button class="btn btn-icon btn-danger" id="btn-cancel-trade">Cancelar</button>
          </div>
          <div class="trade-swap-line">
            <span>Das: <strong>${esc(formatBundle(offer.give))}</strong></span>
            <span>⇄</span>
            <span>Pides: <strong>${esc(formatBundle(offer.want))}</strong></span>
          </div>
          ${respRows}
        </div>
      `;

      this.tradesEl.querySelector('#btn-cancel-trade').addEventListener('click', () => this.cb.onCancelTrade());
      this.tradesEl.querySelectorAll('[data-confirm-trade]').forEach((b) =>
        b.addEventListener('click', () => this.cb.onConfirmTrade(offer.id, b.dataset.confirmTrade, false))
      );
      this.tradesEl.querySelectorAll('[data-confirm-counter]').forEach((b) =>
        b.addEventListener('click', () => this.cb.onConfirmTrade(offer.id, b.dataset.confirmCounter, true))
      );
    } else {
      const myResp = offer.responses[selfId];
      const meRes = game.private_self?.resources || {};
      const canAccept = Object.entries(offer.want).every(([r, amt]) => (meRes[r] || 0) >= amt);

      this.tradesEl.innerHTML = `
        <div class="panel trade-toast" data-testid="floating-trade-card">
          <div class="trade-toast-head">
            <span>🤝 Oferta de ${esc(nameOf(offer.proposer_id))}</span>
            ${offer.is_bot_offer ? '<span class="seat-meta">🤖 12s</span>' : ''}
          </div>
          ${timerHtml}
          <div class="trade-swap-line">
            <span>Recibes: <strong>${esc(formatBundle(offer.give))}</strong></span>
            <span>⇄</span>
            <span>Das: <strong>${esc(formatBundle(offer.want))}</strong></span>
          </div>
          ${
            myResp
              ? `<div class="seat-meta">Tu respuesta: <strong>${myResp === 'accept' ? 'Aceptada' : myResp === 'counter' ? 'Contraoferta enviada' : 'Rechazada'}</strong></div>`
              : `<div class="trade-toast-actions">
                   <button class="btn btn-success btn-icon" id="btn-acc-trade" ${canAccept ? '' : 'disabled'}>✓ Aceptar</button>
                   <button class="btn btn-icon" id="btn-cnt-trade">🔄 Contraofertar</button>
                   <button class="btn btn-danger btn-icon" id="btn-rej-trade">✕ Rechazar</button>
                 </div>`
          }
        </div>
      `;

      const acc = this.tradesEl.querySelector('#btn-acc-trade');
      if (acc) acc.addEventListener('click', () => this.cb.onRespondTrade(offer.id, 'accept'));
      const rej = this.tradesEl.querySelector('#btn-rej-trade');
      if (rej) rej.addEventListener('click', () => this.cb.onRespondTrade(offer.id, 'reject'));
      const cnt = this.tradesEl.querySelector('#btn-cnt-trade');
      if (cnt) cnt.addEventListener('click', () => this.cb.onOpenCounteroffer(offer));

      if (offer.expires_at) {
        const totalMs = 12000;
        const bar = this.tradesEl.querySelector('#bot-trade-bar');
        const tickBar = () => {
          if (!bar) return;
          const remMs = Math.max(0, offer.expires_at * 1000 - Date.now());
          bar.style.width = `${Math.min(100, (remMs / totalMs) * 100)}%`;
        };
        tickBar();
        this._tradeTimerInterval = setInterval(tickBar, 200);
      }
    }
  }

  _renderLog() {
    this.logEl.classList.toggle('collapsed', this.logCollapsed);
    const items = this.logEntries
      .slice(0, 28)
      .map((l) => `<div class="log-item">${esc(l)}</div>`)
      .join('');
    this.logEl.innerHTML = `
      <button class="btn btn-icon log-toggle-btn" id="btn-toggle-log">
        📜 Historial ${this.logCollapsed ? '▸' : '▾'}
      </button>
      <div class="panel log-body">${items || '<div class="seat-meta">Sin eventos aún</div>'}</div>
    `;
    this.logEl.querySelector('#btn-toggle-log').addEventListener('click', () => {
      this.logCollapsed = !this.logCollapsed;
      this._renderLog();
    });
  }

  _renderDiceStats() {
    if (!this.statsEl) return;
    this.statsEl.classList.toggle('collapsed', this.statsCollapsed);
    const stats = this._lastDiceStats || { counts: {}, total_rolls: 0 };
    const counts = stats.counts || {};
    const total = Number(stats.total_rolls || 0);
    const expectedProbs = {
      2: 1 / 36, 3: 2 / 36, 4: 3 / 36, 5: 4 / 36, 6: 5 / 36,
      7: 6 / 36,
      8: 5 / 36, 9: 4 / 36, 10: 3 / 36, 11: 2 / 36, 12: 1 / 36,
    };

    let maxObservedPct = 0;
    let topNum = null;
    let topCount = 0;
    for (let n = 2; n <= 12; n++) {
      const c = Number(counts[String(n)] ?? counts[n] ?? 0);
      if (total > 0) maxObservedPct = Math.max(maxObservedPct, c / total);
      if (c > topCount) {
        topCount = c;
        topNum = n;
      }
    }
    const axisMax = Math.max(0.22, maxObservedPct * 1.08);
    const topLabel = topNum !== null ? ` · Top: <strong>${topNum}</strong> (${topCount}×)` : '';

    const rowsHtml = [];
    for (let n = 2; n <= 12; n++) {
      const c = Number(counts[String(n)] ?? counts[n] ?? 0);
      const pct = total > 0 ? c / total : 0;
      const pctStr = total > 0 ? `${Math.round(pct * 100)}%` : '0%';
      const fillW = Math.min(100, (pct / axisMax) * 100);
      const expLeft = Math.min(98, (expectedProbs[n] / axisMax) * 100);
      const isHot = n === 6 || n === 8;
      const isRobber = n === 7;
      const isLast = this._lastRollTotal === n && total > 0;
      const toneCls = isHot ? 'hot' : isRobber ? 'robber' : '';
      rowsHtml.push(`
        <div class="dice-stat-row ${isLast ? 'is-last' : ''}" data-dice-row="${n}">
          <span class="dice-stat-num ${toneCls}">${n}</span>
          <div class="dice-stat-bar-track" title="Teórico 2d6: ${(expectedProbs[n] * 100).toFixed(1)}%">
            <div class="dice-stat-bar-fill ${toneCls}" style="width:${fillW.toFixed(1)}%;"></div>
            <div class="dice-stat-expected" style="left:${expLeft.toFixed(1)}%;"></div>
          </div>
          <span class="dice-stat-val">${c} <small>(${pctStr})</small></span>
        </div>
      `);
    }

    this.statsEl.innerHTML = `
      <button class="btn btn-icon stats-toggle-btn" id="btn-toggle-stats" data-testid="btn-toggle-stats">
        📊 Dados (${total}) ${this.statsCollapsed ? '▸' : '▾'}
      </button>
      <div class="panel stats-body" data-testid="dice-stats-body">
        ${rowsHtml.join('')}
        <div class="dice-stat-footer">
          <span>Total: <strong data-testid="dice-stats-total">${total}</strong>${topLabel}</span>
          <span>▏ teórico</span>
        </div>
      </div>
    `;
    this.statsEl.querySelector('#btn-toggle-stats').addEventListener('click', () => {
      this.statsCollapsed = !this.statsCollapsed;
      this._renderDiceStats();
    });
  }

  _renderBottom(room, game, selfId) {
    const priv = game.private_self;
    if (!priv) {
      this.bottomEl.innerHTML = '';
      return;
    }

    const resHtml = RESOURCES.map((r) => {
      const cnt = priv.resources[r.id] || 0;
      return `
        <div class="res-card ${cnt === 0 ? 'zero' : ''}" data-res-card="${r.id}" data-testid="hand-${r.id}" style="--rc-color:${r.color};">
          <span class="res-icon">${r.icon}</span>
          <span class="res-count">${cnt}</span>
          <span class="res-name">${r.label}</span>
        </div>
      `;
    }).join('');

    const devHtml = priv.dev_cards.length
      ? `<div class="dev-tray">
          ${priv.dev_cards
            .map((c) => {
              if (c.kind === 'victory_point') {
                return `<span class="dev-chip vp" title="Punto de Victoria oculto (+1 PV secreto)">🏆 ${esc(c.name)} (+1)</span>`;
              }
              const cls = c.playable ? 'playable' : 'locked';
              const tip = c.playable
                ? `Jugar ${c.label}`
                : 'No disponible este turno (comprada hoy o ya jugaste una)';
              return `<button class="dev-chip ${cls}" data-play-dev="${esc(c.kind)}" ${c.playable && !room.paused ? '' : 'disabled'} title="${esc(tip)}">
                🃏 ${esc(c.label)}
              </button>`;
            })
            .join('')}
        </div>`
      : '';

    const targets = priv.legal_targets || {};
    const isMainMine = game.phase === 'MAIN' && game.current_player_id === selfId && !room.paused;
    const anyBuildable =
      isMainMine &&
      ((targets.road_edges || []).length > 0 ||
        (targets.settlement_vertices || []).length > 0 ||
        (targets.city_vertices || []).length > 0);

    const actionsHtml = `
      <div class="panel action-dock">
        ${
          priv.can_roll && !room.paused
            ? `<button id="btn-roll" data-testid="btn-roll" class="btn btn-primary">🎲 Tirar Dados</button>`
            : ''
        }
        ${
          anyBuildable
            ? `<button id="btn-toggle-guides" data-testid="btn-toggle-guides"
                       class="btn ${this.guidesVisible ? 'btn-active-mode' : ''}"
                       title="Mostrar u ocultar guías de construcción en el tablero">
                 ${this.guidesVisible ? '👁️ Guías' : '🙈 Guías'}
               </button>`
            : ''
        }
        <button id="btn-buy-dev" data-testid="btn-buy-dev" class="btn"
                ${priv.can_buy_dev_card && !room.paused ? '' : 'disabled'}
                title="Carta de Desarrollo: 1 Lana + 1 Trigo + 1 Mineral (${game.dev_deck_remaining} restantes)">
          🃏 Desarrollo (${game.dev_deck_remaining})
        </button>
        <button id="btn-trade" data-testid="btn-trade" class="btn"
                ${isMainMine ? '' : 'disabled'} title="Comerciar con Banca, Puertos o Jugadores">
          🤝 Comerciar
        </button>
        <button id="btn-end-turn" data-testid="btn-end-turn" class="btn btn-primary"
                ${priv.can_end_turn && !room.paused ? '' : 'disabled'}>
          ✅ Fin de Turno
        </button>
      </div>
    `;

    const me = game.players.find((p) => p.id === selfId);
    const roadsLeft = me?.roads_left ?? 15;
    const settLeft = me?.settlements_left ?? 5;
    const citiesLeft = me?.cities_left ?? 4;
    const pieceReserveHtml = `
      <div class="piece-reserve" data-testid="piece-reserve" title="Piezas construidas / máximo permitido (disponibles)">
        <div class="piece-pill ${roadsLeft === 0 ? 'depleted' : ''}" data-testid="reserve-roads" title="Caminos: ${15 - roadsLeft} construidos, ${roadsLeft} disponibles de 15">
          <span class="piece-pill-top">🛣️ <strong>${15 - roadsLeft}/15</strong></span>
          <span class="piece-pill-sub">${roadsLeft} disp.</span>
        </div>
        <div class="piece-pill ${settLeft === 0 ? 'depleted' : ''}" data-testid="reserve-settlements" title="Poblados: ${5 - settLeft} construidos, ${settLeft} disponibles de 5">
          <span class="piece-pill-top">🏠 <strong>${5 - settLeft}/5</strong></span>
          <span class="piece-pill-sub">${settLeft} disp.</span>
        </div>
        <div class="piece-pill ${citiesLeft === 0 ? 'depleted' : ''}" data-testid="reserve-cities" title="Ciudades: ${4 - citiesLeft} construidas, ${citiesLeft} disponibles de 4">
          <span class="piece-pill-top">🏰 <strong>${4 - citiesLeft}/4</strong></span>
          <span class="piece-pill-sub">${citiesLeft} disp.</span>
        </div>
      </div>
    `;

    this.bottomEl.innerHTML = `
      <div class="panel hand-dock" data-testid="hand-dock">
        <div class="res-cards">${resHtml}</div>
        ${pieceReserveHtml}
        ${devHtml}
      </div>
      ${actionsHtml}
    `;

    const rollBtn = this.bottomEl.querySelector('#btn-roll');
    if (rollBtn) rollBtn.addEventListener('click', () => this.cb.onRollDice());
    const guidesBtn = this.bottomEl.querySelector('#btn-toggle-guides');
    if (guidesBtn) guidesBtn.addEventListener('click', () => this.cb.onToggleGuides());
    this.bottomEl.querySelector('#btn-buy-dev').addEventListener('click', () => this.cb.onBuyDevCard());
    this.bottomEl.querySelector('#btn-trade').addEventListener('click', () => this.cb.onOpenTrade());
    this.bottomEl.querySelector('#btn-end-turn').addEventListener('click', () => this.cb.onEndTurn());

    this.bottomEl.querySelectorAll('[data-play-dev]').forEach((btn) => {
      btn.addEventListener('click', () => this.cb.onPlayDevCard(btn.dataset.playDev));
    });
  }
}
