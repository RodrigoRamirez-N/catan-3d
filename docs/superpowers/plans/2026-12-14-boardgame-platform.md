# Multi-Game Boardgame Platform (Core + GamePlugin) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refactor Catán 3D into a monolithic multi-game boardgame platform (`Core + GamePlugin`) with user accounts/SQLite, game catalog, live public/private/solo lobbies, per-game human-only ELO, leaderboards, lightweight event sourcing, Conecta 4 as a 1v1 reference game, and an extensibility guide in `README.md`.

**Architecture:** Python 3.12 + FastAPI monolith split into a game-agnostic `server/core/` (SQLite WAL DB, scrypt + `HttpOnly` cookie auth, pairwise 2..N ELO engine, `GamePlugin`/`GameRegistry`, generic `RoomManager` with WebSockets, bots, timers, and deterministic `seed + match_actions` event sourcing) and pluggable `server/games/<id>/` modules (`catan`, `connect4`). The frontend is a zero-build ES Modules SPA (`static/platform/`) that mounts/unmounts per-game adapters (`static/games/<id>/adapter.js`) so Three.js WebGL only runs during Catán matches.

**Tech Stack:** Python 3.12 (`fastapi`, `uvicorn`, `pydantic`, stdlib `sqlite3`/`hashlib.scrypt`/`hmac`/`secrets`), Vanilla ES Modules JS + Three.js (local in `static/vendor/`), `pytest`, `httpx`, `playwright`.

**Spec:** `docs/superpowers/specs/2026-12-14-boardgame-platform-design.md`

## Global Constraints

- Single-command startup via `.\.venv\Scripts\python.exe run.py` serving REST, WebSockets, and static assets on one port (`localhost` and LAN Wi-Fi).
- Zero Node.js/npm/bundler dependencies and zero external runtime CDN dependencies.
- Python dependencies limited to stdlib + existing `requirements.txt` (`fastapi`, `uvicorn`, `pydantic`, `pytest`, `httpx`, `playwright`).
- `server/core/` and `static/platform/` must contain **zero** game-specific conditionals (`if game_id == "catan"`).
- Every `GamePlugin` must be 100 % deterministic given `(players, config, seed)` (no global `random`, no `time.time()` inside engine logic).
- `get_player_view(game, viewer_id)` must strictly redact private hands/hidden state from other players.
- ELO starts at `1000.0`, floor `100.0`, `K = 32` (`games_played < 30`) / `K = 20` (`>= 30`), pairwise across `N - 1` opponents; applies **only** to 100 % human Ranked matches where no human seat remains under `temp_bot_takeover` at `GAME_OVER`.
- Maximum 1 active room/match per user; unstarted waiting rooms auto-leave on creating/joining another room; `in_progress` matches block creating/joining another room with HTTP `409 ACTIVE_MATCH_IN_PROGRESS`.
- Inactivity TTL for all-disconnected `in_progress` matches is `30 minutes` (`1800.0` seconds, configurable in `create_app` for fast tests).
- UI language is Spanish throughout, preserving the dark/gold collector aesthetic.

## Review Focus

1. **Case-insensitive duplicate usernames & invalid/expired `bg_session` cookies:** registering `"Alice"` when `"alice"` exists must return `409`; expired/unknown `bg_session` must return `401` on protected REST routes and close WS with `4401` cleanly. *(Pinned in Task 3: `tests/test_auth_and_db.py`.)*
2. **Restart recovery TTL & bot hold until human reconnects:** on server restart, `in_progress` matches older than `inactivity_ttl_sec` are marked `abandoned` rather than revived; fresh `in_progress` matches replay exact state from `seed + match_actions` and do **not** advance bots while 0 humans are connected. *(Pinned in Task 7: `tests/test_event_sourcing.py`.)*
3. **Temporary bot takeover vs. Ranked ELO & finish idempotency:** activating `temp_bot_takeover` and having the human reconnect *before* `GAME_OVER` preserves Ranked ELO; finishing while a human is still under `temp_bot_takeover` downgrades the match to Casual (`is_ranked = 0`, zero ELO delta); re-triggering finalization never double-applies ELO. *(Pinned in Task 8: `tests/test_multiplayer_ws.py`.)*
4. **1-active-room lock & post-`GAME_OVER` seat cleanup:** a user in an `in_progress` match gets `409 ACTIVE_MATCH_IN_PROGRESS` with `active_room_code` when trying to create/join another room; a user in an unstarted waiting room auto-leaves it; calling `leave_room` after `GAME_OVER` releases the seat immediately so the user can join another room. *(Pinned in Task 8: `tests/test_multiplayer_ws.py`.)*
5. **Catán 3D WebGL lifecycle across SPA transitions:** entering Catán 3D, leaving/abandoning to Catalog, playing Conecta 4, and re-entering Catán 3D must cleanly call `CatanScene.dispose()` with zero console/page errors and no leaked `requestAnimationFrame` loops or window listeners. *(Pinned in Task 11: `tests/test_e2e_browser.py`.)*

---

### Task 1: Core Models, `GamePlugin` Contract & `GameRegistry`

**Files:**
- Modify: `.gitignore` (append `data/`)
- Create: `server/core/__init__.py`
- Create: `server/core/models.py`
- Create: `server/core/plugin.py`
- Test: `tests/test_core_plugin.py`

**Interfaces:**
- Consumes: Python stdlib (`abc`, `dataclasses`, `typing`)
- Produces:
  - `server/core/models.py`: `ActionError(code: str, message: str, extra: dict[str, Any] | None = None)`, `ConfigOption(value: str, label: str)`, `ConfigField(key: str, label: str, type: Literal["select", "boolean"], default: Any, options: list[ConfigOption] = [])`, `GameMetadata(id, name, tagline, description, icon, accent_color, min_players, max_players, default_players, status: Literal["available", "coming_soon"], bot_difficulties: list[tuple[str, str]], config_schema: list[ConfigField], code_prefix: str = "MESA")`, `PlayerRanking(player_id: str, rank: int, score: float)`, `ScheduledTimeout(timer_key: str, delay_sec: float, acting_player_id: str, action: dict[str, Any])` (all with `.to_dict()` where serialized)
  - `server/core/plugin.py`: `GamePlugin(ABC)` with methods `metadata()`, `validate_config(config, max_players)`, `create_game(players, config, seed)`, `execute_action(game, player_id, action)`, `get_player_view(game, viewer_id)`, `get_initial_events(game)`, `sync_player_flags(game, seats)`, `is_game_over(game)`, `get_rankings(game)`, `get_pending_bot_action(game, is_ai_controlled, bot_context)`, `get_fallback_bot_action(game, player_id)` (default `None`), `get_scheduled_timeout(game)` (default `None`), `create_bot_context(seed)` (default `None`); `validate_config_against_schema(schema: list[ConfigField], config: dict[str, Any]) -> dict[str, Any]`; `GameRegistry` with `register(plugin)`, `register_coming_soon(meta: GameMetadata)`, `get(game_id) -> GamePlugin`, `get_metadata(game_id) -> GameMetadata`, `list_catalog() -> list[GameMetadata]`, `list_playable() -> list[GamePlugin]`.

- [ ] **Step 1: Write failing tests in `tests/test_core_plugin.py`**

```python
import pytest
from server.core.models import ActionError, ConfigField, ConfigOption, GameMetadata, PlayerRanking
from server.core.plugin import GamePlugin, GameRegistry, validate_config_against_schema

def test_validate_config_against_schema_applies_defaults_and_rejects_invalid():
    schema = [
        ConfigField(
            key="board_size",
            label="Tablero",
            type="select",
            default="classic",
            options=[ConfigOption("classic", "Clásico"), ConfigOption("wide", "Ancho")],
        ),
        ConfigField(key="fast_mode", label="Rápido", type="boolean", default=False),
    ]
    assert validate_config_against_schema(schema, {}) == {"board_size": "classic", "fast_mode": False}
    assert validate_config_against_schema(schema, {"board_size": "wide", "fast_mode": True}) == {
        "board_size": "wide",
        "fast_mode": True,
    }
    with pytest.raises(ActionError) as exc:
        validate_config_against_schema(schema, {"board_size": "invalid"})
    assert exc.value.code == "INVALID_CONFIG"

def test_registry_lists_playable_and_coming_soon_and_rejects_duplicates():
    reg = GameRegistry()
    coming = GameMetadata(
        id="chess", name="Ajedrez", tagline="Clásico", description="...", icon="♟️",
        accent_color="#c9a84c", min_players=2, max_players=2, default_players=2,
        status="coming_soon", bot_difficulties=[], config_schema=[],
    )
    reg.register_coming_soon(coming)
    assert [m.id for m in reg.list_catalog()] == ["chess"]
    assert reg.list_playable() == []
    with pytest.raises(ActionError) as exc:
        reg.get("chess")
    assert exc.value.code == "GAME_NOT_AVAILABLE"
    with pytest.raises(ValueError):
        reg.register_coming_soon(coming)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\pytest.exe tests/test_core_plugin.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'server.core'`

- [ ] **Step 3: Implement `.gitignore`, `server/core/__init__.py`, `server/core/models.py`, and `server/core/plugin.py`**

Add `data/` to `.gitignore`. Implement dataclasses in `server/core/models.py` and `GamePlugin`, `validate_config_against_schema`, and `GameRegistry` in `server/core/plugin.py` matching the `Produces` signatures above (`GameRegistry.get(game_id)` raises `ActionError("GAME_NOT_FOUND", ...)` for unknown IDs and `ActionError("GAME_NOT_AVAILABLE", ...)` for `coming_soon` IDs).

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\pytest.exe tests/test_core_plugin.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```powershell
git add .gitignore server/core/__init__.py server/core/models.py server/core/plugin.py tests/test_core_plugin.py
git commit -m "feat(core): add GamePlugin contract, core models, and GameRegistry"
```

---

### Task 2: SQLite Database Layer (`data/platform.db`)

**Files:**
- Create: `server/core/db.py`
- Test: `tests/test_auth_and_db.py`

**Interfaces:**
- Consumes: `server/core/models.py` (`ActionError`, `PlayerRanking`), `server/core/elo.py` (`EloResult` passed as dicts/records or plain values to keep DB decoupled from ELO math)
- Produces:
  - `PlatformDB(db_path: str | Path)`: initializes SQLite (`PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;`, thread-safe via `threading.RLock` + `check_same_thread=False`), creates tables `users`, `sessions`, `ratings`, `matches`, `match_players`, `match_actions` matching Section 8 of the spec, plus methods:
    - `close() -> None`
    - `create_user(username: str, display_name: str, password_hash: str, avatar_color: str) -> dict` (raises `ActionError("USERNAME_TAKEN", ...)` on case-insensitive collision)
    - `get_user_by_username(username: str) -> dict | None`
    - `get_user_by_id(user_id: int) -> dict | None`
    - `create_session(token_hash: str, user_id: int, expires_at: float) -> None`
    - `get_session_user(token_hash: str, now: float) -> dict | None` (deletes expired session if `expires_at <= now`)
    - `delete_session(token_hash: str) -> None`
    - `get_or_init_rating(user_id: int, game_id: str) -> dict` (returns `{user_id, game_id, elo: 1000.0, games_played: 0, wins: 0, draws: 0, losses: 0, peak_elo: 1000.0}`)
    - `get_user_ratings(user_id: int) -> list[dict]`
    - `get_leaderboard(game_id: str, limit: int = 50, offset: int = 0) -> list[dict]` (only users with `games_played > 0`, ordered by `elo DESC, wins DESC, games_played DESC`, with 1-based `position`)
    - `get_user_leaderboard_position(game_id: str, user_id: int) -> int | None`
    - `create_match(match_id: str, room_code: str, game_id: str, is_ranked: bool, seed: int, config: dict, host_user_id: int | None, seats: list[dict], started_at: float) -> None`
    - `append_match_action(match_id: str, seq: int, player_id: str, action: dict, created_at: float) -> None` (also updates `matches.last_activity_at`)
    - `set_temp_bot_active(match_id: str, seat_index: int, active: bool) -> None`
    - `update_match_host(match_id: str, host_user_id: int | None) -> None`
    - `finalize_match(match_id: str, effective_ranked: bool, rankings: list[dict], elo_updates: dict[int, dict], finished_at: float) -> bool` (atomic transaction guarded by `WHERE id = ? AND status = 'in_progress'`; returns `True` only on first finalization, `False` if already finished/abandoned; when `effective_ranked=True`, updates `ratings` + `match_players.elo_before/elo_after/elo_delta`)
    - `abandon_match(match_id: str, finished_at: float) -> bool` (atomic `WHERE id = ? AND status = 'in_progress'`, sets `status = 'abandoned'`)
    - `abandon_stale_in_progress_matches(cutoff_ts: float, now: float) -> list[str]`
    - `list_in_progress_matches() -> list[dict]` (each includes `players` from `match_players` ordered by `seat_index`)
    - `get_match_actions(match_id: str) -> list[dict]` (ordered by `seq ASC`)
    - `list_user_matches(user_id: int, game_id: str | None = None, limit: int = 20, offset: int = 0) -> list[dict]` (finished or abandoned matches for that user, ordered by `finished_at DESC`, with participants & user's `final_rank`, `elo_before`, `elo_after`, `elo_delta`, `is_ranked`, `status`).

- [ ] **Step 1: Write failing DB tests in `tests/test_auth_and_db.py`**

```python
import time
import pytest
from server.core.db import PlatformDB
from server.core.models import ActionError

def test_db_users_case_insensitive_unique_and_sessions(tmp_path):
    db = PlatformDB(tmp_path / "test.db")
    u1 = db.create_user("Alice", "Alice", "hash1", "#d7a64d")
    assert u1["username"] == "Alice"
    with pytest.raises(ActionError) as exc:
        db.create_user("alice", "alice", "hash2", "#d7a64d")
    assert exc.value.code == "USERNAME_TAKEN"
    now = time.time()
    db.create_session("tok_ok", u1["id"], now + 60)
    db.create_session("tok_exp", u1["id"], now - 1)
    assert db.get_session_user("tok_ok", now)["id"] == u1["id"]
    assert db.get_session_user("tok_exp", now) is None
    db.close()

def test_db_match_actions_idempotent_finalize_and_stale_cleanup(tmp_path):
    db = PlatformDB(tmp_path / "test.db")
    u1 = db.create_user("p1user", "P1", "h", "#e63946")
    u2 = db.create_user("p2user", "P2", "h", "#457b9d")
    t0 = 1000.0
    seats = [
        {"seat_index": 0, "player_id": "p1", "user_id": u1["id"], "player_name": "P1", "is_bot": False, "bot_difficulty": "tactical"},
        {"seat_index": 1, "player_id": "p2", "user_id": u2["id"], "player_name": "P2", "is_bot": False, "bot_difficulty": "tactical"},
    ]
    db.create_match("m1", "C4-AAAA", "connect4", True, 42, {"board_size": "classic"}, u1["id"], seats, t0)
    db.append_match_action("m1", 1, "p1", {"type": "drop_disc", "column": 3}, t0 + 1)
    assert len(db.get_match_actions("m1")) == 1
    rankings = [{"player_id": "p1", "rank": 1, "score": 1.0}, {"player_id": "p2", "rank": 2, "score": 0.0}]
    elo_updates = {
        u1["id"]: {"before": 1000.0, "after": 1016.0, "delta": 16.0, "outcome": "win"},
        u2["id"]: {"before": 1000.0, "after": 984.0, "delta": -16.0, "outcome": "loss"},
    }
    assert db.finalize_match("m1", True, rankings, elo_updates, t0 + 10) is True
    assert db.finalize_match("m1", True, rankings, elo_updates, t0 + 11) is False
    lb = db.get_leaderboard("connect4")
    assert [r["username"] for r in lb] == ["p1user", "p2user"]
    assert round(lb[0]["elo"]) == 1016
    assert len(db.list_user_matches(u1["id"], game_id="connect4")) == 1

    db.create_match("m_stale", "C4-BBBB", "connect4", False, 7, {}, u1["id"], seats, t0)
    abandoned = db.abandon_stale_in_progress_matches(cutoff_ts=t0 + 100, now=t0 + 2000)
    assert abandoned == ["m_stale"]
    db.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\pytest.exe tests/test_auth_and_db.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'server.core.db'`

- [ ] **Step 3: Implement `PlatformDB` in `server/core/db.py`**

Implement the schema from Section 8 of the spec (`users`, `sessions`, `ratings`, `matches`, `match_players`, `match_actions`, plus indexes on `sessions(user_id)`, `ratings(game_id, elo DESC)`, `matches(status, game_id)`, `match_players(user_id, match_id)`) and every method listed in `Produces`. Ensure parent directory of `db_path` is created automatically (`Path(db_path).parent.mkdir(parents=True, exist_ok=True)` unless `db_path == ":memory:"`).

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\pytest.exe tests/test_auth_and_db.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```powershell
git add server/core/db.py tests/test_auth_and_db.py
git commit -m "feat(core): add SQLite PlatformDB with users, ratings, matches, and action log"
```

---

### Task 3: Authentication & Session Service (`scrypt` + `HttpOnly` Cookie)

**Files:**
- Create: `server/core/auth.py`
- Modify: `tests/test_auth_and_db.py`

**Interfaces:**
- Consumes: `server/core/db.py` (`PlatformDB`), `server/core/models.py` (`ActionError`)
- Produces:
  - Constants: `SESSION_COOKIE_NAME = "bg_session"`, `SESSION_TTL_SECONDS = 30 * 86400`, `AVATAR_PALETTE: tuple[str, ...]`
  - `hash_password(password: str) -> str` (format `scrypt$<salt_hex>$<hash_hex>`, using `hashlib.scrypt(n=2**14, r=8, p=1, dklen=32)`)
  - `verify_password(password: str, stored_hash: str) -> bool` (`hmac.compare_digest`)
  - `hash_session_token(raw_token: str) -> str` (SHA-256 hex digest)
  - `AuthService(db: PlatformDB)`:
    - `register(username: str, password: str, display_name: str | None = None) -> tuple[dict, str]` (validates username `^[a-zA-Z0-9_-]{3,20}$`, password len `>= 6` and `<= 128`, returns `(public_user, raw_session_token)`)
    - `login(username: str, password: str) -> tuple[dict, str]` (raises `ActionError("INVALID_CREDENTIALS", ...)` on bad user or password)
    - `logout(raw_token: str | None) -> None`
    - `authenticate_token(raw_token: str | None) -> dict | None`
  - FastAPI helpers: `set_session_cookie(response, raw_token)`, `clear_session_cookie(response)`, `public_user_dict(user_row) -> dict` (strips `password_hash`).

- [ ] **Step 1: Add failing auth tests to `tests/test_auth_and_db.py`**

Add tests covering:
- `test_auth_register_login_logout_and_password_hashing`: registers `"Jugador_1"`, verifies `password_hash` is not plaintext and salted uniquely, logs in case-insensitively (`"jugador_1"`), rejects wrong password (`INVALID_CREDENTIALS`), authenticates valid session token, rejects tampered/unknown token, and invalidates token on `logout`.
- `test_auth_validation_rejects_bad_username_and_short_password`: rejects `"ab"`, `"bad name!"`, duplicate `"JUGADOR_1"` (`USERNAME_TAKEN`), and password `"12345"` (`INVALID_PASSWORD`).

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\pytest.exe tests/test_auth_and_db.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'server.core.auth'`

- [ ] **Step 3: Implement `server/core/auth.py`**

Implement password hashing/verification, validation, `AuthService`, and cookie helpers (`HttpOnly`, `SameSite="lax"`, `path="/"`). Never return `password_hash` from `public_user_dict`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\pytest.exe tests/test_auth_and_db.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```powershell
git add server/core/auth.py tests/test_auth_and_db.py
git commit -m "feat(core): add scrypt AuthService and HttpOnly session cookie helpers"
```

---

### Task 4: Generalized 2..N Player ELO Engine

**Files:**
- Create: `server/core/elo.py`
- Test: `tests/test_elo.py`

**Interfaces:**
- Consumes: Python stdlib (`dataclasses`)
- Produces:
  - Constants: `DEFAULT_ELO = 1000.0`, `MIN_ELO = 100.0`, `K_NEW = 32.0`, `K_ESTABLISHED = 20.0`, `K_THRESHOLD_GAMES = 30`
  - `EloEntry(user_id: int, rating: float, games_played: int, rank: int)`
  - `EloUpdate(user_id: int, before: float, after: float, delta: float, outcome: Literal["win", "draw", "loss"])`
  - `k_factor(games_played: int) -> float`
  - `compute_elo_updates(entries: list[EloEntry]) -> dict[int, EloUpdate]` (raises `ValueError` if `len(entries) < 2`; uses exact pairwise formula from Section 5 of spec; `outcome` is `"draw"` if all players share `rank == 1`, `"win"` if `rank == 1` uniquely or tied for 1st with losers below? Clarify strictly: `"draw"` when `len({e.rank for e in entries}) == 1`, `"win"` when `entry.rank == 1` and not all tied, else `"loss"`).

- [ ] **Step 1: Write failing tests in `tests/test_elo.py`**

```python
import pytest
from server.core.elo import DEFAULT_ELO, MIN_ELO, EloEntry, compute_elo_updates

def test_elo_1v1_equal_ratings_win_and_draw():
    res = compute_elo_updates([
        EloEntry(user_id=1, rating=1000.0, games_played=0, rank=1),
        EloEntry(user_id=2, rating=1000.0, games_played=0, rank=2),
    ])
    assert res[1].delta == pytest.approx(16.0, abs=1e-6)
    assert res[2].delta == pytest.approx(-16.0, abs=1e-6)
    assert res[1].outcome == "win" and res[2].outcome == "loss"

    draw = compute_elo_updates([
        EloEntry(user_id=1, rating=1200.0, games_played=5, rank=1),
        EloEntry(user_id=2, rating=1000.0, games_played=5, rank=1),
    ])
    assert draw[1].delta < 0 and draw[2].delta > 0
    assert draw[1].delta + draw[2].delta == pytest.approx(0.0, abs=1e-6)
    assert draw[1].outcome == "draw" and draw[2].outcome == "draw"

def test_elo_4_player_pairwise_ordering_ties_k_factor_and_floor():
    res = compute_elo_updates([
        EloEntry(user_id=1, rating=1000.0, games_played=0, rank=1),
        EloEntry(user_id=2, rating=1000.0, games_played=0, rank=2),
        EloEntry(user_id=3, rating=1000.0, games_played=0, rank=2),
        EloEntry(user_id=4, rating=1000.0, games_played=0, rank=4),
    ])
    assert res[1].delta == pytest.approx(16.0, abs=1e-6)
    assert res[2].delta == pytest.approx(0.0, abs=1e-6)
    assert res[3].delta == pytest.approx(0.0, abs=1e-6)
    assert res[4].delta == pytest.approx(-16.0, abs=1e-6)
    assert sum(u.delta for u in res.values()) == pytest.approx(0.0, abs=1e-6)

    # K drops to 20 at >= 30 games, and rating never drops below MIN_ELO (100.0)
    low = compute_elo_updates([
        EloEntry(user_id=10, rating=1000.0, games_played=30, rank=1),
        EloEntry(user_id=11, rating=105.0, games_played=0, rank=2),
    ])
    assert low[10].delta < 10.0  # K=20 against much weaker opponent
    assert low[11].after >= MIN_ELO
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\pytest.exe tests/test_elo.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'server.core.elo'`

- [ ] **Step 3: Implement `server/core/elo.py`**

Implement `EloEntry`, `EloUpdate`, `k_factor`, and `compute_elo_updates` with `after = max(MIN_ELO, before + raw_delta)` and `delta = after - before` (rounded cleanly or full float stored in DB).

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\pytest.exe tests/test_elo.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```powershell
git add server/core/elo.py tests/test_elo.py
git commit -m "feat(core): add pairwise 2..N player ELO calculation engine"
```

---

### Task 5: Refactor Catán 3D Engine & AI into `server/games/catan/` + `CatanPlugin`

**Files:**
- Create: `server/games/__init__.py`, `server/games/catan/__init__.py`, `server/games/catan/plugin.py`
- Move: `server/engine/*` → `server/games/catan/engine/*` and `server/ai/*` → `server/games/catan/ai/*` (update internal imports from `server.engine.*`/`server.ai.*` to `server.games.catan.engine.*`/`server.games.catan.ai.*`; unify `ActionError` import from `server.core.models` so `CatanGame` and `RoomManager` share one `ActionError` class!)
- Modify: `tests/test_board_topology.py`, `tests/test_longest_road.py`, `tests/test_rules_core.py`, `tests/test_robber_and_dev.py`, `tests/test_trading_and_win.py`, `tests/test_bot_simulation.py` (update imports to `server.games.catan.*`)
- Create: `tests/test_catan_plugin.py`

**Interfaces:**
- Consumes: `server/core/models.py`, `server/core/plugin.py`
- Produces:
  - `server/games/catan/plugin.py`: `CatanPlugin(bot_trade_timeout_sec: float = 12.0)` implementing `GamePlugin` with `id = "catan"`, `code_prefix = "ISLA"`, `min_players = 3`, `max_players = 4`, `default_players = 4`, `config_schema = [board_mode (classic|random), harbor_mode (classic|random)]`, `get_rankings(game)` (winner rank 1; others ordered by `(total_vp DESC, buildings_on_board DESC, resource_total DESC)` with equal ties sharing rank), `get_pending_bot_action(...)` (exact 3 priorities from old `rooms.py`: 7-discard → trade response → active turn), `get_fallback_bot_action(...)` (`{"type": "end_turn"}` when `phase == "MAIN"` and active), `get_scheduled_timeout(game)` (returns `ScheduledTimeout(f"trade:{offer.id}", remaining, offer.proposer_id, {"type": "cancel_trade", "reason": "timeout"})` for open bot trade offers; note: keep `expires_at` passed via action or computed outside `CatanGame` so replay stays deterministic).

- [ ] **Step 1: Move `server/engine/` and `server/ai/` into `server/games/catan/` and update internal + existing test imports**

Use `git mv` for `server/engine` → `server/games/catan/engine` and `server/ai` → `server/games/catan/ai`. Re-export `ActionError` in `server/games/catan/engine/models.py` from `server.core.models` so all existing tests and Core catch the exact same exception class. Update `server/main.py` and `server/rooms.py` imports temporarily only if needed so existing tests keep passing until Task 8 replaces them.

- [ ] **Step 2: Run existing 6 Catan unit test suites to verify zero regressions**

Run: `.\.venv\Scripts\pytest.exe tests/test_board_topology.py tests/test_longest_road.py tests/test_rules_core.py tests/test_robber_and_dev.py tests/test_trading_and_win.py tests/test_bot_simulation.py -v`
Expected: ALL PASS

- [ ] **Step 3: Write failing plugin tests in `tests/test_catan_plugin.py`**

```python
from server.games.catan.plugin import CatanPlugin

def test_catan_plugin_metadata_deterministic_replay_and_rankings():
    plugin = CatanPlugin(bot_trade_timeout_sec=12.0)
    meta = plugin.metadata()
    assert meta.id == "catan" and meta.min_players == 3 and meta.max_players == 4
    cfg = plugin.validate_config({}, max_players=3)
    assert cfg == {"board_mode": "classic", "harbor_mode": "classic"}
    players = [
        {"id": "p1", "name": "A", "is_bot": True, "bot_difficulty": "tactical"},
        {"id": "p2", "name": "B", "is_bot": True, "bot_difficulty": "tactical"},
        {"id": "p3", "name": "C", "is_bot": True, "bot_difficulty": "tactical"},
    ]
    g1 = plugin.create_game(players, cfg, seed=12345)
    bot_ctx = plugin.create_bot_context(seed=12345)
    recorded = []
    for _ in range(120):
        if plugin.is_game_over(g1):
            break
        step = plugin.get_pending_bot_action(g1, lambda _pid: (True, "tactical"), bot_ctx)
        assert step is not None
        pid, act = step
        plugin.execute_action(g1, pid, act)
        recorded.append((pid, act))

    # Replay from seed + recorded actions must yield identical player view
    g2 = plugin.create_game(players, cfg, seed=12345)
    for pid, act in recorded:
        plugin.execute_action(g2, pid, act)
    assert plugin.get_player_view(g1, "p1") == plugin.get_player_view(g2, "p1")

    # Simulate end and check rankings tie-breaker
    g1.phase = "GAME_OVER"
    g1.winner_id = "p2"
    ranks = plugin.get_rankings(g1)
    by_id = {r.player_id: r for r in ranks}
    assert by_id["p2"].rank == 1
    assert len(ranks) == 3
```

- [ ] **Step 4: Run `tests/test_catan_plugin.py` to verify it fails, then implement `server/games/catan/plugin.py`**

Run: `.\.venv\Scripts\pytest.exe tests/test_catan_plugin.py -v` (FAIL)
Implement `CatanPlugin` in `server/games/catan/plugin.py` and re-run.
Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add server/games/ tests/
git commit -m "refactor(catan): move Catan engine/AI into server/games/catan and implement CatanPlugin"
```

---

### Task 6: Conecta 4 Reference Game Plugin (`server/games/connect4/`)

**Files:**
- Create: `server/games/connect4/__init__.py`
- Create: `server/games/connect4/engine.py`
- Create: `server/games/connect4/bot.py`
- Create: `server/games/connect4/plugin.py`
- Test: `tests/test_connect4.py`

**Interfaces:**
- Consumes: `server/core/models.py`, `server/core/plugin.py`
- Produces:
  - `Connect4Game(players: list[dict], board_size: str = "classic", first_player: str = "random", seed: int = 0)`:
    - `classic` → `cols=7, rows=6`; `wide` → `cols=9, rows=6`.
    - Grid indexed `board[row][col]` where `row=0` is top and `row=rows-1` is bottom (`None` or `player_id`).
    - Actions: `drop_disc(player_id, column: int)` and `resign(player_id)` (raises `ActionError` on wrong turn, full/invalid column, or finished game).
    - Tracks `phase` (`"PLAYING"` | `"GAME_OVER"`), `winner_id: str | None`, `is_draw: bool`, `winning_cells: list[list[int]]`, `last_move: dict | None`, `move_count: int`, `events: list[dict]` (`game_started`, `disc_dropped`, `player_resigned`, `game_over`).
    - `get_player_view(viewer_id)` returns full public board + `legal_columns` for active viewer.
  - `Connect4Bot(seed: int = 0)`: `choose_action(game, player_id, difficulty: str) -> dict` (`casual`: takes immediate win, 70 % blocks immediate loss, else center-biased seeded random; `tactical`: alpha-beta minimax depth 5 on 7×6 / depth 4 on 9×6 with center & 2/3-in-a-row heuristic, executing in `< 100 ms`).
  - `Connect4Plugin`: `GamePlugin` with `id = "connect4"`, `code_prefix = "C4"`, `min_players = 2`, `max_players = 2`, `default_players = 2`, `config_schema = [board_size (classic|wide), first_player (random|host)]`, `get_rankings(game)` returning `[rank 1 (score 1.0), rank 2 (score 0.0)]` on win or both `rank 1 (score 0.5)` on draw.

- [ ] **Step 1: Write failing tests in `tests/test_connect4.py`**

```python
import time
import pytest
from server.core.models import ActionError
from server.games.connect4.plugin import Connect4Plugin

def test_connect4_win_draw_resign_and_illegal_moves():
    plugin = Connect4Plugin()
    players = [
        {"id": "p1", "name": "Rojo", "is_bot": False},
        {"id": "p2", "name": "Oro", "is_bot": False},
    ]
    cfg = plugin.validate_config({"board_size": "classic", "first_player": "host"}, max_players=2)
    g = plugin.create_game(players, cfg, seed=1)
    assert g.current_player_id == "p1"
    with pytest.raises(ActionError):
        plugin.execute_action(g, "p2", {"type": "drop_disc", "column": 0})
    # p1 builds vertical 4 in col 0 while p2 drops in col 1
    for step in range(3):
        plugin.execute_action(g, "p1", {"type": "drop_disc", "column": 0})
        plugin.execute_action(g, "p2", {"type": "drop_disc", "column": 1})
    plugin.execute_action(g, "p1", {"type": "drop_disc", "column": 0})
    assert plugin.is_game_over(g)
    assert g.winner_id == "p1" and len(g.winning_cells) == 4
    ranks = {r.player_id: (r.rank, r.score) for r in plugin.get_rankings(g)}
    assert ranks == {"p1": (1, 1.0), "p2": (2, 0.0)}

    # Resign test
    g_res = plugin.create_game(players, cfg, seed=2)
    plugin.execute_action(g_res, "p1", {"type": "resign"})
    assert plugin.is_game_over(g_res) and g_res.winner_id == "p2"

def test_connect4_tactical_bot_blocks_and_is_fast_and_deterministic():
    plugin = Connect4Plugin()
    players = [
        {"id": "p1", "name": "H", "is_bot": False},
        {"id": "p2", "name": "IA", "is_bot": True, "bot_difficulty": "tactical"},
    ]
    cfg = plugin.validate_config({"board_size": "classic", "first_player": "host"}, max_players=2)
    g = plugin.create_game(players, cfg, seed=99)
    # Give p1 3 in a row horizontally on bottom row: cols 0, 1, 2
    for c_p1, c_p2 in [(0, 6), (1, 6), (2, 5)]:
        plugin.execute_action(g, "p1", {"type": "drop_disc", "column": c_p1})
        if c_p1 < 2:
            plugin.execute_action(g, "p2", {"type": "drop_disc", "column": c_p2})
    bot_ctx = plugin.create_bot_context(seed=99)
    t0 = time.perf_counter()
    pid, act = plugin.get_pending_bot_action(g, lambda pid_: (pid_ == "p2", "tactical"), bot_ctx)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert pid == "p2" and act == {"type": "drop_disc", "column": 3}
    assert elapsed_ms < 250.0
```

Also add a test `test_connect4_draw_returns_tied_rank_1` filling a 7×6 board without 4-in-a-row and asserting `g.is_draw is True` and both players receive `rank == 1, score == 0.5`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\pytest.exe tests/test_connect4.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'server.games.connect4'`

- [ ] **Step 3: Implement `engine.py`, `bot.py`, and `plugin.py` under `server/games/connect4/`**

Ensure all randomness uses `random.Random(seed)` exclusively and never touches global `random` or `time`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\pytest.exe tests/test_connect4.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```powershell
git add server/games/connect4/ tests/test_connect4.py
git commit -m "feat(games): add Connect 4 reference GamePlugin with tactical alpha-beta bot"
```

---

### Task 7: Generic `RoomManager`, Event Sourcing, Recovery & Live Lobby Broadcast

**Files:**
- Create: `server/core/rooms.py`
- Test: `tests/test_event_sourcing.py`

**Interfaces:**
- Consumes: `server/core/models.py`, `server/core/plugin.py` (`GameRegistry`, `GamePlugin`), `server/core/db.py` (`PlatformDB`), `server/core/elo.py` (`EloEntry`, `compute_elo_updates`)
- Produces:
  - `Seat(seat_index, player_id, user_id, name, avatar_color, is_bot, bot_difficulty, connected, disconnected_at, temp_bot_takeover)`
  - `Room(code, game_id, mode, visibility, requested_ranked, max_players, default_bot_difficulty, config, host_id, match_id, is_ranked, seed, action_seq, paused, paused_at, seats, game, bot_context, abort_votes: set[str], last_elo_summary: dict | None, ...)`
  - `RoomManager(registry: GameRegistry, db: PlatformDB, disconnect_timeout_sec: float = 60.0, bot_step_delay_sec: float = 0.85, inactivity_ttl_sec: float = 1800.0, reaper_interval_sec: float = 60.0)`:
    - `startup(loop) -> None` (calls `restore_active_matches()` and starts background inactivity reaper task)
    - `shutdown() -> None`
    - `restore_active_matches() -> list[str]` (abandons stale matches `> inactivity_ttl_sec`; replays active matches from `seed + match_actions` into `self.rooms` without re-writing DB; sets humans `connected = False` and does **not** start bot loops until a human connects)
    - `get_user_active_room(user_id: int) -> dict | None`
    - `list_public_rooms(game_id: str) -> list[dict]`
    - `count_active_stats_by_game() -> dict[str, dict]` (`open_public_rooms`, `active_players`)
    - `create_room(user: dict, game_id: str, mode: str, visibility: str, ranked: bool, max_players: int | None, bot_difficulty: str, config: dict) -> dict` (enforces 1-active-room rule: auto-leaves waiting room, raises `ActionError("ACTIVE_MATCH_IN_PROGRESS", ...)` with `extra={"active_room_code": ...}` if in an `in_progress` match)
    - `join_room(user: dict, code: str) -> dict` (idempotent if user already seated in that room; enforces same 1-active-room rule for other rooms)
    - `get_room_summary(code: str) -> dict`
    - `connect_lobby_socket(ws)` / `disconnect_lobby_socket(ws)`
    - `connect_socket(code: str, user: dict, ws)` / `disconnect_socket(room, player_id, ws)`
    - `handle_message(room, player_id, data)` handling Core controls (`configure_room`, `set_seat_bot`, `leave_room` [waiting room + `GAME_OVER`], `start_game`, `rematch` [Solo instant new match; Multiplayer resets `room.game = None` back to waiting room], `pause_room`, `resume_room`, `set_temp_bot` [updates `match_players.temp_bot_active`, does NOT permanently strip Ranked], `abandon_match` [Solo or Casual host], `vote_abort` [unanimous Ranked human abort]) and routing all other messages to `plugin.execute_action`, persisting to `match_actions`, syncing plugin scheduled timeout (`get_scheduled_timeout`), finalizing `GAME_OVER` + atomic ELO (checking `not any(seat.temp_bot_takeover for human seats)`), and stepping bots.

- [ ] **Step 1: Write failing Event Sourcing & Recovery tests in `tests/test_event_sourcing.py`**

```python
import time
import pytest
from server.core.db import PlatformDB
from server.core.plugin import GameRegistry
from server.core.rooms import RoomManager
from server.games.catan.plugin import CatanPlugin
from server.games.connect4.plugin import Connect4Plugin

def _make_registry():
    reg = GameRegistry()
    reg.register(CatanPlugin(bot_trade_timeout_sec=1.0))
    reg.register(Connect4Plugin())
    return reg

@pytest.mark.asyncio
async def test_restore_active_matches_replays_catan_and_connect4_and_abandons_stale(tmp_path):
    db = PlatformDB(tmp_path / "es.db")
    u1 = db.create_user("alice", "Alice", "h", "#e63946")
    u2 = db.create_user("bob", "Bob", "h", "#457b9d")
    reg = _make_registry()

    rm1 = RoomManager(reg, db, inactivity_ttl_sec=60.0, bot_step_delay_sec=0.05)
    c4 = rm1.create_room(u1, "connect4", mode="multiplayer", visibility="public", ranked=True, max_players=2, bot_difficulty="tactical", config={"board_size": "classic", "first_player": "host"})
    code = c4["room_code"]
    rm1.join_room(u2, code)
    room = rm1.rooms[code]
    await rm1.handle_message(room, c4["player_id"], {"type": "start_game"})
    await rm1.handle_message(room, c4["player_id"], {"type": "drop_disc", "column": 3})
    await rm1.handle_message(room, room.seats[1].player_id, {"type": "drop_disc", "column": 4})
    view_before = reg.get("connect4").get_player_view(room.game, c4["player_id"])

    # Also create a Solo Catan match and play 1 setup settlement
    u3 = db.create_user("carol", "Carol", "h", "#2a9d8f")
    cat = rm1.create_room(u3, "catan", mode="solo", visibility="private", ranked=False, max_players=3, bot_difficulty="tactical", config={})
    cat_room = rm1.rooms[cat["room_code"]]
    # Force human's turn or apply first bot/human valid action via plugin
    first_pid = cat_room.game.current_player_id
    first_v = cat_room.game.legal_settlement_vertices(first_pid, setup=True)[0]
    await rm1.handle_message(cat_room, first_pid, {"type": "place_setup_settlement", "vertex_id": first_v})
    catan_view_before = reg.get("catan").get_player_view(cat_room.game, cat["player_id"])

    # Insert an expired match older than TTL
    old_ts = time.time() - 120.0
    db.create_match("m_old", "C4-OLD1", "connect4", False, 1, {}, u1["id"], [
        {"seat_index": 0, "player_id": "p1", "user_id": u1["id"], "player_name": "Alice", "is_bot": False, "bot_difficulty": "tactical"},
        {"seat_index": 1, "player_id": "p2", "user_id": None, "player_name": "Bot", "is_bot": True, "bot_difficulty": "tactical"},
    ], old_ts)
    await rm1.shutdown()

    # Simulate server restart with a brand-new RoomManager pointing at same SQLite DB
    rm2 = RoomManager(reg, db, inactivity_ttl_sec=60.0, bot_step_delay_sec=0.05)
    restored = rm2.restore_active_matches()
    assert code in restored and cat["room_code"] in restored
    assert "C4-OLD1" not in rm2.rooms
    # Restored board state matches exactly and bots are NOT running while 0 humans connected
    assert reg.get("connect4").get_player_view(rm2.rooms[code].game, c4["player_id"]) == view_before
    assert reg.get("catan").get_player_view(rm2.rooms[cat["room_code"]].game, cat["player_id"]) == catan_view_before
    assert rm2.rooms[cat["room_code"]].bot_task is None
    await rm2.shutdown()
    db.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\pytest.exe tests/test_event_sourcing.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'server.core.rooms'`

- [ ] **Step 3: Implement `server/core/rooms.py`**

Implement `Seat`, `Room`, and `RoomManager` strictly game-agnostically (no references to `catan` or `connect4`). Key details:
- Use `ActionError("ACTIVE_MATCH_IN_PROGRESS", ..., extra={"active_room_code": ...})` from `server/core/models.py` for the 1-active-room lock.
- Always check `if not room.has_connected_human(): return` inside `_run_bot_loop` so bots never advance matches when all humans are offline (both solo and restored multiplayer).
- When `plugin.get_scheduled_timeout(room.game)` returns a `ScheduledTimeout`, arm/cancel the generic `room.plugin_timer_task` and adjust remaining delay across `pause_room` / `resume_room`.
- On `is_game_over(room.game)`, compute `effective_ranked = room.is_ranked and not any(s.temp_bot_takeover for s in human_seats)`, compute ELO via `compute_elo_updates`, map each `EloUpdate` to `{"before": u.before, "after": u.after, "delta": u.delta, "outcome": u.outcome}`, call `db.finalize_match(...)`, attach `room.last_elo_summary`, and broadcast with the final snapshot.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\pytest.exe tests/test_event_sourcing.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add server/core/rooms.py tests/test_event_sourcing.py
git commit -m "feat(core): add game-agnostic RoomManager with event sourcing, recovery, and live lobby"
```

---

### Task 8: Platform REST & WebSocket Routes + App Assembly (`server/main.py`)

**Files:**
- Create: `server/core/routes.py`
- Modify: `server/main.py` (assemble `PlatformDB`, `AuthService`, `GameRegistry` with `CatanPlugin`, `Connect4Plugin`, and `coming_soon` catalog cards like Ajedrez & Carcassonne, `RoomManager`, mount `routes.py`, SPA fallback routes for `/games/{game_id}`, `/rooms/{code}`, `/profile`)
- Modify: `run.py` (update banner text to Platform title + support `PLATFORM_HOST`/`PLATFORM_PORT` alongside legacy `CATAN_HOST`/`CATAN_PORT`)
- Delete: `server/rooms.py` (replaced by `server/core/rooms.py`)
- Modify: `tests/test_multiplayer_ws.py` (comprehensive authenticated REST + WS platform test suite)

**Interfaces:**
- Consumes: `PlatformDB`, `AuthService`, `GameRegistry`, `RoomManager`, `CatanPlugin`, `Connect4Plugin`
- Produces:
  - `server/main.py`: `create_app(db_path: str | Path | None = None, disconnect_timeout_sec: float = 60.0, bot_step_delay_sec: float = 0.85, bot_trade_timeout_sec: float = 12.0, inactivity_ttl_sec: float = 1800.0) -> FastAPI`
  - REST endpoints per Section 9 of spec:
    - `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`
    - `GET /api/users/{username}/profile`
    - `GET /api/games`, `GET /api/games/{game_id}/rooms`, `GET /api/games/{game_id}/leaderboard`, `GET /api/games/{game_id}/my-matches`, `POST /api/games/{game_id}/rooms`, `GET /api/games/catan/preview-board`
    - `GET /api/rooms/{code}`, `POST /api/rooms/{code}/join`, `GET /api/server-info`
  - WebSocket endpoints:
    - `WS /ws/lobby` (cookie auth; closes `4401` if unauthenticated; pushes initial public rooms + live updates)
    - `WS /ws/rooms/{code}` (cookie auth; closes `4401` if unauthenticated, `4004` if room missing, `4003` if user not seated)

- [ ] **Step 1: Write failing full-stack API + WS tests in `tests/test_multiplayer_ws.py`**

Write tests covering all critical flows and Review Focus #1, #3, #4:
1. `test_auth_cookies_unauthorized_rejection_and_catalog`: unauthenticated `GET /api/auth/me` → `401`; unauthenticated `WS /ws/lobby` closes `4401`; register/login sets `bg_session`; `GET /api/games` lists `catan` (`available`), `connect4` (`available`), and `coming_soon` games.
2. `test_catan_redacted_hands_reconnect_and_temp_bot_ranked_rules`: 3 registered users play Ranked Catan (`mode="multiplayer"`, `ranked=True`); verifies strict hand redaction, reconnect snapshot (`events == []`), host failover after timeout; verifies **Case A**: user disconnects → host enables `set_temp_bot` → user reconnects before `GAME_OVER` → match finishes Ranked and updates ELO; **Case B**: user disconnects → host enables `set_temp_bot` → match finishes while still under temp bot → match downgrades to `is_ranked == False` with 0 ELO change.
3. `test_connect4_ranked_elo_leaderboard_history_and_post_game_rematch`: 2 users via live `WS /ws/lobby` observe public Connect 4 room appear, join, finish Ranked game → ELO updates applied once (idempotent), `GET /api/games/connect4/leaderboard` and `GET /api/games/connect4/my-matches` reflect exact ratings and `elo_delta`; `rematch` in multiplayer returns room to waiting state (`game is None`); `leave_room` in `GAME_OVER` releases seat cleanly.
4. `test_single_active_room_lock_and_abort_rules`: user in unstarted waiting room auto-leaves when creating another room; user in `in_progress` match gets `409 ACTIVE_MATCH_IN_PROGRESS` with `active_room_code` when trying to create/join another room; Solo `abandon_match` frees user immediately; Ranked `vote_abort` requires unanimous human votes (1 of 2 does NOT abort; 2 of 2 marks `abandoned` with 0 ELO change).

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\pytest.exe tests/test_multiplayer_ws.py -v`
Expected: FAIL (new routes / `db_path` parameter missing)

- [ ] **Step 3: Implement `server/core/routes.py`, update `server/main.py` & `run.py`, and remove legacy `server/rooms.py`**

Implement all REST and WS routes in `server/core/routes.py`, register `CatanPlugin`, `Connect4Plugin`, and 2 `"coming_soon"` catalog cards (`chess` — Ajedrez, `carcassonne` — Carcassonne) in `server/main.py`, configure `create_app(..., db_path=...)` defaulting to `BASE_DIR / "data" / "platform.db"`, wire `lifespan` to call `room_manager.startup(loop)` and `shutdown()`, and add SPA fallback routes serving `static/index.html` for `/`, `/games/{game_id}`, `/rooms/{code}`, `/profile`.

- [ ] **Step 4: Run all backend tests to verify everything passes**

Run: `.\.venv\Scripts\pytest.exe tests/ --ignore=tests/test_e2e_browser.py -v`
Expected: ALL PASS

- [ ] **Step 5: Commit**

```powershell
git rm server/rooms.py
git add server/core/routes.py server/main.py run.py tests/test_multiplayer_ws.py
git commit -m "feat(core): wire REST/WS platform API, auth routes, ELO leaderboards, and multi-game app"
```

---

### Task 9: Frontend Platform Shell SPA (`static/index.html`, `static/css/platform.css`, `static/platform/*`)

**Files:**
- Modify: `static/index.html` (Platform Shell root `#platform-root`, `#game-mount`, `#toast-root`, keeping Three.js `importmap` and loading `/static/platform/app.js`)
- Create: `static/css/platform.css` (dark/gold artisanal platform theme: Auth screen, Topbar, Active-match banner, Catalog grid + "Próximamente" cards, Game Hub tabs, Live public rooms table, Waiting Room with dynamic config form + Ranked/Casual badge, Leaderboard table, Profile/History cards)
- Create: `static/platform/api.js` (REST wrapper with JSON error extraction & 401 callback)
- Create: `static/platform/registry.js` (`FRONTEND_GAMES` map with dynamic `import()` loaders for `catan` and `connect4`)
- Create: `static/platform/roomClient.js` (generic `RoomClient` WS manager for `/ws/rooms/{code}` with exponential backoff reconnect + `LobbyClient` for `/ws/lobby`)
- Create: `static/platform/ui/AuthUI.js` (Login + Register tabs, invite room banner when `?room=CODE` or `/rooms/CODE` is present)
- Create: `static/platform/ui/CatalogUI.js` (Topbar, Active Match resume banner, playable game cards showing live rooms count & user ELO, "Próximamente" cards)
- Create: `static/platform/ui/GameHubUI.js` (Shared 3-tab Game Hub: **Salas** [live public list + join by code + create modal for Public/Private/Ranked/Solo] | **Leaderboard** | **Mi historial**)
- Create: `static/platform/ui/WaitingRoomUI.js` (Shared waiting room: seat slots with colors/avatars/connected badges, add/remove bots, dynamic controls rendered from `game.config_schema`, Ranked/Casual live badge, shareable LAN invite URL + copy button, host Start / Leave)
- Create: `static/platform/ui/ProfileUI.js` (User stats per game + recent match history across games)
- Create: `static/platform/app.js` (SPA controller routing `/`, `/games/:id`, `/rooms/:code`, `/profile`, managing auth state, `RoomClient`, `LobbyClient`, and `adapter.mount / onState / unmount` lifecycle)
- Test: `tests/test_static_shell.py`

**Interfaces:**
- Consumes: REST & WS API from Task 8; Frontend adapter contract from Section 7.2 (`createGameAdapter()` → `{ mount(containerEl, context), onState(room, game, events, eloSummary), unmount() }`)
- Produces:
  - Standard `data-testid` hooks for E2E reliability: `auth-username`, `auth-password`, `btn-auth-submit`, `tab-register`, `tab-login`, `game-card-catan`, `game-card-connect4`, `btn-play-solo`, `btn-create-room`, `btn-join-code`, `btn-start-game`, `btn-leave-waiting`, `tab-leaderboard`, `tab-history`, `banner-active-match`, `btn-resume-match`, `btn-logout`.

- [ ] **Step 1: Write failing static shell & SPA route test in `tests/test_static_shell.py`**

```python
from fastapi.testclient import TestClient
from server.main import create_app

def test_spa_routes_and_platform_assets_serve_ok(tmp_path):
    app = create_app(db_path=tmp_path / "ui.db")
    with TestClient(app) as client:
        for path in ("/", "/games/catan", "/games/connect4", "/rooms/ISLA-ABCD", "/profile"):
            r = client.get(path)
            assert r.status_code == 200
            assert 'id="platform-root"' in r.text
            assert '/static/platform/app.js' in r.text
        for asset in (
            "/static/css/platform.css",
            "/static/platform/app.js",
            "/static/platform/api.js",
            "/static/platform/registry.js",
            "/static/platform/roomClient.js",
            "/static/platform/ui/AuthUI.js",
            "/static/platform/ui/CatalogUI.js",
            "/static/platform/ui/GameHubUI.js",
            "/static/platform/ui/WaitingRoomUI.js",
            "/static/platform/ui/ProfileUI.js",
        ):
            r = client.get(asset)
            assert r.status_code == 200, f"Missing {asset}"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\pytest.exe tests/test_static_shell.py -v`
Expected: FAIL (new assets and `#platform-root` not yet created)

- [ ] **Step 3: Implement `static/index.html`, `static/css/platform.css`, and `static/platform/*`**

Keep every UI view cleanly decoupled from specific games: `WaitingRoomUI` renders plugin options purely from `metadata.config_schema`, displays live Ranked/Casual status (Ranked iff `requested_ranked && all occupied seats are humans && no bots`), and `app.js` unmounts any active game adapter whenever transitioning back to Waiting Room (e.g., multiplayer `rematch`), Hub, Catalog, or Login.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\pytest.exe tests/test_static_shell.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add static/index.html static/css/platform.css static/platform/ tests/test_static_shell.py
git commit -m "feat(ui): add Platform Shell SPA with Auth, Catalog, live GameHub, WaitingRoom, Leaderboard, and Profile"
```

---

### Task 10: Frontend Game Adapters — Catán 3D (`dispose()` + `adapter.js`) & Conecta 4 (`adapter.js`)

**Files:**
- Move/Create Catán frontend under `static/games/catan/`:
  - Move `static/js/audio.js` → `static/games/catan/audio.js`
  - Move `static/js/scene/*` → `static/games/catan/scene/*`
  - Move `static/js/ui/HudUI.js` → `static/games/catan/ui/HudUI.js`
  - Move `static/js/ui/ModalsUI.js` → `static/games/catan/ui/ModalsUI.js`
  - Create `static/games/catan/adapter.js` (replaces `static/js/main.js` for gameplay inside `#game-mount`)
  - Delete obsolete `static/js/main.js` and `static/js/ui/LobbyUI.js`
- Modify `static/games/catan/scene/CatanScene.js`: store bound event listener references (`this._boundResize`, `this._boundPointerDown`, `this._boundPointerMove`, `this._boundPointerUp`, `this._boundPointerLeave`) and add `dispose()` to cancel `this._raf`, remove all listeners, dispose `controls`, `composer`, `renderer`, geometries, materials, and textures.
- Modify `static/games/catan/ui/HudUI.js` & `static/games/catan/ui/ModalsUI.js`:
  - Scope DOM queries to the mounted container root (so mounting/unmounting cleanly re-initializes without stale element refs) and clear `this._tradeTimerInterval` on `dispose()`.
  - Update `openVictory(room, game, selfId, eloSummary)` to show per-player ELO delta (`1000 → 1016 (+16)`) when Ranked or badge *"Partida Casual (sin cambio de ELO)"*.
  - Update `openConfirmLeave(room, selfId, callbacks)` to support: **"Seguir jugando"**, **"Salir temporalmente"** (disconnect & return to Hub while match remains active), and **"Abandonar partida"** (Solo / Casual host → `abandon_match`) OR **"Votar cancelar partida"** (Ranked → `vote_abort`, showing current `abort_votes` count).
  - Add Ranked abort-vote banner/status in HUD when a Ranked opponent has requested cancellation.
- Modify `static/css/styles.css`: ensure global body/canvas rules only apply when `.catan-view` is active so Platform Shell and Conecta 4 scroll and style cleanly.
- Create `static/games/connect4/adapter.js` & `static/games/connect4/connect4.css`: complete interactive 2D Connect 4 view (column click/hover preview, disc drop animation, winning 4-cell highlight, turn indicator, Resign button, Host Pause/Temp-Bot controls, two-choice Exit / Ranked Abort Vote, Victory/Draw overlay with ELO delta + Rematch / Volver al Hub).
- Modify `tests/test_static_shell.py`: verify both game adapter modules and CSS assets serve `200 OK`.

**Interfaces:**
- Consumes: `context` from `static/platform/app.js` (`gameId`, `roomCode`, `playerId`, `currentUser`, `sendAction`, `sendRoomControl`, `leaveMatch` [disconnects socket without abandoning and navigates back to Game Hub], `toast`)
- Produces:
  - `static/games/catan/adapter.js`: `export function createGameAdapter()` returning `{ mount, onState, unmount }`
  - `static/games/connect4/adapter.js`: `export function createGameAdapter()` returning `{ mount, onState, unmount }`

- [ ] **Step 1: Add failing game-adapter asset checks to `tests/test_static_shell.py`**

Add assertions checking `200 OK` for `/static/games/catan/adapter.js`, `/static/games/catan/scene/CatanScene.js`, `/static/games/connect4/adapter.js`, `/static/games/connect4/connect4.css`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\pytest.exe tests/test_static_shell.py -v`
Expected: FAIL (adapter files missing)

- [ ] **Step 3: Move Catán client files into `static/games/catan/`, add `CatanScene.dispose()`, implement Catán `adapter.js` and Conecta 4 `adapter.js` + `connect4.css`**

Ensure `CatanScene.dispose()` traverses `this.scene` to dispose geometries/materials/textures, cancels `requestAnimationFrame`, removes `window`/`canvas` listeners, and calls `this.controls.dispose()`, `this.composer.dispose()`, `this.renderer.dispose()`. Scope `styles.css` so Platform Shell pages scroll vertically cleanly without `overflow: hidden` blocking the Catalog or Leaderboard.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\pytest.exe tests/test_static_shell.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add static/ tests/test_static_shell.py
git commit -m "feat(games-ui): migrate Catan 3D to disposable GameAdapter and add Connect 4 frontend"
```

---

### Task 11: Full End-to-End Playwright Verification & Extensibility Guide (`README.md`)

**Files:**
- Modify: `tests/test_e2e_browser.py`
- Modify: `README.md`

**Interfaces:**
- Consumes: Complete running FastAPI + SQLite + Platform Shell + Catán 3D + Conecta 4 stack
- Produces:
  - Playwright E2E suite covering all user journeys + Review Focus #5 (WebGL mount/unmount across games with zero console/page errors)
  - Updated `README.md` with platform architecture overview, launch/test instructions, and the step-by-step **"Cómo añadir un nuevo juego a la plataforma"** developer guide (backend `GamePlugin`, frontend adapter, determinism/Event Sourcing rules, private view redaction, rankings/ELO, timers, `unmount()` cleanup, and testing checklist).

- [ ] **Step 1: Rewrite `tests/test_e2e_browser.py` for the full multi-game platform**

Implement 3 focused Playwright tests against a `tmp_path` SQLite live server:
1. `test_e2e_auth_catalog_catan_3d_mount_unmount_and_active_match_resume`:
   - Registers a user, verifies Catalog displays Catán 3D, Conecta 4, and "Próximamente" cards.
   - Opens Catán 3D Hub → starts Solo match → verifies WebGL `<canvas>` renders, places initial settlement/road, leaves **temporarily** → verifies Home displays `[data-testid="banner-active-match"]` and trying to open Conecta 4 Solo shows active-match block → clicks Resume → returns to exact Catán board → clicks **Abandonar partida** → verifies Catán unmounts cleanly (`#game-mount` empty) → enters Conecta 4 Solo, drops a disc, abandons → re-enters Catán 3D Solo cleanly with **0 console errors and 0 page errors**.
2. `test_e2e_connect4_ranked_multiplayer_live_lobby_elo_leaderboard_and_rematch`:
   - Two isolated browser contexts register `alice` and `bob`.
   - `bob` opens Conecta 4 Hub (subscribed to `/ws/lobby`). `alice` creates a public Ranked Conecta 4 room (`first_player: "host"`).
   - `bob` sees `alice`'s room appear live without manual reload, clicks Join, `alice` clicks Start.
   - Both play alternating columns until `alice` wins 4-in-a-row → victory overlay shows `±Δ` ELO for both.
   - `alice` clicks Rematch → both return cleanly to Waiting Room (`WaitingRoomUI`). Both click Leave → visit **Leaderboard** and **Mi historial** and verify `alice` ranks #1 with ELO `> 1000` and `bob` ranks #2 with ELO `< 1000`.
3. `test_e2e_direct_invite_link_redirects_after_login`:
   - User A creates a private room and copies its `/?room=CODE` URL.
   - Unauthenticated Browser B opens `/?room=CODE` → sees invite banner on Login/Register screen → registers `charlie` → lands automatically inside User A's Waiting Room.

- [ ] **Step 2: Run full test suite (all unit + WS + Playwright E2E tests)**

Run: `.\.venv\Scripts\pytest.exe tests/ -v`
Expected: ALL PASS with 0 failures and 0 browser console/page errors

- [ ] **Step 3: Update `README.md` with platform docs and step-by-step new-game guide**

Document:
- Architecture overview (`server/core/` + `server/games/<id>/`, `static/platform/` + `static/games/<id>/`)
- Quickstart (`run.py`, LAN Wi-Fi URL, SQLite location `data/platform.db`, `pytest`)
- Complete step-by-step **"Cómo añadir un nuevo juego a la plataforma"** tutorial with concrete checklist of required backend methods, frontend adapter contract, determinism rules for Event Sourcing, private view redaction, ELO ranking ties, optional timers, WebGL/DOM cleanup on `unmount()`, and test template.

- [ ] **Step 4: Re-run full pytest suite after final edits**

Run: `.\.venv\Scripts\pytest.exe tests/ -v`
Expected: ALL PASS

- [ ] **Step 5: Commit**

```powershell
git add tests/test_e2e_browser.py README.md
git commit -m "test(e2e): verify full multi-game platform and add new-game developer guide to README"
```
