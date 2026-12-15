/**
 * Modals controller: 7-Discard (X/N), Bank/Port & P2P Trade, 1-Step Counteroffer,
 * Steal Victim Picker, Year of Plenty, Monopoly, Costs Reference, Host Controls, Victory Reveal.
 */
const RESOURCES = [
  { id: 'wood',  label: 'Madera',   icon: '🌲' },
  { id: 'brick', label: 'Ladrillo', icon: '🧱' },
  { id: 'sheep', label: 'Lana',     icon: '🐑' },
  { id: 'wheat', label: 'Trigo',    icon: '🌾' },
  { id: 'ore',   label: 'Mineral',  icon: '⛏' },
];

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

export class ModalsUI {
  constructor(rootEl, callbacks) {
    this.root = rootEl;
    this.cb = callbacks;
    this.currentModal = null; // 'discard' | 'steal' | 'trade' | 'counter' | 'yop' | 'monopoly' | 'costs' | 'host' | 'victory' | 'confirm_leave' | null
    this.dismissible = true;
    this._onKeyDown = (e) => {
      if (e.key === 'Escape' && this.currentModal && this.dismissible) {
        e.preventDefault();
        this.close();
      }
    };
  }

  close() {
    this.currentModal = null;
    this.dismissible = true;
    window.removeEventListener('keydown', this._onKeyDown);
    this.root.classList.add('hidden');
    this.root.innerHTML = '';
    this.root.onclick = null;
  }

  _open(name, html, dismissible = true) {
    this.currentModal = name;
    this.dismissible = dismissible;
    this.root.classList.remove('hidden');
    this.root.innerHTML = `<div class="panel modal-card" data-testid="modal-${esc(name.replace(/_/g, '-'))}">${html}</div>`;
    window.removeEventListener('keydown', this._onKeyDown);
    if (dismissible) {
      window.addEventListener('keydown', this._onKeyDown);
      this.root.onclick = (e) => {
        if (e.target === this.root) this.close();
      };
    } else {
      this.root.onclick = null;
    }
    this.root.querySelectorAll('[data-close-modal]').forEach((btn) => {
      btn.addEventListener('click', () => this.close());
    });
  }

  // 1. Mandatory 7-Discard Modal
  openDiscard(game) {
    const priv = game.private_self;
    if (!priv || !priv.must_discard) return;
    const required = priv.must_discard;
    const chosen = { wood: 0, brick: 0, sheep: 0, wheat: 0, ore: 0 };

    const renderBody = () => {
      const total = Object.values(chosen).reduce((a, b) => a + b, 0);
      this._open(
        'discard',
        `
        <div class="modal-header">
          <h2 class="modal-title">🥷 ¡Salió un 7! Descarta ${required} cartas</h2>
          <span class="dice-chip">${total} / ${required}</span>
        </div>
        <p class="seat-meta">Tienes más de 7 recursos. Selecciona exactamente ${required} cartas para devolver a la banca.</p>
        <div class="stepper-grid">
          ${RESOURCES.map((r) => {
            const have = priv.resources[r.id] || 0;
            const cur = chosen[r.id];
            return `
              <div class="stepper-cell">
                <span>${r.icon} ${r.label}</span>
                <span class="seat-meta">Tienes: ${have}</span>
                <div class="stepper-btns">
                  <button class="step-btn" data-dec="${r.id}" ${cur <= 0 ? 'disabled' : ''}>-</button>
                  <strong>${cur}</strong>
                  <button class="step-btn" data-inc="${r.id}" ${cur >= have || total >= required ? 'disabled' : ''}>+</button>
                </div>
              </div>
            `;
          }).join('')}
        </div>
        <div class="modal-footer">
          <button id="btn-confirm-discard" class="btn btn-primary" ${total === required ? '' : 'disabled'}>
            Confirmar Descarte (${total}/${required})
          </button>
        </div>
        `,
        false
      );

      this.root.querySelectorAll('[data-inc]').forEach((b) =>
        b.addEventListener('click', () => {
          chosen[b.dataset.inc]++;
          renderBody();
        })
      );
      this.root.querySelectorAll('[data-dec]').forEach((b) =>
        b.addEventListener('click', () => {
          chosen[b.dataset.dec]--;
          renderBody();
        })
      );
      this.root.querySelector('#btn-confirm-discard').addEventListener('click', () => {
        const clean = Object.fromEntries(Object.entries(chosen).filter(([, v]) => v > 0));
        this.close();
        this.cb.onDiscard(clean);
      });
    };
    renderBody();
  }

  // 2. Mandatory Steal Victim Modal
  openSteal(game) {
    const victims = (game.steal_candidates || [])
      .map((id) => game.players.find((p) => p.id === id))
      .filter(Boolean);
    if (!victims.length) return;

    this._open(
      'steal',
      `
      <div class="modal-header">
        <h2 class="modal-title">🥷 Robar 1 carta a un rival</h2>
      </div>
      <p class="seat-meta" style="margin-bottom:12px;">Elige a quién robarle 1 recurso al azar junto al hexágono bloqueado:</p>
      <div style="display:flex;flex-direction:column;gap:8px;">
        ${victims
          .map(
            (v) => `
          <button class="btn" data-steal-victim="${esc(v.id)}" style="justify-content:space-between;padding:12px 16px;">
            <span style="display:flex;align-items:center;gap:8px;">
              <span class="color-swatch" style="background:${esc(v.color_hex)};"></span>
              <strong>${esc(v.name)}</strong>
            </span>
            <span class="seat-meta">🃏 ${v.resource_count} cartas · ★ ${v.visible_vp} PV</span>
          </button>
        `
          )
          .join('')}
      </div>
      `,
      false
    );

    this.root.querySelectorAll('[data-steal-victim]').forEach((b) =>
      b.addEventListener('click', () => {
        const vid = b.dataset.stealVictim;
        this.close();
        this.cb.onSteal(vid);
      })
    );
  }

  // 3. Trade Modal (Maritime Bank/Ports — zero pre-selection — + P2P Players)
  openTrade(game, selfId) {
    const priv = game.private_self;
    if (!priv) return;
    let tab = 'bank';
    let bankGive = null;
    let bankRecv = null;

    const p2pGive = { wood: 0, brick: 0, sheep: 0, wheat: 0, ore: 0 };
    const p2pWant = { wood: 0, brick: 0, sheep: 0, wheat: 0, ore: 0 };
    let targetMode = 'all';

    const labelOf = (id) => RESOURCES.find((r) => r.id === id)?.label || id;

    const renderBody = () => {
      let body = '';
      if (tab === 'bank') {
        const rate = bankGive ? priv.maritime_rates[bankGive] : null;
        const canBank = Boolean(
          bankGive &&
            bankRecv &&
            bankGive !== bankRecv &&
            (priv.resources[bankGive] || 0) >= rate &&
            (game.bank[bankRecv] || 0) >= 1
        );
        const ctaText = canBank
          ? `⚓ Cambiar ${rate} ${labelOf(bankGive)} → 1 ${labelOf(bankRecv)}`
          : '⚓ Selecciona qué entregas y qué recibes';

        body = `
          <p class="seat-meta" style="margin-bottom:10px;">Elige manualmente qué entregas y qué recibes (4:1 base · 3:1 puerto genérico · 2:1 puerto especializado).</p>
          <div class="field-label">1. Entregas a la banca:</div>
          <div class="stepper-grid">
            ${RESOURCES.map((r) => {
              const rt = priv.maritime_rates[r.id];
              const ok = (priv.resources[r.id] || 0) >= rt;
              const sel = bankGive === r.id;
              return `
                <button class="btn ${sel ? 'btn-active-mode' : ''}" data-bgive="${r.id}" ${ok ? '' : 'disabled'} style="flex-direction:column;padding:8px 4px;">
                  <span>${r.icon}</span>
                  <span style="font-size:0.74rem;">${r.label}</span>
                  <span class="seat-meta">${rt}:1 (${priv.resources[r.id] || 0})</span>
                </button>
              `;
            }).join('')}
          </div>
          <div class="field-label">2. Recibes 1 carta de la banca:</div>
          <div class="stepper-grid">
            ${RESOURCES.map((r) => {
              const sel = bankRecv === r.id;
              const stock = game.bank[r.id] || 0;
              return `
                <button class="btn ${sel ? 'btn-active-mode' : ''}" data-brecv="${r.id}" ${r.id === bankGive || stock < 1 ? 'disabled' : ''} style="flex-direction:column;padding:8px 4px;">
                  <span>${r.icon}</span>
                  <span style="font-size:0.74rem;">${r.label}</span>
                  <span class="seat-meta">Banca: ${stock}</span>
                </button>
              `;
            }).join('')}
          </div>
          <div class="modal-footer">
            <button class="btn" data-close-modal data-testid="btn-modal-close">Cerrar</button>
            <button id="btn-do-bank-trade" data-testid="btn-do-bank-trade" class="btn btn-primary" ${canBank ? '' : 'disabled'}>
              ${esc(ctaText)}
            </button>
          </div>
        `;
      } else {
        const giveSum = Object.values(p2pGive).reduce((a, b) => a + b, 0);
        const wantSum = Object.values(p2pWant).reduce((a, b) => a + b, 0);
        const overlap = RESOURCES.some((r) => p2pGive[r.id] > 0 && p2pWant[r.id] > 0);
        const canSend = giveSum > 0 && wantSum > 0 && !overlap && !game.active_trade_offer;
        const others = game.players.filter((p) => p.id !== selfId);

        body = `
          ${game.active_trade_offer ? '<p style="color:var(--danger);font-size:0.84rem;margin-bottom:8px;">Ya tienes una oferta activa. Cancélala en la tarjeta flotante antes de crear otra.</p>' : ''}
          <div class="field-label">Ofreces:</div>
          <div class="stepper-grid">
            ${RESOURCES.map((r) => `
              <div class="stepper-cell">
                <span>${r.icon} ${r.label}</span>
                <span class="seat-meta">(${priv.resources[r.id] || 0})</span>
                <div class="stepper-btns">
                  <button class="step-btn" data-gdec="${r.id}" ${p2pGive[r.id] <= 0 ? 'disabled' : ''}>-</button>
                  <strong>${p2pGive[r.id]}</strong>
                  <button class="step-btn" data-ginc="${r.id}" ${p2pGive[r.id] >= (priv.resources[r.id] || 0) ? 'disabled' : ''}>+</button>
                </div>
              </div>
            `).join('')}
          </div>
          <div class="field-label">Pides a cambio:</div>
          <div class="stepper-grid">
            ${RESOURCES.map((r) => `
              <div class="stepper-cell">
                <span>${r.icon} ${r.label}</span>
                <div class="stepper-btns">
                  <button class="step-btn" data-wdec="${r.id}" ${p2pWant[r.id] <= 0 ? 'disabled' : ''}>-</button>
                  <strong>${p2pWant[r.id]}</strong>
                  <button class="step-btn" data-winc="${r.id}" ${p2pGive[r.id] > 0 ? 'disabled' : ''}>+</button>
                </div>
              </div>
            `).join('')}
          </div>
          <div class="field" style="margin-bottom:8px;">
            <span class="field-label">Destinatario</span>
            <select id="p2p-target">
              <option value="all" ${targetMode === 'all' ? 'selected' : ''}>Todos los jugadores</option>
              ${others.map((p) => `<option value="${esc(p.id)}" ${targetMode === p.id ? 'selected' : ''}>Solo ${esc(p.name)}</option>`).join('')}
            </select>
          </div>
          <div class="modal-footer">
            <button class="btn" data-close-modal>Cerrar</button>
            <button id="btn-send-p2p" class="btn btn-primary" ${canSend ? '' : 'disabled'}>🤝 Enviar Oferta</button>
          </div>
        `;
      }

      this._open(
        'trade',
        `
        <div class="modal-header">
          <h2 class="modal-title">🤝 Comercio</h2>
          <button class="btn btn-icon" data-close-modal>✕</button>
        </div>
        <div class="tabs-row">
          <button class="btn ${tab === 'bank' ? 'btn-active-mode' : ''}" data-tab="bank">⚓ Banca y Puertos</button>
          <button class="btn ${tab === 'p2p' ? 'btn-active-mode' : ''}" data-tab="p2p">👥 Con Jugadores</button>
        </div>
        ${body}
        `
      );

      this.root.querySelectorAll('[data-tab]').forEach((b) =>
        b.addEventListener('click', () => {
          tab = b.dataset.tab;
          renderBody();
        })
      );

      if (tab === 'bank') {
        this.root.querySelectorAll('[data-bgive]').forEach((b) =>
          b.addEventListener('click', () => {
            bankGive = bankGive === b.dataset.bgive ? null : b.dataset.bgive;
            if (bankGive && bankRecv === bankGive) {
              bankRecv = null;
            }
            renderBody();
          })
        );
        this.root.querySelectorAll('[data-brecv]').forEach((b) =>
          b.addEventListener('click', () => {
            bankRecv = bankRecv === b.dataset.brecv ? null : b.dataset.brecv;
            renderBody();
          })
        );
        this.root.querySelector('#btn-do-bank-trade').addEventListener('click', () => {
          if (!bankGive || !bankRecv) return;
          this.close();
          this.cb.onBankTrade(bankGive, bankRecv, 1);
        });
      } else {
        this.root.querySelectorAll('[data-ginc]').forEach((b) =>
          b.addEventListener('click', () => { p2pGive[b.dataset.ginc]++; p2pWant[b.dataset.ginc] = 0; renderBody(); })
        );
        this.root.querySelectorAll('[data-gdec]').forEach((b) =>
          b.addEventListener('click', () => { p2pGive[b.dataset.gdec]--; renderBody(); })
        );
        this.root.querySelectorAll('[data-winc]').forEach((b) =>
          b.addEventListener('click', () => { p2pWant[b.dataset.winc]++; renderBody(); })
        );
        this.root.querySelectorAll('[data-wdec]').forEach((b) =>
          b.addEventListener('click', () => { p2pWant[b.dataset.wdec]--; renderBody(); })
        );
        this.root.querySelector('#p2p-target').addEventListener('change', (e) => {
          targetMode = e.target.value;
        });
        this.root.querySelector('#btn-send-p2p').addEventListener('click', () => {
          const g = Object.fromEntries(Object.entries(p2pGive).filter(([, v]) => v > 0));
          const w = Object.fromEntries(Object.entries(p2pWant).filter(([, v]) => v > 0));
          const tgts = targetMode === 'all' ? null : [targetMode];
          this.close();
          this.cb.onProposeTrade(g, w, tgts);
        });
      }
    };
    renderBody();
  }

  // 4. 1-Step Counteroffer Modal
  openCounteroffer(game, offer) {
    const priv = game.private_self;
    if (!priv) return;
    const cGive = { wood: 0, brick: 0, sheep: 0, wheat: 0, ore: 0 };
    const cWant = { wood: 0, brick: 0, sheep: 0, wheat: 0, ore: 0 };

    const renderBody = () => {
      const gs = Object.values(cGive).reduce((a, b) => a + b, 0);
      const ws = Object.values(cWant).reduce((a, b) => a + b, 0);
      const overlap = RESOURCES.some((r) => cGive[r.id] > 0 && cWant[r.id] > 0);
      this._open(
        'counter',
        `
        <div class="modal-header">
          <h2 class="modal-title">🔄 Enviar Contraoferta</h2>
          <button class="btn btn-icon" data-close-modal>✕</button>
        </div>
        <div class="field-label">Tú entregas:</div>
        <div class="stepper-grid">
          ${RESOURCES.map((r) => `
            <div class="stepper-cell">
              <span>${r.icon} ${r.label}</span>
              <span class="seat-meta">(${priv.resources[r.id] || 0})</span>
              <div class="stepper-btns">
                <button class="step-btn" data-cgdec="${r.id}" ${cGive[r.id] <= 0 ? 'disabled' : ''}>-</button>
                <strong>${cGive[r.id]}</strong>
                <button class="step-btn" data-cginc="${r.id}" ${cGive[r.id] >= (priv.resources[r.id] || 0) ? 'disabled' : ''}>+</button>
              </div>
            </div>
          `).join('')}
        </div>
        <div class="field-label">Tú pides a cambio:</div>
        <div class="stepper-grid">
          ${RESOURCES.map((r) => `
            <div class="stepper-cell">
              <span>${r.icon} ${r.label}</span>
              <div class="stepper-btns">
                <button class="step-btn" data-cwdec="${r.id}" ${cWant[r.id] <= 0 ? 'disabled' : ''}>-</button>
                <strong>${cWant[r.id]}</strong>
                <button class="step-btn" data-cwinc="${r.id}" ${cGive[r.id] > 0 ? 'disabled' : ''}>+</button>
              </div>
            </div>
          `).join('')}
        </div>
        <div class="modal-footer">
          <button class="btn" data-close-modal>Cancelar</button>
          <button id="btn-send-counter" class="btn btn-primary" ${gs > 0 && ws > 0 && !overlap ? '' : 'disabled'}>Enviar Contraoferta</button>
        </div>
        `
      );
      this.root.querySelectorAll('[data-cginc]').forEach((b) => b.addEventListener('click', () => { cGive[b.dataset.cginc]++; cWant[b.dataset.cginc] = 0; renderBody(); }));
      this.root.querySelectorAll('[data-cgdec]').forEach((b) => b.addEventListener('click', () => { cGive[b.dataset.cgdec]--; renderBody(); }));
      this.root.querySelectorAll('[data-cwinc]').forEach((b) => b.addEventListener('click', () => { cWant[b.dataset.cwinc]++; renderBody(); }));
      this.root.querySelectorAll('[data-cwdec]').forEach((b) => b.addEventListener('click', () => { cWant[b.dataset.cwdec]--; renderBody(); }));
      this.root.querySelector('#btn-send-counter').addEventListener('click', () => {
        const g = Object.fromEntries(Object.entries(cGive).filter(([, v]) => v > 0));
        const w = Object.fromEntries(Object.entries(cWant).filter(([, v]) => v > 0));
        this.close();
        this.cb.onSendCounteroffer(offer.id, g, w);
      });
    };
    renderBody();
  }

  // 5. Year of Plenty Picker
  openYearOfPlenty(game) {
    const picks = [];
    const renderBody = () => {
      const bankRem = { ...game.bank };
      picks.forEach((r) => { bankRem[r]--; });
      this._open(
        'yop',
        `
        <div class="modal-header">
          <h2 class="modal-title">✨ Año de Abundancia (${picks.length}/2)</h2>
          <button class="btn btn-icon" data-close-modal>✕</button>
        </div>
        <p class="seat-meta" style="margin-bottom:10px;">Elige 2 recursos cualesquiera de la banca:</p>
        <div class="stepper-grid">
          ${RESOURCES.map((r) => `
            <button class="btn" data-yop-pick="${r.id}" ${(bankRem[r.id] || 0) <= 0 || picks.length >= 2 ? 'disabled' : ''} style="flex-direction:column;padding:10px 4px;">
              <span style="font-size:1.3rem;">${r.icon}</span>
              <span style="font-size:0.74rem;">${r.label}</span>
              <span class="seat-meta">(${bankRem[r.id] || 0})</span>
            </button>
          `).join('')}
        </div>
        <div class="modal-footer">
          <button id="btn-yop-clear" class="btn">Reiniciar</button>
          <button id="btn-yop-go" class="btn btn-primary" ${picks.length === 2 ? '' : 'disabled'}>Tomar Recursos</button>
        </div>
        `
      );
      this.root.querySelectorAll('[data-yop-pick]').forEach((b) =>
        b.addEventListener('click', () => { picks.push(b.dataset.yopPick); renderBody(); })
      );
      this.root.querySelector('#btn-yop-clear').addEventListener('click', () => { picks.length = 0; renderBody(); });
      this.root.querySelector('#btn-yop-go').addEventListener('click', () => {
        const [r1, r2] = picks;
        this.close();
        this.cb.onYearOfPlenty(r1, r2);
      });
    };
    renderBody();
  }

  // 6. Monopoly Picker
  openMonopoly() {
    this._open(
      'monopoly',
      `
      <div class="modal-header">
        <h2 class="modal-title">👑 Monopolio</h2>
        <button class="btn btn-icon" data-close-modal>✕</button>
      </div>
      <p class="seat-meta" style="margin-bottom:10px;">Elige 1 recurso; todos los rivales deberán entregarte todas sus cartas de ese tipo:</p>
      <div class="stepper-grid">
        ${RESOURCES.map((r) => `
          <button class="btn" data-mono-pick="${r.id}" style="flex-direction:column;padding:12px 4px;">
            <span style="font-size:1.4rem;">${r.icon}</span>
            <span style="font-size:0.78rem;">${r.label}</span>
          </button>
        `).join('')}
      </div>
      `
    );
    this.root.querySelectorAll('[data-mono-pick]').forEach((b) =>
      b.addEventListener('click', () => {
        const res = b.dataset.monoPick;
        this.close();
        this.cb.onMonopoly(res);
      })
    );
  }

  // 7. Costs & Quick Rules Reference
  openCosts() {
    this._open(
      'costs',
      `
      <div class="modal-header">
        <h2 class="modal-title">📖 Costos de Construcción y Reglas</h2>
        <button class="btn btn-icon" data-close-modal>✕</button>
      </div>
      <table class="costs-table">
        <thead><tr><th>Construcción</th><th>Costo</th><th>Puntos</th></tr></thead>
        <tbody>
          <tr><td>🛣️ Camino</td><td>1 🌲 Madera + 1 🧱 Ladrillo</td><td>0 PV (Ruta ≥5 = +2 PV)</td></tr>
          <tr><td>🏠 Poblado</td><td>1 🌲 + 1 🧱 + 1 🐑 Lana + 1 🌾 Trigo</td><td>1 PV</td></tr>
          <tr><td>🏰 Ciudad</td><td>2 🌾 Trigo + 3 ⛏ Mineral</td><td>2 PV (produce ×2)</td></tr>
          <tr><td>🃏 Desarrollo</td><td>1 🐑 Lana + 1 🌾 Trigo + 1 ⛏ Mineral</td><td>Caballeros / PV / Progreso</td></tr>
        </tbody>
      </table>
      <p class="seat-meta" style="margin-top:12px;line-height:1.5;">
        • Gana quien alcance <strong>10 Puntos de Victoria</strong> en su propio turno.<br/>
        • Al sacar <strong>7</strong>, quien tenga más de 7 cartas descarta la mitad y el Ladrón bloquea un hexágono.<br/>
        • Máximo 1 carta de Desarrollo por turno (no jugable el mismo turno en que se compró; las cartas de PV se revelan al ganar).
      </p>
      <div class="modal-footer"><button class="btn btn-primary" data-close-modal>Entendido</button></div>
      `
    );
  }

  // 8. Host Room Controls (Pause / Resume / Temp Bot Takeover)
  openHostControls(room, game = null) {
    const humanSeats = room.seats.filter((s) => s.player_id && !s.is_bot);
    const playerColorById = new Map(
      (Array.isArray(game?.players) ? game.players : []).map((p) => [p.id, p.color_hex])
    );
    this._open(
      'host',
      `
      <div class="modal-header">
        <h2 class="modal-title">⚙️ Control de Sala (${esc(room.code)})</h2>
        <button class="btn btn-icon" data-close-modal>✕</button>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;padding:12px;border-radius:10px;background:rgba(255,255,255,0.05);margin-bottom:14px;">
        <div>
          <strong>Estado de la partida</strong>
          <div class="seat-meta">${room.paused ? 'Pausada (acciones y bots congelados)' : 'En curso'}</div>
        </div>
        <button id="btn-toggle-pause" class="btn ${room.paused ? 'btn-primary' : 'btn-danger'}">
          ${room.paused ? '▶ Reanudar Sala' : '⏸ Pausar Sala'}
        </button>
      </div>
      <div class="field-label" style="margin-bottom:8px;">Jugadores humanos (relevo temporal por bot si llevan &gt;60s desconectados)</div>
      ${
        room.is_ranked
          ? '<p class="seat-meta" style="color:#ffd87a;margin-bottom:8px;">⚠️ Activar un relevo por bot en una partida Ranked anula el cambio de ELO.</p>'
          : ''
      }
      <div style="display:flex;flex-direction:column;gap:8px;">
        ${humanSeats
          .map((s) => {
            const swatchColor = safeColor(s.avatar_color || playerColorById.get(s.player_id), '#d7a64d');
            return `
          <div class="seat-card">
            <div class="seat-left">
              <span class="color-swatch" style="background:${esc(swatchColor)};"></span>
              <div>
                <strong>${esc(s.name)}</strong>
                <div class="seat-meta">${s.connected ? '🟢 Conectado' : s.temp_bot_takeover ? '🤖 Relevo temporal activo' : '🔴 Desconectado'}</div>
              </div>
            </div>
            ${
              !s.connected
                ? `<button class="btn btn-icon" data-temp-bot="${esc(s.player_id)}" data-enable="${!s.temp_bot_takeover}">
                     ${s.temp_bot_takeover ? 'Quitar Bot' : 'Activar Bot IA'}
                   </button>`
                : ''
            }
          </div>
        `;
          })
          .join('')}
      </div>
      `
    );

    this.root.querySelector('#btn-toggle-pause').addEventListener('click', () => {
      if (room.paused) this.cb.onResumeRoom();
      else this.cb.onPauseRoom();
      this.close();
    });
    this.root.querySelectorAll('[data-temp-bot]').forEach((b) =>
      b.addEventListener('click', () => {
        this.cb.onSetTempBot(b.dataset.tempBot, b.dataset.enable === 'true');
        this.close();
      })
    );
  }

  // 9. Victory Screen (Reveals Hidden VP Cards, Stats & ELO Delta)
  openVictory(room, game, selfId, eloSummary = null) {
    const winner = game.players.find((p) => p.id === game.winner_id);
    const isHost = room.host_id === selfId;
    const sorted = [...game.players].sort((a, b) => (b.total_vp || b.visible_vp) - (a.total_vp || a.visible_vp));
    const isRanked = Boolean(eloSummary?.is_ranked);
    const eloMap = new Map(
      (Array.isArray(eloSummary?.players) ? eloSummary.players : []).map((ep) => [ep.player_id, ep])
    );

    const modeSummaryHtml = isRanked
      ? '<span class="plat-badge ranked" data-testid="victory-elo-mode">🏆 Partida Ranked · ELO actualizado</span>'
      : '<span class="plat-badge casual" data-testid="victory-elo-mode">🎮 Partida Casual (sin cambio de ELO)</span>';

    this._open(
      'victory',
      `
      <div class="modal-header">
        <h2 class="modal-title">🏆 ¡${esc(winner?.name || '')} conquista Catán!</h2>
        <button class="btn btn-icon" data-close-modal>✕</button>
      </div>
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
        <p class="seat-meta">Clasificación final con cartas ocultas de Punto de Victoria reveladas:</p>
        ${modeSummaryHtml}
      </div>
      <div class="victory-standings">
        ${sorted
          .map((p) => {
            const vpCards = (p.revealed_vp_cards || []).map((c) => c.name).join(', ');
            const eloEntry = eloMap.get(p.id);
            let eloHtml = '';
            if (isRanked && eloEntry && eloEntry.before != null && eloEntry.after != null && eloEntry.delta != null) {
              const before = Math.round(Number(eloEntry.before));
              const after = Math.round(Number(eloEntry.after));
              const delta = Math.round(Number(eloEntry.delta));
              const sign = delta > 0 ? '+' : '';
              const cls = delta > 0 ? 'elo-pos' : delta < 0 ? 'elo-neg' : 'seat-meta';
              eloHtml = `<div class="${cls}" style="font-size:0.8rem;" data-testid="victory-elo-${esc(p.id)}">${before} → ${after} (${sign}${delta})</div>`;
            }
            return `
              <div class="standing-row ${p.id === game.winner_id ? 'winner' : ''}">
                <div class="seat-left">
                  <span class="color-swatch" style="background:${esc(p.color_hex)};"></span>
                  <div>
                    <strong>${p.id === game.winner_id ? '👑 ' : ''}${esc(p.name)}</strong>
                    <div class="seat-meta">
                      ${p.has_longest_road ? '🛣️ Ruta más Larga · ' : ''}
                      ${p.has_largest_army ? '⚔️ Gran Ejército · ' : ''}
                      ${vpCards ? `Cartas PV: ${esc(vpCards)}` : `Caballeros: ${p.played_knights} · Ruta: ${p.longest_road_length}`}
                    </div>
                    ${eloHtml}
                  </div>
                </div>
                <strong style="font-size:1.15rem;color:var(--gold);">★ ${p.total_vp ?? p.visible_vp} PV</strong>
              </div>
            `;
          })
          .join('')}
      </div>
      <div class="modal-footer">
        <button id="btn-vic-lobby" data-testid="btn-back-hub" class="btn">Volver al Hub</button>
        ${isHost ? `<button id="btn-vic-rematch" data-testid="btn-rematch" class="btn btn-primary">🎲 Revancha</button>` : ''}
      </div>
      `,
      true
    );

    this.root.querySelector('#btn-vic-lobby').addEventListener('click', () => {
      this.close();
      this.cb.onLeaveRoom();
    });
    const rm = this.root.querySelector('#btn-vic-rematch');
    if (rm) {
      rm.addEventListener('click', () => {
        this.close();
        this.cb.onRematch();
      });
    }
  }

  // 10. Confirm Leaving Active Match (Temporary Exit, Abandon, or Ranked Abort Vote)
  openConfirmLeave(room, selfId, callbacks = {}) {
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
      actionBtnHtml = `<button id="btn-abandon-match" data-testid="btn-abandon-match" class="btn btn-danger">Abandonar partida</button>`;
    } else if (isRankedMulti) {
      actionBtnHtml = `<button id="btn-vote-abort" data-testid="btn-vote-abort" class="btn btn-danger">${
        alreadyVoted ? 'Retirar voto de cancelación' : 'Votar cancelar partida'
      } (${abortVotes.length}/${humanCount})</button>`;
    }

    const descText = isRankedMulti
      ? 'Puedes salir temporalmente al Hub y retomar la partida cuando quieras, o votar para cancelarla por acuerdo unánime de los jugadores humanos.'
      : canAbandon
      ? 'Puedes salir temporalmente (la partida sigue en curso para retomarla desde el Hub) o abandonar la partida definitivamente.'
      : 'Puedes salir temporalmente al Hub y retomar la partida mientras siga en curso.';

    this._open(
      'confirm_leave',
      `
      <div class="modal-header">
        <h2 class="modal-title">🚪 ¿Salir de la partida?</h2>
        <button class="btn btn-icon" data-close-modal>✕</button>
      </div>
      <p class="seat-meta" style="line-height:1.5;margin-bottom:14px;">
        ${esc(descText)}
      </p>
      <div class="modal-footer" style="flex-wrap:wrap;">
        <button class="btn" data-close-modal data-testid="btn-stay-game">Seguir jugando</button>
        <button id="btn-leave-temp" data-testid="btn-leave-temp" class="btn">Salir temporalmente</button>
        ${actionBtnHtml}
      </div>
      `,
      true
    );
    this.root.querySelector('#btn-leave-temp')?.addEventListener('click', () => {
      this.close();
      callbacks.onLeaveTemp?.();
    });
    this.root.querySelector('#btn-abandon-match')?.addEventListener('click', () => {
      this.close();
      callbacks.onAbandonMatch?.();
    });
    this.root.querySelector('#btn-vote-abort')?.addEventListener('click', () => {
      this.close();
      callbacks.onVoteAbort?.(!alreadyVoted);
    });
  }
}
