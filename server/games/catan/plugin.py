"""GamePlugin implementation wrapping the Catán 3D engine and heuristic bot."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from server.core.models import (
    ActionError,
    ConfigField,
    ConfigOption,
    GameMetadata,
    PlayerRanking,
    ScheduledTimeout,
)
from server.core.plugin import GamePlugin, validate_config_against_schema
from server.games.catan.ai.bot import CatanBot
from server.games.catan.ai.bot import execute_action as execute_catan_action
from server.games.catan.engine.game import CatanGame


def _seat_field(seat: Any, name: str, default: Any = None) -> Any:
    """Read a seat attribute from either a dict/Mapping or a Seat object."""
    if isinstance(seat, Mapping):
        return seat.get(name, default)
    return getattr(seat, name, default)


class CatanPlugin(GamePlugin):
    """Platform GamePlugin for Base Catán 3D (3–4 players)."""

    def __init__(self, bot_trade_timeout_sec: float = 12.0) -> None:
        self.bot_trade_timeout_sec = float(bot_trade_timeout_sec)
        self._metadata = GameMetadata(
            id="catan",
            name="Catán 3D",
            tagline="Coloniza la isla, negocia recursos y alcanza 10 puntos de victoria.",
            description=(
                "Edición base oficial de Catán para 3–4 jugadores en isla 3D interactiva "
                "con comercio entre jugadores, ladrón, cartas de desarrollo, "
                "Ruta Comercial más Larga y Gran Ejército."
            ),
            icon="🏝️",
            accent_color="#d7a64d",
            min_players=3,
            max_players=4,
            default_players=4,
            status="available",
            bot_difficulties=[("casual", "Casual"), ("tactical", "Táctico")],
            config_schema=[
                ConfigField(
                    key="board_mode",
                    label="Tablero",
                    type="select",
                    default="classic",
                    options=[
                        ConfigOption("classic", "Clásico"),
                        ConfigOption("random", "Aleatorio"),
                    ],
                ),
                ConfigField(
                    key="harbor_mode",
                    label="Puertos",
                    type="select",
                    default="classic",
                    options=[
                        ConfigOption("classic", "Clásico"),
                        ConfigOption("random", "Aleatorio"),
                    ],
                ),
            ],
            code_prefix="ISLA",
        )

    def metadata(self) -> GameMetadata:
        """Return catalog metadata and configuration schema for Catán 3D."""
        return self._metadata

    def validate_config(self, config: dict[str, Any], max_players: int) -> dict[str, Any]:
        """Validate player count bounds (3–4) and board/harbor configuration."""
        if (
            isinstance(max_players, bool)
            or not isinstance(max_players, int)
            or not (3 <= max_players <= 4)
        ):
            raise ActionError("INVALID_MAX_PLAYERS", "Catán base admite 3 o 4 jugadores.")
        return validate_config_against_schema(self._metadata.config_schema, config)

    def create_game(
        self,
        players: list[dict[str, Any]],
        config: dict[str, Any],
        seed: int | None = None,
    ) -> CatanGame:
        """Instantiate a deterministic CatanGame from validated config and seed."""
        normalized = validate_config_against_schema(self._metadata.config_schema, config)
        return CatanGame(
            players=players,
            board_mode=normalized["board_mode"],
            harbor_mode=normalized["harbor_mode"],
            seed=seed,
        )

    def execute_action(
        self,
        game: CatanGame,
        player_id: str,
        action: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Dispatch a Catan action and return emitted event dictionaries."""
        return execute_catan_action(game, player_id, action)

    def get_player_view(self, game: CatanGame, viewer_id: str | None) -> dict[str, Any]:
        """Return the strictly redacted state snapshot for `viewer_id`."""
        return game.get_player_view(viewer_id)

    def get_initial_events(self, game: CatanGame) -> list[dict[str, Any]]:
        """Return all initial events emitted upon game creation."""
        return game.pop_events_since(0)

    def sync_player_flags(self, game: CatanGame, seats: list[Any]) -> None:
        """Synchronize seat connection and temporary bot takeover flags onto players."""
        for seat in seats:
            player_id = _seat_field(seat, "player_id")
            if not player_id or player_id not in game.players_by_id:
                continue
            player = game.players_by_id[player_id]
            is_bot = bool(_seat_field(seat, "is_bot", False))
            player.connected = True if is_bot else bool(_seat_field(seat, "connected", True))
            player.temp_bot_takeover = bool(_seat_field(seat, "temp_bot_takeover", False))

    def is_game_over(self, game: CatanGame) -> bool:
        """Return True once Catan has reached GAME_OVER."""
        return game.phase == "GAME_OVER"

    def get_rankings(self, game: CatanGame) -> list[PlayerRanking]:
        """Compute final standings: winner rank 1, others by VP, buildings, resources."""
        building_counts: dict[str, int] = {p.id: 0 for p in game.players}
        for owner, _ in game.vertex_owners.values():
            if owner in building_counts:
                building_counts[owner] += 1

        rankings: list[PlayerRanking] = []
        position = 1
        if game.winner_id and game.winner_id in game.players_by_id:
            rankings.append(
                PlayerRanking(
                    player_id=game.winner_id,
                    rank=1,
                    score=float(game.total_vp(game.winner_id)),
                )
            )
            position = 2

        remaining = [p for p in game.players if p.id != game.winner_id]
        scored = [
            (
                (game.total_vp(p.id), building_counts[p.id], p.resource_total),
                p.id,
            )
            for p in remaining
        ]
        scored.sort(key=lambda item: item[0], reverse=True)

        prev_key: tuple[int, int, int] | None = None
        prev_rank = position
        for offset, (tie_key, pid) in enumerate(scored):
            cur_pos = position + offset
            rank = prev_rank if (prev_key is not None and tie_key == prev_key) else cur_pos
            prev_key = tie_key
            prev_rank = rank
            rankings.append(
                PlayerRanking(
                    player_id=pid,
                    rank=rank,
                    score=float(tie_key[0]),
                )
            )

        return rankings

    def create_bot_context(self, seed: int | None = None) -> CatanBot:
        """Create a deterministic per-room CatanBot instance."""
        return CatanBot(seed=seed)

    def get_pending_bot_action(
        self,
        game: CatanGame,
        is_ai_controlled: Callable[[str], tuple[bool, str]],
        bot_context: Any,
    ) -> tuple[str, dict[str, Any]] | None:
        """Select the next AI action following Catan's 3 priority stages."""
        if game.phase == "GAME_OVER":
            return None

        bot: CatanBot = bot_context if bot_context is not None else CatanBot(seed=game.seed)

        # 1. Simultaneous 7-discard by any AI-controlled player
        if game.phase == "DISCARD":
            for pid in list(game.pending_discards.keys()):
                ai_ctrl, diff = is_ai_controlled(pid)
                if ai_ctrl:
                    action = bot.choose_action(game, pid, difficulty=diff)
                    if action is not None:
                        return (pid, action)
            return None

        # 2. Non-active AI bots responding to an open trade offer
        if game.phase == "MAIN" and game.active_trade_offer is not None:
            offer = game.active_trade_offer
            for p in game.players:
                if p.id == offer.proposer_id:
                    continue
                ai_ctrl, diff = is_ai_controlled(p.id)
                if ai_ctrl:
                    resp = bot.choose_trade_response(game, p.id, difficulty=diff)
                    if resp is not None:
                        return (p.id, resp)

        # 3. Active player if AI-controlled
        cur_pid = game.current_player_id
        ai_ctrl, diff = is_ai_controlled(cur_pid)
        if not ai_ctrl:
            return None

        action = bot.choose_action(game, cur_pid, difficulty=diff)
        if action is None:
            return None
        return (cur_pid, action)

    def get_fallback_bot_action(self, game: CatanGame, player_id: str) -> dict[str, Any] | None:
        """Return safe `end_turn` fallback when an active bot fails in MAIN phase."""
        if game.phase == "MAIN" and game.current_player_id == player_id:
            return {"type": "end_turn"}
        return None

    def get_scheduled_timeout(self, game: CatanGame) -> ScheduledTimeout | None:
        """Schedule auto-expiry for an open bot-proposed human trade offer."""
        offer = game.active_trade_offer
        if game.phase == "GAME_OVER" or offer is None or not offer.is_bot_offer:
            return None
        return ScheduledTimeout(
            timer_key=f"trade:{offer.id}",
            delay_sec=self.bot_trade_timeout_sec,
            acting_player_id=offer.proposer_id,
            action={"type": "cancel_trade", "reason": "timeout"},
        )
