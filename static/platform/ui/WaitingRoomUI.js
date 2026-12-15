/**
 * Generic Waiting Room UI: seats, dynamic config_schema options, Ranked/Casual live badge,
 * shareable LAN invite URL, bot seat controls, Start / Leave.
 */
import {
  bindTopbarEvents,
  buildInviteUrl,
  copyToClipboard,
  difficultyLabel,
  esc,
  formatConfigSummary,
  renderConfigSchemaFields,
  renderTopbar,
  safeColor,
} from './shared.js';

export class WaitingRoomUI {
  constructor(rootEl, callbacks) {
    this.root = rootEl;
    this.cb = callbacks; // { onHome, onProfile, onLogout, onConfigure, onSetSeatBot, onStartGame, onLeaveRoom, onToast }
    this.lanIp = null;
  }

  setLanIp(ip) {
    this.lanIp = ip;
  }

  render({ user, room, metadata = null, playerId = null }) {
    if (!room) return;
    const isHost = Boolean(playerId && room.host_id === playerId);
    const minPlayers = metadata?.min_players ?? room.min_players ?? 2;
    const maxPlayersBound = metadata?.max_players ?? room.max_players ?? 4;
    const schema = metadata?.config_schema || [];
    const difficulties = metadata?.bot_difficulties || [];
    const occupied = Number(room.occupied_count ?? room.seats.filter((s) => s.player_id).length);
    const hasBots = room.seats.some((s) => s.player_id && s.is_bot);
    const canStart = isHost && occupied >= minPlayers;
    const inviteUrl = buildInviteUrl(room.code, this.lanIp);

    const rankedBadge = this._renderRankedBadge(room, hasBots);
    const seatsHtml = this._renderSeats(room, isHost, difficulties);
    const configSection = isHost
      ? this._renderHostConfig(room, minPlayers, maxPlayersBound, difficulties, schema)
      : this._renderGuestConfigSummary(room, difficulties, schema);

    this.root.innerHTML = `
      ${renderTopbar(user)}
      <main class="plat-container">
        <section class="plat-card waiting-shell">
          <div class="waiting-header">
            <div>
              <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
                <span style="font-size:1.45rem;">${esc(metadata?.icon || '🎲')}</span>
                <h1 class="hub-title" style="margin:0;">${esc(metadata?.name || room.game_name || room.game_id)}</h1>
                ${rankedBadge}
              </div>
              <p class="plat-muted" style="margin-top:6px;">
                Sala de espera · Comparte el código o enlace para invitar jugadores.
              </p>
            </div>
            <span class="plat-badge">
              ${room.visibility === 'public' ? '🌐 Sala Pública' : '🔒 Sala Privada'}
            </span>
          </div>

          <div class="room-code-box">
            <div style="min-width:0;flex:1;">
              <div class="plat-label">Código de sala</div>
              <div class="room-code-val" data-testid="waiting-room-code">${esc(room.code)}</div>
              <div class="plat-muted" data-testid="waiting-invite-url" style="margin-top:4px;word-break:break-all;user-select:text;">
                🔗 ${esc(inviteUrl)}
              </div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" class="btn" data-testid="btn-copy-code">📋 Copiar Código</button>
              <button type="button" class="btn btn-primary" data-testid="btn-copy-invite">🔗 Copiar Enlace</button>
            </div>
          </div>

          ${configSection}

          <div class="seats-grid">${seatsHtml}</div>

          <div class="waiting-footer">
            <button type="button" class="btn btn-danger" data-testid="btn-leave-waiting">
              🚪 Salir de la sala
            </button>
            ${
              isHost
                ? `<button type="button"
                           class="btn btn-primary"
                           data-testid="btn-start-game"
                           ${canStart ? '' : 'disabled'}>
                     ⚔️ Iniciar Partida (${esc(occupied)}/${esc(room.max_players)})
                   </button>`
                : `<span class="plat-muted">Esperando a que el anfitrión inicie la partida...</span>`
            }
          </div>
        </section>
      </main>
    `;

    bindTopbarEvents(this.root, this.cb);

    this.root.querySelector('[data-testid="btn-copy-code"]').addEventListener('click', async () => {
      const ok = await copyToClipboard(room.code);
      this.cb.onToast?.(
        ok ? `Código ${room.code} copiado` : `Copia manualmente el código: ${room.code}`,
        !ok
      );
    });

    this.root.querySelector('[data-testid="btn-copy-invite"]').addEventListener('click', async () => {
      const ok = await copyToClipboard(inviteUrl);
      this.cb.onToast?.(
        ok ? `Enlace de invitación copiado (${room.code})` : `Copia manualmente el enlace de arriba`,
        !ok
      );
    });

    this.root.querySelector('[data-testid="btn-leave-waiting"]').addEventListener('click', () => {
      this.cb.onLeaveRoom?.();
    });

    if (isHost) {
      this._bindHostControls(room, schema);
    }
  }

  _renderRankedBadge(room, hasBots) {
    if (room.is_ranked) {
      return `
        <span class="plat-badge ranked" data-testid="waiting-ranked-badge" data-ranked="true">
          🏆 Ranked (ELO activo)
        </span>
      `;
    }
    if (hasBots) {
      return `
        <span class="plat-badge casual" data-testid="waiting-ranked-badge" data-ranked="false">
          🎮 Casual (con bots · sin ELO)
        </span>
      `;
    }
    if (!room.requested_ranked) {
      return `
        <span class="plat-badge casual" data-testid="waiting-ranked-badge" data-ranked="false">
          🎮 Casual (sin ELO)
        </span>
      `;
    }
    return `
      <span class="plat-badge ranked" data-testid="waiting-ranked-badge" data-ranked="false">
        ⏳ Ranked (esperando rivales humanos)
      </span>
    `;
  }

  _renderHostConfig(room, minPlayers, maxPlayersBound, difficulties, schema) {
    const playerOptions = [];
    for (let n = minPlayers; n <= maxPlayersBound; n += 1) {
      playerOptions.push(
        `<option value="${n}" ${n === room.max_players ? 'selected' : ''}>${n} Jugadores</option>`
      );
    }
    const diffOptions = (difficulties.length ? difficulties : [{ value: 'tactical', label: 'Estándar' }])
      .map(
        (d) =>
          `<option value="${esc(d.value)}" ${d.value === room.default_bot_difficulty ? 'selected' : ''}>${esc(d.label)}</option>`
      )
      .join('');

    return `
      <div class="waiting-config-grid">
        <div class="plat-field">
          <label class="plat-label" for="w-cfg-visibility">Visibilidad</label>
          <select id="w-cfg-visibility" data-testid="waiting-cfg-visibility">
            <option value="public" ${room.visibility === 'public' ? 'selected' : ''}>Pública</option>
            <option value="private" ${room.visibility === 'private' ? 'selected' : ''}>Privada</option>
          </select>
        </div>

        <div class="plat-field">
          <span class="plat-label">Clasificación</span>
          <label class="plat-toggle-label" for="w-cfg-ranked">
            <span>Ranked</span>
            <input id="w-cfg-ranked"
                   type="checkbox"
                   data-testid="waiting-cfg-ranked"
                   ${room.requested_ranked ? 'checked' : ''} />
          </label>
        </div>

        <div class="plat-field">
          <label class="plat-label" for="w-cfg-max-players">Asientos</label>
          <select id="w-cfg-max-players"
                  data-testid="waiting-cfg-max-players"
                  ${minPlayers === maxPlayersBound ? 'disabled' : ''}>
            ${playerOptions.join('')}
          </select>
        </div>

        <div class="plat-field">
          <label class="plat-label" for="w-cfg-bot-diff">IA por defecto</label>
          <select id="w-cfg-bot-diff" data-testid="waiting-cfg-bot-difficulty">
            ${diffOptions}
          </select>
        </div>

        ${renderConfigSchemaFields(schema, room.config || {}, 'w-cfg', 'waiting-cfg')}
      </div>
    `;
  }

  _renderGuestConfigSummary(room, difficulties, schema) {
    const items = [
      `Asientos: ${room.max_players}`,
      `IA: ${difficultyLabel(difficulties, room.default_bot_difficulty)}`,
      ...formatConfigSummary(schema, room.config || {}),
    ];
    return `
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px;">
        ${items.map((txt) => `<span class="plat-badge">${esc(txt)}</span>`).join('')}
      </div>
    `;
  }

  _renderSeats(room, isHost, difficulties) {
    return (room.seats || [])
      .map((s) => {
        const color = safeColor(s.avatar_color);
        const diffChoices = difficulties.length ? difficulties : [{ value: 'tactical', label: 'Estándar' }];
        let rightCtrl = '';

        if (s.player_id) {
          if (s.is_bot && isHost) {
            const diffOpts = diffChoices
              .map(
                (d) =>
                  `<option value="${esc(d.value)}" ${d.value === s.bot_difficulty ? 'selected' : ''}>${esc(d.label)}</option>`
              )
              .join('');
            rightCtrl = `
              <div style="display:flex;gap:6px;align-items:center;">
                <select class="bot-diff-select"
                        data-testid="bot-diff-${esc(s.seat_index)}"
                        data-bot-diff-seat="${esc(s.seat_index)}"
                        style="width:auto;padding:5px 8px;font-size:0.8rem;">
                  ${diffOpts}
                </select>
                <button type="button"
                        class="btn btn-icon btn-danger"
                        data-testid="remove-bot-${esc(s.seat_index)}"
                        data-remove-bot="${esc(s.seat_index)}">✕</button>
              </div>
            `;
          } else if (s.is_bot) {
            rightCtrl = `<span class="seat-meta">🤖 Bot</span>`;
          } else {
            const role = s.is_host ? '👑 Anfitrión' : 'Jugador';
            const status = s.connected ? '🟢 Listo' : '🔴 Reconectando';
            rightCtrl = `<span class="seat-meta">${role} · ${status}</span>`;
          }
        } else if (isHost) {
          rightCtrl = `
            <button type="button"
                    class="btn btn-icon"
                    data-testid="add-bot-${esc(s.seat_index)}"
                    data-add-bot="${esc(s.seat_index)}">
              + Añadir Bot
            </button>
          `;
        } else {
          rightCtrl = `<span class="seat-meta">Esperando...</span>`;
        }

        const title = s.player_id ? s.name : `Asiento ${s.seat_index + 1} vacío`;
        const sub = s.is_bot
          ? `🤖 Bot IA (${difficultyLabel(difficulties, s.bot_difficulty)})`
          : s.player_id
          ? s.username
            ? `@${s.username}`
            : 'Jugador humano'
          : 'Disponible para amigo o bot';

        return `
          <div class="seat-card">
            <div class="seat-left">
              <span class="color-swatch" style="background:${esc(color)};"></span>
              <div>
                <div style="font-weight:700;">${esc(title)}</div>
                <div class="seat-meta">${esc(sub)}</div>
              </div>
            </div>
            ${rightCtrl}
          </div>
        `;
      })
      .join('');
  }

  _bindHostControls(room, schema) {
    this.root.querySelector('[data-testid="waiting-cfg-visibility"]')?.addEventListener('change', (ev) => {
      this.cb.onConfigure?.({ visibility: ev.target.value });
    });

    this.root.querySelector('[data-testid="waiting-cfg-ranked"]')?.addEventListener('change', (ev) => {
      this.cb.onConfigure?.({ ranked: Boolean(ev.target.checked) });
    });

    this.root.querySelector('[data-testid="waiting-cfg-max-players"]')?.addEventListener('change', (ev) => {
      this.cb.onConfigure?.({ max_players: Number(ev.target.value) });
    });

    this.root.querySelector('[data-testid="waiting-cfg-bot-difficulty"]')?.addEventListener('change', (ev) => {
      this.cb.onConfigure?.({ default_bot_difficulty: ev.target.value });
    });

    for (const field of schema) {
      const el = this.root.querySelector(`[data-config-key="${CSS.escape(field.key)}"]`);
      if (!el) continue;
      el.addEventListener('change', () => {
        const value = field.type === 'boolean' ? Boolean(el.checked) : el.value;
        this.cb.onConfigure?.({ config: { [field.key]: value } });
      });
    }

    this.root.querySelector('[data-testid="btn-start-game"]')?.addEventListener('click', () => {
      this.cb.onStartGame?.();
    });

    this.root.querySelectorAll('[data-add-bot]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this.cb.onSetSeatBot?.(Number(btn.dataset.addBot), true, room.default_bot_difficulty);
      });
    });

    this.root.querySelectorAll('[data-remove-bot]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this.cb.onSetSeatBot?.(Number(btn.dataset.removeBot), false, room.default_bot_difficulty);
      });
    });

    this.root.querySelectorAll('[data-bot-diff-seat]').forEach((sel) => {
      sel.addEventListener('change', () => {
        this.cb.onSetSeatBot?.(Number(sel.dataset.botDiffSeat), true, sel.value);
      });
    });
  }
}
