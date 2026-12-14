/**
 * REST API wrapper with structured error extraction and 401 session-expiry hook.
 */
export class ApiError extends Error {
  constructor(status, code, message, detail = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

let unauthorizedHandler = null;

export function setUnauthorizedHandler(fn) {
  unauthorizedHandler = typeof fn === 'function' ? fn : null;
}

async function request(path, options = {}) {
  const {
    method = 'GET',
    body = undefined,
    skipAuthHandler = false,
  } = options;

  const headers = {};
  let serializedBody;
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    serializedBody = typeof body === 'string' ? body : JSON.stringify(body);
  }

  const res = await fetch(path, {
    method,
    headers,
    body: serializedBody,
    credentials: 'same-origin',
  });

  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }

  if (!res.ok) {
    const detail = data && typeof data.detail === 'object' ? data.detail : null;
    const code = detail?.code || data?.code || `HTTP_${res.status}`;
    const message =
      detail?.message ||
      (typeof data?.detail === 'string' ? data.detail : null) ||
      data?.message ||
      res.statusText ||
      'Error al comunicarse con el servidor';

    if (res.status === 401 && !skipAuthHandler && unauthorizedHandler) {
      unauthorizedHandler();
    }
    throw new ApiError(res.status, code, message, detail);
  }

  return data;
}

export const api = {
  register(payload) {
    return request('/api/auth/register', {
      method: 'POST',
      body: payload,
      skipAuthHandler: true,
    });
  },
  login(payload) {
    return request('/api/auth/login', {
      method: 'POST',
      body: payload,
      skipAuthHandler: true,
    });
  },
  logout() {
    return request('/api/auth/logout', {
      method: 'POST',
      skipAuthHandler: true,
    });
  },
  getMe() {
    return request('/api/auth/me', { skipAuthHandler: true });
  },
  getUserProfile(username) {
    return request(`/api/users/${encodeURIComponent(username)}/profile`);
  },
  listGames() {
    return request('/api/games');
  },
  listGameRooms(gameId) {
    return request(`/api/games/${encodeURIComponent(gameId)}/rooms`);
  },
  getLeaderboard(gameId, limit = 50, offset = 0) {
    return request(
      `/api/games/${encodeURIComponent(gameId)}/leaderboard?limit=${limit}&offset=${offset}`
    );
  },
  getMyMatches(gameId, limit = 20, offset = 0) {
    return request(
      `/api/games/${encodeURIComponent(gameId)}/my-matches?limit=${limit}&offset=${offset}`
    );
  },
  createRoom(gameId, payload) {
    return request(`/api/games/${encodeURIComponent(gameId)}/rooms`, {
      method: 'POST',
      body: payload,
    });
  },
  getRoomSummary(code) {
    return request(`/api/rooms/${encodeURIComponent(code)}`, {
      skipAuthHandler: true,
    });
  },
  joinRoom(code) {
    return request(`/api/rooms/${encodeURIComponent(code)}/join`, {
      method: 'POST',
    });
  },
  getServerInfo() {
    return request('/api/server-info', { skipAuthHandler: true });
  },
};
