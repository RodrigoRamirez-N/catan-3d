"""SQLite persistence layer for users, sessions, ratings, matches, and action logs."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from server.core.models import ActionError

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    avatar_color TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS ratings (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    game_id TEXT NOT NULL,
    elo REAL NOT NULL DEFAULT 1000.0,
    games_played INTEGER NOT NULL DEFAULT 0,
    wins INTEGER NOT NULL DEFAULT 0,
    draws INTEGER NOT NULL DEFAULT 0,
    losses INTEGER NOT NULL DEFAULT 0,
    peak_elo REAL NOT NULL DEFAULT 1000.0,
    updated_at REAL NOT NULL,
    PRIMARY KEY (user_id, game_id)
);

CREATE TABLE IF NOT EXISTS matches (
    id TEXT PRIMARY KEY,
    room_code TEXT NOT NULL,
    game_id TEXT NOT NULL,
    status TEXT NOT NULL,
    is_ranked INTEGER NOT NULL,
    seed INTEGER NOT NULL,
    config_json TEXT NOT NULL,
    host_user_id INTEGER REFERENCES users(id),
    started_at REAL NOT NULL,
    last_activity_at REAL NOT NULL,
    finished_at REAL
);

CREATE TABLE IF NOT EXISTS match_players (
    match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    seat_index INTEGER NOT NULL,
    player_id TEXT NOT NULL,
    user_id INTEGER REFERENCES users(id),
    player_name TEXT NOT NULL,
    is_bot INTEGER NOT NULL DEFAULT 0,
    bot_difficulty TEXT NOT NULL DEFAULT 'tactical',
    temp_bot_active INTEGER NOT NULL DEFAULT 0,
    final_rank INTEGER,
    final_score REAL,
    elo_before REAL,
    elo_after REAL,
    elo_delta REAL,
    PRIMARY KEY (match_id, seat_index)
);

CREATE TABLE IF NOT EXISTS match_actions (
    match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    player_id TEXT NOT NULL,
    action_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (match_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_ratings_game_elo ON ratings(game_id, elo DESC);
CREATE INDEX IF NOT EXISTS idx_matches_status_game ON matches(status, game_id);
CREATE INDEX IF NOT EXISTS idx_match_players_user_match ON match_players(user_id, match_id);
"""


def _row_to_user(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "username": row["username"],
        "display_name": row["display_name"],
        "password_hash": row["password_hash"],
        "avatar_color": row["avatar_color"],
        "created_at": float(row["created_at"]),
    }


def _row_to_rating(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "user_id": int(row["user_id"]),
        "game_id": row["game_id"],
        "elo": float(row["elo"]),
        "games_played": int(row["games_played"]),
        "wins": int(row["wins"]),
        "draws": int(row["draws"]),
        "losses": int(row["losses"]),
        "peak_elo": float(row["peak_elo"]),
        "updated_at": float(row["updated_at"]),
    }


def _as_mapping(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        return item
    if hasattr(item, "to_dict"):
        return item.to_dict()
    return vars(item)


class PlatformDB:
    """Thread-safe SQLite repository for platform accounts, ratings, and matches."""

    def __init__(self, db_path: str | Path) -> None:
        path_str = str(db_path)
        is_memory = path_str == ":memory:"
        if not is_memory:
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path_str, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._closed = False

        with self._lock:
            if not is_memory:
                self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.executescript(_SCHEMA_SQL)

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            if not self._closed:
                self._conn.close()
                self._closed = True

    def create_user(
        self,
        username: str,
        display_name: str,
        password_hash: str,
        avatar_color: str,
    ) -> dict[str, Any]:
        """Create a user or raise ActionError('USERNAME_TAKEN') on collision."""
        now = time.time()
        with self._lock:
            try:
                with self._conn:
                    cur = self._conn.execute(
                        """
                        INSERT INTO users (username, display_name, password_hash, avatar_color, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (username, display_name, password_hash, avatar_color, now),
                    )
                    user_id = int(cur.lastrowid)
            except sqlite3.IntegrityError as exc:
                raise ActionError("USERNAME_TAKEN", f"El usuario '{username}' ya existe.") from exc

            row = self._conn.execute(
                "SELECT id, username, display_name, password_hash, avatar_color, created_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            return _row_to_user(row)

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        """Fetch a user by case-insensitive username."""
        with self._lock:
            row = self._conn.execute(
                "SELECT id, username, display_name, password_hash, avatar_color, created_at FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            return _row_to_user(row) if row is not None else None

    def get_user_by_id(self, user_id: int) -> dict[str, Any] | None:
        """Fetch a user by primary key."""
        with self._lock:
            row = self._conn.execute(
                "SELECT id, username, display_name, password_hash, avatar_color, created_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            return _row_to_user(row) if row is not None else None

    def create_session(self, token_hash: str, user_id: int, expires_at: float) -> None:
        """Persist a hashed session token for a user."""
        now = time.time()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO sessions (token_hash, user_id, created_at, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (token_hash, user_id, now, expires_at),
            )

    def get_session_user(self, token_hash: str, now: float) -> dict[str, Any] | None:
        """Return the session's user if valid, deleting expired sessions automatically."""
        with self._lock:
            row = self._conn.execute(
                "SELECT user_id, expires_at FROM sessions WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            if float(row["expires_at"]) <= now:
                with self._conn:
                    self._conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
                return None
            return self.get_user_by_id(int(row["user_id"]))

    def delete_session(self, token_hash: str) -> None:
        """Revoke a session by its hashed token."""
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def get_or_init_rating(self, user_id: int, game_id: str) -> dict[str, Any]:
        """Return a user's rating for a game, initializing at 1000.0 if absent."""
        now = time.time()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO ratings (
                    user_id, game_id, elo, games_played, wins, draws, losses, peak_elo, updated_at
                ) VALUES (?, ?, 1000.0, 0, 0, 0, 0, 1000.0, ?)
                """,
                (user_id, game_id, now),
            )
            row = self._conn.execute(
                """
                SELECT user_id, game_id, elo, games_played, wins, draws, losses, peak_elo, updated_at
                FROM ratings
                WHERE user_id = ? AND game_id = ?
                """,
                (user_id, game_id),
            ).fetchone()
            return _row_to_rating(row)

    def get_user_ratings(self, user_id: int) -> list[dict[str, Any]]:
        """List all rating records for a user."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT user_id, game_id, elo, games_played, wins, draws, losses, peak_elo, updated_at
                FROM ratings
                WHERE user_id = ?
                ORDER BY game_id ASC
                """,
                (user_id,),
            ).fetchall()
            return [_row_to_rating(row) for row in rows]

    def get_leaderboard(self, game_id: str, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        """Return ranked players with at least one ranked game for the given game."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT
                    r.user_id,
                    u.username,
                    u.display_name,
                    u.avatar_color,
                    r.game_id,
                    r.elo,
                    r.games_played,
                    r.wins,
                    r.draws,
                    r.losses,
                    r.peak_elo
                FROM ratings r
                JOIN users u ON u.id = r.user_id
                WHERE r.game_id = ? AND r.games_played > 0
                ORDER BY r.elo DESC, r.wins DESC, r.games_played DESC, u.id ASC
                LIMIT ? OFFSET ?
                """,
                (game_id, limit, offset),
            ).fetchall()
            return [
                {
                    "position": offset + idx + 1,
                    "user_id": int(row["user_id"]),
                    "username": row["username"],
                    "display_name": row["display_name"],
                    "avatar_color": row["avatar_color"],
                    "game_id": row["game_id"],
                    "elo": float(row["elo"]),
                    "games_played": int(row["games_played"]),
                    "wins": int(row["wins"]),
                    "draws": int(row["draws"]),
                    "losses": int(row["losses"]),
                    "peak_elo": float(row["peak_elo"]),
                }
                for idx, row in enumerate(rows)
            ]

    def get_user_leaderboard_position(self, game_id: str, user_id: int) -> int | None:
        """Return a user's 1-based position on a game's leaderboard, or None if unranked."""
        with self._lock:
            row = self._conn.execute(
                """
                WITH ranked AS (
                    SELECT
                        user_id,
                        ROW_NUMBER() OVER (
                            ORDER BY elo DESC, wins DESC, games_played DESC, user_id ASC
                        ) AS position
                    FROM ratings
                    WHERE game_id = ? AND games_played > 0
                )
                SELECT position FROM ranked WHERE user_id = ?
                """,
                (game_id, user_id),
            ).fetchone()
            return int(row["position"]) if row is not None else None

    def create_match(
        self,
        match_id: str,
        room_code: str,
        game_id: str,
        is_ranked: bool,
        seed: int,
        config: dict[str, Any],
        host_user_id: int | None,
        seats: list[dict[str, Any]],
        started_at: float,
    ) -> None:
        """Insert a new in-progress match and its seats atomically."""
        config_json = json.dumps(config, separators=(",", ":"), sort_keys=True)
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO matches (
                    id, room_code, game_id, status, is_ranked, seed,
                    config_json, host_user_id, started_at, last_activity_at, finished_at
                ) VALUES (?, ?, ?, 'in_progress', ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    match_id,
                    room_code,
                    game_id,
                    1 if is_ranked else 0,
                    seed,
                    config_json,
                    host_user_id,
                    started_at,
                    started_at,
                ),
            )
            self._conn.executemany(
                """
                INSERT INTO match_players (
                    match_id, seat_index, player_id, user_id, player_name,
                    is_bot, bot_difficulty, temp_bot_active
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        match_id,
                        int(seat["seat_index"]),
                        seat["player_id"],
                        seat.get("user_id"),
                        seat["player_name"],
                        1 if seat.get("is_bot", False) else 0,
                        seat.get("bot_difficulty", "tactical"),
                        1 if seat.get("temp_bot_active", False) else 0,
                    )
                    for seat in seats
                ],
            )

    def append_match_action(
        self,
        match_id: str,
        seq: int,
        player_id: str,
        action: dict[str, Any],
        created_at: float,
    ) -> None:
        """Append a validated action to the match log and bump last_activity_at."""
        action_json = json.dumps(action, separators=(",", ":"), sort_keys=True)
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO match_actions (match_id, seq, player_id, action_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (match_id, seq, player_id, action_json, created_at),
            )
            self._conn.execute(
                "UPDATE matches SET last_activity_at = ? WHERE id = ?",
                (created_at, match_id),
            )

    def set_temp_bot_active(self, match_id: str, seat_index: int, active: bool) -> None:
        """Persist whether a human seat currently has temporary bot takeover enabled."""
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE match_players
                SET temp_bot_active = ?
                WHERE match_id = ? AND seat_index = ?
                """,
                (1 if active else 0, match_id, seat_index),
            )

    def update_match_host(self, match_id: str, host_user_id: int | None) -> None:
        """Update the persisted host_user_id after host failover."""
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE matches SET host_user_id = ? WHERE id = ?",
                (host_user_id, match_id),
            )

    def finalize_match(
        self,
        match_id: str,
        effective_ranked: bool,
        rankings: list[Any],
        elo_updates: dict[int, Any],
        finished_at: float,
    ) -> bool:
        """Atomically finalize an in-progress match, saving rankings and optional ELO updates."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE matches
                SET status = 'finished', is_ranked = ?, finished_at = ?, last_activity_at = ?
                WHERE id = ? AND status = 'in_progress'
                """,
                (1 if effective_ranked else 0, finished_at, finished_at, match_id),
            )
            if cur.rowcount != 1:
                return False

            match_row = self._conn.execute(
                "SELECT game_id FROM matches WHERE id = ?",
                (match_id,),
            ).fetchone()
            game_id = match_row["game_id"]

            for ranking in rankings:
                r = _as_mapping(ranking)
                self._conn.execute(
                    """
                    UPDATE match_players
                    SET final_rank = ?, final_score = ?
                    WHERE match_id = ? AND player_id = ?
                    """,
                    (int(r["rank"]), float(r["score"]), match_id, r["player_id"]),
                )

            if effective_ranked:
                for user_id, update in elo_updates.items():
                    u = _as_mapping(update)
                    before = float(u["before"])
                    after = float(u["after"])
                    delta = float(u["delta"])
                    outcome = u["outcome"]
                    win_inc = 1 if outcome == "win" else 0
                    draw_inc = 1 if outcome == "draw" else 0
                    loss_inc = 1 if outcome == "loss" else 0

                    self._conn.execute(
                        """
                        UPDATE match_players
                        SET elo_before = ?, elo_after = ?, elo_delta = ?
                        WHERE match_id = ? AND user_id = ?
                        """,
                        (before, after, delta, match_id, int(user_id)),
                    )
                    self._conn.execute(
                        """
                        INSERT INTO ratings (
                            user_id, game_id, elo, games_played, wins, draws, losses, peak_elo, updated_at
                        ) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)
                        ON CONFLICT(user_id, game_id) DO UPDATE SET
                            elo = excluded.elo,
                            games_played = ratings.games_played + 1,
                            wins = ratings.wins + excluded.wins,
                            draws = ratings.draws + excluded.draws,
                            losses = ratings.losses + excluded.losses,
                            peak_elo = MAX(ratings.peak_elo, excluded.elo),
                            updated_at = excluded.updated_at
                        """,
                        (
                            int(user_id),
                            game_id,
                            after,
                            win_inc,
                            draw_inc,
                            loss_inc,
                            max(before, after),
                            finished_at,
                        ),
                    )
            return True

    def abandon_match(self, match_id: str, finished_at: float) -> bool:
        """Atomically mark an in-progress match as abandoned without touching ratings."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE matches
                SET status = 'abandoned', finished_at = ?
                WHERE id = ? AND status = 'in_progress'
                """,
                (finished_at, match_id),
            )
            return cur.rowcount == 1

    def abandon_stale_in_progress_matches(self, cutoff_ts: float, now: float) -> list[str]:
        """Abandon all in-progress matches whose last_activity_at <= cutoff_ts."""
        with self._lock, self._conn:
            rows = self._conn.execute(
                """
                SELECT id
                FROM matches
                WHERE status = 'in_progress' AND last_activity_at <= ?
                ORDER BY started_at ASC
                """,
                (cutoff_ts,),
            ).fetchall()
            if not rows:
                return []
            match_ids = [row["id"] for row in rows]
            self._conn.execute(
                """
                UPDATE matches
                SET status = 'abandoned', finished_at = ?
                WHERE status = 'in_progress' AND last_activity_at <= ?
                """,
                (now, cutoff_ts),
            )
            return match_ids

    def _fetch_players_by_match(self, match_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        if not match_ids:
            return {}
        placeholders = ",".join("?" for _ in match_ids)
        rows = self._conn.execute(
            f"""
            SELECT
                mp.match_id,
                mp.seat_index,
                mp.player_id,
                mp.user_id,
                mp.player_name,
                mp.is_bot,
                mp.bot_difficulty,
                mp.temp_bot_active,
                mp.final_rank,
                mp.final_score,
                mp.elo_before,
                mp.elo_after,
                mp.elo_delta,
                u.username AS username,
                u.avatar_color AS avatar_color
            FROM match_players mp
            LEFT JOIN users u ON u.id = mp.user_id
            WHERE mp.match_id IN ({placeholders})
            ORDER BY mp.match_id ASC, mp.seat_index ASC
            """,
            match_ids,
        ).fetchall()
        grouped: dict[str, list[dict[str, Any]]] = {mid: [] for mid in match_ids}
        for row in rows:
            grouped[row["match_id"]].append(
                {
                    "seat_index": int(row["seat_index"]),
                    "player_id": row["player_id"],
                    "user_id": int(row["user_id"]) if row["user_id"] is not None else None,
                    "username": row["username"],
                    "avatar_color": row["avatar_color"],
                    "player_name": row["player_name"],
                    "is_bot": bool(row["is_bot"]),
                    "bot_difficulty": row["bot_difficulty"],
                    "temp_bot_active": bool(row["temp_bot_active"]),
                    "final_rank": int(row["final_rank"]) if row["final_rank"] is not None else None,
                    "final_score": float(row["final_score"]) if row["final_score"] is not None else None,
                    "elo_before": float(row["elo_before"]) if row["elo_before"] is not None else None,
                    "elo_after": float(row["elo_after"]) if row["elo_after"] is not None else None,
                    "elo_delta": float(row["elo_delta"]) if row["elo_delta"] is not None else None,
                }
            )
        return grouped

    def list_in_progress_matches(self) -> list[dict[str, Any]]:
        """List all in-progress matches with their ordered player seats."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT
                    id, room_code, game_id, status, is_ranked, seed,
                    config_json, host_user_id, started_at, last_activity_at, finished_at
                FROM matches
                WHERE status = 'in_progress'
                ORDER BY started_at ASC
                """
            ).fetchall()
            match_ids = [row["id"] for row in rows]
            players_by_match = self._fetch_players_by_match(match_ids)
            return [
                {
                    "id": row["id"],
                    "match_id": row["id"],
                    "room_code": row["room_code"],
                    "game_id": row["game_id"],
                    "status": row["status"],
                    "is_ranked": bool(row["is_ranked"]),
                    "seed": int(row["seed"]),
                    "config": json.loads(row["config_json"]),
                    "host_user_id": int(row["host_user_id"]) if row["host_user_id"] is not None else None,
                    "started_at": float(row["started_at"]),
                    "last_activity_at": float(row["last_activity_at"]),
                    "finished_at": float(row["finished_at"]) if row["finished_at"] is not None else None,
                    "players": players_by_match.get(row["id"], []),
                }
                for row in rows
            ]

    def get_match_actions(self, match_id: str) -> list[dict[str, Any]]:
        """Fetch all persisted actions for a match ordered by seq ASC."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT match_id, seq, player_id, action_json, created_at
                FROM match_actions
                WHERE match_id = ?
                ORDER BY seq ASC
                """,
                (match_id,),
            ).fetchall()
            return [
                {
                    "match_id": row["match_id"],
                    "seq": int(row["seq"]),
                    "player_id": row["player_id"],
                    "action": json.loads(row["action_json"]),
                    "created_at": float(row["created_at"]),
                }
                for row in rows
            ]

    def list_user_matches(
        self,
        user_id: int,
        game_id: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """List finished or abandoned matches for a user ordered by recency."""
        with self._lock:
            params: list[Any] = [user_id]
            game_filter = ""
            if game_id is not None:
                game_filter = "AND m.game_id = ?"
                params.append(game_id)
            params.extend([limit, offset])

            rows = self._conn.execute(
                f"""
                SELECT
                    m.id AS match_id,
                    m.room_code,
                    m.game_id,
                    m.status,
                    m.is_ranked,
                    m.started_at,
                    m.last_activity_at,
                    m.finished_at,
                    mp_self.final_rank,
                    mp_self.final_score,
                    mp_self.elo_before,
                    mp_self.elo_after,
                    mp_self.elo_delta
                FROM matches m
                JOIN match_players mp_self
                    ON mp_self.match_id = m.id AND mp_self.user_id = ?
                WHERE m.status IN ('finished', 'abandoned')
                {game_filter}
                ORDER BY COALESCE(m.finished_at, m.last_activity_at) DESC, m.started_at DESC
                LIMIT ? OFFSET ?
                """,
                params,
            ).fetchall()

            match_ids = [row["match_id"] for row in rows]
            players_by_match = self._fetch_players_by_match(match_ids)
            return [
                {
                    "match_id": row["match_id"],
                    "room_code": row["room_code"],
                    "game_id": row["game_id"],
                    "status": row["status"],
                    "is_ranked": bool(row["is_ranked"]),
                    "started_at": float(row["started_at"]),
                    "finished_at": float(row["finished_at"]) if row["finished_at"] is not None else None,
                    "final_rank": int(row["final_rank"]) if row["final_rank"] is not None else None,
                    "final_score": float(row["final_score"]) if row["final_score"] is not None else None,
                    "elo_before": float(row["elo_before"]) if row["elo_before"] is not None else None,
                    "elo_after": float(row["elo_after"]) if row["elo_after"] is not None else None,
                    "elo_delta": float(row["elo_delta"]) if row["elo_delta"] is not None else None,
                    "players": players_by_match.get(row["match_id"], []),
                }
                for row in rows
            ]
