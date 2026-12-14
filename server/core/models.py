"""Core platform models, configuration schema types, and error definitions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


class ActionError(Exception):
    """Raised whenever a player, bot, or room operation is invalid."""

    def __init__(self, code: str, message: str, extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.extra = extra

    def to_dict(self) -> dict[str, Any]:
        """Serialize the error into a JSON-compatible payload."""
        data: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.extra is not None:
            data["extra"] = dict(self.extra)
        return data


@dataclass
class ConfigOption:
    """Selectable option for a select-type game configuration field."""

    value: str
    label: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize the option into a dictionary."""
        return {"value": self.value, "label": self.label}


@dataclass
class ConfigField:
    """Schema descriptor for a configurable game setting."""

    key: str
    label: str
    type: Literal["select", "boolean"]
    default: Any
    options: list[ConfigOption] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the field descriptor and its options."""
        return {
            "key": self.key,
            "label": self.label,
            "type": self.type,
            "default": self.default,
            "options": [opt.to_dict() for opt in self.options],
        }


@dataclass
class GameMetadata:
    """Catalog metadata describing a playable or upcoming boardgame."""

    id: str
    name: str
    tagline: str
    description: str
    icon: str
    accent_color: str
    min_players: int
    max_players: int
    default_players: int
    status: Literal["available", "coming_soon"]
    bot_difficulties: list[tuple[str, str]]
    config_schema: list[ConfigField]
    code_prefix: str = "MESA"

    def to_dict(self) -> dict[str, Any]:
        """Serialize game metadata for catalog and lobby responses."""
        return {
            "id": self.id,
            "name": self.name,
            "tagline": self.tagline,
            "description": self.description,
            "icon": self.icon,
            "accent_color": self.accent_color,
            "min_players": self.min_players,
            "max_players": self.max_players,
            "default_players": self.default_players,
            "status": self.status,
            "bot_difficulties": [{"value": k, "label": v} for k, v in self.bot_difficulties],
            "config_schema": [field_spec.to_dict() for field_spec in self.config_schema],
            "code_prefix": self.code_prefix,
        }


@dataclass
class PlayerRanking:
    """Final standing entry for a finished game."""

    player_id: str
    rank: int
    score: float

    def to_dict(self) -> dict[str, Any]:
        """Serialize the player ranking entry."""
        return {
            "player_id": self.player_id,
            "rank": self.rank,
            "score": self.score,
        }


@dataclass
class ScheduledTimeout:
    """Timer-driven automatic action scheduled by a game plugin."""

    timer_key: str
    delay_sec: float
    acting_player_id: str
    action: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Serialize the scheduled timeout descriptor."""
        return {
            "timer_key": self.timer_key,
            "delay_sec": self.delay_sec,
            "acting_player_id": self.acting_player_id,
            "action": dict(self.action),
        }
