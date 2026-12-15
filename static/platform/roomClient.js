/**
 * Generic WebSocket managers for rooms (/ws/rooms/{code}) and live lobby (/ws/lobby).
 */
function wsOrigin() {
  const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
  return `${proto}://${window.location.host}`;
}

export class RoomClient {
  constructor(code, callbacks = {}) {
    this.code = String(code || '').trim().toUpperCase();
    this.cb = callbacks;
    this.ws = null;
    this._reconnectTimer = null;
    this._reconnectDelay = 900;
    this._intentionalClose = false;
  }

  connect() {
    this._intentionalClose = false;
    clearTimeout(this._reconnectTimer);
    this._openSocket();
  }

  _openSocket() {
    if (this._intentionalClose) return;
    const url = `${wsOrigin()}/ws/rooms/${encodeURIComponent(this.code)}`;
    const ws = new WebSocket(url);
    this.ws = ws;

    ws.onopen = () => {
      if (this.ws !== ws) return;
      this._reconnectDelay = 900;
      this.cb.onOpen?.();
    };

    ws.onmessage = (ev) => {
      if (this.ws !== ws) return;
      let msg;
      try {
        msg = JSON.parse(ev.data);
      } catch {
        return;
      }

      if (msg.type === 'state_snapshot') {
        this.cb.onSnapshot?.(msg);
      } else if (msg.type === 'match_abandoned') {
        this._intentionalClose = true;
        clearTimeout(this._reconnectTimer);
        this.ws = null;
        try {
          ws.onclose = null;
          ws.close();
        } catch {
          // Ignore close errors after server abandonment notice
        }
        this.cb.onAbandoned?.(msg);
      } else if (msg.type === 'error') {
        this.cb.onError?.(msg);
      }
    };

    ws.onclose = (ev) => {
      if (this.ws !== ws) return;
      this.ws = null;
      if (this._intentionalClose) return;

      if (ev.code === 4401) {
        this._intentionalClose = true;
        this.cb.onUnauthorized?.(ev);
        return;
      }
      if (ev.code === 4000) {
        this._intentionalClose = true;
        clearTimeout(this._reconnectTimer);
        this.cb.onSuperseded?.(ev);
        return;
      }
      if (ev.code === 4004 || ev.code === 4003 || ev.code === 1000) {
        this._intentionalClose = true;
        this.cb.onClosed?.(ev);
        return;
      }

      this._reconnectTimer = setTimeout(() => {
        this._reconnectDelay = Math.min(5000, Math.round(this._reconnectDelay * 1.4));
        this._openSocket();
      }, this._reconnectDelay);
      this.cb.onReconnecting?.(this._reconnectDelay);
    };
  }

  send(payload) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(payload));
      return true;
    }
    return false;
  }

  disconnect({ leaveRoom = false } = {}) {
    this._intentionalClose = true;
    clearTimeout(this._reconnectTimer);
    this._reconnectTimer = null;
    const ws = this.ws;
    this.ws = null;
    if (!ws) return;

    if (leaveRoom && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(JSON.stringify({ type: 'leave_room' }));
      } catch {
        // Ignore send errors on closing
      }
    }
    this._clearSocketHandlers(ws);
    try {
      ws.close(1000, 'Client disconnect');
    } catch {
      // Ignore already-closed socket
    }
  }

  disconnectAndWait({ leaveRoom = false, timeoutMs = 400 } = {}) {
    this._intentionalClose = true;
    clearTimeout(this._reconnectTimer);
    this._reconnectTimer = null;
    const ws = this.ws;
    this.ws = null;
    if (!ws || ws.readyState === WebSocket.CLOSED) {
      return Promise.resolve();
    }

    if (!leaveRoom) {
      this._clearSocketHandlers(ws);
      try {
        ws.close(1000, 'Client disconnect');
      } catch {
        // Ignore already-closed socket
      }
      return Promise.resolve();
    }

    return new Promise((resolve) => {
      let settled = false;
      const finish = () => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        this._clearSocketHandlers(ws);
        try {
          if (ws.readyState === WebSocket.CONNECTING || ws.readyState === WebSocket.OPEN) {
            ws.close(1000, 'Client disconnect');
          }
        } catch {
          // Ignore close errors
        }
        resolve();
      };

      const timer = setTimeout(finish, timeoutMs);
      this._clearSocketHandlers(ws);
      ws.onclose = () => finish();
      ws.onerror = () => finish();

      if (ws.readyState === WebSocket.OPEN) {
        try {
          ws.send(JSON.stringify({ type: 'leave_room' }));
        } catch {
          finish();
        }
      } else if (ws.readyState === WebSocket.CONNECTING) {
        ws.onopen = () => {
          try {
            ws.send(JSON.stringify({ type: 'leave_room' }));
          } catch {
            finish();
          }
        };
      } else {
        finish();
      }
    });
  }

  _clearSocketHandlers(ws) {
    ws.onopen = null;
    ws.onmessage = null;
    ws.onclose = null;
    ws.onerror = null;
  }
}

export class LobbyClient {
  constructor(callbacks = {}) {
    this.cb = callbacks;
    this.ws = null;
    this.gameId = null;
    this._reconnectTimer = null;
    this._reconnectDelay = 1000;
    this._intentionalClose = false;
  }

  connect(gameId = null) {
    const normalized = gameId ? String(gameId) : null;
    if (this.ws && this.gameId === normalized && !this._intentionalClose) {
      return;
    }
    this.disconnect();
    this.gameId = normalized;
    this._intentionalClose = false;
    this._openSocket();
  }

  _openSocket() {
    if (this._intentionalClose) return;
    const query = this.gameId ? `?game_id=${encodeURIComponent(this.gameId)}` : '';
    const ws = new WebSocket(`${wsOrigin()}/ws/lobby${query}`);
    this.ws = ws;

    ws.onopen = () => {
      if (this.ws !== ws) return;
      this._reconnectDelay = 1000;
    };

    ws.onmessage = (ev) => {
      if (this.ws !== ws) return;
      let msg;
      try {
        msg = JSON.parse(ev.data);
      } catch {
        return;
      }
      if (msg.type === 'lobby_rooms') {
        this.cb.onRooms?.(msg.game_id, Array.isArray(msg.rooms) ? msg.rooms : []);
      }
    };

    ws.onclose = (ev) => {
      if (this.ws !== ws) return;
      this.ws = null;
      if (this._intentionalClose) return;
      if (ev.code === 4401 || ev.code === 4004) {
        this._intentionalClose = true;
        if (ev.code === 4401) {
          this.cb.onUnauthorized?.(ev);
        }
        return;
      }
      this._reconnectTimer = setTimeout(() => {
        this._reconnectDelay = Math.min(6000, Math.round(this._reconnectDelay * 1.4));
        this._openSocket();
      }, this._reconnectDelay);
    };
  }

  disconnect() {
    this._intentionalClose = true;
    clearTimeout(this._reconnectTimer);
    this._reconnectTimer = null;
    const ws = this.ws;
    this.ws = null;
    if (!ws) return;
    ws.onopen = null;
    ws.onmessage = null;
    ws.onclose = null;
    ws.onerror = null;
    try {
      ws.close(1000, 'Lobby disconnect');
    } catch {
      // Ignore already-closed socket
    }
  }
}
