/**
 * Authentication UI: Login and Register tabs plus public room invite banner.
 */
import { esc } from './shared.js';

export class AuthUI {
  constructor(rootEl, callbacks) {
    this.root = rootEl;
    this.cb = callbacks; // { onLogin, onRegister }
    this.mode = 'login'; // 'login' | 'register'
    this.pendingInvite = null;
    this.errorMsg = null;
    this.submitting = false;
    this.lastUsername = '';
    this.lastDisplayName = '';
  }

  render({ mode = this.mode, pendingInvite = this.pendingInvite, errorMsg = null } = {}) {
    this.mode = mode;
    this.pendingInvite = pendingInvite;
    this.errorMsg = errorMsg;

    const inviteHtml = this._renderInviteBanner(pendingInvite);
    const isRegister = this.mode === 'register';

    this.root.innerHTML = `
      <div class="auth-page">
        <div class="plat-card auth-shell">
          <div class="auth-header">
            <h1 class="auth-title">MESA DE JUEGOS</h1>
            <p class="auth-sub">Inicia sesión o crea una cuenta para jugar en línea y competir en el ranking ELO.</p>
          </div>

          ${inviteHtml}

          <div class="plat-tabs" role="tablist">
            <button type="button"
                    class="plat-tab-btn ${!isRegister ? 'active' : ''}"
                    data-testid="tab-login">
              Iniciar Sesión
            </button>
            <button type="button"
                    class="plat-tab-btn ${isRegister ? 'active' : ''}"
                    data-testid="tab-register">
              Registrarse
            </button>
          </div>

          ${this.errorMsg ? `<div class="plat-error-box" role="alert" style="margin-bottom:14px;">${esc(this.errorMsg)}</div>` : ''}

          <form id="auth-form" class="auth-form">
            <div class="plat-field">
              <label class="plat-label" for="auth-username-input">Usuario</label>
              <input id="auth-username-input"
                     data-testid="auth-username"
                     type="text"
                     autocomplete="username"
                     minlength="3"
                     maxlength="20"
                     required
                     value="${esc(this.lastUsername)}"
                     placeholder="Ej. alejandro_99" />
              ${isRegister ? '<span class="plat-hint">3–20 caracteres: letras, números, "-" o "_".</span>' : ''}
            </div>

            ${
              isRegister
                ? `
              <div class="plat-field">
                <label class="plat-label" for="auth-display-name-input">Nombre visible (opcional)</label>
                <input id="auth-display-name-input"
                       data-testid="auth-display-name"
                       type="text"
                       maxlength="24"
                       value="${esc(this.lastDisplayName)}"
                       placeholder="Cómo te verán en la mesa" />
              </div>`
                : ''
            }

            <div class="plat-field">
              <label class="plat-label" for="auth-password-input">Contraseña</label>
              <input id="auth-password-input"
                     data-testid="auth-password"
                     type="password"
                     autocomplete="${isRegister ? 'new-password' : 'current-password'}"
                     minlength="6"
                     maxlength="128"
                     required
                     placeholder="Mínimo 6 caracteres" />
            </div>

            <button type="submit"
                    class="btn btn-primary"
                    data-testid="btn-auth-submit"
                    style="width:100%;padding:12px;margin-top:4px;">
              ${isRegister ? 'Crear cuenta y entrar' : 'Entrar a la plataforma'}
            </button>
          </form>
        </div>
      </div>
    `;

    this.root.querySelector('[data-testid="tab-login"]').addEventListener('click', () => {
      if (this.mode !== 'login') {
        this.render({ mode: 'login', pendingInvite: this.pendingInvite, errorMsg: null });
      }
    });

    this.root.querySelector('[data-testid="tab-register"]').addEventListener('click', () => {
      if (this.mode !== 'register') {
        this.render({ mode: 'register', pendingInvite: this.pendingInvite, errorMsg: null });
      }
    });

    const form = this.root.querySelector('#auth-form');
    const submitBtn = this.root.querySelector('[data-testid="btn-auth-submit"]');

    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      if (this.submitting) return;

      const username = (this.root.querySelector('[data-testid="auth-username"]').value || '').trim();
      const password = this.root.querySelector('[data-testid="auth-password"]').value || '';
      const displayInput = this.root.querySelector('[data-testid="auth-display-name"]');
      const displayName = displayInput ? displayInput.value.trim() : '';
      this.lastUsername = username;
      this.lastDisplayName = displayName;

      this.submitting = true;
      submitBtn.disabled = true;
      submitBtn.textContent = 'Procesando...';

      try {
        if (this.mode === 'register') {
          await this.cb.onRegister({
            username,
            password,
            display_name: displayName || null,
          });
        } else {
          await this.cb.onLogin({ username, password });
        }
        this.lastUsername = '';
        this.lastDisplayName = '';
      } catch (err) {
        this.submitting = false;
        this.render({
          mode: this.mode,
          pendingInvite: this.pendingInvite,
          errorMsg: err?.message || 'No se pudo completar la autenticación.',
        });
        return;
      }
      this.submitting = false;
    });
  }

  _renderInviteBanner(invite) {
    if (!invite) return '';
    if (invite.error || !invite.summary) {
      return `
        <div class="auth-invite-banner invalid" data-testid="auth-invite-banner">
          <div style="font-weight:700;">Invitación a sala ${esc(invite.code)}</div>
          <div class="plat-muted">${esc(invite.error || 'La sala solicitada no existe o ya expiró.')}</div>
        </div>
      `;
    }

    const s = invite.summary;
    const hostSeat =
      (s.seats || []).find((seat) => seat.player_id === s.host_id || seat.is_host) ||
      (s.seats || []).find((seat) => seat.player_id);
    const hostName = hostSeat ? hostSeat.name : 'Anfitrión';
    const modeNote = s.started
      ? 'Partida en curso (reconexión)'
      : `${s.occupied_count}/${s.max_players} jugadores`;

    return `
      <div class="auth-invite-banner" data-testid="auth-invite-banner">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <strong>🎟️ Invitación a ${esc(s.game_name || s.game_id)}</strong>
          <span class="room-code-chip">${esc(s.code)}</span>
        </div>
        <div class="plat-muted">
          Anfitrión: <strong>${esc(hostName)}</strong> · ${esc(modeNote)}
        </div>
        <div style="font-size:0.8rem;color:#ffe6a3;">
          Inicia sesión o regístrate para entrar automáticamente a la sala.
        </div>
      </div>
    `;
  }
}
