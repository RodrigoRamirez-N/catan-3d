"""Core platform abstractions, models, and game registry."""

from server.core.models import (
    ActionError,
    ConfigField,
    ConfigOption,
    GameMetadata,
    PlayerRanking,
    ScheduledTimeout,
)
from server.core.plugin import GamePlugin, GameRegistry, validate_config_against_schema

__all__ = [
    "ActionError",
    "ConfigField",
    "ConfigOption",
    "GameMetadata",
    "GamePlugin",
    "GameRegistry",
    "PlayerRanking",
    "ScheduledTimeout",
    "validate_config_against_schema",
]
