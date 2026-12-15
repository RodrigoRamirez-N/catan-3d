/**
 * Shared Game Hub UI: 3-tab view (Salas en vivo, Leaderboard, Mi historial),
 * 1-click Solo launcher, Join by Code, and dynamic Create Room modal.
 */
import {
  bindActiveMatchBanner,
  bindTopbarEvents,
  difficultyLabel,
  esc,
  formatConfigSummary,
  formatElo,
  readConfigSchemaValues,
  renderActiveMatchBanner,
  renderConfigSchemaFields,
  renderMatchHistoryCards,
  renderTopbar,
  safeColor,
} from './shared.js';

export class GameHubUI {
  constructor(rootEl, callbacks) {
    this.root = rootEl;
    this.cb = callbacks; // { onHome, onProfile, onLogout, onResumeMatch, onCreateRoom, onJoinRoom, onFetchRooms, onFetchLeaderboard, onFetchMyMatches, onToast }
    this.game = null;
    this.user = null;
    this.gamesById = new Map();
    this.activeRoom = null;
    this.activeTab = 'rooms';
    this.rooms = [];
    this.leaderboard = null;
    this.history = null;
    this.modalOpen = false;
    this.modalError = null;
    this.modalActiveCode = null;
    this._requestPending = false;
  }

  render({
    user,
    game,
    gamesById,
    activeRoom = null,
    activeTab = 'rooms',
    rooms = [],
    highlightBanner = false,
  }) {
    this.user = user;
    this.game = game;
    this.gamesById = gamesById || new Map();
    this.activeRoom = activeRoom;
    this.activeTab = activeTab;
    this.rooms = Array.isArray(rooms) ? rooms : [];
    this.leaderboard = null;
    this.history = null;
    this.modalOpen = false;
    this.modalError = null;
    this.modalActiveCode = null;
    this._requestPending = false;

    this._renderFull({ highlightBanner });
  }

  _renderFull({ highlightBanner = false } = {}) {
    const g = this.game;
    if (!g) return;

    const myElo = formatElo(g.my_elo);
    const myPlayed = g.my_games_played ?? 0;
    const playerRange = this._buildPlayerCountOptions(g.default_players);
    const diffOptions = this._buildDifficultyOptions(g.bot_difficulties?.[0]?.value);

    this.root.innerHTML = `
      ${renderTopbar(this.user)}
      <main class="plat-container">
        <div id="hub-banner-slot">
          ${renderActiveMatchBanner(this.activeRoom, { highlighted: highlightBanner })}
        </div>

        <section class="plat-card" style="margin-bottom:20px;border-top:3px solid ${esc(safeColor(g.accent_color))};">
          <div class="hub-header">
            <div class="hub-title-wrap">
              <div class="game-icon-box">${esc(g.icon || '🎲')}</div>
              <div>
                <div style="margin-bottom:6px;">
                  <button type="button" class="btn btn-icon" data-testid="btn-back-catalog">← Catálogo</button>
                </div>
                <h1 class="hub-title">${esc(g.name)}</h1>
                <p class="plat-muted">${esc(g.description)}</p>
              </div>
            </div>
            <div class="hub-elo-strip">
              <span class="plat-badge ranked">🏆 Tu ELO: ${esc(myElo)}</span>
              <span class="plat-badge">${esc(myPlayed)} Ranked</span>
            </div>
          </div>

          <div class="hub-actions-grid">
            <div class="hub-action-card">
              <h3>🤖 Partida Solo vs IA</h3>
              <p class="plat-muted">Inicia al instante contra bots configurables (no altera ELO).</p>
              <div class="hub-inline-row">
                <div class="plat-field">
                  <label class="plat-label" for="solo-max-players">Jugadores</label>
                  <select id="solo-max-players" ${g.min_players === g.max_players ? 'disabled' : ''}>
                    ${playerRange}
                  </select>
                </div>
                <div class="plat-field">
                  <label class="plat-label" for="solo-bot-diff">Dificultad IA</label>
                  <select id="solo-bot-diff">${diffOptions}</select>
                </div>
              </div>
              <button type="button" class="btn btn-primary" data-testid="btn-play-solo" style="margin-top:auto;">
                ⚔️ Jugar Solo
              </button>
            </div>

            <div class="hub-action-card">
              <h3>🌐 Sala Multijugador</h3>
              <p class="plat-muted">Abre una sala pública o privada para competir con humanos o mezclar bots.</p>
              <button type="button" class="btn btn-primary" data-testid="btn-create-room" style="margin-top:auto;">
                🏰 Crear Sala
              </button>
            </div>

            <div class="hub-action-card">
              <h3>🔑 Unirse con Código</h3>
              <p class="plat-muted">Introduce el código de invitación de un amigo para entrar a su mesa.</p>
              <div class="hub-join-row" style="margin-top:auto;">
                <input id="hub-join-code-input"
                       data-testid="input-join-code"
                       type="text"
                       maxlength="14"
                       placeholder="Ej. ${esc(g.code_prefix || 'MESA')}-XXXX" />
                <button type="button" class="btn" data-testid="btn-join-code">Unirse</button>
              </div>
            </div>
          </div>

          <div class="plat-tabs" role="tablist">
            <button type="button"
                    class="plat-tab-btn ${this.activeTab === 'rooms' ? 'active' : ''}"
                    data-testid="tab-rooms">
              🟢 Salas Públicas
            </button>
            <button type="button"
                    class="plat-tab-btn ${this.activeTab === 'leaderboard' ? 'active' : ''}"
                    data-testid="tab-leaderboard">
              🏆 Leaderboard
            </button>
            <button type="button"
                    class="plat-tab-btn ${this.activeTab === 'history' ? 'active' : ''}"
                    data-testid="tab-history">
              📜 Mi historial
            </button>
          </div>

          <div id="hub-tab-panel"></div>
        </section>
      </main>
      <div id="hub-modal-slot"></div>
    `;

    bindTopbarEvents(this.root, this.cb);
    bindActiveMatchBanner(this.root, this.activeRoom, this.cb.onResumeMatch);

    this.root.querySelector('[data-testid="btn-back-catalog"]').addEventListener('click', () => {
      this.cb.onHome?.();
    });

    const soloBtn = this.root.querySelector('[data-testid="btn-play-solo"]');
    soloBtn.addEventListener('click', () => {
      const mp = Number(this.root.querySelector('#solo-max-players').value);
      const diff = this.root.querySelector('#solo-bot-diff').value;
      const defaultConfig = {};
      for (const field of g.config_schema || []) {
        defaultConfig[field.key] = field.default;
      }
      this._runActionWithGuard(
        soloBtn,
        () =>
          this.cb.onCreateRoom?.(g.id, {
            mode: 'solo',
            visibility: 'private',
            ranked: false,
            max_players: mp,
            bot_difficulty: diff,
            config: defaultConfig,
          }),
        'Iniciando...'
      );
    });

    this.root.querySelector('[data-testid="btn-create-room"]').addEventListener('click', () => {
      this.openCreateModal();
    });

    const joinInput = this.root.querySelector('[data-testid="input-join-code"]');
    const joinCodeBtn = this.root.querySelector('[data-testid="btn-join-code"]');
    const triggerJoin = () => {
      const code = (joinInput.value || '').trim().toUpperCase();
      if (!code) {
        this.cb.onToast?.('Escribe un código de sala para unirte.', true);
        return;
      }
      this._runActionWithGuard(joinCodeBtn, () => this.cb.onJoinRoom?.(code), 'Uniéndose...');
    };
    joinCodeBtn.addEventListener('click', triggerJoin);
    joinInput.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter') {
        ev.preventDefault();
        triggerJoin();
      }
    });

    this.root.querySelector('[data-testid="tab-rooms"]').addEventListener('click', () => this.switchTab('rooms'));
    this.root.querySelector('[data-testid="tab-leaderboard"]').addEventListener('click', () => this.switchTab('leaderboard'));
    this.root.querySelector('[data-testid="tab-history"]').addEventListener('click', () => this.switchTab('history'));

    this._renderTabContent();
  }

  refreshActiveBanner(activeRoom, { highlighted = false } = {}) {
    this.activeRoom = activeRoom;
    const slot = this.root.querySelector('#hub-banner-slot');
    if (!slot) return;
    slot.innerHTML = renderActiveMatchBanner(activeRoom, { highlighted });
    bindActiveMatchBanner(slot, activeRoom, this.cb.onResumeMatch);
  }

  updatePublicRooms(rooms) {
    this.rooms = Array.isArray(rooms) ? rooms : [];
    if (this.activeTab === 'rooms') {
      this._renderRoomsTab();
    }
  }

  switchTab(tab) {
    this.activeTab = tab;
    this.root.querySelector('[data-testid="tab-rooms"]')?.classList.toggle('active', tab === 'rooms');
    this.root.querySelector('[data-testid="tab-leaderboard"]')?.classList.toggle('active', tab === 'leaderboard');
    this.root.querySelector('[data-testid="tab-history"]')?.classList.toggle('active', tab === 'history');
    this._renderTabContent();
  }

  async _renderTabContent() {
    if (this.activeTab === 'rooms') {
      this._renderRoomsTab();
      return;
    }
    if (this.activeTab === 'leaderboard') {
      await this._loadAndRenderLeaderboard();
      return;
    }
    if (this.activeTab === 'history') {
      await this._loadAndRenderHistory();
    }
  }

  _renderRoomsTab() {
    const panel = this.root.querySelector('#hub-tab-panel');
    if (!panel || !this.game) return;

    const schema = this.game.config_schema || [];
    const listHtml =
      this.rooms.length === 0
        ? `<div class="plat-empty">No hay salas públicas abiertas ahora mismo. ¡Crea una sala pública y aparecerá aquí en vivo!</div>`
        : this.rooms
            .map((r) => {
              const isFull = r.occupied_seats >= r.max_players;
              const rankedBadge = r.is_ranked
                ? '<span class="plat-badge ranked">🏆 Ranked</span>'
                : '<span class="plat-badge casual">🎮 Casual</span>';
              const cfgSummary = formatConfigSummary(schema, r.config)
                .map((item) => `<span class="plat-badge muted">${esc(item)}</span>`)
                .join('');
              const diffText = difficultyLabel(this.game.bot_difficulties, r.default_bot_difficulty);

              return `
                <div class="room-row">
                  <div class="room-row-main">
                    <div class="room-row-title">
                      <span class="room-code-chip">${esc(r.code)}</span>
                      <span>Anfitrión: <strong>${esc(r.host_name || 'Anfitrión')}</strong></span>
                      ${rankedBadge}
                      <span class="plat-badge">${esc(r.occupied_seats)}/${esc(r.max_players)} jugadores</span>
                    </div>
                    <div style="display:flex;gap:6px;flex-wrap:wrap;">
                      ${cfgSummary}
                      <span class="plat-badge muted">IA: ${esc(diffText)}</span>
                    </div>
                  </div>
                  <button type="button"
                          class="btn btn-primary"
                          data-testid="btn-join-room-${esc(r.code)}"
                          data-join-room-code="${esc(r.code)}"
                          ${isFull ? 'disabled' : ''}>
                    ${isFull ? 'Llena' : 'Unirse →'}
                  </button>
                </div>
              `;
            })
            .join('');

    panel.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px;flex-wrap:wrap;">
        <div class="plat-muted">Salas públicas en sala de espera (actualización en tiempo real)</div>
        <span class="plat-badge success">● En vivo</span>
      </div>
      <div class="rooms-list" data-testid="public-rooms-list">${listHtml}</div>
    `;

    panel.querySelectorAll('[data-join-room-code]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const roomCode = btn.dataset.joinRoomCode;
        this._runActionWithGuard(btn, () => this.cb.onJoinRoom?.(roomCode), 'Uniéndose...');
      });
    });
  }

  async _runActionWithGuard(btn, fn, pendingText = null) {
    if (this._requestPending) return false;
    this._requestPending = true;
    const origText = btn ? btn.textContent : null;
    if (btn) {
      btn.disabled = true;
      if (pendingText) btn.textContent = pendingText;
    }
    try {
      return await fn();
    } finally {
      this._requestPending = false;
      if (btn && btn.isConnected) {
        btn.disabled = false;
        if (pendingText && origText !== null) btn.textContent = origText;
      }
    }
  }

  async _loadAndRenderLeaderboard() {
    const panel = this.root.querySelector('#hub-tab-panel');
    if (!panel || !this.game) return;
    const targetGameId = this.game.id;
    panel.innerHTML = `<div class="plat-empty">Cargando clasificación ELO...</div>`;

    try {
      const data = await this.cb.onFetchLeaderboard?.(targetGameId);
      if (this.game?.id !== targetGameId || this.activeTab !== 'leaderboard') return;
      this.leaderboard = data;
      this._renderLeaderboardTable(panel, data);
    } catch (err) {
      if (this.game?.id !== targetGameId || this.activeTab !== 'leaderboard') return;
      panel.innerHTML = `<div class="plat-error-box">${esc(err?.message || 'Error al cargar leaderboard.')}</div>`;
    }
  }

  _renderLeaderboardTable(panel, data) {
    const entries = data?.entries || [];
    const myPos = data?.my_position;
    const myRating = data?.my_rating;

    const mySummaryHtml = myRating
      ? `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:14px;">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span class="plat-badge ranked">
              ${myPos != null ? `Tu puesto: #${esc(myPos)}` : 'Sin clasificar aún'}
            </span>
            <span class="plat-badge">ELO: ${esc(formatElo(myRating.elo))}</span>
            <span class="plat-badge muted">${esc(myRating.games_played)} Ranked</span>
          </div>
        </div>
      `
      : '';

    const rowsHtml =
      entries.length === 0
        ? `<tr><td colspan="6" style="text-align:center;color:var(--plat-muted);padding:24px;">Nadie ha completado partidas Ranked en este juego todavía.</td></tr>`
        : entries
            .map((e) => {
              const isSelf = this.user && e.user_id === this.user.id;
              return `
                <tr class="${isSelf ? 'is-self' : ''}">
                  <td class="num-col"><strong>#${esc(e.position)}</strong></td>
                  <td>
                    <div style="display:flex;align-items:center;gap:8px;">
                      <span class="plat-avatar" style="background:${esc(safeColor(e.avatar_color))};">
                        ${esc(String(e.display_name || e.username || 'J').charAt(0).toUpperCase())}
                      </span>
                      <span>
                        <strong>${esc(e.display_name)}</strong>
                        <span class="plat-muted">@${esc(e.username)}</span>
                      </span>
                    </div>
                  </td>
                  <td class="num-col"><strong>${esc(formatElo(e.elo))}</strong></td>
                  <td class="num-col">${esc(e.games_played)}</td>
                  <td class="num-col">${esc(e.wins)} / ${esc(e.draws)} / ${esc(e.losses)}</td>
                  <td class="num-col">${esc(formatElo(e.peak_elo))}</td>
                </tr>
              `;
            })
            .join('');

    panel.innerHTML = `
      ${mySummaryHtml}
      <div class="table-wrap">
        <table class="plat-table" data-testid="leaderboard-table">
          <thead>
            <tr>
              <th>#</th>
              <th>Jugador</th>
              <th>ELO</th>
              <th>Partidas</th>
              <th>V / E / D</th>
              <th>Pico</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    `;
  }

  async _loadAndRenderHistory() {
    const panel = this.root.querySelector('#hub-tab-panel');
    if (!panel || !this.game) return;
    const targetGameId = this.game.id;
    panel.innerHTML = `<div class="plat-empty">Cargando tu historial de partidas...</div>`;

    try {
      const data = await this.cb.onFetchMyMatches?.(targetGameId);
      if (this.game?.id !== targetGameId || this.activeTab !== 'history') return;
      this.history = data?.matches || [];
      panel.innerHTML = `
        <div class="history-list" data-testid="history-list">
          ${renderMatchHistoryCards(this.history, this.user, this.gamesById, { showGameBadge: false })}
        </div>
      `;
    } catch (err) {
      if (this.game?.id !== targetGameId || this.activeTab !== 'history') return;
      panel.innerHTML = `<div class="plat-error-box">${esc(err?.message || 'Error al cargar tu historial.')}</div>`;
    }
  }

  openCreateModal(errorMsg = null, activeRoomCode = null) {
    if (!this.game) return;
    this.modalOpen = true;
    this.modalError = errorMsg;
    this.modalActiveCode = activeRoomCode;
    const g = this.game;
    const slot = this.root.querySelector('#hub-modal-slot');
    if (!slot) return;

    const defaultCfg = {};
    for (const f of g.config_schema || []) {
      defaultCfg[f.key] = f.default;
    }

    slot.innerHTML = `
      <div class="plat-modal-backdrop" id="create-room-backdrop">
        <div class="plat-card plat-modal-card" data-testid="create-room-modal" role="dialog" aria-modal="true">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:16px;">
            <h2 class="plat-section-title" style="margin:0;">Crear Sala — ${esc(g.name)}</h2>
            <button type="button" class="btn btn-icon" id="btn-close-create-modal">✕</button>
          </div>

          ${
            this.modalError
              ? `
            <div class="plat-error-box" style="margin-bottom:14px;">
              <span>${esc(this.modalError)}</span>
              ${
                this.modalActiveCode
                  ? `<button type="button" class="btn btn-primary btn-icon" id="btn-modal-resume-active">
                       Volver a sala ${esc(this.modalActiveCode)} →
                     </button>`
                  : ''
              }
            </div>`
              : ''
          }

          <form id="create-room-form" class="plat-form-stack">
            <div class="plat-form-grid">
              <div class="plat-field">
                <label class="plat-label" for="create-visibility">Visibilidad</label>
                <select id="create-visibility" data-testid="create-room-visibility">
                  <option value="public" selected>Pública (en el lobby)</option>
                  <option value="private">Privada (solo enlace/código)</option>
                </select>
              </div>
              <div class="plat-field">
                <label class="plat-label" for="create-max-players">Asientos máximos</label>
                <select id="create-max-players"
                        data-testid="create-room-max-players"
                        ${g.min_players === g.max_players ? 'disabled' : ''}>
                  ${this._buildPlayerCountOptions(g.default_players)}
                </select>
              </div>
            </div>

            <div class="plat-form-grid">
              <div class="plat-field">
                <label class="plat-label" for="create-bot-diff">Dificultad de Bots (si se añaden)</label>
                <select id="create-bot-diff" data-testid="create-room-bot-difficulty">
                  ${this._buildDifficultyOptions(g.bot_difficulties?.[0]?.value)}
                </select>
              </div>
              <div class="plat-field">
                <span class="plat-label">Clasificación ELO</span>
                <label class="plat-toggle-label" for="create-ranked">
                  <span>Partida Ranked</span>
                  <input id="create-ranked" data-testid="create-room-ranked" type="checkbox" checked />
                </label>
              </div>
            </div>

            ${
              (g.config_schema || []).length > 0
                ? `<div class="plat-form-grid">
                     ${renderConfigSchemaFields(g.config_schema, defaultCfg, 'create-cfg', 'create-config')}
                   </div>`
                : ''
            }

            <div style="display:flex;justify-content:flex-end;gap:10px;margin-top:8px;">
              <button type="button" class="btn" id="btn-cancel-create-modal">Cancelar</button>
              <button type="submit" class="btn btn-primary" data-testid="create-room-submit">
                Crear Sala →
              </button>
            </div>
          </form>
        </div>
      </div>
    `;

    slot.querySelector('#btn-close-create-modal').addEventListener('click', () => this.closeCreateModal());
    slot.querySelector('#btn-cancel-create-modal').addEventListener('click', () => this.closeCreateModal());
    slot.querySelector('#create-room-backdrop').addEventListener('click', (ev) => {
      if (ev.target.id === 'create-room-backdrop') {
        this.closeCreateModal();
      }
    });
    slot.querySelector('#btn-modal-resume-active')?.addEventListener('click', () => {
      const code = this.modalActiveCode;
      this.closeCreateModal();
      this.cb.onResumeMatch?.(code);
    });

    const form = slot.querySelector('#create-room-form');
    const submitBtn = slot.querySelector('[data-testid="create-room-submit"]');
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      if (this._requestPending) return;

      const payload = {
        mode: 'multiplayer',
        visibility: slot.querySelector('[data-testid="create-room-visibility"]').value,
        ranked: Boolean(slot.querySelector('[data-testid="create-room-ranked"]').checked),
        max_players: Number(slot.querySelector('[data-testid="create-room-max-players"]').value),
        bot_difficulty: slot.querySelector('[data-testid="create-room-bot-difficulty"]').value,
        config: readConfigSchemaValues(slot, g.config_schema || []),
      };

      const ok = await this._runActionWithGuard(
        submitBtn,
        () =>
          this.cb.onCreateRoom?.(g.id, payload, {
            onConflictError: (msg, activeCode) => {
              this.openCreateModal(msg, activeCode);
            },
          }),
        'Creando...'
      );
      if (ok && this.modalOpen) {
        this.closeCreateModal();
      }
    });
  }

  closeCreateModal() {
    this.modalOpen = false;
    this.modalError = null;
    this.modalActiveCode = null;
    const slot = this.root.querySelector('#hub-modal-slot');
    if (slot) slot.innerHTML = '';
  }

  _buildPlayerCountOptions(selectedCount) {
    const min = this.game?.min_players ?? 2;
    const max = this.game?.max_players ?? 4;
    const items = [];
    for (let n = min; n <= max; n += 1) {
      const selected = n === selectedCount ? 'selected' : '';
      items.push(`<option value="${n}" ${selected}>${n} Jugadores</option>`);
    }
    return items.join('');
  }

  _buildDifficultyOptions(selectedVal) {
    const diffs = this.game?.bot_difficulties || [];
    if (diffs.length === 0) {
      return '<option value="tactical" selected>Estándar</option>';
    }
    return diffs
      .map((d) => {
        const selected = d.value === selectedVal ? 'selected' : '';
        return `<option value="${esc(d.value)}" ${selected}>${esc(d.label)}</option>`;
      })
      .join('');
  }
}
