"""GamePlugin implementation wrapping the Conecta 4 engine and alpha-beta bot."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from server.core.models import (
    ActionError,
    ConfigField,
    ConfigOption,
    GameMetadata,
    PlayerRanking,
)
from server.core.plugin import GamePlugin, validate_config_against_schema
from server.games.connect4.bot import Connect4Bot
from server.games.connect4.bot import execute_action as execute_connect4_action
from server.games.connect4.engine import Connect4Game


def _seat_field(seat: Any, name: str, default: Any = None) -> Any:
    """Read a seat attribute from either a dict/Mapping or a Seat object."""
    if isinstance(seat, Mapping):
        return seat.get(name, default)
    return getattr(seat, name, default)


class Connect4Plugin(GamePlugin):
    """Platform GamePlugin for 2-player Conecta 4."""

    def __init__(self) -> None:
        self._metadata = GameMetadata(
            id="connect4",
            name="Conecta 4",
            tagline="Conecta cuatro fichas en línea antes que tu rival.",
            description=(
                "Duelo táctico por turnos para 2 jugadores en tablero clásico (7×6) "
                "o amplio (9×6) con victorias horizontales, verticales y diagonales."
            ),
            icon="🔴",
            accent_color="#e04a3f",
            min_players=2,
            max_players=2,
            default_players=2,
            status="available",
            bot_difficulties=[("casual", "Casual"), ("tactical", "Táctico")],
            config_schema=[
                ConfigField(
                    key="board_size",
                    label="Tablero",
                    type="select",
                    default="classic",
                    options=[
                        ConfigOption("classic", "Clásico (7×6)"),
                        ConfigOption("wide", "Amplio (9×6)"),
                    ],
                ),
                ConfigField(
                    key="first_player",
                    label="Primer turno",
                    type="select",
                    default="random",
                    options=[
                        ConfigOption("random", "Aleatorio"),
                        ConfigOption("host", "Anfitrión"),
                    ],
                ),
            ],
            code_prefix="C4",
        )

    def metadata(self) -> GameMetadata:
        """Return catalog metadata and configuration schema for Conecta 4."""
        return self._metadata

    def validate_config(self, config: dict[str, Any], max_players: int) -> dict[str, Any]:
        """Validate 2-player bound and normalize Conecta 4 configuration."""
        if (
            isinstance(max_players, bool)
            or not isinstance(max_players, int)
            or max_players != 2
        ):
            raise ActionError("INVALID_MAX_PLAYERS", "Conecta 4 requiere exactamente 2 jugadores.")
        return validate_config_against_schema(self._metadata.config_schema, config)

    def create_game(
        self,
        players: list[dict[str, Any]],
        config: dict[str, Any],
        seed: int | None = None,
    ) -> Connect4Game:
        """Instantiate a deterministic Connect4Game from validated config and seed."""
        normalized = validate_config_against_schema(self._metadata.config_schema, config)
        return Connect4Game(
            players=players,
            board_size=normalized["board_size"],
            first_player=normalized["first_player"],
            seed=seed,
        )

    def execute_action(
        self,
        game: Connect4Game,
        player_id: str,
        action: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Dispatch a Conecta 4 action and return emitted event dictionaries."""
        return execute_connect4_action(game, player_id, action)

    def get_player_view(self, game: Connect4Game, viewer_id: str | None) -> dict[str, Any]:
        """Return the state snapshot tailored for `viewer_id`."""
        return game.get_player_view(viewer_id)

    def get_initial_events(self, game: Connect4Game) -> list[dict[str, Any]]:
        """Return initial events emitted upon game creation."""
        return game.pop_events_since(0)

    def sync_player_flags(self, game: Connect4Game, seats: list[Any]) -> None:
        """Synchronize seat connection and temporary bot takeover flags onto players."""
        for seat in seats:
            player_id = _seat_field(seat, "player_id")
            if not player_id or player_id not in game.players_by_id:
                continue
            player = game.players_by_id[player_id]
            is_bot = bool(_seat_field(seat, "is_bot", False))
            player.connected = True if is_bot else bool(_seat_field(seat, "connected", True))
            player.temp_bot_takeover = bool(_seat_field(seat, "temp_bot_takeover", False))

    def is_game_over(self, game: Connect4Game) -> bool:
        """Return True once Conecta 4 has reached GAME_OVER."""
        return game.phase == "GAME_OVER"

    def get_rankings(self, game: Connect4Game) -> list[PlayerRanking]:
        """Return [winner rank 1 (1.0), loser rank 2 (0.0)] or tied rank 1 (0.5) on draw."""
        if game.is_draw or not game.winner_id or game.winner_id not in game.players_by_id:
            return [
                PlayerRanking(player_id=p.id, rank=1, score=0.5)
                for p in game.players
            ]
        loser = next(p for p in game.players if p.id != game.winner_id)
        return [
            PlayerRanking(player_id=game.winner_id, rank=1, score=1.0),
            PlayerRanking(player_id=loser.id, rank=2, score=0.0),
        ]

    def create_bot_context(self, seed: int | None = None) -> Connect4Bot:
        """Create a deterministic per-room Connect4Bot instance."""
        return Connect4Bot(seed=seed)

    def get_pending_bot_action(
        self,
        game: Connect4Game,
        is_ai_controlled: Callable[[str], tuple[bool, str]],
        bot_context: Any,
    ) -> tuple[str, dict[str, Any]] | None:
        """Return `(current_player_id, action)` if the active player is AI-controlled."""
        if game.phase == "GAME_OVER":
            return None
        cur_pid = game.current_player_id
        ai_ctrl, diff = is_ai_controlled(cur_pid)
        if not ai_ctrl:
            return None
        bot: Connect4Bot = bot_context if bot_context is not None else Connect4Bot(seed=game.seed)
        action = bot.choose_action(game, cur_pid, difficulty=diff)
        if action is None:
            return None
        return (cur_pid, action)

    def get_fallback_bot_action(self, game: Connect4Game, player_id: str) -> dict[str, Any] | None:
        """Return the first legal column drop if `player_id` is currently active."""
        if game.phase == "PLAYING" and game.current_player_id == player_id:
            legal = game.legal_columns()
            if legal:
                return {"type": "drop_disc", "column": legal[0]}
        return None
