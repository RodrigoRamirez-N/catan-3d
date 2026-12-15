/**
 * Conecta 4 GameAdapter: interactive 2D board (7x6 / 9x6), disc drop animation,
 * winning-4 highlight, turn & host controls, resign, exit / Ranked abort vote, and ELO victory overlay.
 */
function esc(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function safeColor(color, fallback = '#d7a64d') {
  const val = String(color ?? '').trim();
  return /^#[0-9a-fA-F]{3,8}$/.test(val) ? val : fallback;
}

function ensureStylesheetLoaded() {
  const href = '/static/games/connect4/connect4.css';
  if (document.querySelector(`link[href="${href}"]`)) return;
  const link = document.createElement('link');
  link.rel = 'stylesheet';
  link.href = href;
  document.head.appendChild(link);
}

class Connect4Adapter {
  constructor() {
    this.containerEl = null;
    this.context = null;
    this.roomState = null;
    this.gameState = null;
    this.eloSummary = null;

    this.activeModal = null; // 'confirm_leave' | 'host' | null
    this._victoryCollapsed = false;
    this._boardDims = null; // { rows, cols }
    this._cellEls = [];
    this._colEls = [];
    this._previewDiscEls = [];
    this._lastAnimatedMoveNum = 0;
    this._unmounted = false;

    this._boundKeyDown = (ev) => this._onKeyDown(ev);
  }

  mount(containerEl, context) {
    ensureStylesheetLoaded();
    this.containerEl = containerEl;
    this.context = context;
    this.roomState = null;
    this.gameState = null;
    this.eloSummary = null;
    this.activeModal = null;
    this._victoryCollapsed = false;
    this._boardDims = null;
    this._cellEls = [];
    this._colEls = [];
    this._previewDiscEls = [];
    this._lastAnimatedMoveNum = 0;
    this._unmounted = false;

    containerEl.innerHTML = `
      <div class="c4-view">
        <header id="c4-topbar" class="panel c4-topbar"></header>
        <div id="c4-banners" class="c4-banners"></div>
        <section id="c4-players" class="c4-players-row"></section>
        <main id="c4-stage" class="c4-board-stage">
          <div class="c4-board-frame">
            <div id="c4-board-columns" class="c4-board-columns"></div>
          </div>
        </main>
        <div id="c4-postgame-slot"></div>
        <div id="c4-modal-slot"></div>
      </div>
    `;

    window.addEventListener('keydown', this._boundKeyDown);
  }

  onState(room, game, events = [], eloSummary = null) {
    if (this._unmounted || !game || !this.containerEl) return;

    const prevPhase = this.gameState?.phase || null;
    const isFreshMatch =
      (Array.isArray(events) && events.some((e) => e.type === 'game_started')) ||
      (prevPhase === 'GAME_OVER' && game.phase === 'PLAYING') ||
      (game.move_count === 0 && this._lastAnimatedMoveNum > 0);

    if (isFreshMatch) {
      this._victoryCollapsed = false;
      this._lastAnimatedMoveNum = 0;
      this.activeModal = null;
    }

    this.roomState = room;
    this.gameState = game;
    this.eloSummary = eloSummary || null;

    if (game.phase === 'GAME_OVER') {
      this.activeModal = null;
    }

    this._renderTopbar();
    this._renderBanners();
    this._renderPlayers();
    this._renderBoard();
    this._renderPostgameAndModal();
  }

  unmount() {
    if (this._unmounted) return;
    this._unmounted = true;
    window.removeEventListener('keydown', this._boundKeyDown);
    if (this.containerEl) {
      this.containerEl.innerHTML = '';
    }
    this.containerEl = null;
    this.context = null;
    this.roomState = null;
    this.gameState = null;
    this.eloSummary = null;
    this.activeModal = null;
    this._boardDims = null;
    this._cellEls = [];
    this._colEls = [];
    this._previewDiscEls = [];
  }

  _viewerId() {
    return this.gameState?.private_self?.player_id || this.context?.playerId || null;
  }

  _sendAction(payload) {
    return this.context?.sendAction ? this.context.sendAction(payload) : false;
  }

  _sendControl(payload) {
    return this.context?.sendRoomControl ? this.context.sendRoomControl(payload) : false;
  }

  _onKeyDown(ev) {
    if (this._unmounted || !this.gameState) return;
    if (ev.key === 'Escape' && this.activeModal) {
      ev.preventDefault();
      this.activeModal = null;
      this._renderPostgameAndModal();
      return;
    }
    if (this.activeModal || this.roomState?.paused || this.gameState.phase !== 'PLAYING') {
      return;
    }
    const targetTag = ev.target?.tagName;
    if (targetTag === 'INPUT' || targetTag === 'SELECT' || targetTag === 'TEXTAREA') {
      return;
    }
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (/^[1-9]$/.test(ev.key)) {
      const col = Number(ev.key) - 1;
      const priv = this.gameState.private_self;
      if (priv?.can_drop && Array.isArray(priv.legal_columns) && priv.legal_columns.includes(col)) {
        ev.preventDefault();
        this._sendAction({ type: 'drop_disc', column: col });
      }
    }
  }

  _renderTopbar() {
    const el = this.containerEl?.querySelector('#c4-topbar');
    if (!el || !this.roomState || !this.gameState) return;

    const room = this.roomState;
    const game = this.gameState;
    const selfId = this._viewerId();
    const isHost = room.host_id === selfId;
    const priv = game.private_self;
    const curPlayer = game.players.find((p) => p.id === game.current_player_id);
    const winner = game.players.find((p) => p.id === game.winner_id);
    const isMyTurn = game.phase === 'PLAYING' && priv?.can_drop && !room.paused;

    let turnLabel = '';
    let dotColor = curPlayer ? safeColor(curPlayer.color_hex) : '#d7a64d';
    if (game.phase === 'GAME_OVER') {
      if (game.is_draw) {
        turnLabel = '🤝 ¡Empate! Tablero completo';
        dotColor = '#9eb0c9';
      } else {
        turnLabel = `🏆 ¡Victoria de ${winner?.name || 'Ganador'}!`;
        dotColor = winner ? safeColor(winner.color_hex) : '#d7a64d';
      }
    } else if (room.paused) {
      turnLabel = '⏸ Partida pausada';
    } else if (isMyTurn) {
      turnLabel = 'Tu turno · Elige una columna';
    } else {
      turnLabel = `Turno de ${curPlayer?.name || '...'}`;
    }

    const modeBadge = room.is_ranked
      ? '<span class="plat-badge ranked" data-testid="c4-mode-badge">🏆 Ranked</span>'
      : '<span class="plat-badge casual" data-testid="c4-mode-badge">🎮 Casual</span>';

    const showHostBtn = isHost && game.phase === 'PLAYING';
    const showResignBtn = Boolean(game.phase === 'PLAYING' && priv?.can_resign);

    el.innerHTML = `
      <div class="c4-brand-group">
        <span class="c4-title">🔴 CONECTA 4</span>
        <span class="room-code-chip">${esc(room.code)}</span>
        ${modeBadge}
        <span class="plat-badge muted">${esc(game.cols)}×${esc(game.rows)}</span>
      </div>

      <div class="c4-turn-pill ${isMyTurn ? 'my-turn' : ''}" data-testid="c4-turn-indicator">
        <span class="c4-turn-dot" style="background:${esc(dotColor)};"></span>
        <span>${esc(turnLabel)}</span>
      </div>

      <div class="c4-actions">
        ${
          showHostBtn
            ? '<button type="button" class="btn btn-icon" id="c4-btn-host" data-testid="btn-host-controls" title="Control de sala">⚙️ Sala</button>'
            : ''
        }
        ${
          showResignBtn
            ? `<button type="button" class="btn btn-icon" id="c4-btn-resign" data-testid="btn-resign" ${
                room.paused ? 'disabled' : ''
              }>🏳️ Rendirse</button>`
            : ''
        }
        <button type="button" class="btn btn-icon btn-danger" id="c4-btn-exit" data-testid="btn-leave-game">
          🚪 Salir
        </button>
      </div>
    `;

    el.querySelector('#c4-btn-host')?.addEventListener('click', () => {
      this.activeModal = 'host';
      this._renderPostgameAndModal();
    });
    el.querySelector('#c4-btn-resign')?.addEventListener('click', () => {
      if (this.roomState?.paused || this.gameState?.phase !== 'PLAYING') return;
      this._sendAction({ type: 'resign' });
    });
    el.querySelector('#c4-btn-exit')?.addEventListener('click', () => {
      if (this.gameState?.phase === 'GAME_OVER') {
        this._sendControl({ type: 'leave_room' });
      } else {
        this.activeModal = 'confirm_leave';
        this._renderPostgameAndModal();
      }
    });
  }

  _renderBanners() {
    const el = this.containerEl?.querySelector('#c4-banners');
    if (!el || !this.roomState || !this.gameState) return;

    const room = this.roomState;
    const game = this.gameState;
    const selfId = this._viewerId();
    const isHost = room.host_id === selfId;
    const parts = [];

    if (room.paused) {
      parts.push(`
        <div class="c4-banner paused" data-testid="c4-paused-banner">
          <span>⏸ Partida pausada por el anfitrión</span>
          ${
            isHost
              ? '<button type="button" class="btn btn-primary btn-icon" id="c4-btn-resume-inline">▶ Reanudar</button>'
              : ''
          }
        </div>
      `);
    }

    const votes = Array.isArray(room.abort_votes) ? room.abort_votes : [];
    if (
      room.is_ranked &&
      room.mode === 'multiplayer' &&
      game.phase !== 'GAME_OVER' &&
      votes.length > 0
    ) {
      const humanCount =
        Number(
          room.human_count ??
            (room.seats || []).filter((s) => s.player_id && !s.is_bot).length
        ) || 2;
      const alreadyVoted = votes.includes(selfId);
      const voterNames = votes
        .map((pid) => game.players.find((p) => p.id === pid)?.name || pid)
        .join(', ');
      parts.push(`
        <div class="c4-banner abort" data-testid="c4-abort-banner">
          <span>⚠️ Cancelación Ranked solicitada (${votes.length}/${humanCount}${
            voterNames ? ` · ${esc(voterNames)}` : ''
          })</span>
          <button type="button"
                  id="c4-btn-banner-abort"
                  data-testid="btn-banner-vote-abort"
                  class="btn btn-icon ${alreadyVoted ? '' : 'btn-danger'}">
            ${alreadyVoted ? 'Retirar voto' : 'Votar cancelar'}
          </button>
        </div>
      `);
    }

    el.innerHTML = parts.join('');

    el.querySelector('#c4-btn-resume-inline')?.addEventListener('click', () => {
      this._sendControl({ type: 'resume_room' });
    });
    el.querySelector('#c4-btn-banner-abort')?.addEventListener('click', () => {
      const votesNow = Array.isArray(this.roomState?.abort_votes) ? this.roomState.abort_votes : [];
      const votedNow = votesNow.includes(this._viewerId());
      this._sendControl({ type: 'vote_abort', vote: !votedNow });
    });
  }

  _renderPlayers() {
    const el = this.containerEl?.querySelector('#c4-players');
    if (!el || !this.gameState) return;

    const game = this.gameState;
    const selfId = this._viewerId();

    el.innerHTML = game.players
      .map((p) => {
        const isCurrent = game.phase === 'PLAYING' && game.current_player_id === p.id;
        const isWinner = game.phase === 'GAME_OVER' && game.winner_id === p.id;
        const offline = !p.is_bot && !p.connected;
        const colorHex = safeColor(p.color_hex);
        const isMe = p.id === selfId;

        let statusText = '🟢 Conectado';
        if (p.is_bot) {
          statusText = p.bot_difficulty === 'casual' ? '🤖 Bot Casual' : '🤖 Bot Táctico';
        } else if (p.temp_bot_takeover) {
          statusText = '🤖 Relevo IA temporal';
        } else if (!p.connected) {
          statusText = '🔴 Desconectado';
        }

        let rightBadge = '';
        if (isWinner) {
          rightBadge = '<span class="plat-badge success">👑 Ganador</span>';
        } else if (isCurrent) {
          rightBadge = isMe
            ? '<span class="plat-badge ranked">Tu turno</span>'
            : '<span class="plat-badge">En turno</span>';
        }

        return `
          <div class="panel c4-player-card ${isCurrent ? 'active' : ''} ${isWinner ? 'winner' : ''} ${
            offline ? 'offline' : ''
          }" data-testid="c4-player-${esc(p.id)}">
            <div class="c4-player-left">
              <span class="c4-player-disc" style="background:${esc(colorHex)};"></span>
              <div style="min-width:0;">
                <div class="c4-player-name">${esc(p.name)}${isMe ? ' (Tú)' : ''}</div>
                <div class="seat-meta">${esc(statusText)}</div>
              </div>
            </div>
            ${rightBadge}
          </div>
        `;
      })
      .join('');
  }

  _ensureBoardGrid(rows, cols) {
    const stage = this.containerEl?.querySelector('#c4-stage');
    const colsWrap = this.containerEl?.querySelector('#c4-board-columns');
    if (!stage || !colsWrap) return;

    if (this._boardDims && this._boardDims.rows === rows && this._boardDims.cols === cols) {
      return;
    }

    this._boardDims = { rows, cols };
    stage.style.setProperty('--c4-rows', String(rows));
    stage.style.setProperty('--c4-cols', String(cols));

    colsWrap.innerHTML = '';
    this._colEls = [];
    this._previewDiscEls = [];
    this._cellEls = Array.from({ length: rows }, () => Array(cols).fill(null));

    for (let c = 0; c < cols; c += 1) {
      const colBtn = document.createElement('button');
      colBtn.type = 'button';
      colBtn.className = 'c4-col';
      colBtn.dataset.testid = `c4-col-${c}`;
      colBtn.dataset.col = String(c);
      colBtn.setAttribute('aria-label', `Soltar ficha en columna ${c + 1}`);

      const previewSlot = document.createElement('div');
      previewSlot.className = 'c4-preview-slot';
      const previewDisc = document.createElement('div');
      previewDisc.className = 'c4-preview-disc';
      previewSlot.appendChild(previewDisc);
      colBtn.appendChild(previewSlot);

      for (let r = 0; r < rows; r += 1) {
        const cell = document.createElement('div');
        cell.className = 'c4-cell';
        cell.dataset.testid = `c4-cell-${r}-${c}`;
        cell.dataset.row = String(r);
        cell.dataset.col = String(c);

        const disc = document.createElement('div');
        disc.className = 'c4-disc';
        cell.appendChild(disc);
        colBtn.appendChild(cell);
        this._cellEls[r][c] = { cell, disc };
      }

      const numEl = document.createElement('span');
      numEl.className = 'c4-col-num';
      numEl.textContent = String(c + 1);
      colBtn.appendChild(numEl);

      colBtn.addEventListener('click', () => {
        const priv = this.gameState?.private_self;
        const canDrop = Boolean(
          this.gameState?.phase === 'PLAYING' &&
            !this.roomState?.paused &&
            priv?.can_drop &&
            Array.isArray(priv.legal_columns) &&
            priv.legal_columns.includes(c)
        );
        if (!canDrop) return;
        this._sendAction({ type: 'drop_disc', column: c });
      });

      colsWrap.appendChild(colBtn);
      this._colEls.push(colBtn);
      this._previewDiscEls.push(previewDisc);
    }
  }

  _renderBoard() {
    const game = this.gameState;
    if (!game) return;
    const rows = Number(game.rows || 6);
    const cols = Number(game.cols || 7);
    this._ensureBoardGrid(rows, cols);

    const playerColorMap = new Map(
      (game.players || []).map((p) => [p.id, safeColor(p.color_hex)])
    );
    const selfColor = playerColorMap.get(this._viewerId()) || '#e04a3f';
    const priv = game.private_self;
    const legalSet = new Set(Array.isArray(priv?.legal_columns) ? priv.legal_columns : []);
    const canInteract = Boolean(game.phase === 'PLAYING' && !this.roomState?.paused && priv?.can_drop);

    const winningSet = new Set(
      (Array.isArray(game.winning_cells) ? game.winning_cells : []).map(([r, c]) => `${r}:${c}`)
    );
    const lastMove = game.last_move;
    const isNewDrop = Boolean(lastMove && lastMove.move_number !== this._lastAnimatedMoveNum);
    if (lastMove && isNewDrop) {
      this._lastAnimatedMoveNum = lastMove.move_number;
    }

    for (let c = 0; c < cols; c += 1) {
      const colBtn = this._colEls[c];
      const previewDisc = this._previewDiscEls[c];
      const colEnabled = canInteract && legalSet.has(c);
      colBtn.disabled = !colEnabled;
      previewDisc.style.setProperty('--preview-color', selfColor);

      for (let r = 0; r < rows; r += 1) {
        const entry = this._cellEls[r][c];
        const ownerId = game.board?.[r]?.[c] ?? null;
        const isWinCell = winningSet.has(`${r}:${c}`);
        const isLastCell = Boolean(lastMove && lastMove.row === r && lastMove.col === c);

        entry.cell.classList.toggle('is-winning', isWinCell);
        entry.disc.classList.toggle('is-winning', isWinCell);
        entry.disc.classList.toggle('is-last', Boolean(ownerId && isLastCell));

        if (ownerId) {
          const color = playerColorMap.get(ownerId) || '#e04a3f';
          entry.disc.style.setProperty('--disc-color', color);
          entry.disc.style.setProperty('--drop-rows', String(r + 1));
          entry.disc.classList.add('filled');
          if (isLastCell && isNewDrop) {
            entry.disc.classList.remove('is-dropping');
            void entry.disc.offsetWidth;
            entry.disc.classList.add('is-dropping');
          } else if (!isLastCell) {
            entry.disc.classList.remove('is-dropping');
          }
        } else {
          entry.disc.classList.remove('filled', 'is-dropping', 'is-last', 'is-winning');
          entry.disc.style.removeProperty('--disc-color');
        }
      }
    }
  }

  _renderEloSummaryHtml() {
    const eloSummary = this.eloSummary;
    const game = this.gameState;
    if (!eloSummary?.is_ranked) {
      return '<div class="plat-badge casual" data-testid="c4-elo-summary">🎮 Partida Casual (sin cambio de ELO)</div>';
    }

    const playerById = new Map((game?.players || []).map((p) => [p.id, p]));
    const rows = (Array.isArray(eloSummary.players) ? eloSummary.players : []).map((ep) => {
      const p = playerById.get(ep.player_id);
      const colorHex = safeColor(p?.color_hex);
      const before = ep.before != null ? Math.round(Number(ep.before)) : null;
      const after = ep.after != null ? Math.round(Number(ep.after)) : null;
      const delta = ep.delta != null ? Math.round(Number(ep.delta)) : null;
      const sign = delta > 0 ? '+' : '';
      const cls = delta > 0 ? 'elo-pos' : delta < 0 ? 'elo-neg' : 'plat-muted';
      const eloStr =
        before != null && after != null && delta != null
          ? `${before} → ${after} (${sign}${delta})`
          : 'Sin cambio';

      return `
        <div class="c4-elo-row ${ep.rank === 1 ? 'winner' : ''}">
          <div class="seat-left">
            <span class="color-swatch" style="background:${esc(colorHex)};"></span>
            <span><strong>#${esc(ep.rank ?? '-')}</strong> ${esc(ep.name)}</span>
          </div>
          <span class="num-col ${cls}">${esc(eloStr)}</span>
        </div>
      `;
    });

    return `
      <div data-testid="c4-elo-summary">
        <div class="plat-badge ranked" style="margin-bottom:8px;">🏆 Partida Ranked · ELO actualizado</div>
        <div class="c4-elo-list">${rows.join('')}</div>
      </div>
    `;
  }

  _renderPostgameAndModal() {
    const postSlot = this.containerEl?.querySelector('#c4-postgame-slot');
    const modalSlot = this.containerEl?.querySelector('#c4-modal-slot');
    if (!postSlot || !modalSlot || !this.roomState || !this.gameState) return;

    const room = this.roomState;
    const game = this.gameState;
    const selfId = this._viewerId();
    const isHost = room.host_id === selfId;

    if (game.phase === 'GAME_OVER') {
      const winner = game.players.find((p) => p.id === game.winner_id);
      const hasWinningCells = Array.isArray(game.winning_cells) && game.winning_cells.length > 0;
      const isResignation = Boolean(!game.is_draw && !hasWinningCells && game.winner_id);
      const resigner = game.resigned_by
        ? game.players.find((p) => p.id === game.resigned_by)
        : isResignation
        ? game.players.find((p) => p.id !== game.winner_id)
        : null;
      const headline = game.is_draw
        ? '🤝 ¡Empate!'
        : `🏆 ¡${esc(winner?.name || 'Ganador')} gana!`;
      const subtitle = resigner
        ? `Por rendición de ${resigner.name} (${game.move_count} jugadas)`
        : game.is_draw
        ? `Tablero completo tras ${game.move_count} jugadas`
        : `4 en línea tras ${game.move_count} jugadas`;

      const eloHtml = this._renderEloSummaryHtml();
      const actionBtns = `
        <button type="button" class="btn" id="c4-btn-back-hub" data-testid="btn-back-hub">
          Volver al Hub
        </button>
        ${
          isHost
            ? '<button type="button" class="btn btn-primary" id="c4-btn-rematch" data-testid="btn-rematch">🎲 Revancha</button>'
            : ''
        }
      `;

      if (this._victoryCollapsed) {
        modalSlot.innerHTML = '';
        postSlot.innerHTML = `
          <div class="panel c4-postgame-bar" data-testid="c4-victory-overlay">
            <div>
              <strong>${headline}</strong>
              <div class="seat-meta">${esc(subtitle)}</div>
              <div style="margin-top:8px;">${eloHtml}</div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
              <button type="button" class="btn btn-icon" id="c4-btn-expand-vic">📊 Resumen</button>
              ${actionBtns}
            </div>
          </div>
        `;
        postSlot.querySelector('#c4-btn-expand-vic')?.addEventListener('click', () => {
          this._victoryCollapsed = false;
          this._renderPostgameAndModal();
        });
        postSlot.querySelector('#c4-btn-back-hub')?.addEventListener('click', () => {
          this._sendControl({ type: 'leave_room' });
        });
        postSlot.querySelector('#c4-btn-rematch')?.addEventListener('click', () => {
          this._sendControl({ type: 'rematch' });
        });
      } else {
        postSlot.innerHTML = '';
        modalSlot.innerHTML = `
          <div class="c4-modal-backdrop" id="c4-victory-backdrop">
            <div class="panel c4-modal-card" data-testid="c4-victory-overlay" role="dialog" aria-modal="true">
              <div class="modal-header">
                <h2 class="modal-title">${headline}</h2>
                <button type="button" class="btn btn-icon" id="c4-btn-peek-board" title="Ver tablero">✕</button>
              </div>
              <p class="seat-meta" style="margin-bottom:12px;">${esc(subtitle)}</p>
              ${eloHtml}
              <div class="modal-footer" style="flex-wrap:wrap;">
                <button type="button" class="btn" id="c4-btn-peek-board-text">👁️ Ver tablero</button>
                ${actionBtns}
              </div>
            </div>
          </div>
        `;
        const collapse = () => {
          this._victoryCollapsed = true;
          this._renderPostgameAndModal();
        };
        modalSlot.querySelector('#c4-btn-peek-board')?.addEventListener('click', collapse);
        modalSlot.querySelector('#c4-btn-peek-board-text')?.addEventListener('click', collapse);
        modalSlot.querySelector('#c4-victory-backdrop')?.addEventListener('click', (ev) => {
          if (ev.target.id === 'c4-victory-backdrop') collapse();
        });
        modalSlot.querySelector('#c4-btn-back-hub')?.addEventListener('click', () => {
          this._sendControl({ type: 'leave_room' });
        });
        modalSlot.querySelector('#c4-btn-rematch')?.addEventListener('click', () => {
          this._sendControl({ type: 'rematch' });
        });
      }
      return;
    }

    postSlot.innerHTML = '';
    if (this.activeModal === 'confirm_leave') {
      this._renderConfirmLeaveModal(modalSlot);
    } else if (this.activeModal === 'host') {
      this._renderHostModal(modalSlot);
    } else {
      modalSlot.innerHTML = '';
    }
  }

  _renderConfirmLeaveModal(modalSlot) {
    const room = this.roomState;
    const selfId = this._viewerId();
    const isRankedMulti = Boolean(room?.is_ranked && room?.mode === 'multiplayer');
    const canAbandon = !isRankedMulti && (room?.mode === 'solo' || room?.host_id === selfId);
    const abortVotes = Array.isArray(room?.abort_votes) ? room.abort_votes : [];
    const alreadyVoted = abortVotes.includes(selfId);
    const humanCount =
      Number(
        room?.human_count ??
          (room?.seats || []).filter((s) => s.player_id && !s.is_bot).length
      ) || 2;

    let actionBtnHtml = '';
    if (canAbandon) {
      actionBtnHtml =
        '<button type="button" id="c4-btn-abandon" data-testid="btn-abandon-match" class="btn btn-danger">Abandonar partida</button>';
    } else if (isRankedMulti) {
      actionBtnHtml = `<button type="button" id="c4-btn-vote-abort" data-testid="btn-vote-abort" class="btn btn-danger">${
        alreadyVoted ? 'Retirar voto de cancelación' : 'Votar cancelar partida'
      } (${abortVotes.length}/${humanCount})</button>`;
    }

    const descText = isRankedMulti
      ? 'Puedes salir temporalmente al Hub y volver más tarde, o votar para cancelar la partida Ranked por acuerdo unánime.'
      : canAbandon
      ? 'Puedes salir temporalmente (la partida sigue activa para retomarla después) o abandonarla definitivamente.'
      : 'Puedes salir temporalmente al Hub y retomar la partida mientras siga en curso.';

    modalSlot.innerHTML = `
      <div class="c4-modal-backdrop" id="c4-leave-backdrop">
        <div class="panel c4-modal-card" data-testid="modal-confirm-leave" role="dialog" aria-modal="true">
          <div class="modal-header">
            <h2 class="modal-title">🚪 ¿Salir de la partida?</h2>
            <button type="button" class="btn btn-icon" data-c4-close>✕</button>
          </div>
          <p class="seat-meta" style="line-height:1.5;margin-bottom:14px;">${esc(descText)}</p>
          <div class="modal-footer" style="flex-wrap:wrap;">
            <button type="button" class="btn" data-c4-close data-testid="btn-stay-game">Seguir jugando</button>
            <button type="button" id="c4-btn-leave-temp" data-testid="btn-leave-temp" class="btn">Salir temporalmente</button>
            ${actionBtnHtml}
          </div>
        </div>
      </div>
    `;

    const closeModal = () => {
      this.activeModal = null;
      this._renderPostgameAndModal();
    };
    modalSlot.querySelectorAll('[data-c4-close]').forEach((b) =>
      b.addEventListener('click', closeModal)
    );
    modalSlot.querySelector('#c4-leave-backdrop')?.addEventListener('click', (ev) => {
      if (ev.target.id === 'c4-leave-backdrop') closeModal();
    });
    modalSlot.querySelector('#c4-btn-leave-temp')?.addEventListener('click', () => {
      this.activeModal = null;
      this.context?.leaveMatch?.();
    });
    modalSlot.querySelector('#c4-btn-abandon')?.addEventListener('click', () => {
      this.activeModal = null;
      this._sendControl({ type: 'abandon_match' });
    });
    modalSlot.querySelector('#c4-btn-vote-abort')?.addEventListener('click', () => {
      this.activeModal = null;
      this._sendControl({ type: 'vote_abort', vote: !alreadyVoted });
    });
  }

  _renderHostModal(modalSlot) {
    const room = this.roomState;
    const humanSeats = (room.seats || []).filter((s) => s.player_id && !s.is_bot);

    modalSlot.innerHTML = `
      <div class="c4-modal-backdrop" id="c4-host-backdrop">
        <div class="panel c4-modal-card" data-testid="modal-host" role="dialog" aria-modal="true">
          <div class="modal-header">
            <h2 class="modal-title">⚙️ Control de Sala (${esc(room.code)})</h2>
            <button type="button" class="btn btn-icon" data-c4-close>✕</button>
          </div>
          <div style="display:flex;justify-content:space-between;align-items:center;padding:12px;border-radius:10px;background:rgba(255,255,255,0.05);margin-bottom:14px;">
            <div>
              <strong>Estado de la partida</strong>
              <div class="seat-meta">${room.paused ? 'Pausada (jugadas y bots congelados)' : 'En curso'}</div>
            </div>
            <button type="button" id="c4-btn-toggle-pause" class="btn ${room.paused ? 'btn-primary' : 'btn-danger'}">
              ${room.paused ? '▶ Reanudar Sala' : '⏸ Pausar Sala'}
            </button>
          </div>
          <div class="field-label" style="margin-bottom:8px;">Jugadores humanos (relevo temporal por bot si está desconectado)</div>
          ${
            room.is_ranked
              ? '<p class="seat-meta" style="color:#ffd87a;margin-bottom:8px;">⚠️ Activar un relevo por bot en Ranked anula el cambio de ELO.</p>'
              : ''
          }
          <div style="display:flex;flex-direction:column;gap:8px;">
            ${humanSeats
              .map(
                (s) => `
              <div class="seat-card">
                <div class="seat-left">
                  <span class="color-swatch" style="background:${esc(safeColor(s.avatar_color))};"></span>
                  <div>
                    <strong>${esc(s.name)}</strong>
                    <div class="seat-meta">${
                      s.connected
                        ? '🟢 Conectado'
                        : s.temp_bot_takeover
                        ? '🤖 Relevo temporal activo'
                        : '🔴 Desconectado'
                    }</div>
                  </div>
                </div>
                ${
                  !s.connected
                    ? `<button type="button" class="btn btn-icon" data-c4-temp-bot="${esc(s.player_id)}" data-enable="${!s.temp_bot_takeover}">
                         ${s.temp_bot_takeover ? 'Quitar Bot' : 'Activar Bot IA'}
                       </button>`
                    : ''
                }
              </div>
            `
              )
              .join('')}
          </div>
        </div>
      </div>
    `;

    const closeModal = () => {
      this.activeModal = null;
      this._renderPostgameAndModal();
    };
    modalSlot.querySelectorAll('[data-c4-close]').forEach((b) =>
      b.addEventListener('click', closeModal)
    );
    modalSlot.querySelector('#c4-host-backdrop')?.addEventListener('click', (ev) => {
      if (ev.target.id === 'c4-host-backdrop') closeModal();
    });
    modalSlot.querySelector('#c4-btn-toggle-pause')?.addEventListener('click', () => {
      this.activeModal = null;
      this._sendControl({ type: room.paused ? 'resume_room' : 'pause_room' });
    });
    modalSlot.querySelectorAll('[data-c4-temp-bot]').forEach((b) =>
      b.addEventListener('click', () => {
        this.activeModal = null;
        this._sendControl({
          type: 'set_temp_bot',
          player_id: b.dataset.c4TempBot,
          enabled: b.dataset.enable === 'true',
        });
      })
    );
  }
}

export function createGameAdapter() {
  return new Connect4Adapter();
}
