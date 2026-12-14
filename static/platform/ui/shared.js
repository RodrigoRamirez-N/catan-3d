/**
 * Shared UI helpers, escaping, clipboard/LAN URL utilities, dynamic config schema renderer,
 * Topbar, Active-Match banner, and Match History card rendering.
 */
export function esc(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function safeColor(color, fallback = '#d7a64d') {
  const val = String(color ?? '').trim();
  return /^#[0-9a-fA-F]{3,8}$/.test(val) ? val : fallback;
}

export function formatElo(val) {
  const n = Number(val ?? 1000);
  return Number.isFinite(n) ? String(Math.round(n)) : '1000';
}

export function formatDateTime(epochSec) {
  if (!epochSec) return '—';
  try {
    return new Intl.DateTimeFormat('es', {
      dateStyle: 'medium',
      timeStyle: 'short',
    }).format(new Date(Number(epochSec) * 1000));
  } catch {
    return '—';
  }
}

export async function copyToClipboard(text) {
  if (
    window.isSecureContext &&
    navigator.clipboard &&
    typeof navigator.clipboard.writeText === 'function'
  ) {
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

export function difficultyLabel(botDifficulties, value) {
  const list = Array.isArray(botDifficulties) ? botDifficulties : [];
  const found = list.find((d) => d.value === value);
  return found ? found.label : String(value || 'Estándar');
}

export function renderTopbar(user) {
  const displayName = user?.display_name || user?.username || 'Jugador';
  const initial = String(displayName).trim().charAt(0).toUpperCase() || 'J';
  const avatarColor = safeColor(user?.avatar_color);

  return `
    <header class="plat-topbar">
      <div class="plat-topbar-inner">
        <button type="button" class="plat-brand" data-testid="btn-nav-home">
          <span class="plat-brand-mark">♛</span>
          <span>
            <span class="plat-brand-title">MESA DE JUEGOS</span>
            <span class="plat-brand-sub">Plataforma Multijugador &amp; ELO</span>
          </span>
        </button>
        <div class="plat-nav-actions">
          <button type="button" class="plat-user-btn" data-testid="btn-nav-profile">
            <span class="plat-avatar" style="background:${esc(avatarColor)};">${esc(initial)}</span>
            <span>${esc(displayName)}</span>
          </button>
          <button type="button" class="btn btn-icon" data-testid="btn-logout">Salir</button>
        </div>
      </div>
    </header>
  `;
}

export function bindTopbarEvents(rootEl, { onHome, onProfile, onLogout }) {
  rootEl.querySelector('[data-testid="btn-nav-home"]')?.addEventListener('click', () => onHome?.());
  rootEl.querySelector('[data-testid="btn-nav-profile"]')?.addEventListener('click', () => onProfile?.());
  rootEl.querySelector('[data-testid="btn-logout"]')?.addEventListener('click', () => onLogout?.());
}

export function renderActiveMatchBanner(activeRoom, { highlighted = false } = {}) {
  if (!activeRoom) return '';
  const statusLabel = activeRoom.started ? 'Partida en curso' : 'Sala de espera activa';
  const modeLabel = activeRoom.mode === 'solo' ? 'Solo vs IA' : 'Multijugador';
  const rankedBadge = activeRoom.is_ranked
    ? '<span class="plat-badge ranked">🏆 Ranked</span>'
    : '<span class="plat-badge casual">🎮 Casual</span>';

  return `
    <div class="active-match-banner ${highlighted ? 'pulse-highlight' : ''}" data-testid="banner-active-match">
      <div class="active-match-info">
        <div class="active-match-title">
          <span>⚔️ Tienes una ${esc(statusLabel)}</span>
          <span class="room-code-chip">${esc(activeRoom.room_code)}</span>
          ${rankedBadge}
        </div>
        <div class="active-match-meta">
          ${esc(activeRoom.game_name || activeRoom.game_id)} · ${esc(modeLabel)}
        </div>
      </div>
      <button type="button" class="btn btn-primary" data-testid="btn-resume-match">
        Volver a la sala →
      </button>
    </div>
  `;
}

export function bindActiveMatchBanner(rootEl, activeRoom, onResume) {
  if (!activeRoom) return;
  rootEl.querySelector('[data-testid="btn-resume-match"]')?.addEventListener('click', () => {
    onResume?.(activeRoom.room_code);
  });
}

export function renderConfigSchemaFields(schema, currentValues = {}, idPrefix = 'cfg', testIdPrefix = 'cfg') {
  const fields = Array.isArray(schema) ? schema : [];
  return fields
    .map((field) => {
      const val =
        currentValues && Object.prototype.hasOwnProperty.call(currentValues, field.key)
          ? currentValues[field.key]
          : field.default;
      const inputId = `${idPrefix}-${field.key}`;
      const testId = `${testIdPrefix}-${field.key}`;

      if (field.type === 'boolean') {
        const checked = Boolean(val) ? 'checked' : '';
        return `
          <div class="plat-field">
            <span class="plat-label">${esc(field.label)}</span>
            <label class="plat-toggle-label" for="${esc(inputId)}">
              <span>Activar</span>
              <input id="${esc(inputId)}" type="checkbox"
                     data-config-key="${esc(field.key)}"
                     data-testid="${esc(testId)}" ${checked} />
            </label>
          </div>
        `;
      }

      const optionsHtml = (field.options || [])
        .map((opt) => {
          const selected = String(opt.value) === String(val) ? 'selected' : '';
          return `<option value="${esc(opt.value)}" ${selected}>${esc(opt.label)}</option>`;
        })
        .join('');

      return `
        <div class="plat-field">
          <label class="plat-label" for="${esc(inputId)}">${esc(field.label)}</label>
          <select id="${esc(inputId)}" data-config-key="${esc(field.key)}" data-testid="${esc(testId)}">
            ${optionsHtml}
          </select>
        </div>
      `;
    })
    .join('');
}

export function readConfigSchemaValues(containerEl, schema) {
  const fields = Array.isArray(schema) ? schema : [];
  const config = {};
  for (const field of fields) {
    const el = containerEl.querySelector(`[data-config-key="${CSS.escape(field.key)}"]`);
    if (!el) continue;
    config[field.key] = field.type === 'boolean' ? Boolean(el.checked) : el.value;
  }
  return config;
}

export function formatConfigSummary(schema, config = {}) {
  const fields = Array.isArray(schema) ? schema : [];
  return fields
    .map((field) => {
      const val =
        config && Object.prototype.hasOwnProperty.call(config, field.key)
          ? config[field.key]
          : field.default;
      if (field.type === 'boolean') {
        return `${field.label}: ${val ? 'Sí' : 'No'}`;
      }
      const opt = (field.options || []).find((o) => String(o.value) === String(val));
      return `${field.label}: ${opt ? opt.label : String(val ?? '')}`;
    })
    .filter(Boolean);
}

export function renderMatchHistoryCards(matches, currentUser, gamesById, { showGameBadge = false } = {}) {
  if (!matches || matches.length === 0) {
    return `<div class="plat-empty">Aún no hay partidas finalizadas o abandonadas registradas.</div>`;
  }

  return matches
    .map((match) => {
      const gameMeta = gamesById.get(match.game_id);
      const gameLabel = gameMeta ? `${gameMeta.icon} ${gameMeta.name}` : match.game_id;
      const players = Array.isArray(match.players) ? match.players : [];
      const winnersCount = players.filter((p) => p.final_rank === 1).length;

      let outcomeHtml = '<span class="plat-badge muted">Finalizada</span>';
      if (match.status === 'abandoned') {
        outcomeHtml = '<span class="plat-badge danger">Abandonada</span>';
      } else if (match.final_rank === 1) {
        outcomeHtml =
          winnersCount > 1
            ? '<span class="plat-badge casual">🤝 Empate (#1)</span>'
            : '<span class="plat-badge success">🏆 Victoria (#1)</span>';
      } else if (match.final_rank != null) {
        outcomeHtml = `<span class="plat-badge muted">Puesto #${esc(match.final_rank)}</span>`;
      }

      const modeBadge = match.is_ranked
        ? '<span class="plat-badge ranked">🏆 Ranked</span>'
        : '<span class="plat-badge casual">🎮 Casual</span>';

      let eloHtml = '<span class="plat-muted">Sin cambio de ELO</span>';
      if (match.is_ranked && match.elo_delta != null) {
        const delta = Math.round(Number(match.elo_delta));
        const sign = delta > 0 ? '+' : '';
        const cls = delta > 0 ? 'elo-pos' : delta < 0 ? 'elo-neg' : 'plat-muted';
        eloHtml = `<span class="num-col ${cls}">${formatElo(match.elo_before)} → ${formatElo(match.elo_after)} (${sign}${delta})</span>`;
      }

      const playersHtml = players
        .map((p) => {
          const isSelf = currentUser && p.user_id === currentUser.id;
          const rankTag = p.final_rank != null ? `#${p.final_rank}` : '';
          const botTag = p.is_bot ? '🤖 ' : '';
          return `
            <span class="history-player-pill ${isSelf ? 'self' : ''}">
              <span>${botTag}${esc(p.player_name)}</span>
              ${rankTag ? `<span class="plat-muted">${esc(rankTag)}</span>` : ''}
            </span>
          `;
        })
        .join('');

      return `
        <article class="history-card">
          <div class="history-card-top">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              ${showGameBadge ? `<span class="plat-badge">${esc(gameLabel)}</span>` : ''}
              <span class="room-code-chip">${esc(match.room_code)}</span>
              ${outcomeHtml}
              ${modeBadge}
            </div>
            <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
              ${eloHtml}
              <span class="plat-muted">${esc(formatDateTime(match.finished_at || match.started_at))}</span>
            </div>
          </div>
          <div class="history-players">${playersHtml}</div>
        </article>
      `;
    })
    .join('');
}
