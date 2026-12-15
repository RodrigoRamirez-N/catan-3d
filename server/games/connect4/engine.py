"""Deterministic Conecta 4 rules engine and state machine."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from server.core.models import ActionError

BOARD_SIZES: dict[str, tuple[int, int]] = {
    "classic": (6, 7),
    "wide": (6, 9),
}

PLAYER_COLORS: tuple[dict[str, str], ...] = (
    {"id": "crimson", "hex": "#e04a3f", "label": "Carmesí"},
    {"id": "amber", "hex": "#f0b840", "label": "Ámbar"},
)

_WIN_DIRECTIONS: tuple[tuple[int, int], ...] = (
    (0, 1),   # Horizontal
    (1, 0),   # Vertical
    (1, 1),   # Diagonal down-right
    (1, -1),  # Diagonal down-left
)


@dataclass
class Connect4Player:
    """State record for one seated Conecta 4 player."""

    id: str
    name: str
    seat_index: int
    color: str
    color_hex: str
    is_bot: bool = False
    bot_difficulty: str = "tactical"
    connected: bool = True
    temp_bot_takeover: bool = False

    def to_public_dict(self) -> dict[str, Any]:
        """Serialize public player metadata for client views."""
        return {
            "id": self.id,
            "name": self.name,
            "seat_index": self.seat_index,
            "color": self.color,
            "color_hex": self.color_hex,
            "is_bot": self.is_bot,
            "bot_difficulty": self.bot_difficulty,
            "connected": self.connected,
            "temp_bot_takeover": self.temp_bot_takeover,
        }


@dataclass
class GameEvent:
    """Monotonically sequenced domain event emitted by the Conecta 4 engine."""

    seq: int
    type: str
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Serialize the event into a JSON-compatible dictionary."""
        return {"seq": self.seq, "type": self.type, "payload": dict(self.payload)}


class Connect4Game:
    """Complete deterministic state machine for 2-player Conecta 4."""

    game_id: str = "connect4"

    def __init__(
        self,
        players: list[dict[str, Any]],
        board_size: str = "classic",
        first_player: str = "random",
        seed: int | None = 0,
    ) -> None:
        if len(players) != 2:
            raise ValueError("Conecta 4 requiere exactamente 2 jugadores.")
        if board_size not in BOARD_SIZES:
            raise ValueError(f"Tamaño de tablero inválido: {board_size}")
        if first_player not in ("random", "host"):
            raise ValueError(f"Modo de primer jugador inválido: {first_player}")

        self.seed = seed
        self.rng = random.Random(seed)
        self.board_size = board_size
        self.first_player = first_player
        self.rows, self.cols = BOARD_SIZES[board_size]
        self.board: list[list[str | None]] = [
            [None for _ in range(self.cols)] for _ in range(self.rows)
        ]

        self.players: list[Connect4Player] = []
        self.players_by_id: dict[str, Connect4Player] = {}
        for idx, p_cfg in enumerate(players):
            color_spec = PLAYER_COLORS[idx]
            player = Connect4Player(
                id=p_cfg["id"],
                name=p_cfg["name"],
                seat_index=idx,
                color=color_spec["id"],
                color_hex=color_spec["hex"],
                is_bot=bool(p_cfg.get("is_bot", False)),
                bot_difficulty=p_cfg.get("bot_difficulty", "tactical"),
                connected=True if p_cfg.get("is_bot", False) else bool(p_cfg.get("connected", True)),
                temp_bot_takeover=bool(p_cfg.get("temp_bot_takeover", False)),
            )
            self.players.append(player)
            self.players_by_id[player.id] = player

        if first_player == "host":
            starting_id = self.players[0].id
        else:
            starting_id = self.rng.choice([self.players[0].id, self.players[1].id])

        self.starting_player_id: str = starting_id
        self.current_player_id: str = starting_id
        self.phase: str = "PLAYING"
        self.winner_id: str | None = None
        self.is_draw: bool = False
        self.winning_cells: list[list[int]] = []
        self.last_move: dict[str, Any] | None = None
        self.move_count: int = 0
        self.resigned_by: str | None = None

        self._event_seq: int = 0
        self.events: list[GameEvent] = []
        self._emit(
            "game_started",
            {
                "board_size": self.board_size,
                "first_player": self.first_player,
                "rows": self.rows,
                "cols": self.cols,
                "starting_player_id": self.current_player_id,
                "players": [p.id for p in self.players],
            },
        )

    def _emit(self, event_type: str, payload: dict[str, Any]) -> GameEvent:
        self._event_seq += 1
        ev = GameEvent(seq=self._event_seq, type=event_type, payload=payload)
        self.events.append(ev)
        return ev

    def pop_events_since(self, seq: int) -> list[dict[str, Any]]:
        """Return all emitted event dictionaries with sequence number strictly greater than `seq`."""
        return [ev.to_dict() for ev in self.events if ev.seq > seq]

    def opponent_id(self, player_id: str) -> str:
        """Return the opposing player's ID."""
        return self.players[1].id if self.players[0].id == player_id else self.players[0].id

    def legal_columns(self) -> list[int]:
        """Return columns that still have at least one empty cell while playing."""
        if self.phase != "PLAYING":
            return []
        return [c for c in range(self.cols) if self.board[0][c] is None]

    def _require_seated_playing(self, player_id: str) -> None:
        if player_id not in self.players_by_id:
            raise ActionError("UNKNOWN_PLAYER", "El jugador no pertenece a esta partida.")
        if self.phase == "GAME_OVER":
            raise ActionError("GAME_OVER", "La partida ya ha terminado.")

    def _find_winning_cells(self, row: int, col: int, player_id: str) -> list[list[int]]:
        for dr, dc in _WIN_DIRECTIONS:
            cells: list[list[int]] = [[row, col]]
            for sign in (-1, 1):
                step = 1
                while True:
                    nr = row + dr * sign * step
                    nc = col + dc * sign * step
                    if 0 <= nr < self.rows and 0 <= nc < self.cols and self.board[nr][nc] == player_id:
                        cells.append([nr, nc])
                        step += 1
                    else:
                        break
            if len(cells) >= 4:
                cells.sort(key=lambda pair: (pair[0], pair[1]))
                return cells
        return []

    def drop_disc(self, player_id: str, column: int) -> list[dict[str, Any]]:
        """Drop a disc for `player_id` into `column` and return newly emitted events."""
        self._require_seated_playing(player_id)
        if self.current_player_id != player_id:
            raise ActionError("NOT_YOUR_TURN", "No es tu turno.")
        if isinstance(column, bool) or not isinstance(column, int):
            raise ActionError("INVALID_COLUMN", "La columna debe ser un número entero válido.")
        if not (0 <= column < self.cols):
            raise ActionError(
                "INVALID_COLUMN",
                f"Columna inválida: debe estar entre 0 y {self.cols - 1}.",
            )

        target_row = -1
        for r in range(self.rows - 1, -1, -1):
            if self.board[r][column] is None:
                target_row = r
                break
        if target_row < 0:
            raise ActionError("COLUMN_FULL", "Esa columna ya está llena.")

        start_idx = len(self.events)
        self.board[target_row][column] = player_id
        self.move_count += 1
        self.last_move = {
            "player_id": player_id,
            "row": target_row,
            "col": column,
            "move_number": self.move_count,
        }
        self._emit(
            "disc_dropped",
            {
                "player_id": player_id,
                "row": target_row,
                "col": column,
                "move_number": self.move_count,
            },
        )

        winning = self._find_winning_cells(target_row, column, player_id)
        if winning:
            self.winning_cells = winning
            self.winner_id = player_id
            self.phase = "GAME_OVER"
            self._emit(
                "game_over",
                {
                    "reason": "connect4",
                    "winner_id": player_id,
                    "is_draw": False,
                    "winning_cells": [list(cell) for cell in winning],
                    "move_count": self.move_count,
                },
            )
        elif self.move_count >= self.rows * self.cols:
            self.is_draw = True
            self.phase = "GAME_OVER"
            self._emit(
                "game_over",
                {
                    "reason": "draw",
                    "winner_id": None,
                    "is_draw": True,
                    "winning_cells": [],
                    "move_count": self.move_count,
                },
            )
        else:
            self.current_player_id = self.opponent_id(player_id)

        return [ev.to_dict() for ev in self.events[start_idx:]]

    def resign(self, player_id: str) -> list[dict[str, Any]]:
        """Forfeit the match for `player_id`, awarding victory to the opponent."""
        self._require_seated_playing(player_id)
        start_idx = len(self.events)
        winner = self.opponent_id(player_id)
        self.resigned_by = player_id
        self.winner_id = winner
        self.phase = "GAME_OVER"
        self._emit(
            "player_resigned",
            {"player_id": player_id, "winner_id": winner},
        )
        self._emit(
            "game_over",
            {
                "reason": "resign",
                "winner_id": winner,
                "is_draw": False,
                "winning_cells": [],
                "move_count": self.move_count,
            },
        )
        return [ev.to_dict() for ev in self.events[start_idx:]]

    def get_player_view(self, viewer_id: str | None) -> dict[str, Any]:
        """Build the serialized Conecta 4 state snapshot for `viewer_id`."""
        private_self: dict[str, Any] | None = None
        if viewer_id is not None and viewer_id in self.players_by_id:
            is_playing = self.phase == "PLAYING"
            can_drop = is_playing and self.current_player_id == viewer_id
            private_self = {
                "player_id": viewer_id,
                "can_drop": can_drop,
                "legal_columns": self.legal_columns() if can_drop else [],
                "can_resign": is_playing,
            }

        return {
            "game_id": self.game_id,
            "phase": self.phase,
            "rows": self.rows,
            "cols": self.cols,
            "board": [list(row) for row in self.board],
            "players": [p.to_public_dict() for p in self.players],
            "current_player_id": self.current_player_id,
            "winner_id": self.winner_id,
            "is_draw": self.is_draw,
            "winning_cells": [list(cell) for cell in self.winning_cells],
            "last_move": dict(self.last_move) if self.last_move is not None else None,
            "move_count": self.move_count,
            "board_size": self.board_size,
            "first_player": self.first_player,
            "private_self": private_self,
        }
