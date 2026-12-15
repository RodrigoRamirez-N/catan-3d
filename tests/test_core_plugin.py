"""Tests for server.core models, config schema validation, GamePlugin, and GameRegistry."""

from __future__ import annotations

from typing import Any

import pytest

from server.core.models import (
    ActionError,
    ConfigField,
    ConfigOption,
    GameMetadata,
    PlayerRanking,
    ScheduledTimeout,
)
from server.core.plugin import GamePlugin, GameRegistry, validate_config_against_schema


class _DummyPlugin(GamePlugin):
    def __init__(self, meta: GameMetadata):
        self._meta = meta

    def metadata(self) -> GameMetadata:
        return self._meta

    def validate_config(self, config: dict[str, Any], max_players: int) -> dict[str, Any]:
        return validate_config_against_schema(self._meta.config_schema, config)

    def create_game(self, players: list[dict[str, Any]], config: dict[str, Any], seed: int | None = None) -> Any:
        return {"players": players, "config": config, "seed": seed}

    def execute_action(self, game: Any, player_id: str, action: dict[str, Any]) -> list[dict[str, Any]]:
        return []

    def get_player_view(self, game: Any, viewer_id: str | None) -> dict[str, Any]:
        return {"viewer_id": viewer_id}

    def get_initial_events(self, game: Any) -> list[dict[str, Any]]:
        return []

    def sync_player_flags(self, game: Any, seats: list[Any]) -> None:
        return None

    def is_game_over(self, game: Any) -> bool:
        return False

    def get_rankings(self, game: Any) -> list[PlayerRanking]:
        return []

    def get_pending_bot_action(self, game: Any, is_ai_controlled: Any, bot_context: Any) -> tuple[str, dict[str, Any]] | None:
        return None


def _available_meta(game_id: str = "dummy") -> GameMetadata:
    return GameMetadata(
        id=game_id,
        name="Dummy",
        tagline="Test game",
        description="A test plugin",
        icon="🎲",
        accent_color="#2563eb",
        min_players=2,
        max_players=4,
        default_players=2,
        status="available",
        bot_difficulties=[("casual", "Casual"), ("tactical", "Táctico")],
        config_schema=[
            ConfigField(key="fast_mode", label="Rápido", type="boolean", default=False),
        ],
    )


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

    with pytest.raises(ActionError) as exc_bool:
        validate_config_against_schema(schema, {"fast_mode": "yes"})
    assert exc_bool.value.code == "INVALID_CONFIG"


def test_registry_lists_playable_and_coming_soon_and_rejects_duplicates():
    reg = GameRegistry()
    coming = GameMetadata(
        id="chess",
        name="Ajedrez",
        tagline="Clásico",
        description="...",
        icon="♟️",
        accent_color="#c9a84c",
        min_players=2,
        max_players=2,
        default_players=2,
        status="coming_soon",
        bot_difficulties=[],
        config_schema=[],
    )
    reg.register_coming_soon(coming)
    assert [m.id for m in reg.list_catalog()] == ["chess"]
    assert reg.list_playable() == []
    with pytest.raises(ActionError) as exc:
        reg.get("chess")
    assert exc.value.code == "GAME_NOT_AVAILABLE"
    with pytest.raises(ValueError):
        reg.register_coming_soon(coming)


def test_registry_register_playable_lookup_and_not_found():
    reg = GameRegistry()
    plugin = _DummyPlugin(_available_meta("catan"))
    reg.register(plugin)

    assert reg.get("catan") is plugin
    assert reg.get_metadata("catan").name == "Dummy"
    assert [p.metadata().id for p in reg.list_playable()] == ["catan"]
    assert [m.id for m in reg.list_catalog()] == ["catan"]

    with pytest.raises(ActionError) as exc:
        reg.get("missing")
    assert exc.value.code == "GAME_NOT_FOUND"

    with pytest.raises(ActionError) as exc_meta:
        reg.get_metadata("missing")
    assert exc_meta.value.code == "GAME_NOT_FOUND"

    with pytest.raises(ValueError):
        reg.register(plugin)


def test_core_models_serialization_and_plugin_defaults():
    err = ActionError("ERR", "Mensaje", extra={"field": "x"})
    assert err.to_dict() == {"code": "ERR", "message": "Mensaje", "extra": {"field": "x"}}

    ranking = PlayerRanking(player_id="p1", rank=1, score=10.0)
    assert ranking.to_dict() == {"player_id": "p1", "rank": 1, "score": 10.0}

    timeout = ScheduledTimeout(
        timer_key="turn_1",
        delay_sec=15.0,
        acting_player_id="p1",
        action={"type": "pass"},
    )
    assert timeout.to_dict() == {
        "timer_key": "turn_1",
        "delay_sec": 15.0,
        "acting_player_id": "p1",
        "action": {"type": "pass"},
    }

    meta = _available_meta("dummy")
    meta_dict = meta.to_dict()
    assert meta_dict["id"] == "dummy"
    assert meta_dict["code_prefix"] == "MESA"
    assert meta_dict["config_schema"][0]["key"] == "fast_mode"

    plugin = _DummyPlugin(meta)
    assert plugin.get_fallback_bot_action({}, "p1") is None
    assert plugin.get_scheduled_timeout({}) is None
    assert plugin.create_bot_context(42) is None
