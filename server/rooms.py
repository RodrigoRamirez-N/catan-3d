"""Multiplayer room manager, WebSocket broadcast with redaction, failover, and bot runner."""

from __future__ import annotations

import asyncio
import random
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from server.games.catan.ai.bot import CatanBot, execute_action
from server.games.catan.engine.constants import PLAYER_COLORS
from server.games.catan.engine.game import CatanGame
from server.games.catan.engine.models import ActionError

ROOM_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
BOT_NAMES = ("Valeria IA", "Marco IA", "Elena IA", "Tiberio IA")


@dataclass
class Seat:
    seat_index: int
    player_id: str | None = None
    token: str | None = None
    name: str = ""
    is_bot: bool = False
    bot_difficulty: str = "tactical"
    connected: bool = False
    disconnected_at: float | None = None
    temp_bot_takeover: bool = False

    def is_occupied(self) -> bool:
        return self.player_id is not None

    def to_public_dict(self, room_host_id: str | None, disconnect_timeout: float) -> dict[str, Any]:
        color_spec = PLAYER_COLORS[self.seat_index]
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
            "name": self.name,
            "color": color_spec["id"],
            "color_hex": color_spec["hex"],
            "is_bot": self.is_bot,
            "bot_difficulty": self.bot_difficulty,
            "connected": self.connected if not self.is_bot else True,
            "temp_bot_takeover": self.temp_bot_takeover,
            "can_temp_bot": can_temp_bot,
            "is_host": self.player_id is not None and self.player_id == room_host_id,
        }


@dataclass
class Room:
    code: str
    mode: str  # "solo" | "multiplayer"
    max_players: int = 4
    board_mode: str = "classic"
    harbor_mode: str = "classic"
    default_bot_difficulty: str = "tactical"
    host_id: str | None = None
    paused: bool = False
    paused_at: float | None = None
    seats: list[Seat] = field(default_factory=list)
    game: CatanGame | None = None
    sockets: dict[str, WebSocket] = field(default_factory=dict)
    bot: CatanBot = field(default_factory=CatanBot)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    loop: asyncio.AbstractEventLoop | None = None
    bot_task: asyncio.Task | None = None
    disconnect_tasks: dict[str, asyncio.Task] = field(default_factory=dict)
    trade_expiry_task: asyncio.Task | None = None
    _player_counter: int = 0

    def next_player_id(self) -> str:
        self._player_counter += 1
        return f"p{self._player_counter}"

    def seat_by_token(self, token: str) -> Seat | None:
        for s in self.seats:
            if s.token == token and s.player_id is not None:
                return s
        return None

    def seat_by_player_id(self, player_id: str) -> Seat | None:
        for s in self.seats:
            if s.player_id == player_id:
                return s
        return None

    def to_public_dict(self, disconnect_timeout: float) -> dict[str, Any]:
        return {
            "code": self.code,
            "mode": self.mode,
            "max_players": self.max_players,
            "board_mode": self.board_mode,
            "harbor_mode": self.harbor_mode,
            "default_bot_difficulty": self.default_bot_difficulty,
            "host_id": self.host_id,
            "paused": self.paused,
            "started": self.game is not None,
            "seats": [
                s.to_public_dict(self.host_id, disconnect_timeout)
                for s in self.seats[: self.max_players]
            ],
        }


class RoomManager:
    """Manages active Catan rooms, WebSocket sessions, failover, and AI execution."""

    def __init__(
        self,
        disconnect_timeout_sec: float = 60.0,
        bot_step_delay_sec: float = 0.85,
        bot_trade_timeout_sec: float = 12.0,
    ):
        self.disconnect_timeout_sec = disconnect_timeout_sec
        self.bot_step_delay_sec = bot_step_delay_sec
        self.bot_trade_timeout_sec = bot_trade_timeout_sec
        self.rooms: dict[str, Room] = {}
        self.app_loop: asyncio.AbstractEventLoop | None = None

    def _spawn_task(self, room: Room, coro) -> asyncio.Task:
        loop = self.app_loop or room.loop or asyncio.get_running_loop()
        return loop.create_task(coro)

    async def shutdown(self) -> None:
        for room in self.rooms.values():
            if room.bot_task and not room.bot_task.done():
                room.bot_task.cancel()
            if room.trade_expiry_task and not room.trade_expiry_task.done():
                room.trade_expiry_task.cancel()
            for t in room.disconnect_tasks.values():
                if not t.done():
                    t.cancel()

    def _generate_code(self) -> str:
        for _ in range(100):
            suffix = "".join(random.choices(ROOM_CODE_ALPHABET, k=4))
            code = f"ISLA-{suffix}"
            if code not in self.rooms:
                return code
        return f"ISLA-{secrets.token_hex(3).upper()}"

    def create_room(
        self,
        host_name: str,
        mode: str = "multiplayer",
        max_players: int = 4,
        board_mode: str = "classic",
        harbor_mode: str = "classic",
        bot_difficulty: str = "tactical",
    ) -> dict[str, Any]:
        if max_players not in (3, 4):
            raise ActionError("INVALID_MAX_PLAYERS", "Catán base admite 3 o 4 jugadores.")
        if board_mode not in ("classic", "random"):
            raise ActionError("INVALID_BOARD_MODE", "Modo de tablero inválido.")
        if harbor_mode not in ("classic", "random"):
            raise ActionError("INVALID_HARBOR_MODE", "Modo de puertos inválido.")
        if bot_difficulty not in ("casual", "tactical"):
            raise ActionError("INVALID_DIFFICULTY", "Dificultad inválida.")

        clean_name = (host_name or "Colono").strip()[:24] or "Colono"
        code = self._generate_code()
        room = Room(
            code=code,
            mode=mode,
            max_players=max_players,
            board_mode=board_mode,
            harbor_mode=harbor_mode,
            default_bot_difficulty=bot_difficulty,
            seats=[Seat(seat_index=i) for i in range(4)],
        )

        host_id = room.next_player_id()
        host_token = secrets.token_urlsafe(24)
        room.seats[0].player_id = host_id
        room.seats[0].token = host_token
        room.seats[0].name = clean_name
        room.seats[0].is_bot = False
        room.host_id = host_id

        if mode == "solo":
            for i in range(1, max_players):
                room.seats[i].player_id = room.next_player_id()
                room.seats[i].name = BOT_NAMES[i % len(BOT_NAMES)]
                room.seats[i].is_bot = True
                room.seats[i].bot_difficulty = bot_difficulty
                room.seats[i].connected = True
            self._init_game(room)

        self.rooms[code] = room
        return {
            "room_code": code,
            "player_id": host_id,
            "player_token": host_token,
            "room": room.to_public_dict(self.disconnect_timeout_sec),
        }

    def join_room(self, code: str, name: str) -> dict[str, Any]:
        norm_code = code.strip().upper()
        room = self.rooms.get(norm_code)
        if room is None:
            raise ActionError("ROOM_NOT_FOUND", "No existe una sala con ese código.")
        if room.game is not None:
            raise ActionError("GAME_ALREADY_STARTED", "La partida en esta sala ya comenzó.")

        clean_name = (name or "Colono").strip()[:24] or "Colono"
        open_seat = next(
            (s for s in room.seats[: room.max_players] if not s.is_occupied()), None
        )
        if open_seat is None:
            raise ActionError("ROOM_FULL", "La sala está llena.")

        pid = room.next_player_id()
        tok = secrets.token_urlsafe(24)
        open_seat.player_id = pid
        open_seat.token = tok
        open_seat.name = clean_name
        open_seat.is_bot = False

        return {
            "room_code": room.code,
            "player_id": pid,
            "player_token": tok,
            "room": room.to_public_dict(self.disconnect_timeout_sec),
        }

    def get_room_summary(self, code: str) -> dict[str, Any]:
        room = self.rooms.get(code.strip().upper())
        if room is None:
            raise ActionError("ROOM_NOT_FOUND", "Sala no encontrada.")
        return room.to_public_dict(self.disconnect_timeout_sec)

    def _init_game(self, room: Room) -> None:
        active_seats = [s for s in room.seats[: room.max_players] if s.is_occupied()]
        if len(active_seats) < 3:
            raise ActionError(
                "NOT_ENOUGH_PLAYERS",
                "Se necesitan al menos 3 jugadores (humanos o bots) para iniciar.",
            )
        room.max_players = len(active_seats)
        player_cfgs = [
            {
                "id": s.player_id,
                "name": s.name,
                "is_bot": s.is_bot,
                "bot_difficulty": s.bot_difficulty,
                "connected": True if s.is_bot else s.connected,
                "temp_bot_takeover": s.temp_bot_takeover,
            }
            for s in active_seats
        ]
        room.paused = False
        room.game = CatanGame(
            players=player_cfgs,
            board_mode=room.board_mode,
            harbor_mode=room.harbor_mode,
        )

    def _sync_player_flags_to_game(self, room: Room) -> None:
        if room.game is None:
            return
        for s in room.seats[: room.max_players]:
            if s.player_id and s.player_id in room.game.players_by_id:
                p = room.game.players_by_id[s.player_id]
                p.connected = True if s.is_bot else s.connected
                p.temp_bot_takeover = s.temp_bot_takeover

    async def connect_socket(
        self, code: str, token: str, ws: WebSocket
    ) -> tuple[Room, Seat] | None:
        room = self.rooms.get(code.strip().upper())
        if room is None:
            await ws.close(code=4004, reason="Sala no encontrada")
            return None

        seat = room.seat_by_token(token)
        if seat is None or seat.player_id is None:
            await ws.close(code=4001, reason="Token inválido")
            return None

        await ws.accept()
        room.loop = asyncio.get_running_loop()

        async with room.lock:
            # Close any stale socket for the same player cleanly
            old_ws = room.sockets.get(seat.player_id)
            room.sockets[seat.player_id] = ws
            seat.connected = True
            seat.disconnected_at = None

            # Cancel pending disconnect timeout task
            disc_task = room.disconnect_tasks.pop(seat.player_id, None)
            if disc_task is not None and not disc_task.done():
                disc_task.cancel()

            # Instant automatic reclamation if seat was temporarily delegated to a bot
            if seat.temp_bot_takeover:
                seat.temp_bot_takeover = False

            # Late reconnect host promotion: if current host disconnected past timeout, promote reconnecting human
            if room.host_id != seat.player_id:
                host_seat = room.seat_by_player_id(room.host_id) if room.host_id else None
                if host_seat is None or (
                    not host_seat.is_bot
                    and not host_seat.connected
                    and host_seat.disconnected_at is not None
                    and (time.time() - host_seat.disconnected_at)
                    >= self.disconnect_timeout_sec
                ):
                    room.host_id = seat.player_id

            self._sync_player_flags_to_game(room)

            # Send full snapshot with events=[] to reconnecting client (never replay stale events)
            await self._send_snapshot(room, seat.player_id, ws, events=[])
            # Notify everyone else about updated connection / reclamation state
            await self._broadcast_state(room, events=[], exclude={seat.player_id})

        if old_ws is not None and old_ws is not ws:
            try:
                await old_ws.close(code=4000, reason="Reconectado en otra pestaña")
            except Exception:
                pass

        if room.game is not None and not room.paused:
            self._ensure_bot_loop(room)

        return room, seat

    def _mark_disconnected(self, room: Room, player_id: str) -> bool:
        seat = room.seat_by_player_id(player_id)
        if seat is None or seat.is_bot:
            return False
        if not seat.connected and seat.disconnected_at is not None:
            return False
        seat.connected = False
        seat.disconnected_at = time.time()
        self._sync_player_flags_to_game(room)

        old_t = room.disconnect_tasks.pop(player_id, None)
        if old_t is not None and not old_t.done():
            old_t.cancel()
        room.disconnect_tasks[player_id] = self._spawn_task(
            room, self._handle_disconnect_timeout(room, player_id)
        )
        return True

    async def disconnect_socket(
        self, room: Room, player_id: str, ws: WebSocket
    ) -> None:
        async with room.lock:
            if room.sockets.get(player_id) is not ws:
                return
            room.sockets.pop(player_id, None)
            if self._mark_disconnected(room, player_id):
                await self._broadcast_state(room, events=[])

    async def _handle_disconnect_timeout(self, room: Room, player_id: str) -> None:
        try:
            await asyncio.sleep(self.disconnect_timeout_sec)
        except asyncio.CancelledError:
            return

        async with room.lock:
            seat = room.seat_by_player_id(player_id)
            if seat is None or seat.connected:
                return
            # If disconnected player is current host, transfer host to next connected human
            if room.host_id == player_id:
                candidates = [
                    s
                    for s in room.seats[: room.max_players]
                    if s.player_id is not None
                    and not s.is_bot
                    and s.connected
                    and s.player_id != player_id
                ]
                if candidates:
                    room.host_id = candidates[0].player_id
            await self._broadcast_state(room, events=[])

    async def handle_message(
        self, room: Room, player_id: str, data: dict[str, Any]
    ) -> None:
        msg_type = data.get("type")
        try:
            async with room.lock:
                if msg_type == "configure_room":
                    self._handle_configure_room(room, player_id, data)
                    await self._broadcast_state(room, events=[])
                    return

                if msg_type == "set_seat_bot":
                    self._handle_set_seat_bot(room, player_id, data)
                    await self._broadcast_state(room, events=[])
                    return

                if msg_type == "leave_room":
                    if room.game is not None:
                        raise ActionError(
                            "GAME_IN_PROGRESS",
                            "No puedes liberar el asiento una vez iniciada la partida.",
                        )
                    seat = room.seat_by_player_id(player_id)
                    if seat is not None and not seat.is_bot:
                        idx = seat.seat_index
                        disc_task = room.disconnect_tasks.pop(player_id, None)
                        if disc_task is not None and not disc_task.done():
                            disc_task.cancel()
                        ws_leaving = room.sockets.pop(player_id, None)
                        room.seats[idx] = Seat(seat_index=idx)
                        remaining_humans = [
                            s
                            for s in room.seats[: room.max_players]
                            if s.player_id is not None and not s.is_bot
                        ]
                        if not remaining_humans:
                            self.rooms.pop(room.code, None)
                        else:
                            if room.host_id == player_id:
                                connected_humans = [s for s in remaining_humans if s.connected]
                                room.host_id = (
                                    connected_humans[0].player_id
                                    if connected_humans
                                    else remaining_humans[0].player_id
                                )
                            await self._broadcast_state(room, events=[])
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
                    self._init_game(room)
                    events = room.game.pop_events_since(0)
                    await self._broadcast_state(room, events=events)
                    self._ensure_bot_loop(room)
                    return

                if msg_type == "rematch":
                    self._require_host(room, player_id)
                    if room.game is None or room.game.phase != "GAME_OVER":
                        raise ActionError("NOT_FINISHED", "La partida aún no termina.")
                    self._init_game(room)
                    events = room.game.pop_events_since(0)
                    await self._broadcast_state(room, events=events)
                    self._ensure_bot_loop(room)
                    return

                if msg_type == "pause_room":
                    self._require_host(room, player_id)
                    if not room.paused:
                        room.paused = True
                        room.paused_at = time.time()
                        if room.trade_expiry_task and not room.trade_expiry_task.done():
                            room.trade_expiry_task.cancel()
                    await self._broadcast_state(room, events=[])
                    return

                if msg_type == "resume_room":
                    self._require_host(room, player_id)
                    paused_dur = (
                        time.time() - room.paused_at
                        if room.paused and room.paused_at is not None
                        else 0.0
                    )
                    room.paused = False
                    room.paused_at = None
                    if (
                        room.game is not None
                        and room.game.active_trade_offer is not None
                        and room.game.active_trade_offer.is_bot_offer
                    ):
                        offer = room.game.active_trade_offer
                        if offer.expires_at is not None:
                            offer.expires_at += paused_dur
                            rem = max(0.02, offer.expires_at - time.time())
                        else:
                            rem = self.bot_trade_timeout_sec
                        self.schedule_bot_trade_expiry(room, offer.id, rem)
                    await self._broadcast_state(room, events=[])
                    if room.game is not None:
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
                    self._sync_player_flags_to_game(room)
                    await self._broadcast_state(room, events=[])
                    if enabled and room.game is not None and not room.paused:
                        self._ensure_bot_loop(room)
                    return

                # Regular game action
                if room.game is None:
                    raise ActionError("NOT_STARTED", "La partida todavía no inicia.")
                if room.paused:
                    raise ActionError(
                        "ROOM_PAUSED",
                        "La partida está pausada por el anfitrión.",
                    )

                events = execute_action(room.game, player_id, data)
                await self._broadcast_state(room, events=events)
                self._ensure_bot_loop(room)

        except ActionError as exc:
            ws = room.sockets.get(player_id)
            if ws is not None:
                try:
                    await ws.send_json(
                        {"type": "error", "code": exc.code, "message": exc.message}
                    )
                except Exception:
                    pass

    def _require_host(self, room: Room, player_id: str) -> None:
        if room.host_id != player_id:
            raise ActionError("NOT_HOST", "Solo el anfitrión puede realizar esa acción.")

    def _handle_configure_room(
        self, room: Room, player_id: str, data: dict[str, Any]
    ) -> None:
        self._require_host(room, player_id)
        if room.game is not None:
            raise ActionError("ALREADY_STARTED", "No puedes cambiar ajustes tras iniciar.")
        if "max_players" in data:
            try:
                mp = int(data["max_players"])
            except (TypeError, ValueError) as exc:
                raise ActionError("INVALID_PAYLOAD", "Número de jugadores inválido.") from exc
            if mp not in (3, 4):
                raise ActionError("INVALID_MAX_PLAYERS", "Solo 3 o 4 jugadores.")
            if mp == 3 and room.seats[3].is_occupied() and not room.seats[3].is_bot:
                raise ActionError(
                    "SEAT_OCCUPIED", "Hay un jugador humano en el asiento 4."
                )
            if mp == 3 and room.seats[3].is_bot:
                room.seats[3] = Seat(seat_index=3)
            room.max_players = mp
        if "board_mode" in data:
            bm = str(data["board_mode"])
            if bm not in ("classic", "random"):
                raise ActionError("INVALID_BOARD_MODE", "Modo de tablero inválido.")
            room.board_mode = bm
        if "harbor_mode" in data:
            hm = str(data["harbor_mode"])
            if hm not in ("classic", "random"):
                raise ActionError("INVALID_HARBOR_MODE", "Modo de puertos inválido.")
            room.harbor_mode = hm
        if "default_bot_difficulty" in data:
            diff = str(data["default_bot_difficulty"])
            if diff not in ("casual", "tactical"):
                raise ActionError("INVALID_DIFFICULTY", "Dificultad inválida.")
            room.default_bot_difficulty = diff

    def _handle_set_seat_bot(
        self, room: Room, player_id: str, data: dict[str, Any]
    ) -> None:
        self._require_host(room, player_id)
        if room.game is not None:
            raise ActionError("ALREADY_STARTED", "La partida ya comenzó.")
        try:
            idx = int(data.get("seat_index", -1))
        except (TypeError, ValueError) as exc:
            raise ActionError("INVALID_PAYLOAD", "Índice de asiento inválido.") from exc
        if not (0 <= idx < room.max_players):
            raise ActionError("INVALID_SEAT", "Asiento fuera de rango.")
        seat = room.seats[idx]
        if seat.is_occupied() and not seat.is_bot:
            raise ActionError("SEAT_HUMAN", "Ese asiento pertenece a un jugador humano.")
        is_bot = bool(data.get("is_bot", True))
        diff = str(data.get("difficulty", room.default_bot_difficulty))
        if diff not in ("casual", "tactical"):
            diff = "tactical"
        if is_bot:
            if not seat.is_occupied():
                seat.player_id = room.next_player_id()
            seat.is_bot = True
            seat.name = BOT_NAMES[idx % len(BOT_NAMES)]
            seat.bot_difficulty = diff
            seat.connected = True
        else:
            room.seats[idx] = Seat(seat_index=idx)

    async def _send_snapshot(
        self,
        room: Room,
        player_id: str,
        ws: WebSocket,
        events: list[dict[str, Any]],
    ) -> None:
        payload = {
            "type": "state_snapshot",
            "room": room.to_public_dict(self.disconnect_timeout_sec),
            "game": room.game.get_player_view(player_id) if room.game else None,
            "events": events,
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

    def _is_ai_controlled(self, room: Room, player_id: str) -> tuple[bool, str]:
        seat = room.seat_by_player_id(player_id)
        if seat is None:
            return (False, "tactical")
        if seat.is_bot or seat.temp_bot_takeover:
            return (True, seat.bot_difficulty or room.default_bot_difficulty)
        return (False, "tactical")

    def _ensure_bot_loop(self, room: Room) -> None:
        if room.bot_task is not None and not room.bot_task.done():
            return
        target_loop = self.app_loop or room.loop
        try:
            running = asyncio.get_running_loop()
            if target_loop is None or target_loop is running:
                room.loop = running
                room.bot_task = running.create_task(self._run_bot_loop(room))
                return
        except RuntimeError:
            pass
        if target_loop is not None and not target_loop.is_closed():
            target_loop.call_soon_threadsafe(self._ensure_bot_loop, room)

    def schedule_bot_trade_expiry(
        self, room: Room, offer_id: str, delay_sec: float | None = None
    ) -> None:
        timeout = delay_sec if delay_sec is not None else self.bot_trade_timeout_sec
        target_loop = self.app_loop or room.loop

        def _spawn() -> None:
            if room.trade_expiry_task is not None and not room.trade_expiry_task.done():
                room.trade_expiry_task.cancel()
            room.trade_expiry_task = self._spawn_task(
                room, self._expire_bot_trade(room, offer_id, timeout)
            )
            self._ensure_bot_loop(room)

        try:
            running = asyncio.get_running_loop()
            if target_loop is None or target_loop is running:
                _spawn()
                return
        except RuntimeError:
            pass
        if target_loop is not None and not target_loop.is_closed():
            target_loop.call_soon_threadsafe(_spawn)

    async def _expire_bot_trade(
        self, room: Room, offer_id: str, timeout: float
    ) -> None:
        try:
            await asyncio.sleep(timeout)
        except asyncio.CancelledError:
            return

        async with room.lock:
            g = room.game
            if g is None or room.paused:
                return
            offer = g.active_trade_offer
            if offer is None or offer.id != offer_id or not offer.is_bot_offer:
                return
            events = execute_action(
                g,
                offer.proposer_id,
                {"type": "cancel_trade", "reason": "timeout"},
            )
            await self._broadcast_state(room, events=events)
            self._ensure_bot_loop(room)

    async def _run_bot_loop(self, room: Room) -> None:
        while True:
            await asyncio.sleep(self.bot_step_delay_sec)
            async with room.lock:
                g = room.game
                if g is None or g.phase == "GAME_OVER" or room.paused:
                    return
                if room.mode == "solo" and not room.sockets:
                    return

                acted = False

                # 1. Simultaneous 7-discard by any AI-controlled player
                if g.phase == "DISCARD":
                    for pid in list(g.pending_discards.keys()):
                        ai_ctrl, diff = self._is_ai_controlled(room, pid)
                        if ai_ctrl:
                            action = room.bot.choose_action(g, pid, difficulty=diff)
                            if action is not None:
                                events = execute_action(g, pid, action)
                                await self._broadcast_state(room, events=events)
                                acted = True
                                break
                    if acted:
                        continue
                    return

                # 2. Non-active AI bots responding to an open human trade offer
                if g.phase == "MAIN" and g.active_trade_offer is not None:
                    offer = g.active_trade_offer
                    for p in g.players:
                        if p.id == offer.proposer_id:
                            continue
                        ai_ctrl, diff = self._is_ai_controlled(room, p.id)
                        if ai_ctrl:
                            resp = room.bot.choose_trade_response(g, p.id, difficulty=diff)
                            if resp is not None:
                                events = execute_action(g, p.id, resp)
                                await self._broadcast_state(room, events=events)
                                acted = True
                                break
                    if acted:
                        continue

                # 3. Active player if AI-controlled
                cur_pid = g.current_player_id
                ai_ctrl, diff = self._is_ai_controlled(room, cur_pid)
                if not ai_ctrl:
                    return

                action = room.bot.choose_action(g, cur_pid, difficulty=diff)
                if action is None:
                    # Bot is waiting for human response on its 12s expiring trade offer
                    return

                if action.get("type") == "propose_trade" and action.get("is_bot_offer"):
                    action["expires_at"] = time.time() + self.bot_trade_timeout_sec

                try:
                    events = execute_action(g, cur_pid, action)
                except ActionError:
                    # Fallback safe end_turn if state changed right before bot action
                    if g.phase == "MAIN" and g.current_player_id == cur_pid:
                        events = execute_action(g, cur_pid, {"type": "end_turn"})
                    else:
                        return

                await self._broadcast_state(room, events=events)

                # If bot just opened a human trade offer, arm its 12s auto-expiry timer
                if (
                    g.active_trade_offer is not None
                    and g.active_trade_offer.is_bot_offer
                    and g.active_trade_offer.proposer_id == cur_pid
                ):
                    self.schedule_bot_trade_expiry(
                        room, g.active_trade_offer.id, self.bot_trade_timeout_sec
                    )
