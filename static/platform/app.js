/**
 * Platform Shell SPA Controller:
 * Routes /, /?room=CODE, /games/:gameId, /rooms/:code, /profile via History API,
 * manages authentication, live LobbyClient & RoomClient WebSockets,
 * and orchestrates game adapter mount / onState / unmount lifecycle.
 */
import { api, setUnauthorizedHandler } from './api.js';
import { loadGameAdapter } from './registry.js';
import { LobbyClient, RoomClient } from './roomClient.js';
import { AuthUI } from './ui/AuthUI.js';
import { CatalogUI } from './ui/CatalogUI.js';
import { GameHubUI } from './ui/GameHubUI.js';
import { ProfileUI } from './ui/ProfileUI.js';
import { WaitingRoomUI } from './ui/WaitingRoomUI.js';

class PlatformApp {
  constructor() {
    this.platformRoot = document.getElementById('platform-root');
    this.gameMountEl = document.getElementById('game-mount');
    this.toastRoot = document.getElementById('toast-root');

    this.currentUser = null;
    this.ratings = [];
    this.activeRoom = null;
    this.games = [];
    this.gamesById = new Map();
    this.lanIp = null;

    this.pendingInvite = null;
    this.currentRoute = { view: 'boot' };
    this._navGeneration = 0;

    this.roomClient = null;
    this.activeRoomCode = null;
    this.activeRoomState = null;
    this.activeGameId = null;
    this.activePlayerId = null;

    this.mountedAdapter = null; // { gameId, roomCode, adapter }
    this._mountGeneration = 0;
    this._mountingTarget = null; // { gameId, roomCode }
    this._pendingSnapshots = [];

    this.lobbyClient = new LobbyClient({
      onRooms: (gameId, rooms) => this._onLobbyRooms(gameId, rooms),
      onUnauthorized: () => this._handleSessionExpired(),
    });

    const navCallbacks = {
      onHome: () => this.navigate('/'),
      onProfile: () => this.navigate('/profile'),
      onLogout: () => this._logout(),
      onResumeMatch: (code) => this._enterRoom(code),
      onSelectGame: (gameId) => this.navigate(`/games/${encodeURIComponent(gameId)}`),
    };

    this.authUI = new AuthUI(this.platformRoot, {
      onLogin: (creds) => this._onAuthSuccess(api.login(creds)),
      onRegister: (creds) => this._onAuthSuccess(api.register(creds)),
    });

    this.catalogUI = new CatalogUI(this.platformRoot, navCallbacks);

    this.gameHubUI = new GameHubUI(this.platformRoot, {
      ...navCallbacks,
      onCreateRoom: (gameId, payload, hooks) => this._createRoom(gameId, payload, hooks),
      onJoinRoom: (code) => this._enterRoom(code),
      onFetchLeaderboard: (gameId) => api.getLeaderboard(gameId),
      onFetchMyMatches: (gameId) => api.getMyMatches(gameId),
      onToast: (msg, isError) => this.toast(msg, isError),
    });

    this.waitingRoomUI = new WaitingRoomUI(this.platformRoot, {
      ...navCallbacks,
      onConfigure: (patch) => this._sendRoomControl({ type: 'configure_room', ...patch }),
      onSetSeatBot: (seatIndex, isBot, difficulty) =>
        this._sendRoomControl({
          type: 'set_seat_bot',
          seat_index: seatIndex,
          is_bot: isBot,
          difficulty,
        }),
      onStartGame: () => this._sendRoomControl({ type: 'start_game' }),
      onLeaveRoom: () => this._leaveWaitingRoom(),
      onToast: (msg, isError) => this.toast(msg, isError),
    });

    this.profileUI = new ProfileUI(this.platformRoot, navCallbacks);

    setUnauthorizedHandler(() => this._handleSessionExpired());
    window.addEventListener('popstate', () => this._onPopState());

    this._boot();
  }

  toast(message, isError = false) {
    if (!this.toastRoot || !message) return;
    const el = document.createElement('div');
    el.className = `toast-msg ${isError ? 'error' : ''}`;
    el.textContent = String(message);
    this.toastRoot.appendChild(el);
    setTimeout(() => el.remove(), 3400);
  }

  // ---------------------------------------------------------------------------
  // Boot, Routing & Authentication
  // ---------------------------------------------------------------------------
  async _boot() {
    api
      .getServerInfo()
      .then((info) => {
        if (info?.lan_ip) {
          this.lanIp = info.lan_ip;
          this.waitingRoomUI.setLanIp(info.lan_ip);
          if (this.activeRoomState && !this.mountedAdapter && this.currentRoute.view === 'room') {
            this._renderWaitingRoom(this.activeRoomState);
          }
        }
      })
      .catch(() => {});

    const parsed = this._parseUrl();
    const inviteCode = parsed.inviteCode;

    await this._loadGamesCatalog();
    const hasAvailable = this.games.some((g) => g.status === 'available');
    const maybeAuthenticated =
      !hasAvailable || this.games.some((g) => g.status === 'available' && g.my_elo !== null);

    let me = null;
    if (maybeAuthenticated) {
      try {
        me = await api.getMe();
      } catch {
        me = null;
      }
    }

    if (!me || !me.user) {
      this.currentUser = null;
      this.ratings = [];
      this.activeRoom = null;
      if (inviteCode) {
        this.pendingInvite = await this._fetchPublicInvite(inviteCode);
      }
      this._showAuthView({ mode: 'login', pendingInvite: this.pendingInvite });
      return;
    }

    this._applyMe(me);

    if (inviteCode) {
      await this._enterRoom(inviteCode, { replaceUrl: true });
      return;
    }

    await this._renderRoute(parsed, { replaceUrl: true });
  }

  _parseUrl(pathOrHref = null) {
    const url = pathOrHref
      ? new URL(pathOrHref, window.location.origin)
      : new URL(window.location.href);
    const pathname = url.pathname || '/';
    const queryRoom = (url.searchParams.get('room') || '').trim().toUpperCase();

    const roomMatch = pathname.match(/^\/rooms\/([^/]+)\/?$/i);
    if (roomMatch) {
      const code = decodeURIComponent(roomMatch[1]).trim().toUpperCase();
      return {
        view: 'room',
        code,
        inviteCode: code,
      };
    }

    if (queryRoom) {
      return {
        view: 'room',
        code: queryRoom,
        inviteCode: queryRoom,
      };
    }

    const gameMatch = pathname.match(/^\/games\/([^/]+)\/?$/i);
    if (gameMatch) {
      return {
        view: 'game_hub',
        gameId: decodeURIComponent(gameMatch[1]),
        inviteCode: null,
      };
    }

    if (/^\/profile\/?$/i.test(pathname)) {
      return { view: 'profile', inviteCode: null };
    }

    return { view: 'catalog', inviteCode: null };
  }

  _showAuthView({ mode = 'login', pendingInvite = this.pendingInvite } = {}) {
    this._navGeneration += 1;
    this.currentRoute = { view: 'auth' };
    this._showPlatformView();
    this.authUI.render({ mode, pendingInvite });
  }

  async _fetchPublicInvite(code) {
    try {
      const summary = await api.getRoomSummary(code);
      return { code, summary, error: null };
    } catch (err) {
      return {
        code,
        summary: null,
        error: err?.message || `No se encontró la sala ${code}.`,
      };
    }
  }

  _applyMe(me) {
    this.currentUser = me?.user || null;
    this.ratings = Array.isArray(me?.ratings) ? me.ratings : [];
    this.activeRoom = me?.active_room || null;
  }

  async _refreshMe() {
    if (!this.currentUser) return null;
    try {
      const me = await api.getMe();
      this._applyMe(me);
      return me;
    } catch (err) {
      if (err?.status === 401) {
        this._handleSessionExpired();
      }
      return null;
    }
  }

  async _loadGamesCatalog() {
    try {
      const data = await api.listGames();
      this.games = Array.isArray(data?.games) ? data.games : [];
      this.gamesById = new Map(this.games.map((g) => [g.id, g]));
    } catch {
      this.games = [];
      this.gamesById = new Map();
    }
  }

  async _onAuthSuccess(authPromise) {
    const payload = await authPromise;
    this._applyMe(payload);
    await this._loadGamesCatalog();

    const invite = this.pendingInvite;
    this.pendingInvite = null;

    if (invite && !invite.error && invite.code) {
      await this._enterRoom(invite.code, { replaceUrl: true });
      return;
    }

    const parsed = this._parseUrl();
    if (parsed.view === 'game_hub' || parsed.view === 'profile') {
      await this._renderRoute(parsed);
    } else {
      await this.navigate('/', { replaceUrl: true });
    }
  }

  async _logout() {
    this._navGeneration += 1;
    const leavingUnstarted = Boolean(this.roomClient && this.activeRoomState && !this.activeRoomState.started);
    this.lobbyClient.disconnect();
    await this._teardownRoomConnection({ leaveRoom: leavingUnstarted });
    try {
      await api.logout();
    } catch {
      // Clear local state regardless
    }
    this.currentUser = null;
    this.ratings = [];
    this.activeRoom = null;
    this.pendingInvite = null;
    this._setHistoryUrl('/', true);
    this._showAuthView({ mode: 'login', pendingInvite: null });
  }

  _handleSessionExpired() {
    if (!this.currentUser) return;
    this._navGeneration += 1;
    this._teardownRoomConnection({ leaveRoom: false });
    this.lobbyClient.disconnect();
    this.currentUser = null;
    this.ratings = [];
    this.activeRoom = null;
    this.toast('Tu sesión expiró. Inicia sesión nuevamente.', true);
    this._showAuthView({ mode: 'login', pendingInvite: this.pendingInvite });
  }

  _setHistoryUrl(path, replace = false) {
    const target = path || '/';
    const current = `${window.location.pathname}${window.location.search}`;
    if (current === target) return;
    if (replace) {
      window.history.replaceState({}, '', target);
    } else {
      window.history.pushState({}, '', target);
    }
  }

  async _leaveCurrentRoomIfNeeded(targetParsed) {
    if (
      !this.roomClient ||
      (targetParsed.view === 'room' && targetParsed.code === this.activeRoomCode)
    ) {
      return;
    }
    const leavingUnstarted = Boolean(this.activeRoomState && !this.activeRoomState.started);
    await this._teardownRoomConnection({ leaveRoom: leavingUnstarted });
    await this._refreshMe();
  }

  async navigate(path, { replaceUrl = false, highlightBanner = false } = {}) {
    if (!this.currentUser) {
      this._showAuthView();
      return;
    }

    const navToken = ++this._navGeneration;
    const targetParsed = this._parseUrl(path);
    await this._leaveCurrentRoomIfNeeded(targetParsed);
    if (this._navGeneration !== navToken || !this.currentUser) return;

    this._setHistoryUrl(path, replaceUrl);
    const parsed = this._parseUrl();
    if (parsed.view === 'room' && parsed.code) {
      await this._enterRoom(parsed.code, { replaceUrl: true });
      return;
    }
    await this._renderRoute(parsed, { highlightBanner });
  }

  async _onPopState() {
    const navToken = ++this._navGeneration;
    const parsed = this._parseUrl();
    if (!this.currentUser) {
      this.pendingInvite = parsed.inviteCode
        ? await this._fetchPublicInvite(parsed.inviteCode)
        : null;
      if (this._navGeneration !== navToken || this.currentUser) return;
      this._showAuthView({ mode: 'login', pendingInvite: this.pendingInvite });
      return;
    }

    await this._leaveCurrentRoomIfNeeded(parsed);
    if (this._navGeneration !== navToken || !this.currentUser) return;

    if (parsed.view === 'room' && parsed.code) {
      await this._enterRoom(parsed.code, { replaceUrl: true });
      return;
    }
    await this._renderRoute(parsed);
  }

  async _renderRoute(parsed, { highlightBanner = false } = {}) {
    const navGen = ++this._navGeneration;
    this._unmountActiveAdapter();
    this._showPlatformView();

    if (parsed.view === 'game_hub') {
      await this._loadGamesCatalog();
      if (this._navGeneration !== navGen || !this.currentUser) return;

      const game = this.gamesById.get(parsed.gameId);
      if (!game || game.status !== 'available') {
        this.toast('Ese juego no está disponible en este momento.', true);
        await this.navigate('/', { replaceUrl: true });
        return;
      }

      this.currentRoute = { view: 'game_hub', gameId: game.id };
      let rooms = [];
      try {
        const res = await api.listGameRooms(game.id);
        rooms = Array.isArray(res?.rooms) ? res.rooms : [];
      } catch {
        rooms = [];
      }
      if (this._navGeneration !== navGen || !this.currentUser) return;

      this.gameHubUI.render({
        user: this.currentUser,
        game,
        gamesById: this.gamesById,
        activeRoom: this.activeRoom,
        activeTab: 'rooms',
        rooms,
        highlightBanner,
      });
      this.lobbyClient.connect(game.id);
      return;
    }

    if (parsed.view === 'profile') {
      this.currentRoute = { view: 'profile' };
      this.lobbyClient.disconnect();
      await this._loadGamesCatalog();
      if (this._navGeneration !== navGen || !this.currentUser) return;

      this.profileUI.renderLoading({ user: this.currentUser, activeRoom: this.activeRoom });
      try {
        const profile = await api.getUserProfile(this.currentUser.username);
        if (this._navGeneration !== navGen || this.currentRoute.view !== 'profile' || !this.currentUser) {
          return;
        }
        this.profileUI.render({
          user: this.currentUser,
          profile,
          games: this.games,
          gamesById: this.gamesById,
          activeRoom: this.activeRoom,
          highlightBanner,
        });
      } catch (err) {
        if (this._navGeneration !== navGen || !this.currentUser) return;
        this.toast(err?.message || 'No se pudo cargar el perfil.', true);
      }
      return;
    }

    // Default: Catalog (/)
    this.currentRoute = { view: 'catalog' };
    await this._loadGamesCatalog();
    if (this._navGeneration !== navGen || !this.currentUser) return;

    this.catalogUI.render({
      user: this.currentUser,
      games: this.games,
      activeRoom: this.activeRoom,
      highlightBanner,
    });
    this.lobbyClient.connect(null);
  }

  _onLobbyRooms(gameId, rooms) {
    if (this.currentRoute.view === 'game_hub' && this.currentRoute.gameId === gameId) {
      this.gameHubUI.updatePublicRooms(rooms);
    } else if (this.currentRoute.view === 'catalog') {
      const target = this.gamesById.get(gameId);
      if (target) {
        target.open_public_rooms = rooms.length;
      }
      this.catalogUI.updateOpenRoomsCount(gameId, rooms.length);
    }
  }

  // ---------------------------------------------------------------------------
  // Room Creation, Joining, WebSocket & Game Adapter Lifecycle
  // ---------------------------------------------------------------------------
  async _createRoom(gameId, payload, hooks = {}) {
    try {
      const res = await api.createRoom(gameId, payload);
      if (!this.currentUser) return false;
      this._connectToJoinedRoom(res);
      return true;
    } catch (err) {
      await this._handleRoomActionError(err, hooks);
      return false;
    }
  }

  async _enterRoom(code, { replaceUrl = false } = {}) {
    const cleanCode = String(code || '').trim().toUpperCase();
    if (!cleanCode) return false;

    try {
      const res = await api.joinRoom(cleanCode);
      if (!this.currentUser) return false;
      this._connectToJoinedRoom(res, { replaceUrl });
      return true;
    } catch (err) {
      await this._handleRoomActionError(err);
      const stayOnView =
        this.currentRoute.view === 'game_hub' ||
        this.currentRoute.view === 'catalog' ||
        this.currentRoute.view === 'profile';
      if (!stayOnView && this.currentUser) {
        await this.navigate('/', {
          replaceUrl: true,
          highlightBanner: err?.code === 'ACTIVE_MATCH_IN_PROGRESS',
        });
      }
      return false;
    }
  }

  async _handleRoomActionError(err, hooks = {}) {
    if (err?.code === 'ACTIVE_MATCH_IN_PROGRESS') {
      const activeCode = err?.detail?.active_room_code || this.activeRoom?.room_code || null;
      this.toast(err.message || 'Ya tienes una partida en curso.', true);
      await this._refreshMe();
      if (hooks.onConflictError) {
        hooks.onConflictError(err.message, activeCode);
      }
      if (this.currentRoute.view === 'game_hub') {
        this.gameHubUI.refreshActiveBanner(this.activeRoom, { highlighted: true });
      } else if (this.currentRoute.view === 'catalog') {
        this.catalogUI.render({
          user: this.currentUser,
          games: this.games,
          activeRoom: this.activeRoom,
          highlightBanner: true,
        });
      } else if (this.currentRoute.view === 'profile') {
        await this._renderRoute({ view: 'profile' }, { highlightBanner: true });
      }
      return;
    }
    this.toast(err?.message || 'No se pudo completar la operación.', true);
  }

  _connectToJoinedRoom(joinRes, { replaceUrl = false } = {}) {
    const code = joinRes.room_code;
    const room = joinRes.room;

    this._navGeneration += 1;
    this._teardownRoomConnection({ leaveRoom: false });
    this.lobbyClient.disconnect();

    this.activeRoomCode = code;
    this.activeRoomState = room;
    this.activeGameId = room?.game_id || null;
    this.activePlayerId = joinRes.player_id || null;
    this.currentRoute = { view: 'room', code };
    this._setHistoryUrl(`/rooms/${encodeURIComponent(code)}`, replaceUrl);

    if (room && !room.started) {
      this._showPlatformView();
      this._renderWaitingRoom(room);
    }

    this.roomClient = new RoomClient(code, {
      onSnapshot: (msg) => this._onRoomSnapshot(msg),
      onError: (msg) => this.toast(msg?.message || 'Acción inválida.', true),
      onAbandoned: (msg) => this._onMatchAbandoned(msg),
      onUnauthorized: () => this._handleSessionExpired(),
      onSuperseded: () => {
        this.toast('Esta partida se abrió en otra pestaña.', true);
      },
      onClosed: (ev) => this._onRoomSocketClosed(ev),
    });
    this.roomClient.connect();
  }

  async _onRoomSnapshot(msg) {
    const room = msg.room;
    const gameId = msg.game_id || room?.game_id || this.activeGameId;
    this.activeRoomState = room;
    this.activeGameId = gameId;

    const mySeat = (room?.seats || []).find(
      (s) => !s.is_bot && s.user_id === this.currentUser?.id
    );
    if (mySeat?.player_id) {
      this.activePlayerId = mySeat.player_id;
    }

    if (msg.game === null || msg.game === undefined) {
      this._unmountActiveAdapter();
      this._showPlatformView();
      this._renderWaitingRoom(room);
      return;
    }

    await this._mountOrUpdateAdapter(gameId, room, msg.game, msg.events || [], msg.elo_summary || null);
  }

  async _mountOrUpdateAdapter(gameId, room, gameState, events, eloSummary) {
    const roomCode = room.code;

    if (
      this.mountedAdapter &&
      this.mountedAdapter.gameId === gameId &&
      this.mountedAdapter.roomCode === roomCode
    ) {
      this.mountedAdapter.adapter.onState(room, gameState, events, eloSummary);
      return;
    }

    if (
      this._mountingTarget &&
      this._mountingTarget.gameId === gameId &&
      this._mountingTarget.roomCode === roomCode
    ) {
      this._pendingSnapshots.push({ room, gameState, events, eloSummary });
      return;
    }

    this._unmountActiveAdapter();
    this._showGameView();

    const gen = ++this._mountGeneration;
    this._mountingTarget = { gameId, roomCode };
    this._pendingSnapshots = [{ room, gameState, events, eloSummary }];

    let adapter;
    try {
      adapter = await loadGameAdapter(gameId);
    } catch (err) {
      if (this._mountGeneration !== gen) return;
      this._mountingTarget = null;
      this._pendingSnapshots = [];
      this.toast(err?.message || `No se pudo cargar el juego "${gameId}".`, true);
      await this.leaveMatch();
      return;
    }

    if (
      this._mountGeneration !== gen ||
      !this.roomClient ||
      this.activeRoomCode !== roomCode
    ) {
      try {
        adapter.unmount?.();
      } catch {
        // Ignore cleanup errors for cancelled mount
      }
      return;
    }

    const context = {
      gameId,
      roomCode,
      playerId: this.activePlayerId,
      currentUser: this.currentUser,
      sendAction: (actionObj) => this._sendGameAction(actionObj),
      sendRoomControl: (controlObj) => this._sendRoomControl(controlObj),
      leaveMatch: () => this.leaveMatch(),
      toast: (msg, isError = false) => this.toast(msg, isError),
    };

    try {
      this.gameMountEl.innerHTML = '';
      adapter.mount(this.gameMountEl, context);
      this.mountedAdapter = { gameId, roomCode, adapter };
      const queued = this._pendingSnapshots.slice();
      this._mountingTarget = null;
      this._pendingSnapshots = [];
      for (const snap of queued) {
        if (this.mountedAdapter?.adapter === adapter) {
          adapter.onState(snap.room, snap.gameState, snap.events, snap.eloSummary);
        }
      }
    } catch (err) {
      this._mountingTarget = null;
      this._pendingSnapshots = [];
      try {
        adapter.unmount?.();
      } catch {
        // Ignore failed mount cleanup error
      }
      this.toast(err?.message || 'Error al iniciar la vista del juego.', true);
      await this.leaveMatch();
    }
  }

  _sendGameAction(actionObj) {
    return this.roomClient ? this.roomClient.send(actionObj) : false;
  }

  _sendRoomControl(controlObj) {
    return this.roomClient ? this.roomClient.send(controlObj) : false;
  }

  async leaveMatch() {
    const returnGameId = this.activeGameId;
    await this._teardownRoomConnection({ leaveRoom: false });
    await this._refreshMe();
    const target = returnGameId ? `/games/${encodeURIComponent(returnGameId)}` : '/';
    await this.navigate(target);
  }

  async _leaveWaitingRoom() {
    const returnGameId = this.activeGameId;
    await this._teardownRoomConnection({ leaveRoom: true });
    await this._refreshMe();
    const target = returnGameId ? `/games/${encodeURIComponent(returnGameId)}` : '/';
    await this.navigate(target);
  }

  async _onMatchAbandoned(msg) {
    const returnGameId = msg?.game_id || this.activeGameId;
    this._teardownRoomConnection({ leaveRoom: false });
    const reasonText =
      msg?.reason === 'vote_abort'
        ? 'La partida Ranked fue cancelada por acuerdo unánime.'
        : msg?.reason === 'inactivity_timeout'
        ? 'La partida se cerró por inactividad.'
        : 'La partida fue abandonada.';
    this.toast(reasonText);
    await this._refreshMe();
    const target = returnGameId ? `/games/${encodeURIComponent(returnGameId)}` : '/';
    await this.navigate(target);
  }

  async _onRoomSocketClosed(ev) {
    const returnGameId = this.activeGameId;
    this._teardownRoomConnection({ leaveRoom: false });

    const code = ev?.code;
    if (code === 4004) {
      this.toast('La sala ya no existe.', true);
    } else if (code === 4003) {
      this.toast('No perteneces a esta sala.', true);
    } else {
      this.toast('Has salido de la sala.');
    }

    await this._refreshMe();
    const target = returnGameId ? `/games/${encodeURIComponent(returnGameId)}` : '/';
    await this.navigate(target);
  }

  async _teardownRoomConnection({ leaveRoom = false } = {}) {
    this._unmountActiveAdapter();
    const client = this.roomClient;
    this.roomClient = null;
    this.activeRoomCode = null;
    this.activeRoomState = null;
    this.activeGameId = null;
    this.activePlayerId = null;
    if (!client) return;

    if (leaveRoom) {
      await client.disconnectAndWait({ leaveRoom: true, timeoutMs: 400 });
    } else {
      client.disconnect({ leaveRoom: false });
    }
  }

  _unmountActiveAdapter() {
    this._mountGeneration += 1;
    this._mountingTarget = null;
    this._pendingSnapshots = [];
    if (this.mountedAdapter) {
      try {
        this.mountedAdapter.adapter.unmount?.();
      } catch {
        // Ignore adapter cleanup errors
      }
      this.mountedAdapter = null;
    }
    if (this.gameMountEl) {
      this.gameMountEl.innerHTML = '';
    }
  }

  _showPlatformView() {
    document.documentElement.classList.remove('game-active');
    document.body.classList.remove('game-active');
    this.gameMountEl?.classList.remove('active');
    this.gameMountEl?.classList.add('hidden');
    this.platformRoot?.classList.remove('hidden');
  }

  _showGameView() {
    document.documentElement.classList.add('game-active');
    document.body.classList.add('game-active');
    this.platformRoot?.classList.add('hidden');
    this.gameMountEl?.classList.remove('hidden');
    this.gameMountEl?.classList.add('active');
  }

  _renderWaitingRoom(room) {
    const metadata = this.gamesById.get(room?.game_id) || null;
    this.waitingRoomUI.render({
      user: this.currentUser,
      room,
      metadata,
      playerId: this.activePlayerId,
    });
  }
}

window.__platformApp = new PlatformApp();
