"""Game-agnostic room manager, WebSocket broadcast, event sourcing, recovery, and lobby."""

from __future__ import annotations

import asyncio
import copy
import secrets
import time
import uuid
import weakref
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from server.core.db import PlatformDB
from server.core.elo import EloEntry, compute_elo_updates
from server.core.models import ActionError, GameMetadata
from server.core.plugin import GamePlugin, GameRegistry

ROOM_CODE_ALPHABET: str = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
BOT_NAMES: tuple[str, ...] = ("Valeria IA", "Marco IA", "Elena IA", "Tiberio IA")
BOT_AVATAR_COLOR: str = "#6c757d"
DEFAULT_AVATAR_COLOR: str = "#d7a64d"


def _clean_display_name(user: dict[str, Any]) -> str:
    raw = user.get("display_name") or user.get("username") or "Jugador"
    clean = str(raw).strip()[:24]
    return clean or "Jugador"


def _parse_player_num(player_id: str | None) -> int:
    if not player_id or not player_id.startswith("p"):
        return 0
    suffix = player_id[1:]
    return int(suffix) if suffix.isdigit() else 0


@dataclass
class Seat:
    """Represents one player slot inside a waiting room or active match."""

    seat_index: int
    player_id: str | None = None
    user_id: int | None = None
    name: str = ""
    avatar_color: str = DEFAULT_AVATAR_COLOR
    is_bot: bool = False
    bot_difficulty: str = "tactical"
    connected: bool = False
    disconnected_at: float | None = None
    temp_bot_takeover: bool = False
    username: str | None = None

    def is_occupied(self) -> bool:
        """Return True when a human or bot currently holds this seat."""
        return self.player_id is not None

    def to_public_dict(self, room_host_id: str | None, disconnect_timeout: float) -> dict[str, Any]:
        """Serialize seat state for room snapshots and public lobby summaries."""
        can_temp_bot = (
            self.player_id is not None
            and not self.is_bot
            and not self.connected
            and self.disconnected_at is not None
            and (time.time() - self.disconnected_at) >= disconnect_timeout
        )
        return {
            "seat_index": self.seat_index,
            "player_id": self.player_id,
            "user_id": self.user_id,
            "username": self.username,
            "name": self.name,
            "avatar_color": self.avatar_color,
            "is_bot": self.is_bot,
            "bot_difficulty": self.bot_difficulty,
            "connected": True if (self.is_bot and self.player_id is not None) else self.connected,
            "temp_bot_takeover": self.temp_bot_takeover,
            "can_temp_bot": can_temp_bot,
            "is_host": self.player_id is not None and self.player_id == room_host_id,
        }


@dataclass
class Room:
    """In-memory state for a waiting room or running match."""

    code: str
    game_id: str
    mode: str
    visibility: str = "public"
    requested_ranked: bool = True
    max_players: int = 4
    default_bot_difficulty: str = "tactical"
    config: dict[str, Any] = field(default_factory=dict)
    host_id: str | None = None
    match_id: str | None = None
    is_ranked: bool = False
    seed: int | None = None
    action_seq: int = 0
    paused: bool = False
    paused_at: float | None = None
    seats: list[Seat] = field(default_factory=list)
    game: Any = None
    bot_context: Any = None
    abort_votes: set[str] = field(default_factory=set)
    last_elo_summary: dict[str, Any] | None = None
    sockets: dict[str, WebSocket] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    loop: asyncio.AbstractEventLoop | None = None
    bot_task: asyncio.Task[Any] | None = None
    disconnect_tasks: dict[str, asyncio.Task[Any]] = field(default_factory=dict)
    plugin_timer_task: asyncio.Task[Any] | None = None
    plugin_timer_key: str | None = None
    plugin_timer_deadline: float | None = None
    plugin_timer_remaining: float | None = None
    all_disconnected_since: float | None = None
    _player_counter: int = 0

    def next_player_id(self) -> str:
        """Allocate a collision-free player_id within this room."""
        existing = {s.player_id for s in self.seats if s.player_id is not None}
        while True:
            self._player_counter += 1
            candidate = f"p{self._player_counter}"
            if candidate not in existing:
                return candidate

    def active_seats(self) -> list[Seat]:
        """Return all occupied seats within max_players."""
        return [s for s in self.seats[: self.max_players] if s.is_occupied()]

    def human_seats(self) -> list[Seat]:
        """Return all occupied human seats within max_players."""
        return [s for s in self.seats[: self.max_players] if s.is_occupied() and not s.is_bot]

    def has_connected_human(self) -> bool:
        """Return True if at least one human seat currently has an active connection."""
        return any(s.connected for s in self.human_seats())

    def seat_by_user_id(self, user_id: int) -> Seat | None:
        """Find the human seat belonging to user_id, if any."""
        for seat in self.seats:
            if seat.is_occupied() and not seat.is_bot and seat.user_id == user_id:
                return seat
        return None

    def seat_by_player_id(self, player_id: str | None) -> Seat | None:
        """Find an occupied seat matching player_id."""
        if not player_id:
            return None
        for seat in self.seats:
            if seat.player_id == player_id:
                return seat
        return None

    def would_be_ranked(self) -> bool:
        """Compute whether the current seat lineup qualifies for Ranked play."""
        active = self.active_seats()
        if not self.requested_ranked or self.mode != "multiplayer":
            return False
        if len(active) < 2 or any(s.is_bot for s in active):
            return False
        user_ids = {s.user_id for s in active if s.user_id is not None}
        return len(user_ids) == len(active)

    def to_public_dict(
        self,
        disconnect_timeout: float,
        metadata: GameMetadata | None = None,
        is_game_over: bool = False,
    ) -> dict[str, Any]:
        """Serialize room state for snapshots and REST summaries."""
        active = self.active_seats()
        started = self.game is not None
        scheduled_timeout: dict[str, Any] | None = None
        if self.plugin_timer_key is not None:
            scheduled_timeout = {
                "timer_key": self.plugin_timer_key,
                "expires_at": self.plugin_timer_deadline,
                "remaining_sec": self.plugin_timer_remaining,
            }
        return {
            "code": self.code,
            "game_id": self.game_id,
            "game_name": metadata.name if metadata is not None else self.game_id,
            "mode": self.mode,
            "visibility": self.visibility,
            "requested_ranked": self.requested_ranked,
            "is_ranked": self.is_ranked if started else self.would_be_ranked(),
            "max_players": self.max_players,
            "min_players": metadata.min_players if metadata is not None else 2,
            "default_bot_difficulty": self.default_bot_difficulty,
            "config": dict(self.config),
            "host_id": self.host_id,
            "match_id": self.match_id,
            "paused": self.paused,
            "started": started,
            "game_over": is_game_over,
            "abort_votes": sorted(self.abort_votes),
            "occupied_count": len(active),
            "human_count": len(self.human_seats()),
            "scheduled_timeout": scheduled_timeout,
            "seats": [
                s.to_public_dict(self.host_id, disconnect_timeout)
                for s in self.seats[: self.max_players]
            ],
        }


class RoomManager:
    """Game-agnostic manager for rooms, WebSockets, bots, timers, ELO, and recovery."""

    def __init__(
        self,
        registry: GameRegistry,
        db: PlatformDB,
        disconnect_timeout_sec: float = 60.0,
        bot_step_delay_sec: float = 0.85,
        inactivity_ttl_sec: float = 1800.0,
        reaper_interval_sec: float = 60.0,
    ) -> None:
        self.registry = registry
        self.db = db
        self.disconnect_timeout_sec = float(disconnect_timeout_sec)
        self.bot_step_delay_sec = float(bot_step_delay_sec)
        self.inactivity_ttl_sec = float(inactivity_ttl_sec)
        self.reaper_interval_sec = float(reaper_interval_sec)
        self.rooms: dict[str, Room] = {}
        self.lobby_sockets: dict[int, WebSocket] = {}
        self.app_loop: asyncio.AbstractEventLoop | None = None
        self._reaper_task: asyncio.Task[Any] | None = None
        self._user_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[int, asyncio.Lock]] = (
            weakref.WeakKeyDictionary()
        )

    # ------------------------------------------------------------------
    # Lifecycle, Recovery & Reaper
    # ------------------------------------------------------------------
    def startup(self, loop: asyncio.AbstractEventLoop | None = None) -> list[str]:
        """Restore persisted active matches and start the background inactivity reaper."""
        if loop is None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
        self.app_loop = loop
        restored = self.restore_active_matches()
        if self.app_loop is not None and not self.app_loop.is_closed():
            if self._reaper_task is None or self._reaper_task.done():
                self._reaper_task = self.app_loop.create_task(self._reaper_loop())
        return restored

    async def shutdown(self) -> None:
        """Cancel background tasks and detach sockets cleanly without abandoning matches."""
        tasks_to_cancel: list[asyncio.Task[Any]] = []
        reaper_task = self._reaper_task
        self._reaper_task = None
        if self._cancel_task(reaper_task) and reaper_task is not None:
            tasks_to_cancel.append(reaper_task)

        for room in list(self.rooms.values()):
            tasks_to_cancel.extend(self._cancel_room_tasks(room))

        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is not None:
            same_loop_tasks = [t for t in tasks_to_cancel if t.get_loop() is running]
            if same_loop_tasks:
                await asyncio.gather(*same_loop_tasks, return_exceptions=True)

    def restore_active_matches(self) -> list[str]:
        """Abandon stale matches past TTL and replay remaining in-progress matches from DB."""
        now = time.time()
        cutoff = now - self.inactivity_ttl_sec
        abandoned_ids = set(self.db.abandon_stale_in_progress_matches(cutoff_ts=cutoff, now=now))
        if abandoned_ids:
            for code in list(self.rooms.keys()):
                room = self.rooms[code]
                if room.match_id in abandoned_ids:
                    self._cancel_room_tasks(room)
                    self.rooms.pop(code, None)

        restored_codes: list[str] = []
        for match in self.db.list_in_progress_matches():
            code = match["room_code"]
            match_id = match["match_id"]
            if code in self.rooms or any(r.match_id == match_id for r in self.rooms.values()):
                continue

            game_id = match["game_id"]
            try:
                plugin = self.registry.get(game_id)
            except ActionError:
                continue
            meta = plugin.metadata()

            players_data = match["players"]
            raw_cfg = dict(match["config"])
            max_players = int(raw_cfg.get("max_players") or len(players_data) or meta.default_players)
            default_diff = str(raw_cfg.get("default_bot_difficulty") or "tactical")
            human_count = sum(1 for mp in players_data if not mp["is_bot"])
            inferred_mode = "solo" if (human_count <= 1 and len(players_data) > 1) else "multiplayer"
            mode = str(raw_cfg.get("mode") or inferred_mode)
            visibility = str(raw_cfg.get("visibility") or "private")
            requested_ranked = bool(raw_cfg.get("requested_ranked", match["is_ranked"]))
            plugin_config = plugin.validate_config(raw_cfg, max_players)

            total_slots = max(meta.max_players, max_players)
            seats = [Seat(seat_index=i) for i in range(total_slots)]
            max_p_num = 0
            for mp in players_data:
                idx = int(mp["seat_index"])
                is_bot = bool(mp["is_bot"])
                pid = mp["player_id"]
                max_p_num = max(max_p_num, _parse_player_num(pid))
                seats[idx] = Seat(
                    seat_index=idx,
                    player_id=pid,
                    user_id=mp["user_id"],
                    name=mp["player_name"],
                    avatar_color=mp.get("avatar_color") or (BOT_AVATAR_COLOR if is_bot else DEFAULT_AVATAR_COLOR),
                    is_bot=is_bot,
                    bot_difficulty=mp.get("bot_difficulty") or default_diff,
                    connected=True if is_bot else False,
                    disconnected_at=None if is_bot else now,
                    temp_bot_takeover=bool(mp.get("temp_bot_active", False)),
                    username=mp.get("username"),
                )

            host_user_id = match.get("host_user_id")
            host_seat = next(
                (s for s in seats[:max_players] if s.is_occupied() and not s.is_bot and s.user_id == host_user_id),
                None,
            )
            if host_seat is None:
                host_seat = next(
                    (s for s in seats[:max_players] if s.is_occupied() and not s.is_bot),
                    None,
                )

            player_cfgs = [
                {
                    "id": s.player_id,
                    "name": s.name,
                    "is_bot": s.is_bot,
                    "bot_difficulty": s.bot_difficulty,
                    "connected": True if s.is_bot else False,
                    "temp_bot_takeover": s.temp_bot_takeover,
                    "seat_index": s.seat_index,
                }
                for s in seats[:max_players]
                if s.is_occupied()
            ]
            game = plugin.create_game(player_cfgs, plugin_config, seed=int(match["seed"]))
            bot_context = plugin.create_bot_context(seed=int(match["seed"]))

            actions = self.db.get_match_actions(match_id)
            last_seq = 0
            for row in actions:
                plugin.execute_action(game, row["player_id"], copy.deepcopy(row["action"]))
                last_seq = int(row["seq"])
            plugin.sync_player_flags(game, seats[:max_players])

            room = Room(
                code=code,
                game_id=game_id,
                mode=mode,
                visibility=visibility,
                requested_ranked=requested_ranked,
                max_players=max_players,
                default_bot_difficulty=default_diff,
                config=plugin_config,
                host_id=host_seat.player_id if host_seat is not None else None,
                match_id=match_id,
                is_ranked=bool(match["is_ranked"]),
                seed=int(match["seed"]),
                action_seq=last_seq,
                seats=seats,
                game=game,
                bot_context=bot_context,
                all_disconnected_since=float(match["last_activity_at"]),
                _player_counter=max(max_p_num, len(players_data)),
            )
            self.rooms[code] = room
            self._finalize_game_if_needed(room)
            restored_codes.append(code)

        return restored_codes

    async def reap_inactive_rooms(self, now: float | None = None) -> list[str]:
        """Abandon any in-progress match whose human players have all been offline past TTL."""
        cur = time.time() if now is None else now
        abandoned_codes: list[str] = []
        for code in list(self.rooms.keys()):
            room = self.rooms.get(code)
            if room is None:
                continue
            async with room.lock:
                if room.code not in self.rooms or room.game is None:
                    continue
                plugin = self.registry.get(room.game_id)
                if plugin.is_game_over(room.game):
                    continue
                if room.has_connected_human():
                    continue
                if room.all_disconnected_since is None:
                    room.all_disconnected_since = cur
                    continue
                if (cur - room.all_disconnected_since) >= self.inactivity_ttl_sec:
                    await self._abandon_room_match_locked(room, reason="inactivity_timeout", now=cur)
                    abandoned_codes.append(code)
        return abandoned_codes

    async def _reaper_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self.reaper_interval_sec)
                await self.reap_inactive_rooms()
        except asyncio.CancelledError:
            return

    # ------------------------------------------------------------------
    # Queries & Public Lobby
    # ------------------------------------------------------------------
    def get_user_active_room(self, user_id: int) -> dict[str, Any] | None:
        """Return summary info for user_id's current waiting or in-progress room, if any."""
        for room in self.rooms.values():
            seat = room.seat_by_user_id(user_id)
            if seat is None:
                continue
            plugin = self.registry.get(room.game_id)
            if room.game is not None and plugin.is_game_over(room.game):
                continue
            started = room.game is not None
            return {
                "room_code": room.code,
                "game_id": room.game_id,
                "game_name": plugin.metadata().name,
                "mode": room.mode,
                "visibility": room.visibility,
                "player_id": seat.player_id,
                "started": started,
                "status": "in_progress" if started else "waiting",
                "is_ranked": room.is_ranked if started else room.would_be_ranked(),
            }
        return None

    def list_public_rooms(self, game_id: str) -> list[dict[str, Any]]:
        """List all open public multiplayer waiting rooms for game_id."""
        plugin = self.registry.get(game_id)
        meta = plugin.metadata()
        rooms_out: list[dict[str, Any]] = []
        for room in self.rooms.values():
            if (
                room.game_id == game_id
                and room.visibility == "public"
                and room.mode == "multiplayer"
                and room.game is None
            ):
                host_seat = room.seat_by_player_id(room.host_id)
                active = room.active_seats()
                rooms_out.append(
                    {
                        "code": room.code,
                        "room_code": room.code,
                        "game_id": room.game_id,
                        "game_name": meta.name,
                        "mode": room.mode,
                        "visibility": room.visibility,
                        "host_id": room.host_id,
                        "host_name": host_seat.name if host_seat else "",
                        "occupied_seats": len(active),
                        "human_seats": len(room.human_seats()),
                        "max_players": room.max_players,
                        "is_ranked": room.would_be_ranked(),
                        "requested_ranked": room.requested_ranked,
                        "default_bot_difficulty": room.default_bot_difficulty,
                        "config": dict(room.config),
                        "seats": [
                            s.to_public_dict(room.host_id, self.disconnect_timeout_sec)
                            for s in room.seats[: room.max_players]
                        ],
                    }
                )
        return rooms_out

    def count_active_stats_by_game(self) -> dict[str, dict[str, int]]:
        """Aggregate open_public_rooms and active_players across registered games."""
        stats: dict[str, dict[str, int]] = {
            meta.id: {"open_public_rooms": 0, "active_players": 0}
            for meta in self.registry.list_catalog()
        }
        for room in self.rooms.values():
            entry = stats.setdefault(room.game_id, {"open_public_rooms": 0, "active_players": 0})
            if room.visibility == "public" and room.mode == "multiplayer" and room.game is None:
                entry["open_public_rooms"] += 1
            entry["active_players"] += len(room.human_seats())
        return stats

    def get_room_summary(self, code: str) -> dict[str, Any]:
        """Return public room summary for code or raise ActionError('ROOM_NOT_FOUND')."""
        room = self.rooms.get(code.strip().upper())
        if room is None:
            raise ActionError("ROOM_NOT_FOUND", "Sala no encontrada.")
        return self._room_public_dict(room)

    # ------------------------------------------------------------------
    # Room Creation, Joining & Single-Active-Room Enforcement
    # ------------------------------------------------------------------
    def _generate_code(self, prefix: str) -> str:
        clean_prefix = (prefix or "MESA").strip().upper()
        for _ in range(100):
            suffix = "".join(secrets.choice(ROOM_CODE_ALPHABET) for _ in range(4))
            code = f"{clean_prefix}-{suffix}"
            if code not in self.rooms:
                return code
        return f"{clean_prefix}-{secrets.token_hex(3).upper()}"

    def _validate_difficulty(self, meta: GameMetadata, bot_difficulty: str) -> str:
        allowed = [d[0] for d in meta.bot_difficulties]
        if allowed and bot_difficulty not in allowed:
            raise ActionError("INVALID_DIFFICULTY", "Dificultad de IA inválida.")
        return bot_difficulty

    def _get_user_lock(self, user_id: int) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        loop_locks = self._user_locks.get(loop)
        if loop_locks is None:
            loop_locks = {}
            self._user_locks[loop] = loop_locks
        lock = loop_locks.get(user_id)
        if lock is None:
            lock = asyncio.Lock()
            loop_locks[user_id] = lock
        return lock

    def _enforce_user_on_room(
        self,
        room: Room,
        user_id: int,
        check_only: bool,
    ) -> tuple[WebSocket | None, bool, bool] | None:
        """Check or detach user_id from a single room; async callers hold room.lock."""
        seat = room.seat_by_user_id(user_id)
        if seat is None:
            return None
        plugin = self.registry.get(room.game_id)
        if room.game is not None and not plugin.is_game_over(room.game):
            raise ActionError(
                "ACTIVE_MATCH_IN_PROGRESS",
                "Ya tienes una partida en curso. Retómala o abandónala primero.",
                extra={"active_room_code": room.code},
            )
        if check_only or seat.player_id is None:
            return None
        was_public_waiting = (
            room.visibility == "public" and room.mode == "multiplayer" and room.game is None
        )
        ws_leaving, still_alive = self._detach_human_seat(room, seat.player_id)
        return (ws_leaving, still_alive, was_public_waiting)

    def _enforce_single_active_room(
        self,
        user_id: int,
        target_code: str | None,
        check_only: bool = False,
    ) -> None:
        for room in list(self.rooms.values()):
            if target_code is not None and room.code == target_code:
                continue
            detached = self._enforce_user_on_room(room, user_id, check_only=check_only)
            if detached is None:
                continue
            ws_leaving, still_alive, was_public_waiting = detached
            if ws_leaving is not None:
                self._schedule_coro(
                    lambda ws=ws_leaving: self._close_socket_quietly(ws, code=1000, reason="Cambió de sala"),
                    room=room,
                )
            if still_alive:
                self._schedule_coro(
                    lambda r=room: self._broadcast_state_locked(r),
                    room=room,
                )
            if was_public_waiting:
                self._schedule_coro(lambda gid=room.game_id: self._broadcast_lobby(gid))

    async def _enforce_single_active_room_async(
        self,
        user_id: int,
        target_code: str | None,
        check_only: bool = False,
    ) -> None:
        for room in list(self.rooms.values()):
            if target_code is not None and room.code == target_code:
                continue
            if room.seat_by_user_id(user_id) is None:
                continue
            ws_leaving: WebSocket | None = None
            was_public_waiting = False
            async with room.lock:
                if self.rooms.get(room.code) is not room:
                    continue
                detached = self._enforce_user_on_room(room, user_id, check_only=check_only)
                if detached is None:
                    continue
                ws_leaving, still_alive, was_public_waiting = detached
                if still_alive:
                    await self._broadcast_state(room, events=[])
            if ws_leaving is not None:
                await self._close_socket_quietly(ws_leaving, code=1000, reason="Cambió de sala")
            if was_public_waiting:
                await self._broadcast_lobby(room.game_id)

    def _validate_create_room_params(
        self,
        game_id: str,
        mode: str,
        visibility: str,
        max_players: int | None,
        bot_difficulty: str,
        config: dict[str, Any] | None,
    ) -> tuple[GameMetadata, int, dict[str, Any], str]:
        plugin = self.registry.get(game_id)
        meta = plugin.metadata()

        if mode not in ("solo", "multiplayer"):
            raise ActionError("INVALID_MODE", "Modo de sala inválido.")
        if visibility not in ("public", "private"):
            raise ActionError("INVALID_VISIBILITY", "Visibilidad de sala inválida.")

        mp = meta.default_players if max_players is None else max_players
        if isinstance(mp, bool) or not isinstance(mp, int) or not (meta.min_players <= mp <= meta.max_players):
            raise ActionError(
                "INVALID_MAX_PLAYERS",
                f"{meta.name} admite entre {meta.min_players} y {meta.max_players} jugadores.",
            )
        validated_config = plugin.validate_config(config or {}, mp)
        diff = self._validate_difficulty(meta, bot_difficulty)
        return meta, mp, validated_config, diff

    def _build_and_register_room(
        self,
        user: dict[str, Any],
        meta: GameMetadata,
        mode: str,
        visibility: str,
        ranked: bool,
        max_players: int,
        diff: str,
        validated_config: dict[str, Any],
    ) -> tuple[Room, dict[str, Any]]:
        user_id = int(user["id"])
        effective_visibility = "private" if mode == "solo" else visibility
        effective_ranked = False if mode == "solo" else bool(ranked)
        code = self._generate_code(meta.code_prefix)
        room = Room(
            code=code,
            game_id=meta.id,
            mode=mode,
            visibility=effective_visibility,
            requested_ranked=effective_ranked,
            max_players=max_players,
            default_bot_difficulty=diff,
            config=validated_config,
            seats=[Seat(seat_index=i) for i in range(meta.max_players)],
        )

        host_id = room.next_player_id()
        room.seats[0].player_id = host_id
        room.seats[0].user_id = user_id
        room.seats[0].username = user.get("username")
        room.seats[0].name = _clean_display_name(user)
        room.seats[0].avatar_color = user.get("avatar_color") or DEFAULT_AVATAR_COLOR
        room.seats[0].is_bot = False
        room.host_id = host_id

        if mode == "solo":
            for i in range(1, max_players):
                room.seats[i].player_id = room.next_player_id()
                room.seats[i].user_id = None
                room.seats[i].name = BOT_NAMES[i % len(BOT_NAMES)]
                room.seats[i].avatar_color = BOT_AVATAR_COLOR
                room.seats[i].is_bot = True
                room.seats[i].bot_difficulty = diff
                room.seats[i].connected = True
            self._init_game(room)

        self.rooms[code] = room
        return room, {
            "room_code": code,
            "player_id": host_id,
            "room": self._room_public_dict(room),
        }

    def create_room(
        self,
        user: dict[str, Any],
        game_id: str,
        mode: str = "multiplayer",
        visibility: str = "public",
        ranked: bool = True,
        max_players: int | None = None,
        bot_difficulty: str = "tactical",
        config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a waiting room (or immediate solo match) for an authenticated user.

        Intended for synchronous unit tests and off-loop callers; async route handlers
        should use ``create_room_async`` so previous-room locks are acquired cleanly.
        """
        meta, mp, validated_config, diff = self._validate_create_room_params(
            game_id, mode, visibility, max_players, bot_difficulty, config
        )
        self._enforce_single_active_room(int(user["id"]), target_code=None)
        room, payload = self._build_and_register_room(
            user, meta, mode, visibility, ranked, mp, diff, validated_config
        )
        if room.visibility == "public" and room.mode == "multiplayer":
            self._schedule_coro(lambda gid=room.game_id: self._broadcast_lobby(gid))
        return payload

    async def create_room_async(
        self,
        user: dict[str, Any],
        game_id: str,
        mode: str = "multiplayer",
        visibility: str = "public",
        ranked: bool = True,
        max_players: int | None = None,
        bot_difficulty: str = "tactical",
        config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Async variant of create_room that acquires previous-room locks before detaching."""
        meta, mp, validated_config, diff = self._validate_create_room_params(
            game_id, mode, visibility, max_players, bot_difficulty, config
        )
        user_id = int(user["id"])
        async with self._get_user_lock(user_id):
            await self._enforce_single_active_room_async(user_id, target_code=None)
            room, payload = self._build_and_register_room(
                user, meta, mode, visibility, ranked, mp, diff, validated_config
            )
        if room.visibility == "public" and room.mode == "multiplayer":
            await self._broadcast_lobby(room.game_id)
        return payload

    def _seat_user_in_room(self, room: Room, user: dict[str, Any], open_seat: Seat) -> str:
        pid = room.next_player_id()
        open_seat.player_id = pid
        open_seat.user_id = int(user["id"])
        open_seat.username = user.get("username")
        open_seat.name = _clean_display_name(user)
        open_seat.avatar_color = user.get("avatar_color") or DEFAULT_AVATAR_COLOR
        open_seat.is_bot = False
        open_seat.connected = False
        open_seat.disconnected_at = None
        open_seat.temp_bot_takeover = False
        return pid

    def join_room(self, user: dict[str, Any], code: str) -> dict[str, Any]:
        """Seat an authenticated user in room code, or return their existing seat idempotently.

        Intended for synchronous unit tests and off-loop callers; async route handlers
        should use ``join_room_async`` so room locks are acquired cleanly.
        """
        norm_code = code.strip().upper()
        room = self.rooms.get(norm_code)
        if room is None:
            raise ActionError("ROOM_NOT_FOUND", "No existe una sala con ese código.")

        user_id = int(user["id"])
        existing = room.seat_by_user_id(user_id)
        if existing is not None and existing.player_id is not None:
            return {
                "room_code": room.code,
                "player_id": existing.player_id,
                "room": self._room_public_dict(room),
            }

        # Block before checking target state so active matches always surface ACTIVE_MATCH_IN_PROGRESS
        self._enforce_single_active_room(user_id, target_code=room.code, check_only=True)

        if room.game is not None:
            raise ActionError("GAME_ALREADY_STARTED", "La partida en esta sala ya comenzó.")

        open_seat = next((s for s in room.seats[: room.max_players] if not s.is_occupied()), None)
        if open_seat is None:
            raise ActionError("ROOM_FULL", "La sala está llena.")

        # Auto-leave any waiting or finished room only after verifying target room is joinable
        self._enforce_single_active_room(user_id, target_code=room.code, check_only=False)

        pid = self._seat_user_in_room(room, user, open_seat)

        self._schedule_coro(lambda r=room: self._broadcast_state_locked(r), room=room)
        if room.visibility == "public" and room.mode == "multiplayer":
            self._schedule_coro(lambda gid=room.game_id: self._broadcast_lobby(gid))

        return {
            "room_code": room.code,
            "player_id": pid,
            "room": self._room_public_dict(room),
        }

    async def join_room_async(self, user: dict[str, Any], code: str) -> dict[str, Any]:
        """Async variant of join_room that locks rooms across checks, detachment, and seating."""
        norm_code = code.strip().upper()
        user_id = int(user["id"])

        async with self._get_user_lock(user_id):
            room = self.rooms.get(norm_code)
            if room is None:
                raise ActionError("ROOM_NOT_FOUND", "No existe una sala con ese código.")

            async with room.lock:
                if self.rooms.get(norm_code) is not room:
                    raise ActionError("ROOM_NOT_FOUND", "No existe una sala con ese código.")
                existing = room.seat_by_user_id(user_id)
                if existing is not None and existing.player_id is not None:
                    return {
                        "room_code": room.code,
                        "player_id": existing.player_id,
                        "room": self._room_public_dict(room),
                    }

            # Block before checking target state so active matches always surface ACTIVE_MATCH_IN_PROGRESS
            await self._enforce_single_active_room_async(user_id, target_code=room.code, check_only=True)

            async with room.lock:
                if self.rooms.get(norm_code) is not room:
                    raise ActionError("ROOM_NOT_FOUND", "No existe una sala con ese código.")
                if room.game is not None:
                    raise ActionError("GAME_ALREADY_STARTED", "La partida en esta sala ya comenzó.")
                if next((s for s in room.seats[: room.max_players] if not s.is_occupied()), None) is None:
                    raise ActionError("ROOM_FULL", "La sala está llena.")

            # Auto-leave any waiting or finished room only after verifying target room is joinable
            await self._enforce_single_active_room_async(user_id, target_code=room.code, check_only=False)

            async with room.lock:
                if self.rooms.get(norm_code) is not room:
                    raise ActionError("ROOM_NOT_FOUND", "No existe una sala con ese código.")
                existing = room.seat_by_user_id(user_id)
                if existing is not None and existing.player_id is not None:
                    return {
                        "room_code": room.code,
                        "player_id": existing.player_id,
                        "room": self._room_public_dict(room),
                    }
                if room.game is not None:
                    raise ActionError("GAME_ALREADY_STARTED", "La partida en esta sala ya comenzó.")
                open_seat = next((s for s in room.seats[: room.max_players] if not s.is_occupied()), None)
                if open_seat is None:
                    raise ActionError("ROOM_FULL", "La sala está llena.")

                pid = self._seat_user_in_room(room, user, open_seat)
                await self._broadcast_state(room, events=[])
                payload = {
                    "room_code": room.code,
                    "player_id": pid,
                    "room": self._room_public_dict(room),
                }
                should_broadcast_lobby = room.visibility == "public" and room.mode == "multiplayer"

        if should_broadcast_lobby:
            await self._broadcast_lobby(room.game_id)

        return payload

    # ------------------------------------------------------------------
    # WebSocket Lobby & Room Connections
    # ------------------------------------------------------------------
    async def connect_lobby_socket(self, ws: WebSocket, game_id: str | None = None) -> None:
        """Accept a lobby WebSocket and push initial public room lists."""
        await ws.accept()
        self.lobby_sockets[id(ws)] = ws
        target_ids = [game_id] if game_id is not None else [p.metadata().id for p in self.registry.list_playable()]
        for gid in target_ids:
            await ws.send_json(
                {
                    "type": "lobby_rooms",
                    "game_id": gid,
                    "rooms": self.list_public_rooms(gid),
                }
            )

    async def disconnect_lobby_socket(self, ws: WebSocket) -> None:
        """Unregister a lobby WebSocket."""
        self.lobby_sockets.pop(id(ws), None)

    async def connect_socket(
        self,
        code: str,
        user: dict[str, Any],
        ws: WebSocket,
    ) -> tuple[Room, Seat] | None:
        """Authenticate seat ownership, attach WebSocket, reclaim temp bot, and sync state."""
        norm_code = code.strip().upper()
        room = self.rooms.get(norm_code)
        if room is None:
            await ws.close(code=4004, reason="Sala no encontrada")
            return None

        user_id = int(user["id"])
        seat = room.seat_by_user_id(user_id)
        if seat is None or seat.player_id is None:
            await ws.close(code=4003, reason="No perteneces a esta sala")
            return None

        await ws.accept()
        plugin = self.registry.get(room.game_id)
        host_promoted = False
        old_ws: WebSocket | None = None
        close_args: tuple[int, str] | None = None

        async with room.lock:
            if self.rooms.get(norm_code) is not room:
                close_args = (4004, "Sala no encontrada")
            elif room.seat_by_user_id(user_id) is not seat or seat.player_id is None:
                close_args = (4003, "No perteneces a esta sala")
            else:
                room.loop = asyncio.get_running_loop()
                old_ws = room.sockets.get(seat.player_id)
                room.sockets[seat.player_id] = ws
                seat.connected = True
                seat.disconnected_at = None
                room.all_disconnected_since = None

                disc_task = room.disconnect_tasks.pop(seat.player_id, None)
                self._cancel_task(disc_task)

                game_over = room.game is not None and plugin.is_game_over(room.game)
                if seat.temp_bot_takeover and not game_over:
                    seat.temp_bot_takeover = False
                    if room.match_id is not None:
                        self.db.set_temp_bot_active(room.match_id, seat.seat_index, False)

                if room.host_id != seat.player_id:
                    host_seat = room.seat_by_player_id(room.host_id)
                    if host_seat is None or (
                        not host_seat.is_bot
                        and not host_seat.connected
                        and host_seat.disconnected_at is not None
                        and (time.time() - host_seat.disconnected_at) >= self.disconnect_timeout_sec
                    ):
                        room.host_id = seat.player_id
                        host_promoted = True
                        if room.match_id is not None:
                            self.db.update_match_host(room.match_id, seat.user_id)

                if room.game is not None:
                    plugin.sync_player_flags(room.game, room.seats[: room.max_players])

                try:
                    await self._send_snapshot(room, seat.player_id, ws, events=[])
                except Exception:
                    if room.sockets.get(seat.player_id) is ws:
                        room.sockets.pop(seat.player_id, None)
                    self._mark_disconnected(room, seat.player_id)
                    await self._broadcast_state(room, events=[])
                    if old_ws is not None and old_ws is not ws:
                        await self._close_socket_quietly(old_ws, code=4000, reason="Reconectado en otra pestaña")
                    if host_promoted and room.game is None and room.visibility == "public":
                        await self._broadcast_lobby(room.game_id)
                    raise

                await self._broadcast_state(room, events=[], exclude={seat.player_id})

                if room.game is not None and not game_over and not room.paused:
                    self._sync_plugin_timer(room)
                    self._ensure_bot_loop(room)

        if close_args is not None:
            await self._close_socket_quietly(ws, code=close_args[0], reason=close_args[1])
            return None

        if host_promoted and room.game is None and room.visibility == "public":
            await self._broadcast_lobby(room.game_id)

        if old_ws is not None and old_ws is not ws:
            await self._close_socket_quietly(old_ws, code=4000, reason="Reconectado en otra pestaña")

        return room, seat

    async def disconnect_socket(self, room: Room, player_id: str, ws: WebSocket) -> None:
        """Handle WebSocket disconnection and arm host-failover timeout."""
        async with room.lock:
            if room.sockets.get(player_id) is not ws:
                return
            room.sockets.pop(player_id, None)
            if self._mark_disconnected(room, player_id):
                await self._broadcast_state(room, events=[])

    # ------------------------------------------------------------------
    # Message Dispatch & Room Controls
    # ------------------------------------------------------------------
    async def handle_message(self, room: Room, player_id: str, data: dict[str, Any]) -> None:
        """Route a room control or game action message under the room lock."""
        msg_type = data.get("type")
        try:
            async with room.lock:
                if self.rooms.get(room.code) is not room or room.seat_by_player_id(player_id) is None:
                    return
                plugin = self.registry.get(room.game_id)

                if msg_type == "configure_room":
                    was_public = room.visibility == "public" and room.mode == "multiplayer"
                    self._handle_configure_room(room, player_id, data, plugin)
                    await self._broadcast_state(room, events=[])
                    if was_public or (room.visibility == "public" and room.mode == "multiplayer"):
                        await self._broadcast_lobby(room.game_id)
                    return

                if msg_type == "set_seat_bot":
                    self._handle_set_seat_bot(room, player_id, data, plugin)
                    await self._broadcast_state(room, events=[])
                    if room.visibility == "public" and room.mode == "multiplayer":
                        await self._broadcast_lobby(room.game_id)
                    return

                if msg_type == "leave_room":
                    if room.game is not None and not plugin.is_game_over(room.game):
                        raise ActionError(
                            "GAME_IN_PROGRESS",
                            "No puedes liberar el asiento mientras la partida está en curso.",
                        )
                    was_public_waiting = (
                        room.visibility == "public" and room.mode == "multiplayer" and room.game is None
                    )
                    ws_leaving, still_alive = self._detach_human_seat(room, player_id)
                    if still_alive:
                        await self._broadcast_state(room, events=[])
                    if was_public_waiting:
                        await self._broadcast_lobby(room.game_id)
                    if ws_leaving is not None:
                        try:
                            await ws_leaving.close(code=1000, reason="Salió de la sala")
                        except Exception:
                            pass
                    return

                if msg_type == "start_game":
                    self._require_host(room, player_id)
                    if room.game is not None:
                        raise ActionError("ALREADY_STARTED", "La partida ya comenzó.")
                    was_public = room.visibility == "public" and room.mode == "multiplayer"
                    self._init_game(room)
                    events = plugin.get_initial_events(room.game)
                    self._finalize_game_if_needed(room)
                    self._sync_plugin_timer(room)
                    await self._broadcast_state(room, events=events)
                    if was_public:
                        await self._broadcast_lobby(room.game_id)
                    self._ensure_bot_loop(room)
                    return

                if msg_type == "rematch":
                    self._require_host(room, player_id)
                    if room.game is None or not plugin.is_game_over(room.game):
                        raise ActionError("NOT_FINISHED", "La partida aún no termina.")
                    if room.mode == "solo":
                        self._init_game(room)
                        events = plugin.get_initial_events(room.game)
                        self._finalize_game_if_needed(room)
                        self._sync_plugin_timer(room)
                        await self._broadcast_state(room, events=events)
                        self._ensure_bot_loop(room)
                    else:
                        self._reset_to_waiting_room(room)
                        await self._broadcast_state(room, events=[])
                        if room.visibility == "public":
                            await self._broadcast_lobby(room.game_id)
                    return

                if msg_type == "pause_room":
                    self._require_host(room, player_id)
                    if not room.paused:
                        now = time.time()
                        room.paused = True
                        room.paused_at = now
                        self._cancel_plugin_timer_task(room)
                        if room.plugin_timer_key is not None and room.plugin_timer_deadline is not None:
                            room.plugin_timer_remaining = max(0.02, room.plugin_timer_deadline - now)
                            room.plugin_timer_deadline = None
                    await self._broadcast_state(room, events=[])
                    return

                if msg_type == "resume_room":
                    self._require_host(room, player_id)
                    room.paused = False
                    room.paused_at = None
                    if room.game is not None and not plugin.is_game_over(room.game):
                        self._sync_plugin_timer(room)
                    await self._broadcast_state(room, events=[])
                    if room.game is not None and not plugin.is_game_over(room.game):
                        self._ensure_bot_loop(room)
                    return

                if msg_type == "set_temp_bot":
                    self._require_host(room, player_id)
                    target_pid = str(data.get("player_id", ""))
                    enabled = bool(data.get("enabled", True))
                    seat = room.seat_by_player_id(target_pid)
                    if seat is None or seat.is_bot:
                        raise ActionError("INVALID_SEAT", "Asiento humano inválido.")
                    if enabled and seat.connected:
                        raise ActionError(
                            "PLAYER_CONNECTED",
                            "El jugador está conectado; no requiere relevo de bot.",
                        )
                    seat.temp_bot_takeover = enabled
                    if room.match_id is not None:
                        self.db.set_temp_bot_active(room.match_id, seat.seat_index, enabled)
                    if room.game is not None:
                        plugin.sync_player_flags(room.game, room.seats[: room.max_players])
                    await self._broadcast_state(room, events=[])
                    if enabled and room.game is not None and not room.paused:
                        self._ensure_bot_loop(room)
                    return

                if msg_type == "abandon_match":
                    if room.game is None:
                        raise ActionError("NOT_STARTED", "La partida todavía no inicia.")
                    if plugin.is_game_over(room.game):
                        raise ActionError("ALREADY_FINISHED", "La partida ya terminó.")
                    if room.is_ranked:
                        raise ActionError(
                            "RANKED_REQUIRES_VOTE",
                            "Las partidas Ranked requieren votación unánime para cancelarse.",
                        )
                    seat = room.seat_by_player_id(player_id)
                    if seat is None or seat.is_bot:
                        raise ActionError("INVALID_SEAT", "Asiento inválido.")
                    if room.mode != "solo":
                        self._require_host(room, player_id)
                    await self._abandon_room_match_locked(room, reason="abandoned", now=time.time())
                    return

                if msg_type == "vote_abort":
                    if room.game is None:
                        raise ActionError("NOT_STARTED", "La partida todavía no inicia.")
                    if plugin.is_game_over(room.game):
                        raise ActionError("ALREADY_FINISHED", "La partida ya terminó.")
                    if not room.is_ranked:
                        raise ActionError(
                            "NOT_RANKED",
                            "La votación de cancelación solo aplica a partidas Ranked.",
                        )
                    seat = room.seat_by_player_id(player_id)
                    if seat is None or seat.is_bot:
                        raise ActionError("INVALID_SEAT", "Solo los jugadores humanos pueden votar.")
                    vote = bool(data["vote"]) if "vote" in data else True
                    if vote:
                        room.abort_votes.add(player_id)
                    else:
                        room.abort_votes.discard(player_id)
                    human_pids = {s.player_id for s in room.human_seats() if s.player_id is not None}
                    if human_pids and human_pids.issubset(room.abort_votes):
                        await self._abandon_room_match_locked(room, reason="vote_abort", now=time.time())
                        return
                    await self._broadcast_state(room, events=[])
                    return

                # Regular game action routed to the GamePlugin
                if room.game is None:
                    raise ActionError("NOT_STARTED", "La partida todavía no inicia.")
                if plugin.is_game_over(room.game):
                    raise ActionError("GAME_OVER", "La partida ya terminó.")
                if room.paused:
                    raise ActionError("ROOM_PAUSED", "La partida está pausada por el anfitrión.")

                await self._execute_and_persist_action(room, plugin, player_id, data)

        except ActionError as exc:
            ws = room.sockets.get(player_id)
            if ws is not None:
                payload: dict[str, Any] = {
                    "type": "error",
                    "code": exc.code,
                    "message": exc.message,
                }
                if exc.extra is not None:
                    payload["extra"] = dict(exc.extra)
                try:
                    await ws.send_json(payload)
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Internal Game Lifecycle, Timers, Bots & Persistence
    # ------------------------------------------------------------------
    def _init_game(self, room: Room) -> None:
        plugin = self.registry.get(room.game_id)
        meta = plugin.metadata()
        active_seats = room.active_seats()
        if len(active_seats) < meta.min_players:
            raise ActionError(
                "NOT_ENOUGH_PLAYERS",
                f"Se necesitan al menos {meta.min_players} jugadores (humanos o bots) para iniciar.",
            )

        # Compact occupied seats into contiguous 0..N-1 slots matching DB match_players
        total_slots = max(meta.max_players, len(active_seats))
        compacted = [Seat(seat_index=i) for i in range(total_slots)]
        for new_idx, seat in enumerate(active_seats):
            seat.seat_index = new_idx
            seat.temp_bot_takeover = False
            compacted[new_idx] = seat
        room.seats = compacted
        room.max_players = len(active_seats)

        room.is_ranked = room.would_be_ranked()
        seed = secrets.randbelow(2**31 - 1) + 1
        room.seed = seed
        room.match_id = uuid.uuid4().hex
        room.action_seq = 0
        room.paused = False
        room.paused_at = None
        room.abort_votes.clear()
        room.last_elo_summary = None
        self._clear_plugin_timer(room)

        player_cfgs = [
            {
                "id": s.player_id,
                "name": s.name,
                "is_bot": s.is_bot,
                "bot_difficulty": s.bot_difficulty,
                "connected": True if s.is_bot else s.connected,
                "temp_bot_takeover": False,
                "seat_index": s.seat_index,
            }
            for s in active_seats
        ]
        room.game = plugin.create_game(player_cfgs, room.config, seed=seed)
        room.bot_context = plugin.create_bot_context(seed=seed)

        host_seat = room.seat_by_player_id(room.host_id)
        host_user_id = host_seat.user_id if host_seat and not host_seat.is_bot else None
        config_to_store = {
            **room.config,
            "max_players": room.max_players,
            "default_bot_difficulty": room.default_bot_difficulty,
            "mode": room.mode,
            "visibility": room.visibility,
            "requested_ranked": room.requested_ranked,
        }
        db_seats = [
            {
                "seat_index": s.seat_index,
                "player_id": s.player_id,
                "user_id": s.user_id,
                "player_name": s.name,
                "is_bot": s.is_bot,
                "bot_difficulty": s.bot_difficulty,
                "temp_bot_active": False,
            }
            for s in active_seats
        ]
        now = time.time()
        self.db.create_match(
            match_id=room.match_id,
            room_code=room.code,
            game_id=room.game_id,
            is_ranked=room.is_ranked,
            seed=seed,
            config=config_to_store,
            host_user_id=host_user_id,
            seats=db_seats,
            started_at=now,
        )
        room.all_disconnected_since = None if room.has_connected_human() else now

    def _reset_to_waiting_room(self, room: Room) -> None:
        bot_task = room.bot_task
        room.bot_task = None
        self._cancel_task(bot_task)
        self._clear_plugin_timer(room)
        room.game = None
        room.match_id = None
        room.seed = None
        room.action_seq = 0
        room.is_ranked = False
        room.paused = False
        room.paused_at = None
        room.abort_votes.clear()
        room.last_elo_summary = None
        room.bot_context = None
        room.all_disconnected_since = None
        for seat in room.seats:
            seat.temp_bot_takeover = False

    async def _execute_and_persist_action(
        self,
        room: Room,
        plugin: GamePlugin,
        player_id: str,
        action: dict[str, Any],
    ) -> None:
        action_to_log = copy.deepcopy(action)
        events = plugin.execute_action(room.game, player_id, copy.deepcopy(action))
        room.action_seq += 1
        if room.match_id is not None:
            self.db.append_match_action(
                room.match_id,
                room.action_seq,
                player_id,
                action_to_log,
                time.time(),
            )
        self._finalize_game_if_needed(room)
        self._sync_plugin_timer(room)
        await self._broadcast_state(room, events=events)
        self._ensure_bot_loop(room)

    def _finalize_game_if_needed(self, room: Room) -> bool:
        if room.game is None or room.match_id is None:
            return False
        plugin = self.registry.get(room.game_id)
        if not plugin.is_game_over(room.game):
            return False
        if room.last_elo_summary is not None:
            return False

        bot_task = room.bot_task
        room.bot_task = None
        self._cancel_task(bot_task)
        self._clear_plugin_timer(room)

        rankings = plugin.get_rankings(room.game)
        ranking_dicts = [r.to_dict() for r in rankings]
        rank_by_pid = {r.player_id: r for r in rankings}

        human_seats = room.human_seats()
        effective_ranked = bool(
            room.is_ranked
            and not any(s.temp_bot_takeover for s in human_seats)
            and len(human_seats) >= 2
        )

        elo_updates_db: dict[int, dict[str, Any]] = {}
        elo_players_summary: list[dict[str, Any]] = []

        if effective_ranked:
            entries: list[EloEntry] = []
            for seat in human_seats:
                assert seat.user_id is not None and seat.player_id is not None
                rating_row = self.db.get_or_init_rating(seat.user_id, room.game_id)
                r_entry = rank_by_pid[seat.player_id]
                entries.append(
                    EloEntry(
                        user_id=seat.user_id,
                        rating=float(rating_row["elo"]),
                        games_played=int(rating_row["games_played"]),
                        rank=int(r_entry.rank),
                    )
                )
            computed = compute_elo_updates(entries)
            for uid, upd in computed.items():
                elo_updates_db[uid] = {
                    "before": upd.before,
                    "after": upd.after,
                    "delta": upd.delta,
                    "outcome": upd.outcome,
                }
            ordered_humans = sorted(
                human_seats,
                key=lambda s: (rank_by_pid[s.player_id].rank if s.player_id in rank_by_pid else 99, s.seat_index),
            )
            for seat in ordered_humans:
                assert seat.user_id is not None and seat.player_id is not None
                upd = computed[seat.user_id]
                r_entry = rank_by_pid[seat.player_id]
                elo_players_summary.append(
                    {
                        "player_id": seat.player_id,
                        "user_id": seat.user_id,
                        "name": seat.name,
                        "rank": r_entry.rank,
                        "score": r_entry.score,
                        "before": upd.before,
                        "after": upd.after,
                        "delta": upd.delta,
                        "outcome": upd.outcome,
                    }
                )
        else:
            ordered_all = sorted(
                room.active_seats(),
                key=lambda s: (rank_by_pid[s.player_id].rank if s.player_id in rank_by_pid else 99, s.seat_index),
            )
            for seat in ordered_all:
                r_entry = rank_by_pid.get(seat.player_id) if seat.player_id else None
                elo_players_summary.append(
                    {
                        "player_id": seat.player_id,
                        "user_id": seat.user_id,
                        "name": seat.name,
                        "rank": r_entry.rank if r_entry else None,
                        "score": r_entry.score if r_entry else None,
                        "before": None,
                        "after": None,
                        "delta": None,
                        "outcome": None,
                    }
                )

        self.db.finalize_match(
            room.match_id,
            effective_ranked,
            ranking_dicts,
            elo_updates_db,
            time.time(),
        )
        room.is_ranked = effective_ranked
        room.last_elo_summary = {
            "is_ranked": effective_ranked,
            "players": elo_players_summary,
        }
        return True

    async def _abandon_room_match_locked(self, room: Room, reason: str, now: float) -> None:
        if room.match_id is not None:
            self.db.abandon_match(room.match_id, now)
        self._cancel_room_tasks(room)
        self.rooms.pop(room.code, None)

        notice = {
            "type": "match_abandoned",
            "room_code": room.code,
            "game_id": room.game_id,
            "reason": reason,
        }
        sockets = list(room.sockets.values())
        room.sockets.clear()
        for ws in sockets:
            try:
                await ws.send_json(notice)
            except Exception:
                pass
            try:
                await ws.close(code=1000, reason="Partida abandonada")
            except Exception:
                pass
        await self._broadcast_lobby(room.game_id)

    def _detach_human_seat(self, room: Room, player_id: str) -> tuple[WebSocket | None, bool]:
        seat = room.seat_by_player_id(player_id)
        if seat is None or seat.is_bot:
            return (None, room.code in self.rooms)

        idx = seat.seat_index
        disc_task = room.disconnect_tasks.pop(player_id, None)
        self._cancel_task(disc_task)
        ws_leaving = room.sockets.pop(player_id, None)
        room.abort_votes.discard(player_id)
        room.seats[idx] = Seat(seat_index=idx)

        remaining_humans = room.human_seats()
        if not remaining_humans:
            self._cancel_room_tasks(room)
            self.rooms.pop(room.code, None)
            return (ws_leaving, False)

        if room.host_id == player_id:
            connected_humans = [s for s in remaining_humans if s.connected]
            room.host_id = connected_humans[0].player_id if connected_humans else remaining_humans[0].player_id
        return (ws_leaving, True)

    def _require_host(self, room: Room, player_id: str) -> None:
        if room.host_id != player_id:
            raise ActionError("NOT_HOST", "Solo el anfitrión puede realizar esa acción.")

    def _handle_configure_room(
        self,
        room: Room,
        player_id: str,
        data: dict[str, Any],
        plugin: GamePlugin,
    ) -> None:
        self._require_host(room, player_id)
        if room.game is not None:
            raise ActionError("ALREADY_STARTED", "No puedes cambiar ajustes tras iniciar.")

        meta = plugin.metadata()

        new_visibility = room.visibility
        if "visibility" in data:
            vis = str(data["visibility"])
            if vis not in ("public", "private"):
                raise ActionError("INVALID_VISIBILITY", "Visibilidad de sala inválida.")
            new_visibility = "private" if room.mode == "solo" else vis

        new_requested_ranked = room.requested_ranked
        if "ranked" in data or "requested_ranked" in data:
            val = data["ranked"] if "ranked" in data else data["requested_ranked"]
            new_requested_ranked = False if room.mode == "solo" else bool(val)

        new_max_players = room.max_players
        if "max_players" in data:
            raw_mp = data["max_players"]
            if isinstance(raw_mp, bool) or not isinstance(raw_mp, int):
                raise ActionError("INVALID_MAX_PLAYERS", "Número de jugadores inválido.")
            if not (meta.min_players <= raw_mp <= meta.max_players):
                raise ActionError(
                    "INVALID_MAX_PLAYERS",
                    f"{meta.name} admite entre {meta.min_players} y {meta.max_players} jugadores.",
                )
            for seat in room.seats[raw_mp:]:
                if seat.is_occupied() and not seat.is_bot:
                    raise ActionError("SEAT_OCCUPIED", "Hay un jugador humano en uno de los asientos superiores.")
            new_max_players = raw_mp

        new_difficulty = room.default_bot_difficulty
        if "default_bot_difficulty" in data:
            new_difficulty = self._validate_difficulty(meta, str(data["default_bot_difficulty"]))

        merged_config = dict(room.config)
        if isinstance(data.get("config"), dict):
            merged_config.update(data["config"])
        schema_keys = {f.key for f in meta.config_schema}
        for key in schema_keys:
            if key in data:
                merged_config[key] = data[key]
        new_config = plugin.validate_config(merged_config, new_max_players)

        room.visibility = new_visibility
        room.requested_ranked = new_requested_ranked
        if new_max_players < room.max_players:
            for idx in range(new_max_players, len(room.seats)):
                room.seats[idx] = Seat(seat_index=idx)
        room.max_players = new_max_players
        room.default_bot_difficulty = new_difficulty
        room.config = new_config

    def _handle_set_seat_bot(
        self,
        room: Room,
        player_id: str,
        data: dict[str, Any],
        plugin: GamePlugin,
    ) -> None:
        self._require_host(room, player_id)
        if room.game is not None:
            raise ActionError("ALREADY_STARTED", "La partida ya comenzó.")
        raw_idx = data.get("seat_index", -1)
        if isinstance(raw_idx, bool) or not isinstance(raw_idx, int):
            raise ActionError("INVALID_PAYLOAD", "Índice de asiento inválido.")
        if not (0 <= raw_idx < room.max_players):
            raise ActionError("INVALID_SEAT", "Asiento fuera de rango.")
        seat = room.seats[raw_idx]
        if seat.is_occupied() and not seat.is_bot:
            raise ActionError("SEAT_HUMAN", "Ese asiento pertenece a un jugador humano.")

        is_bot = bool(data.get("is_bot", True))
        allowed_diffs = {d[0] for d in plugin.metadata().bot_difficulties}
        diff = str(data.get("difficulty", room.default_bot_difficulty))
        if allowed_diffs and diff not in allowed_diffs:
            diff = room.default_bot_difficulty

        if is_bot:
            if not seat.is_occupied():
                seat.player_id = room.next_player_id()
            seat.user_id = None
            seat.username = None
            seat.is_bot = True
            seat.name = BOT_NAMES[raw_idx % len(BOT_NAMES)]
            seat.avatar_color = BOT_AVATAR_COLOR
            seat.bot_difficulty = diff
            seat.connected = True
        else:
            room.seats[raw_idx] = Seat(seat_index=raw_idx)

    # ------------------------------------------------------------------
    # Generic Plugin Scheduled Timeout Management
    # ------------------------------------------------------------------
    def _cancel_plugin_timer_task(self, room: Room) -> asyncio.Task[Any] | None:
        task = room.plugin_timer_task
        room.plugin_timer_task = None
        if self._cancel_task(task):
            return task
        return None

    def _clear_plugin_timer(self, room: Room) -> asyncio.Task[Any] | None:
        cancelled = self._cancel_plugin_timer_task(room)
        room.plugin_timer_key = None
        room.plugin_timer_deadline = None
        room.plugin_timer_remaining = None
        return cancelled

    def _sync_plugin_timer(self, room: Room) -> None:
        if room.game is None:
            self._clear_plugin_timer(room)
            return
        plugin = self.registry.get(room.game_id)
        if plugin.is_game_over(room.game):
            self._clear_plugin_timer(room)
            return
        timeout = plugin.get_scheduled_timeout(room.game)
        if timeout is None:
            self._clear_plugin_timer(room)
            return

        if room.paused:
            self._cancel_plugin_timer_task(room)
            if room.plugin_timer_key != timeout.timer_key:
                room.plugin_timer_key = timeout.timer_key
                room.plugin_timer_remaining = float(timeout.delay_sec)
                room.plugin_timer_deadline = None
            return

        if (
            room.plugin_timer_key == timeout.timer_key
            and room.plugin_timer_task is not None
            and not room.plugin_timer_task.done()
        ):
            return

        self._cancel_plugin_timer_task(room)
        if room.plugin_timer_key == timeout.timer_key and room.plugin_timer_remaining is not None:
            delay = max(0.02, float(room.plugin_timer_remaining))
        else:
            delay = max(0.0, float(timeout.delay_sec))

        room.plugin_timer_key = timeout.timer_key
        room.plugin_timer_remaining = None
        room.plugin_timer_deadline = time.time() + delay
        room.plugin_timer_task = self._schedule_coro(
            lambda r=room, k=timeout.timer_key, d=delay: self._run_plugin_timeout(r, k, d),
            room=room,
        )

    async def _run_plugin_timeout(self, room: Room, timer_key: str, delay_sec: float) -> None:
        try:
            await asyncio.sleep(max(0.0, delay_sec))
        except asyncio.CancelledError:
            return

        async with room.lock:
            if room.code not in self.rooms or room.game is None or room.paused:
                return
            plugin = self.registry.get(room.game_id)
            if plugin.is_game_over(room.game):
                return
            current_timeout = plugin.get_scheduled_timeout(room.game)
            if current_timeout is None or current_timeout.timer_key != timer_key:
                return
            if room.plugin_timer_task is asyncio.current_task():
                room.plugin_timer_task = None
            room.plugin_timer_key = None
            room.plugin_timer_deadline = None
            room.plugin_timer_remaining = None
            try:
                await self._execute_and_persist_action(
                    room,
                    plugin,
                    current_timeout.acting_player_id,
                    current_timeout.action,
                )
            except ActionError:
                self._sync_plugin_timer(room)

    # ------------------------------------------------------------------
    # Bot Runner Loop & Disconnect Timeout
    # ------------------------------------------------------------------
    def _is_ai_controlled(self, room: Room, player_id: str) -> tuple[bool, str]:
        seat = room.seat_by_player_id(player_id)
        if seat is None:
            return (False, "tactical")
        if seat.is_bot or seat.temp_bot_takeover:
            return (True, seat.bot_difficulty or room.default_bot_difficulty)
        return (False, "tactical")

    def _ensure_bot_loop(self, room: Room) -> None:
        if room.game is None or room.paused or not room.has_connected_human():
            return
        plugin = self.registry.get(room.game_id)
        if plugin.is_game_over(room.game):
            return
        if room.bot_task is not None and not room.bot_task.done():
            return
        room.bot_task = self._schedule_coro(lambda r=room: self._run_bot_loop(r), room=room)

    async def _run_bot_loop(self, room: Room) -> None:
        try:
            while True:
                await asyncio.sleep(self.bot_step_delay_sec)
                async with room.lock:
                    if room.code not in self.rooms or room.game is None or room.paused:
                        return
                    if not room.has_connected_human():
                        return
                    plugin = self.registry.get(room.game_id)
                    if plugin.is_game_over(room.game):
                        return

                    step = plugin.get_pending_bot_action(
                        room.game,
                        lambda pid: self._is_ai_controlled(room, pid),
                        room.bot_context,
                    )
                    if step is None:
                        return

                    acting_pid, action = step
                    action_to_log = copy.deepcopy(action)
                    try:
                        events = plugin.execute_action(room.game, acting_pid, copy.deepcopy(action))
                    except ActionError:
                        fallback = plugin.get_fallback_bot_action(room.game, acting_pid)
                        if fallback is None:
                            return
                        action_to_log = copy.deepcopy(fallback)
                        try:
                            events = plugin.execute_action(room.game, acting_pid, copy.deepcopy(fallback))
                        except ActionError:
                            return

                    room.action_seq += 1
                    if room.match_id is not None:
                        self.db.append_match_action(
                            room.match_id,
                            room.action_seq,
                            acting_pid,
                            action_to_log,
                            time.time(),
                        )
                    self._finalize_game_if_needed(room)
                    self._sync_plugin_timer(room)
                    await self._broadcast_state(room, events=events)
                    if plugin.is_game_over(room.game):
                        return
        except asyncio.CancelledError:
            return

    def _mark_disconnected(self, room: Room, player_id: str) -> bool:
        seat = room.seat_by_player_id(player_id)
        if seat is None or seat.is_bot:
            return False
        if not seat.connected and seat.disconnected_at is not None:
            return False

        now = time.time()
        seat.connected = False
        seat.disconnected_at = now
        if not room.has_connected_human() and room.all_disconnected_since is None:
            room.all_disconnected_since = now

        if room.game is not None:
            plugin = self.registry.get(room.game_id)
            plugin.sync_player_flags(room.game, room.seats[: room.max_players])

        old_task = room.disconnect_tasks.pop(player_id, None)
        self._cancel_task(old_task)
        task = self._schedule_coro(
            lambda r=room, pid=player_id: self._handle_disconnect_timeout(r, pid),
            room=room,
        )
        if task is not None:
            room.disconnect_tasks[player_id] = task
        return True

    async def _handle_disconnect_timeout(self, room: Room, player_id: str) -> None:
        try:
            await asyncio.sleep(self.disconnect_timeout_sec)
        except asyncio.CancelledError:
            return

        async with room.lock:
            if room.code not in self.rooms:
                return
            seat = room.seat_by_player_id(player_id)
            if seat is None or seat.connected:
                return
            host_transferred = False
            if room.host_id == player_id:
                candidates = [
                    s
                    for s in room.human_seats()
                    if s.connected and s.player_id != player_id
                ]
                if candidates:
                    room.host_id = candidates[0].player_id
                    host_transferred = True
                    if room.match_id is not None:
                        self.db.update_match_host(room.match_id, candidates[0].user_id)
            await self._broadcast_state(room, events=[])
            if host_transferred and room.game is None and room.visibility == "public":
                await self._broadcast_lobby(room.game_id)

    # ------------------------------------------------------------------
    # Serialization, Snapshots & Async Scheduling Helpers
    # ------------------------------------------------------------------
    def _room_public_dict(self, room: Room) -> dict[str, Any]:
        plugin = self.registry.get(room.game_id)
        is_over = bool(room.game is not None and plugin.is_game_over(room.game))
        return room.to_public_dict(
            self.disconnect_timeout_sec,
            metadata=plugin.metadata(),
            is_game_over=is_over,
        )

    async def _send_snapshot(
        self,
        room: Room,
        player_id: str,
        ws: WebSocket,
        events: list[dict[str, Any]],
    ) -> None:
        plugin = self.registry.get(room.game_id)
        payload = {
            "type": "state_snapshot",
            "game_id": room.game_id,
            "room": self._room_public_dict(room),
            "game": plugin.get_player_view(room.game, player_id) if room.game is not None else None,
            "events": events,
            "elo_summary": room.last_elo_summary,
        }
        await ws.send_json(payload)

    async def _broadcast_state(
        self,
        room: Room,
        events: list[dict[str, Any]],
        exclude: set[str] | None = None,
        _notify_dead: bool = True,
    ) -> None:
        dead: list[str] = []
        for pid, ws in list(room.sockets.items()):
            if exclude and pid in exclude:
                continue
            try:
                await self._send_snapshot(room, pid, ws, events)
            except Exception:
                dead.append(pid)
        if dead:
            marked = False
            for pid in dead:
                room.sockets.pop(pid, None)
                if self._mark_disconnected(room, pid):
                    marked = True
            if marked and _notify_dead:
                await self._broadcast_state(room, events=[], _notify_dead=False)

    async def _broadcast_state_locked(self, room: Room) -> None:
        async with room.lock:
            if room.code not in self.rooms or self.rooms[room.code] is not room:
                return
            await self._broadcast_state(room, events=[])

    async def _close_socket_quietly(self, ws: WebSocket, code: int = 1000, reason: str = "") -> None:
        try:
            await ws.close(code=code, reason=reason)
        except Exception:
            pass

    async def _broadcast_lobby(self, game_id: str) -> None:
        if not self.lobby_sockets:
            return
        payload = {
            "type": "lobby_rooms",
            "game_id": game_id,
            "rooms": self.list_public_rooms(game_id),
        }
        dead_keys: list[int] = []
        for key, ws in list(self.lobby_sockets.items()):
            try:
                await ws.send_json(payload)
            except Exception:
                dead_keys.append(key)
        for key in dead_keys:
            self.lobby_sockets.pop(key, None)

    def _cancel_task(self, task: asyncio.Task[Any] | None) -> bool:
        if task is None or task.done():
            return False
        try:
            if task is asyncio.current_task():
                return False
        except RuntimeError:
            pass
        task_loop = task.get_loop()
        try:
            running = asyncio.get_running_loop()
            if running is task_loop:
                task.cancel()
                return True
        except RuntimeError:
            pass
        if task_loop.is_running() and not task_loop.is_closed():
            task_loop.call_soon_threadsafe(task.cancel)
            return True
        return False

    def _cancel_room_tasks(self, room: Room) -> list[asyncio.Task[Any]]:
        cancelled: list[asyncio.Task[Any]] = []
        bot_task = room.bot_task
        room.bot_task = None
        if self._cancel_task(bot_task) and bot_task is not None:
            cancelled.append(bot_task)
        timer_task = self._clear_plugin_timer(room)
        if timer_task is not None:
            cancelled.append(timer_task)
        for task in list(room.disconnect_tasks.values()):
            if self._cancel_task(task):
                cancelled.append(task)
        room.disconnect_tasks.clear()
        return cancelled

    def _schedule_coro(
        self,
        coro_factory: Callable[[], Coroutine[Any, Any, Any]],
        room: Room | None = None,
    ) -> asyncio.Task[Any] | None:
        try:
            running = asyncio.get_running_loop()
            if not running.is_closed():
                if room is not None and room.loop is None:
                    room.loop = running
                return running.create_task(coro_factory())
        except RuntimeError:
            pass

        for candidate in (self.app_loop, room.loop if room is not None else None):
            if candidate is not None and candidate.is_running() and not candidate.is_closed():
                candidate.call_soon_threadsafe(lambda c=candidate, f=coro_factory: c.create_task(f()))
                return None
        return None
