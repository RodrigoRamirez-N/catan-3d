/**
 * User Profile UI: Per-game ELO statistics and cross-game recent match history.
 */
import {
  bindActiveMatchBanner,
  bindTopbarEvents,
  esc,
  formatDateTime,
  formatElo,
  renderActiveMatchBanner,
  renderMatchHistoryCards,
  renderTopbar,
  safeColor,
} from './shared.js';

export class ProfileUI {
  constructor(rootEl, callbacks) {
    this.root = rootEl;
    this.cb = callbacks; // { onHome, onProfile, onLogout, onResumeMatch, onSelectGame }
  }

  renderLoading({ user, activeRoom = null }) {
    this.root.innerHTML = `
      ${renderTopbar(user)}
      <main class="plat-container">
        ${renderActiveMatchBanner(activeRoom)}
        <div class="plat-empty">Cargando perfil y estadísticas...</div>
      </main>
    `;
    bindTopbarEvents(this.root, this.cb);
    bindActiveMatchBanner(this.root, activeRoom, this.cb.onResumeMatch);
  }

  render({ user, profile, games = [], gamesById, activeRoom = null, highlightBanner = false }) {
    const profileUser = profile?.user || user;
    const displayName = profileUser?.display_name || profileUser?.username || 'Jugador';
    const initial = String(displayName).trim().charAt(0).toUpperCase() || 'J';
    const avatarColor = safeColor(profileUser?.avatar_color);
    const ratingsByGame = new Map((profile?.ratings || []).map((r) => [r.game_id, r]));
    const availableGames = games.filter((g) => g.status === 'available');

    const ratingsHtml = availableGames
      .map((g) => {
        const r = ratingsByGame.get(g.id) || {
          elo: 1000,
          games_played: 0,
          wins: 0,
          draws: 0,
          losses: 0,
          peak_elo: 1000,
        };
        const winRate =
          r.games_played > 0 ? Math.round((Number(r.wins) / Number(r.games_played)) * 100) : 0;

        return `
          <article class="rating-card" data-profile-game="${esc(g.id)}" tabindex="0" role="button">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;">
              <div style="display:flex;align-items:center;gap:10px;">
                <span style="font-size:1.45rem;">${esc(g.icon || '🎲')}</span>
                <strong>${esc(g.name)}</strong>
              </div>
              <span class="plat-badge ranked">Pico ${esc(formatElo(r.peak_elo))}</span>
            </div>
            <div class="rating-big">${esc(formatElo(r.elo))} <span class="plat-muted" style="font-size:0.85rem;">ELO</span></div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <span class="plat-badge">${esc(r.games_played)} Ranked</span>
              <span class="plat-badge muted">${esc(r.wins)}V · ${esc(r.draws)}E · ${esc(r.losses)}D</span>
              <span class="plat-badge success">${esc(winRate)}% victorias</span>
            </div>
          </article>
        `;
      })
      .join('');

    const recentMatches = profile?.recent_matches || [];

    this.root.innerHTML = `
      ${renderTopbar(user)}
      <main class="plat-container">
        ${renderActiveMatchBanner(activeRoom, { highlighted: highlightBanner })}

        <section class="plat-card" style="margin-bottom:22px;">
          <div style="margin-bottom:14px;">
            <button type="button" class="btn btn-icon" data-testid="btn-profile-back">← Catálogo</button>
          </div>

          <div class="profile-header">
            <span class="plat-avatar plat-avatar-lg" style="background:${esc(avatarColor)};">
              ${esc(initial)}
            </span>
            <div>
              <h1 class="hub-title" style="margin:0;">${esc(displayName)}</h1>
              <div class="plat-muted">
                @${esc(profileUser?.username || '')} · Miembro desde ${esc(formatDateTime(profileUser?.created_at))}
              </div>
            </div>
          </div>

          <h2 class="plat-section-title">Clasificación ELO por juego</h2>
          <div class="ratings-grid" data-testid="profile-ratings-grid">
            ${ratingsHtml || '<div class="plat-empty">No hay juegos disponibles todavía.</div>'}
          </div>

          <h2 class="plat-section-title">Historial reciente (todos los juegos)</h2>
          <div class="history-list" data-testid="profile-history-list">
            ${renderMatchHistoryCards(recentMatches, user, gamesById, { showGameBadge: true })}
          </div>
        </section>
      </main>
    `;

    bindTopbarEvents(this.root, this.cb);
    bindActiveMatchBanner(this.root, activeRoom, this.cb.onResumeMatch);

    this.root.querySelector('[data-testid="btn-profile-back"]').addEventListener('click', () => {
      this.cb.onHome?.();
    });

    this.root.querySelectorAll('[data-profile-game]').forEach((card) => {
      const gid = card.dataset.profileGame;
      card.addEventListener('click', () => this.cb.onSelectGame?.(gid));
      card.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ') {
          ev.preventDefault();
          this.cb.onSelectGame?.(gid);
        }
      });
    });
  }
}
