"""Action dispatcher and deterministic Casual/Tactical AI for Conecta 4."""

from __future__ import annotations

import random
from functools import lru_cache
from typing import Any

from server.core.models import ActionError
from server.games.connect4.engine import Connect4Game

_WIN_SCORE = 100_000
_DIRECTIONS: tuple[tuple[int, int], ...] = ((0, 1), (1, 0), (1, 1), (1, -1))


def execute_action(
    game: Connect4Game,
    player_id: str,
    action: dict[str, Any],
) -> list[dict[str, Any]]:
    """Validate and execute a Conecta 4 action dictionary."""
    if not isinstance(action, dict):
        raise ActionError("INVALID_ACTION", "La acción debe ser un objeto.")
    action_type = action.get("type")
    if action_type == "drop_disc":
        if "column" not in action:
            raise ActionError("INVALID_ACTION", "Falta el campo 'column'.")
        return game.drop_disc(player_id, action["column"])
    if action_type == "resign":
        return game.resign(player_id)
    raise ActionError("UNKNOWN_ACTION", f"Acción desconocida: {action_type}")


@lru_cache(maxsize=8)
def _board_geometry(
    rows: int, cols: int
) -> tuple[tuple[int, ...], tuple[tuple[tuple[int, int], ...], ...]]:
    """Precompute center-first column order and all 4-cell evaluation windows."""
    center = (cols - 1) / 2.0
    col_order = tuple(sorted(range(cols), key=lambda c: (abs(c - center), c)))
    windows: list[tuple[tuple[int, int], ...]] = []
    for r in range(rows):
        for c in range(cols - 3):
            windows.append(((r, c), (r, c + 1), (r, c + 2), (r, c + 3)))
    for r in range(rows - 3):
        for c in range(cols):
            windows.append(((r, c), (r + 1, c), (r + 2, c), (r + 3, c)))
    for r in range(rows - 3):
        for c in range(cols - 3):
            windows.append(((r, c), (r + 1, c + 1), (r + 2, c + 2), (r + 3, c + 3)))
    for r in range(rows - 3):
        for c in range(3, cols):
            windows.append(((r, c), (r + 1, c - 1), (r + 2, c - 2), (r + 3, c - 3)))
    return col_order, tuple(windows)


def _check_win_at(
    grid: list[list[int]],
    rows: int,
    cols: int,
    row: int,
    col: int,
    mark: int,
) -> bool:
    """Return True if placing `mark` at `(row, col)` completes 4-in-a-row."""
    for dr, dc in _DIRECTIONS:
        count = 1
        r = row + dr
        c = col + dc
        while 0 <= r < rows and 0 <= c < cols and grid[r][c] == mark:
            count += 1
            if count >= 4:
                return True
            r += dr
            c += dc
        r = row - dr
        c = col - dc
        while 0 <= r < rows and 0 <= c < cols and grid[r][c] == mark:
            count += 1
            if count >= 4:
                return True
            r -= dr
            c -= dc
    return False


def _evaluate_grid(
    grid: list[list[int]],
    rows: int,
    cols: int,
    windows: tuple[tuple[tuple[int, int], ...], ...],
) -> int:
    """Heuristic board evaluation from bot (+1) perspective."""
    score = 0
    center_col = cols // 2
    for r in range(rows):
        cell = grid[r][center_col]
        if cell == 1:
            score += 3
        elif cell == -1:
            score -= 3

    for w in windows:
        bot_count = 0
        opp_count = 0
        for r, c in w:
            v = grid[r][c]
            if v == 1:
                bot_count += 1
            elif v == -1:
                opp_count += 1
        if bot_count and opp_count:
            continue
        if bot_count == 3:
            score += 10
        elif bot_count == 2:
            score += 3
        elif opp_count == 3:
            score -= 12
        elif opp_count == 2:
            score -= 3
    return score


def _to_numeric_board(
    game: Connect4Game, bot_id: str
) -> tuple[list[list[int]], list[int]]:
    """Convert `Connect4Game.board` into a compact int grid (+1 bot, -1 opp, 0 empty) and next_row array."""
    rows, cols = game.rows, game.cols
    grid = [[0] * cols for _ in range(rows)]
    next_row = [-1] * cols
    for c in range(cols):
        for r in range(rows - 1, -1, -1):
            owner = game.board[r][c]
            if owner is None:
                if next_row[c] == -1:
                    next_row[c] = r
            else:
                grid[r][c] = 1 if owner == bot_id else -1
    return grid, next_row


class Connect4Bot:
    """Deterministic seeded AI supporting `casual` and `tactical` difficulties."""

    def __init__(self, seed: int | None = 0) -> None:
        self.seed = seed
        self.rng = random.Random(seed)

    def choose_action(
        self,
        game: Connect4Game,
        player_id: str,
        difficulty: str = "tactical",
    ) -> dict[str, Any] | None:
        """Select the next `drop_disc` action for `player_id`, or None if unavailable."""
        if game.phase != "PLAYING" or game.current_player_id != player_id:
            return None
        legal = game.legal_columns()
        if not legal:
            return None
        if difficulty == "casual":
            col = self._choose_casual(game, player_id, legal)
        else:
            col = self._choose_tactical(game, player_id)
        return {"type": "drop_disc", "column": col}

    def _choose_casual(
        self, game: Connect4Game, player_id: str, legal: list[int]
    ) -> int:
        rows, cols = game.rows, game.cols
        grid, next_row = _to_numeric_board(game, player_id)
        col_order, _ = _board_geometry(rows, cols)

        # 1. Always take an immediate winning column if one exists
        for c in col_order:
            r = next_row[c]
            if r >= 0:
                grid[r][c] = 1
                won = _check_win_at(grid, rows, cols, r, c, 1)
                grid[r][c] = 0
                if won:
                    return c

        # 2. ~70% chance to block an opponent's immediate winning column
        opp_wins: list[int] = []
        for c in col_order:
            r = next_row[c]
            if r >= 0:
                grid[r][c] = -1
                if _check_win_at(grid, rows, cols, r, c, -1):
                    opp_wins.append(c)
                grid[r][c] = 0
        if opp_wins and self.rng.random() < 0.70:
            return self.rng.choice(opp_wins)

        # 3. Otherwise choose a legal column biased toward the center
        center = (cols - 1) / 2.0
        half_span = cols / 2.0 + 1.0
        weights = [max(1.0, half_span - abs(c - center)) for c in legal]
        return self.rng.choices(legal, weights=weights, k=1)[0]

    def _choose_tactical(self, game: Connect4Game, player_id: str) -> int:
        rows, cols = game.rows, game.cols
        grid, next_row = _to_numeric_board(game, player_id)
        col_order, windows = _board_geometry(rows, cols)
        depth = 5 if cols <= 7 else 4

        # Immediate winning move check (instantaneous)
        for c in col_order:
            r = next_row[c]
            if r >= 0:
                grid[r][c] = 1
                won = _check_win_at(grid, rows, cols, r, c, 1)
                grid[r][c] = 0
                if won:
                    return c

        empty_cells = sum(r + 1 for r in next_row if r >= 0)

        def alphabeta(
            rem_depth: int,
            alpha: int,
            beta: int,
            maximizing: bool,
            rem_empty: int,
        ) -> int:
            if rem_empty == 0:
                return 0
            if rem_depth == 0:
                return _evaluate_grid(grid, rows, cols, windows)

            if maximizing:
                best = -(_WIN_SCORE * 10)
                for c in col_order:
                    r = next_row[c]
                    if r < 0:
                        continue
                    grid[r][c] = 1
                    next_row[c] = r - 1
                    if _check_win_at(grid, rows, cols, r, c, 1):
                        val = _WIN_SCORE + rem_depth
                    else:
                        val = alphabeta(rem_depth - 1, alpha, beta, False, rem_empty - 1)
                    next_row[c] = r
                    grid[r][c] = 0
                    if val > best:
                        best = val
                    if best > alpha:
                        alpha = best
                    if alpha >= beta:
                        break
                return best

            best = _WIN_SCORE * 10
            for c in col_order:
                r = next_row[c]
                if r < 0:
                    continue
                grid[r][c] = -1
                next_row[c] = r - 1
                if _check_win_at(grid, rows, cols, r, c, -1):
                    val = -_WIN_SCORE - rem_depth
                else:
                    val = alphabeta(rem_depth - 1, alpha, beta, True, rem_empty - 1)
                next_row[c] = r
                grid[r][c] = 0
                if val < best:
                    best = val
                if best < beta:
                    beta = best
                if alpha >= beta:
                    break
            return best

        best_col = next(c for c in col_order if next_row[c] >= 0)
        best_score = -(_WIN_SCORE * 10)
        alpha = -(_WIN_SCORE * 10)
        beta = _WIN_SCORE * 10

        for c in col_order:
            r = next_row[c]
            if r < 0:
                continue
            grid[r][c] = 1
            next_row[c] = r - 1
            if _check_win_at(grid, rows, cols, r, c, 1):
                score = _WIN_SCORE + depth
            else:
                score = alphabeta(depth - 1, alpha, beta, False, empty_cells - 1)
            next_row[c] = r
            grid[r][c] = 0
            if score > best_score:
                best_score = score
                best_col = c
            if score > alpha:
                alpha = score

        return best_col
