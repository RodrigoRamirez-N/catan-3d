/**
 * Catalog UI: Topbar, Active Match Resume banner, playable game cards, and Upcoming cards.
 */
import {
  bindActiveMatchBanner,
  bindTopbarEvents,
  esc,
  formatElo,
  renderActiveMatchBanner,
  renderTopbar,
  safeColor,
} from './shared.js';

export class CatalogUI {
  constructor(rootEl, callbacks) {
    this.root = rootEl;
    this.cb = callbacks; // { onHome, onProfile, onLogout, onResumeMatch, onSelectGame }
  }

  render({ user, games = [], activeRoom = null, highlightBanner = false }) {
    const available = games.filter((g) => g.status === 'available');
    const upcoming = games.filter((g) => g.status !== 'available');

    const playableHtml = available
      .map((g) => {
        const playersLabel =
          g.min_players === g.max_players
            ? `${g.min_players} jugadores`
            : `${g.min_players}–${g.max_players} jugadores`;
        const eloText = g.my_elo != null ? formatElo(g.my_elo) : '1000';
        const played = g.my_games_played ?? 0;

        return `
          <article class="plat-card game-card"
                   style="--game-accent:${esc(safeColor(g.accent_color))};"
                   data-testid="game-card-${esc(g.id)}"
                   data-game-id="${esc(g.id)}"
                   tabindex="0"
                   role="button">
            <div class="game-card-top">
              <div style="display:flex;align-items:center;gap:12px;">
                <div class="game-icon-box">${esc(g.icon || '🎲')}</div>
                <div>
                  <h2 class="game-card-title">${esc(g.name)}</h2>
                  <div class="game-card-tagline">${esc(g.tagline)}</div>
                </div>
              </div>
              <span class="plat-badge ranked">ELO ${esc(eloText)}</span>
            </div>

            <p class="game-card-desc">${esc(g.description)}</p>

            <div class="game-stats-row">
              <span class="plat-badge">👥 ${esc(playersLabel)}</span>
              <span class="plat-badge success" data-game-open-rooms="${esc(g.id)}">
                🟢 ${esc(g.open_public_rooms ?? 0)} salas abiertas
              </span>
              <span class="plat-badge muted">
                🎮 ${esc(g.active_players ?? 0)} en juego
              </span>
            </div>

            <div class="game-card-footer">
              <span class="plat-muted">${esc(played)} partidas Ranked</span>
              <span class="btn btn-primary btn-icon">Entrar al Hub →</span>
            </div>
          </article>
        `;
      })
      .join('');

    const upcomingHtml = upcoming
      .map((g, idx) => {
        const playersLabel =
          g.min_players === g.max_players
            ? `${g.min_players} jugadores`
            : `${g.min_players}–${g.max_players} jugadores`;
        const testId =
          idx === 0 ? 'game-card-coming-soon' : `game-card-upcoming-${esc(g.id)}`;
        return `
          <article class="plat-card game-card coming-soon"
                   style="--game-accent:${esc(safeColor(g.accent_color, '#7c98b3'))};"
                   data-testid="${testId}"
                   data-upcoming-card="${esc(g.id)}">
            <div class="game-card-top">
              <div style="display:flex;align-items:center;gap:12px;">
                <div class="game-icon-box">${esc(g.icon || '♟️')}</div>
                <div>
                  <h2 class="game-card-title">${esc(g.name)}</h2>
                  <div class="game-card-tagline">${esc(g.tagline)}</div>
                </div>
              </div>
              <span class="plat-badge muted">Próximamente</span>
            </div>
            <p class="game-card-desc">${esc(g.description)}</p>
            <div class="game-stats-row">
              <span class="plat-badge muted">👥 ${esc(playersLabel)}</span>
              <span class="plat-badge muted">En desarrollo</span>
            </div>
          </article>
        `;
      })
      .join('');

    this.root.innerHTML = `
      ${renderTopbar(user)}
      <main class="plat-container">
        ${renderActiveMatchBanner(activeRoom, { highlighted: highlightBanner })}

        <section class="catalog-hero">
          <div>
            <h1>CATÁLOGO DE JUEGOS</h1>
            <p>Elige un juego para abrir salas públicas en vivo, invitar amigos con código o competir por ELO independiente.</p>
          </div>
        </section>

        <section aria-label="Juegos disponibles">
          <div class="games-grid">${playableHtml}</div>
        </section>

        ${
          upcoming.length > 0
            ? `
          <section aria-label="Próximamente">
            <h2 class="plat-section-title">Próximamente en la plataforma</h2>
            <div class="games-grid">${upcomingHtml}</div>
          </section>`
            : ''
        }
      </main>
    `;

    bindTopbarEvents(this.root, this.cb);
    bindActiveMatchBanner(this.root, activeRoom, this.cb.onResumeMatch);

    this.root.querySelectorAll('[data-game-id]').forEach((card) => {
      const gid = card.dataset.gameId;
      card.addEventListener('click', () => this.cb.onSelectGame?.(gid));
      card.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ') {
          ev.preventDefault();
          this.cb.onSelectGame?.(gid);
        }
      });
    });
  }

  updateOpenRoomsCount(gameId, openCount) {
    const pill = this.root.querySelector(`[data-game-open-rooms="${CSS.escape(gameId)}"]`);
    if (pill) {
      pill.textContent = `🟢 ${openCount} salas abiertas`;
    }
  }
}
