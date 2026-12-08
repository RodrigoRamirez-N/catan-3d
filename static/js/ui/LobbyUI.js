/**
 * Lobby & Waiting Room UI: 1-Click Solo launcher, Create/Join Room by code,
 * shareable invite link, hybrid Human/Bot seat toggles, and Start Game.
 */
function esc(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export async function copyToClipboard(text) {
  if (window.isSecureContext && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fall through to HTTP-safe textarea fallback
    }
  }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.top = '-9999px';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    ta.setSelectionRange(0, text.length);
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return Boolean(ok);
  } catch {
    return false;
  }
}

export function buildInviteUrl(code, lanIp = null) {
  const loc = window.location;
  const isLocalHost =
    loc.hostname === 'localhost' ||
    loc.hostname === '127.0.0.1' ||
    loc.hostname === '::1' ||
    loc.hostname === '[::1]';
  let origin = loc.origin;
  if (isLocalHost && lanIp && lanIp !== '127.0.0.1') {
    const portPart = loc.port ? `:${loc.port}` : '';
    origin = `${loc.protocol}//${lanIp}${portPart}`;
  }
  return `${origin}/?room=${encodeURIComponent(code)}`;
}

export class LobbyUI {
  constructor(rootEl, callbacks) {
    this.root = rootEl;
    this.cb = callbacks; // { onCreateSolo, onCreateMulti, onJoinRoom, onConfigure, onSetSeatBot, onStartGame, onLeaveRoom, onGoLanding }
    this.savedName = localStorage.getItem('catan_player_name') || '';
    this.lanIp = null;
    const params = new URLSearchParams(window.location.search);
    this.prefillCode = (params.get('room') || '').toUpperCase();
  }

  setLanIp(ip) {
    this.lanIp = ip;
  }

  hide() {
    this.root.classList.add('hidden');
  }

  show() {
    this.root.classList.remove('hidden');
  }

  renderLanding() {
    this.show();
    this.root.innerHTML = `
      <div class="panel lobby-shell">
        <div class="lobby-header">
          <h1 class="lobby-title">CATÁN 3D</h1>
          <p class="lobby-sub">Edición Coleccionista · Reglas Oficiales Base · Isla 3D Interactiva</p>
        </div>

        <div class="lobby-name-bar">
          <label for="player-name-input">Tu nombre de colono</label>
          <input id="player-name-input" data-testid="player-name-input" type="text" maxlength="24"
                 placeholder="Ej. Rodrigo" value="${esc(this.savedName)}" />
        </div>

        <div class="lobby-grid">
          <section class="lobby-card">
            <h2>⚔️ Partida Rápida en Solitario</h2>
            <p class="seat-meta">Entra en 1 clic contra bots estratégicos con animaciones 3D.</p>
            <div class="form-row">
              <div class="field">
                <span class="field-label">Jugadores</span>
                <select id="solo-players">
                  <option value="3">3 (2 Bots)</option>
                  <option value="4" selected>4 (3 Bots)</option>
                </select>
              </div>
              <div class="field">
                <span class="field-label">Bots IA</span>
                <select id="solo-diff">
                  <option value="tactical" selected>Táctico</option>
                  <option value="casual">Casual</option>
                </select>
              </div>
            </div>
            <div class="form-row">
              <div class="field">
                <span class="field-label">Mapa</span>
                <select id="solo-board">
                  <option value="classic" selected>Clásico Oficial</option>
                  <option value="random">Aleatorio Equilibrado</option>
                </select>
              </div>
              <div class="field">
                <span class="field-label">Puertos</span>
                <select id="solo-harbors">
                  <option value="classic" selected>Clásicos</option>
                  <option value="random">Aleatorios</option>
                </select>
              </div>
            </div>
            <button id="btn-play-solo" data-testid="btn-play-solo" class="btn btn-primary" style="margin-top:auto;">
              🎲 Jugar Solo Ahora
            </button>
          </section>

          <section class="lobby-card">
            <h2>🌐 Jugar con Amigos</h2>
            <p class="seat-meta">Cada jugador en su PC o celular con cartas privadas en tiempo real.</p>
            <div class="form-row">
              <div class="field">
                <span class="field-label">Asientos</span>
                <select id="multi-players">
                  <option value="3">3 Jugadores</option>
                  <option value="4" selected>4 Jugadores</option>
                </select>
              </div>
              <div class="field">
                <span class="field-label">Mapa</span>
                <select id="multi-board">
                  <option value="classic" selected>Clásico Oficial</option>
                  <option value="random">Aleatorio Equilibrado</option>
                </select>
              </div>
            </div>
            <button id="btn-create-room" data-testid="btn-create-room" class="btn btn-primary">
              🏰 Crear Sala Privada
            </button>
            <div class="divider-line"></div>
            <div class="field">
              <span class="field-label">¿Tienes código de sala?</span>
              <div class="join-row">
                <input id="join-code-input" data-testid="join-code-input" type="text" maxlength="12"
                       placeholder="ISLA-XXXX" value="${esc(this.prefillCode)}" />
                <button id="btn-join-room" data-testid="btn-join-room" class="btn">Unirse</button>
              </div>
            </div>
          </section>
        </div>
      </div>
    `;

    const getName = () => {
      const val = (this.root.querySelector('#player-name-input').value || '').trim() || 'Colono';
      this.savedName = val;
      localStorage.setItem('catan_player_name', val);
      return val;
    };

    this.root.querySelector('#btn-play-solo').addEventListener('click', () => {
      this.cb.onCreateSolo({
        host_name: getName(),
        mode: 'solo',
        max_players: Number(this.root.querySelector('#solo-players').value),
        board_mode: this.root.querySelector('#solo-board').value,
        harbor_mode: this.root.querySelector('#solo-harbors').value,
        bot_difficulty: this.root.querySelector('#solo-diff').value,
      });
    });

    this.root.querySelector('#btn-create-room').addEventListener('click', () => {
      this.cb.onCreateMulti({
        host_name: getName(),
        mode: 'multiplayer',
        max_players: Number(this.root.querySelector('#multi-players').value),
        board_mode: this.root.querySelector('#multi-board').value,
        harbor_mode: this.root.querySelector('#multi-board').value,
        bot_difficulty: 'tactical',
      });
    });

    this.root.querySelector('#btn-join-room').addEventListener('click', () => {
      const code = (this.root.querySelector('#join-code-input').value || '').trim().toUpperCase();
      if (!code) return;
      this.cb.onJoinRoom(code, getName());
    });
  }

  renderInviteJoin(roomSummary, code, errorMsg = null) {
    this.show();
    const canJoin = roomSummary && !roomSummary.started && roomSummary.seats.some((s) => !s.player_id);
    const seatsPreview = roomSummary
      ? roomSummary.seats
          .map(
            (s) => `
          <div class="seat-card">
            <div class="seat-left">
              <span class="color-swatch" style="background:${esc(s.color_hex)};"></span>
              <div>
                <div style="font-weight:700;">${s.player_id ? esc(s.name) : `Asiento ${s.seat_index + 1} libre`}</div>
                <div class="seat-meta">${s.is_bot ? '🤖 Bot IA' : s.player_id ? 'Jugador humano' : 'Disponible para ti'}</div>
              </div>
            </div>
          </div>`
          )
          .join('')
      : '';

    this.root.innerHTML = `
      <div class="panel lobby-shell" data-testid="invite-join-card" style="max-width:560px;">
        <div class="lobby-header">
          <h1 class="lobby-title">INVITACIÓN A CATÁN 3D</h1>
          <p class="lobby-sub">Sala <strong style="color:var(--gold);letter-spacing:0.12em;">${esc(code)}</strong></p>
        </div>

        ${
          errorMsg || !roomSummary
            ? `<p style="text-align:center;color:var(--danger);margin-bottom:18px;">${esc(errorMsg || 'Esta sala ya no existe o expiró.')}</p>`
            : roomSummary.started
            ? `<p style="text-align:center;color:var(--danger);margin-bottom:18px;">La partida en esta sala ya comenzó.</p>`
            : !canJoin
            ? `<p style="text-align:center;color:var(--danger);margin-bottom:18px;">La sala ya está llena.</p>`
            : `
          <p class="seat-meta" style="text-align:center;margin-bottom:14px;">
            Mapa: <strong>${roomSummary.board_mode === 'classic' ? 'Clásico Oficial' : 'Aleatorio Equilibrado'}</strong> ·
            Puertos: <strong>${roomSummary.harbor_mode === 'classic' ? 'Clásicos' : 'Aleatorios'}</strong>
          </p>
          <div class="seats-grid">${seatsPreview}</div>
          <div class="lobby-name-bar" style="margin-bottom:16px;">
            <label for="invite-name-input">Tu nombre de colono</label>
            <input id="invite-name-input" data-testid="invite-name-input" type="text" maxlength="24"
                   placeholder="Ej. Luis" value="${esc(this.savedName)}" />
          </div>
          <button id="btn-accept-invite" data-testid="btn-accept-invite" class="btn btn-primary" style="width:100%;padding:12px;">
            ⚔️ Unirme a la Sala ${esc(code)}
          </button>
        `
        }

        <div style="margin-top:14px;text-align:center;">
          <button id="btn-invite-to-lobby" class="btn">← Ir al menú principal</button>
        </div>
      </div>
    `;

    const acceptBtn = this.root.querySelector('#btn-accept-invite');
    if (acceptBtn) {
      acceptBtn.addEventListener('click', () => {
        const val = (this.root.querySelector('#invite-name-input').value || '').trim() || 'Colono';
        this.savedName = val;
        localStorage.setItem('catan_player_name', val);
        this.cb.onJoinRoom(code, val);
      });
    }
    this.root.querySelector('#btn-invite-to-lobby').addEventListener('click', () => {
      if (window.location.search) window.history.replaceState({}, '', '/');
      this.prefillCode = '';
      this.renderLanding();
    });
  }

  renderWaitingRoom(room, selfId) {
    this.show();
    const isHost = room.host_id === selfId;
    const occupiedCount = room.seats.filter((s) => s.player_id).length;
    const canStart = isHost && occupiedCount >= 3;
    const inviteUrl = buildInviteUrl(room.code, this.lanIp);

    const seatsHtml = room.seats
      .map((s) => {
        let rightCtrl = '';
        if (s.player_id) {
          if (s.is_bot && isHost) {
            rightCtrl = `
              <div style="display:flex;gap:5px;">
                <button class="btn btn-icon" data-bot-diff="${s.seat_index}" data-next-diff="${s.bot_difficulty === 'tactical' ? 'casual' : 'tactical'}">
                  ${s.bot_difficulty === 'tactical' ? 'Táctico' : 'Casual'}
                </button>
                <button class="btn btn-icon btn-danger" data-remove-bot="${s.seat_index}">✕</button>
              </div>`;
          } else {
            rightCtrl = `<span class="seat-meta">${s.is_host ? '👑 Anfitrión' : s.connected ? '🟢 Listo' : '🔴 Desconectado'}</span>`;
          }
        } else if (isHost) {
          rightCtrl = `<button class="btn btn-icon" data-testid="add-bot-${s.seat_index}" data-add-bot="${s.seat_index}">+ Añadir Bot</button>`;
        } else {
          rightCtrl = `<span class="seat-meta">Esperando...</span>`;
        }

        return `
          <div class="seat-card">
            <div class="seat-left">
              <span class="color-swatch" style="background:${esc(s.color_hex)};"></span>
              <div>
                <div style="font-weight:700;">${s.player_id ? esc(s.name) : `Asiento ${s.seat_index + 1} vacío`}</div>
                <div class="seat-meta">${s.is_bot ? `🤖 Bot IA (${s.bot_difficulty === 'tactical' ? 'Táctico' : 'Casual'})` : s.player_id ? 'Jugador humano' : 'Disponible para amigo o bot'}</div>
              </div>
            </div>
            ${rightCtrl}
          </div>
        `;
      })
      .join('');

    this.root.innerHTML = `
      <div class="panel lobby-shell">
        <div class="lobby-header">
          <h1 class="lobby-title">SALA DE ESPERA</h1>
          <p class="lobby-sub">Comparte el código o enlace con tus amigos en Wi-Fi o internet</p>
        </div>

        <div class="room-code-box">
          <div style="min-width:0;flex:1;">
            <div class="field-label">Código de sala</div>
            <div class="room-code-val" data-testid="waiting-room-code">${esc(room.code)}</div>
            <div class="seat-meta" data-testid="invite-url-preview" style="margin-top:4px;word-break:break-all;user-select:text;">
              🔗 ${esc(inviteUrl)}
            </div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button id="btn-copy-code" data-testid="btn-copy-code" class="btn">📋 Copiar Código</button>
            <button id="btn-copy-link" data-testid="btn-copy-link" class="btn btn-primary">🔗 Copiar Enlace</button>
          </div>
        </div>

        ${
          isHost
            ? `
          <div class="form-row" style="grid-template-columns:repeat(3,1fr);margin-bottom:14px;">
            <div class="field">
              <span class="field-label">Asientos</span>
              <select id="cfg-max-players">
                <option value="3" ${room.max_players === 3 ? 'selected' : ''}>3 Jugadores</option>
                <option value="4" ${room.max_players === 4 ? 'selected' : ''}>4 Jugadores</option>
              </select>
            </div>
            <div class="field">
              <span class="field-label">Tablero</span>
              <select id="cfg-board-mode">
                <option value="classic" ${room.board_mode === 'classic' ? 'selected' : ''}>Clásico Oficial</option>
                <option value="random" ${room.board_mode === 'random' ? 'selected' : ''}>Aleatorio Equilibrado</option>
              </select>
            </div>
            <div class="field">
              <span class="field-label">Puertos</span>
              <select id="cfg-harbor-mode">
                <option value="classic" ${room.harbor_mode === 'classic' ? 'selected' : ''}>Clásicos</option>
                <option value="random" ${room.harbor_mode === 'random' ? 'selected' : ''}>Aleatorios</option>
              </select>
            </div>
          </div>`
            : `<p class="seat-meta" style="margin-bottom:14px;">Mapa: <strong>${room.board_mode === 'classic' ? 'Clásico' : 'Aleatorio'}</strong> · Puertos: <strong>${room.harbor_mode === 'classic' ? 'Clásicos' : 'Aleatorios'}</strong></p>`
        }

        <div class="seats-grid">${seatsHtml}</div>

        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <button id="btn-leave-room" data-testid="btn-leave-waiting-room" class="btn btn-danger">🚪 Salir</button>
          ${
            isHost
              ? `<button id="btn-start-game" data-testid="btn-start-game" class="btn btn-primary" ${canStart ? '' : 'disabled'}>
                   ⚔️ Iniciar Partida (${occupiedCount}/${room.max_players})
                 </button>`
              : `<span class="seat-meta">Esperando a que el anfitrión inicie la partida...</span>`
          }
        </div>
      </div>
    `;

    this.root.querySelector('#btn-copy-code').addEventListener('click', async () => {
      const ok = await copyToClipboard(room.code);
      this.cb.onToast?.(
        ok ? `Código ${room.code} copiado` : `Copia manualmente el código: ${room.code}`,
        !ok
      );
    });
    this.root.querySelector('#btn-copy-link').addEventListener('click', async () => {
      const ok = await copyToClipboard(inviteUrl);
      this.cb.onToast?.(
        ok ? `Enlace de invitación copiado (${room.code})` : `Copia manualmente el enlace mostrado arriba`,
        !ok
      );
    });
    this.root.querySelector('#btn-leave-room').addEventListener('click', () => {
      this.cb.onLeaveRoom();
    });

    if (isHost) {
      this.root.querySelector('#cfg-max-players').addEventListener('change', (e) => {
        this.cb.onConfigure({ max_players: Number(e.target.value) });
      });
      this.root.querySelector('#cfg-board-mode').addEventListener('change', (e) => {
        this.cb.onConfigure({ board_mode: e.target.value });
      });
      this.root.querySelector('#cfg-harbor-mode').addEventListener('change', (e) => {
        this.cb.onConfigure({ harbor_mode: e.target.value });
      });
      this.root.querySelector('#btn-start-game').addEventListener('click', () => {
        this.cb.onStartGame();
      });
      this.root.querySelectorAll('[data-add-bot]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this.cb.onSetSeatBot(Number(btn.dataset.addBot), true, room.default_bot_difficulty);
        });
      });
      this.root.querySelectorAll('[data-remove-bot]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this.cb.onSetSeatBot(Number(btn.dataset.removeBot), false, room.default_bot_difficulty);
        });
      });
      this.root.querySelectorAll('[data-bot-diff]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this.cb.onSetSeatBot(Number(btn.dataset.botDiff), true, btn.dataset.nextDiff);
        });
      });
    }
  }
}
