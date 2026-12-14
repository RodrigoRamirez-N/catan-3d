"""Abstract GamePlugin contract, config schema validator, and GameRegistry."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

from server.core.models import (
    ActionError,
    ConfigField,
    GameMetadata,
    PlayerRanking,
    ScheduledTimeout,
)


def _validate_field_value(field_spec: ConfigField, value: Any) -> Any:
    """Validate a single configuration value against its ConfigField specification."""
    if field_spec.type == "select":
        allowed = {opt.value for opt in field_spec.options}
        if not isinstance(value, str) or value not in allowed:
            raise ActionError(
                "INVALID_CONFIG",
                f"Valor inválido para '{field_spec.key}'.",
                extra={"key": field_spec.key, "allowed": [opt.value for opt in field_spec.options]},
            )
        return value
    if field_spec.type == "boolean":
        if not isinstance(value, bool):
            raise ActionError(
                "INVALID_CONFIG",
                f"Valor booleano inválido para '{field_spec.key}'.",
                extra={"key": field_spec.key},
            )
        return value
    raise ActionError(
        "INVALID_CONFIG",
        f"Tipo de configuración no soportado: {field_spec.type}.",
        extra={"key": field_spec.key},
    )


def validate_config_against_schema(schema: list[ConfigField], config: dict[str, Any]) -> dict[str, Any]:
    """Normalize and validate a game configuration dictionary against a schema."""
    if config is None:
        raw_config: dict[str, Any] = {}
    elif isinstance(config, dict):
        raw_config = config
    else:
        raise ActionError("INVALID_CONFIG", "La configuración debe ser un objeto.")

    validated: dict[str, Any] = {}
    for field_spec in schema:
        if field_spec.key in raw_config:
            validated[field_spec.key] = _validate_field_value(field_spec, raw_config[field_spec.key])
        else:
            validated[field_spec.key] = field_spec.default
    return validated


class GamePlugin(ABC):
    """Abstract interface implemented by each boardgame hosted on the platform."""

    @abstractmethod
    def metadata(self) -> GameMetadata:
        """Return catalog metadata and configuration schema for this game."""

    @abstractmethod
    def validate_config(self, config: dict[str, Any], max_players: int) -> dict[str, Any]:
        """Validate and normalize room configuration for the given player count."""

    @abstractmethod
    def create_game(
        self,
        players: list[dict[str, Any]],
        config: dict[str, Any],
        seed: int | None = None,
    ) -> Any:
        """Create and return a new game state instance."""

    @abstractmethod
    def execute_action(
        self,
        game: Any,
        player_id: str,
        action: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Execute a player action and return emitted event dictionaries."""

    @abstractmethod
    def get_player_view(self, game: Any, viewer_id: str | None) -> dict[str, Any]:
        """Build a redacted game state view tailored for the specified viewer."""

    @abstractmethod
    def get_initial_events(self, game: Any) -> list[dict[str, Any]]:
        """Return initial event dictionaries emitted when the game starts."""

    @abstractmethod
    def sync_player_flags(self, game: Any, seats: list[Any]) -> None:
        """Synchronize seat connection and bot-takeover flags onto the game state."""

    @abstractmethod
    def is_game_over(self, game: Any) -> bool:
        """Return True if the game has reached a terminal state."""

    @abstractmethod
    def get_rankings(self, game: Any) -> list[PlayerRanking]:
        """Return ordered player rankings for a completed game."""

    @abstractmethod
    def get_pending_bot_action(
        self,
        game: Any,
        is_ai_controlled: Callable[[str], tuple[bool, str]],
        bot_context: Any,
    ) -> tuple[str, dict[str, Any]] | None:
        """Return the next (player_id, action) to execute for an AI-controlled player, or None."""

    def get_fallback_bot_action(self, game: Any, player_id: str) -> dict[str, Any] | None:
        """Return a safe fallback action if a bot's primary decision fails, or None."""
        return None

    def get_scheduled_timeout(self, game: Any) -> ScheduledTimeout | None:
        """Return a timeout descriptor if the game currently waits on a timed action, or None."""
        return None

    def create_bot_context(self, seed: int | None = None) -> Any:
        """Create an optional per-room bot runner context object."""
        return None


class GameRegistry:
    """Registry holding playable game plugins and coming-soon catalog entries."""

    def __init__(self) -> None:
        self._plugins: dict[str, GamePlugin] = {}
        self._catalog: dict[str, GameMetadata] = {}

    def register(self, plugin: GamePlugin) -> None:
        """Register an available playable game plugin."""
        meta = plugin.metadata()
        if meta.id in self._catalog:
            raise ValueError(f"Game '{meta.id}' is already registered.")
        if meta.status != "available":
            raise ValueError(f"Playable plugin '{meta.id}' must have status 'available'.")
        self._catalog[meta.id] = meta
        self._plugins[meta.id] = plugin

    def register_coming_soon(self, meta: GameMetadata) -> None:
        """Register metadata for a catalog game that is not yet playable."""
        if meta.id in self._catalog:
            raise ValueError(f"Game '{meta.id}' is already registered.")
        if meta.status != "coming_soon":
            raise ValueError(f"Coming-soon entry '{meta.id}' must have status 'coming_soon'.")
        self._catalog[meta.id] = meta

    def get(self, game_id: str) -> GamePlugin:
        """Return the playable plugin for game_id or raise ActionError."""
        if game_id not in self._catalog:
            raise ActionError("GAME_NOT_FOUND", f"Juego no encontrado: {game_id}")
        if game_id not in self._plugins:
            raise ActionError("GAME_NOT_AVAILABLE", f"El juego '{game_id}' aún no está disponible.")
        return self._plugins[game_id]

    def get_metadata(self, game_id: str) -> GameMetadata:
        """Return catalog metadata for game_id or raise ActionError."""
        if game_id not in self._catalog:
            raise ActionError("GAME_NOT_FOUND", f"Juego no encontrado: {game_id}")
        return self._catalog[game_id]

    def list_catalog(self) -> list[GameMetadata]:
        """Return metadata for all registered games (playable and coming soon)."""
        return list(self._catalog.values())

    def list_playable(self) -> list[GamePlugin]:
        """Return all registered playable game plugins."""
        return list(self._plugins.values())
