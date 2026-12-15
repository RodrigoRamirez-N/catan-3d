"""Tests for generic RoomManager, event sourcing, recovery, timers, and lobby broadcast."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from server.core.db import PlatformDB
from server.core.models import (
    ActionError,
    ConfigField,
    ConfigOption,
    GameMetadata,
    PlayerRanking,
    ScheduledTimeout,
)
from server.core.plugin import GamePlugin, GameRegistry, validate_config_against_schema
from server.core.rooms import RoomManager
from server.games.catan.plugin import CatanPlugin
from server.games.connect4.plugin import Connect4Plugin


class _FakeWebSocket:
    """Minimal async WebSocket test double capturing sent payloads and close codes."""

    def __init__(self, fail_on_send: bool = False, on_accept: Any = None) -> None:
        self.accepted: bool = False
        self.closed: tuple[int, str] | None = None
        self.sent: list[dict[str, Any]] = []
        self.fail_on_send: bool = fail_on_send
        self.on_accept: Any = on_accept

    async def accept(self) -> None:
        self.accepted = True
        if self.on_accept is not None:
            res = self.on_accept()
            if asyncio.iscoroutine(res):
                await res

    async def send_json(self, data: dict[str, Any]) -> None:
        await asyncio.sleep(0)
        if self.fail_on_send:
            raise ConnectionResetError("Simulated broken client socket")
        if self.closed is not None:
            raise RuntimeError("Socket already closed")
        self.sent.append(data)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self.closed = (code, reason)


class _TimedTestPlugin(GamePlugin):
    """Minimal game plugin with a configurable ScheduledTimeout for generic timer tests."""

    def __init__(self, timeout_delay_sec: float = 0.08) -> None:
        self.timeout_delay_sec = timeout_delay_sec
        self._meta = GameMetadata(
            id="timed_duel",
            name="Timed Duel",
            tagline="Test plugin",
            description="Deterministic plugin with ScheduledTimeout.",
            icon="⏱️",
            accent_color="#d7a64d",
            min_players=2,
            max_players=2,
            default_players=2,
            status="available",
            bot_difficulties=[("tactical", "Táctico")],
            config_schema=[
                ConfigField(
                    key="variant",
                    label="Variante",
                    type="select",
                    default="std",
                    options=[ConfigOption("std", "Estándar")],
                )
            ],
            code_prefix="TD",
        )

    def metadata(self) -> GameMetadata:
        return self._meta

    def validate_config(self, config: dict[str, Any], max_players: int) -> dict[str, Any]:
        if max_players != 2:
            raise ActionError("INVALID_MAX_PLAYERS", "Requiere 2 jugadores.")
        return validate_config_against_schema(self._meta.config_schema, config)

    def create_game(self, players: list[dict[str, Any]], config: dict[str, Any], seed: int | None = None) -> dict[str, Any]:
        return {
            "players": [p["id"] for p in players],
            "seed": seed,
            "armed": False,
            "finish_on_expire": False,
            "expired": False,
            "winner_id": None,
            "moves": [],
        }

    def execute_action(self, game: dict[str, Any], player_id: str, action: dict[str, Any]) -> list[dict[str, Any]]:
        atype = action.get("type")
        if atype == "arm_timer":
            game["armed"] = True
            game["finish_on_expire"] = bool(action.get("finish_on_expire", False))
            game["moves"].append((player_id, "arm_timer"))
            return [{"type": "timer_armed", "player_id": player_id}]
        if atype == "expire_timer":
            if not game["armed"]:
                raise ActionError("NOT_ARMED", "Timer not armed.")
            game["armed"] = False
            game["expired"] = True
            game["moves"].append((player_id, "expire_timer"))
            if game["finish_on_expire"]:
                game["winner_id"] = player_id
                return [
                    {"type": "timer_expired", "player_id": player_id},
                    {"type": "game_over", "winner_id": player_id},
                ]
            return [{"type": "timer_expired", "player_id": player_id}]
        if atype == "finish":
            game["winner_id"] = player_id
            game["moves"].append((player_id, "finish"))
            return [{"type": "game_over", "winner_id": player_id}]
        raise ActionError("UNKNOWN_ACTION", f"Acción desconocida: {atype}")

    def get_player_view(self, game: dict[str, Any], viewer_id: str | None) -> dict[str, Any]:
        return {
            "viewer_id": viewer_id,
            "armed": game["armed"],
            "expired": game["expired"],
            "winner_id": game["winner_id"],
            "moves": list(game["moves"]),
        }

    def get_initial_events(self, game: dict[str, Any]) -> list[dict[str, Any]]:
        return [{"type": "game_started"}]

    def sync_player_flags(self, game: dict[str, Any], seats: list[Any]) -> None:
        return None

    def is_game_over(self, game: dict[str, Any]) -> bool:
        return game["winner_id"] is not None

    def get_rankings(self, game: dict[str, Any]) -> list[PlayerRanking]:
        winner = game["winner_id"]
        loser = next(pid for pid in game["players"] if pid != winner)
        return [
            PlayerRanking(player_id=winner, rank=1, score=1.0),
            PlayerRanking(player_id=loser, rank=2, score=0.0),
        ]

    def get_pending_bot_action(self, game: dict[str, Any], is_ai_controlled: Any, bot_context: Any) -> tuple[str, dict[str, Any]] | None:
        if game["winner_id"] is not None:
            return None
        for pid in game["players"]:
            ai_ctrl, _ = is_ai_controlled(pid)
            if ai_ctrl:
                return (pid, {"type": "finish"})
        return None

    def get_scheduled_timeout(self, game: dict[str, Any]) -> ScheduledTimeout | None:
        if game["armed"] and not game["expired"] and game["winner_id"] is None:
            return ScheduledTimeout(
                timer_key="duel:expire",
                delay_sec=self.timeout_delay_sec,
                acting_player_id=game["players"][0],
                action={"type": "expire_timer"},
            )
        return None


def _make_registry(timed_plugin: _TimedTestPlugin | None = None) -> GameRegistry:
    reg = GameRegistry()
    reg.register(CatanPlugin(bot_trade_timeout_sec=1.0))
    reg.register(Connect4Plugin())
    if timed_plugin is not None:
        reg.register(timed_plugin)
    return reg


def test_restore_active_matches_replays_catan_and_connect4_and_abandons_stale(tmp_path):
    async def scenario() -> None:
        db = PlatformDB(tmp_path / "es.db")
        u1 = db.create_user("alice", "Alice", "h", "#e63946")
        u2 = db.create_user("bob", "Bob", "h", "#457b9d")
        u3 = db.create_user("carol", "Carol", "h", "#2a9d8f")
        reg = _make_registry()

        rm1 = RoomManager(reg, db, inactivity_ttl_sec=60.0, bot_step_delay_sec=0.05)

        # 1. Ranked Connect 4 match with 2 moves
        c4 = rm1.create_room(
            u1,
            "connect4",
            mode="multiplayer",
            visibility="public",
            ranked=True,
            max_players=2,
            bot_difficulty="tactical",
            config={"board_size": "classic", "first_player": "host"},
        )
        code = c4["room_code"]
        assert code.startswith("C4-")
        rm1.join_room(u2, code)
        room = rm1.rooms[code]
        await rm1.handle_message(room, c4["player_id"], {"type": "start_game"})
        await rm1.handle_message(room, c4["player_id"], {"type": "drop_disc", "column": 3})
        await rm1.handle_message(room, room.seats[1].player_id, {"type": "drop_disc", "column": 4})
        view_before = reg.get("connect4").get_player_view(room.game, c4["player_id"])

        # 2. Solo Catan match with 1 setup settlement
        cat = rm1.create_room(
            u3,
            "catan",
            mode="solo",
            visibility="private",
            ranked=False,
            max_players=3,
            bot_difficulty="tactical",
            config={},
        )
        assert cat["room_code"].startswith("ISLA-")
        cat_room = rm1.rooms[cat["room_code"]]
        first_pid = cat_room.game.current_player_id
        first_v = cat_room.game.legal_settlement_vertices(first_pid, setup=True)[0]
        await rm1.handle_message(cat_room, first_pid, {"type": "place_setup_settlement", "vertex_id": first_v})
        catan_view_before = reg.get("catan").get_player_view(cat_room.game, cat["player_id"])

        # 3. Insert an expired match older than TTL
        old_ts = time.time() - 120.0
        db.create_match(
            "m_old",
            "C4-OLD1",
            "connect4",
            False,
            1,
            {},
            u1["id"],
            [
                {"seat_index": 0, "player_id": "p1", "user_id": u1["id"], "player_name": "Alice", "is_bot": False, "bot_difficulty": "tactical"},
                {"seat_index": 1, "player_id": "p2", "user_id": None, "player_name": "Bot", "is_bot": True, "bot_difficulty": "tactical"},
            ],
            old_ts,
        )
        await rm1.shutdown()

        # Simulate server restart with a brand-new RoomManager pointing at same SQLite DB
        rm2 = RoomManager(reg, db, inactivity_ttl_sec=60.0, bot_step_delay_sec=0.05)
        restored = rm2.restore_active_matches()
        assert code in restored and cat["room_code"] in restored
        assert "C4-OLD1" not in rm2.rooms
        assert all(s.connected is False for s in rm2.rooms[code].human_seats())
        assert reg.get("connect4").get_player_view(rm2.rooms[code].game, c4["player_id"]) == view_before
        assert reg.get("catan").get_player_view(rm2.rooms[cat["room_code"]].game, cat["player_id"]) == catan_view_before
        assert rm2.rooms[cat["room_code"]].bot_task is None
        await rm2.shutdown()
        db.close()

    asyncio.run(scenario())


def test_restored_bots_stay_paused_until_human_connects(tmp_path):
    async def scenario() -> None:
        db = PlatformDB(tmp_path / "bots_hold.db")
        u1 = db.create_user("solo_user", "SoloUser", "h", "#e63946")
        reg = _make_registry()

        rm1 = RoomManager(reg, db, inactivity_ttl_sec=120.0, bot_step_delay_sec=0.02)
        c4 = rm1.create_room(
            u1,
            "connect4",
            mode="solo",
            visibility="private",
            ranked=False,
            max_players=2,
            bot_difficulty="casual",
            config={"board_size": "classic", "first_player": "host"},
        )
        code = c4["room_code"]
        room1 = rm1.rooms[code]
        # Human plays move 1 so it becomes the bot's turn immediately
        await rm1.handle_message(room1, c4["player_id"], {"type": "drop_disc", "column": 3})
        seq_before_restart = room1.action_seq
        assert seq_before_restart == 1
        await rm1.shutdown()

        # Restart with startup(loop)
        rm2 = RoomManager(reg, db, inactivity_ttl_sec=120.0, bot_step_delay_sec=0.02, reaper_interval_sec=10.0)
        rm2.startup(asyncio.get_running_loop())
        room2 = rm2.rooms[code]
        assert room2.bot_task is None

        # Wait well past bot_step_delay_sec while 0 humans connected: bot MUST NOT move
        await asyncio.sleep(0.12)
        assert room2.action_seq == 1
        assert room2.game.current_player_id == room2.seats[1].player_id

        # Now human connects via WS -> bot loop wakes up and plays move 2
        ws = _FakeWebSocket()
        connected = await rm2.connect_socket(code, u1, ws)
        assert connected is not None
        deadline = time.time() + 1.0
        while time.time() < deadline and room2.action_seq < 2:
            await asyncio.sleep(0.02)
        assert room2.action_seq >= 2
        assert len(db.get_match_actions(room2.match_id)) >= 2

        await rm2.shutdown()
        db.close()

    asyncio.run(scenario())


def test_generic_plugin_timeout_persists_pause_resumes_and_replays(tmp_path):
    async def scenario() -> None:
        db = PlatformDB(tmp_path / "timers.db")
        u1 = db.create_user("t1", "T1", "h", "#e63946")
        u2 = db.create_user("t2", "T2", "h", "#457b9d")
        timed = _TimedTestPlugin(timeout_delay_sec=0.10)
        reg = _make_registry(timed)

        rm1 = RoomManager(reg, db, inactivity_ttl_sec=120.0, bot_step_delay_sec=0.05)
        res = rm1.create_room(u1, "timed_duel", mode="multiplayer", visibility="private", ranked=True, max_players=2, bot_difficulty="tactical", config={})
        code = res["room_code"]
        rm1.join_room(u2, code)
        room = rm1.rooms[code]
        ws1, ws2 = _FakeWebSocket(), _FakeWebSocket()
        await rm1.connect_socket(code, u1, ws1)
        await rm1.connect_socket(code, u2, ws2)

        await rm1.handle_message(room, res["player_id"], {"type": "start_game"})
        await rm1.handle_message(room, res["player_id"], {"type": "arm_timer"})
        assert room.plugin_timer_key == "duel:expire"

        # Pause immediately -> timer must NOT fire while paused
        await rm1.handle_message(room, res["player_id"], {"type": "pause_room"})
        await asyncio.sleep(0.16)
        assert room.game["expired"] is False
        assert room.action_seq == 1

        # Resume -> remaining timer fires and persists expire_timer to match_actions
        await rm1.handle_message(room, res["player_id"], {"type": "resume_room"})
        deadline = time.time() + 1.0
        while time.time() < deadline and not room.game["expired"]:
            await asyncio.sleep(0.02)
        assert room.game["expired"] is True
        assert room.action_seq == 2
        logged = db.get_match_actions(room.match_id)
        assert [row["action"]["type"] for row in logged] == ["arm_timer", "expire_timer"]
        view_before = timed.get_player_view(room.game, res["player_id"])
        await rm1.shutdown()

        # Restart and replay -> exact same view including timer expiration
        rm2 = RoomManager(reg, db, inactivity_ttl_sec=120.0, bot_step_delay_sec=0.05)
        rm2.restore_active_matches()
        assert timed.get_player_view(rm2.rooms[code].game, res["player_id"]) == view_before
        await rm2.shutdown()
        db.close()

    asyncio.run(scenario())


def test_single_active_room_lock_abandon_vote_abort_reaper_and_rematch(tmp_path):
    async def scenario() -> None:
        db = PlatformDB(tmp_path / "rules.db")
        u1 = db.create_user("u1", "U1", "h", "#e63946")
        u2 = db.create_user("u2", "U2", "h", "#457b9d")
        u3 = db.create_user("u3", "U3", "h", "#2a9d8f")
        reg = _make_registry()

        rm = RoomManager(reg, db, inactivity_ttl_sec=0.15, reaper_interval_sec=0.05, bot_step_delay_sec=0.05)
        lobby_ws = _FakeWebSocket()
        await rm.connect_lobby_socket(lobby_ws)

        # 1. Waiting room auto-leave when creating a different room (with host transfer)
        r_wait = rm.create_room(u1, "connect4", mode="multiplayer", visibility="public", ranked=True, max_players=2, bot_difficulty="tactical", config={})
        wait_code = r_wait["room_code"]
        rm.join_room(u2, wait_code)
        assert len(rm.list_public_rooms("connect4")) == 1
        stats = rm.count_active_stats_by_game()
        assert stats["connect4"] == {"open_public_rooms": 1, "active_players": 2}
        await asyncio.sleep(0.01)

        # Live lobby saw public room appear and update to 2 occupied seats
        assert any(
            msg.get("type") == "lobby_rooms"
            and msg.get("game_id") == "connect4"
            and len(msg["rooms"]) == 1
            and msg["rooms"][0]["occupied_seats"] == 2
            for msg in lobby_ws.sent
        )

        # u1 creates a Solo match -> automatically leaves wait_code, transferring host to u2!
        r_solo = rm.create_room(u1, "connect4", mode="solo", visibility="public", ranked=True, max_players=2, bot_difficulty="casual", config={"first_player": "host"})
        solo_code = r_solo["room_code"]
        assert rm.rooms[solo_code].visibility == "private"
        assert rm.rooms[solo_code].is_ranked is False
        assert rm.rooms[wait_code].seat_by_user_id(u1["id"]) is None
        assert rm.rooms[wait_code].host_id == rm.rooms[wait_code].human_seats()[0].player_id

        # 2. Joining/creating another room while Solo match is in_progress raises ACTIVE_MATCH_IN_PROGRESS
        with pytest.raises(ActionError) as exc_lock:
            rm.join_room(u1, wait_code)
        assert exc_lock.value.code == "ACTIVE_MATCH_IN_PROGRESS"
        assert exc_lock.value.extra == {"active_room_code": solo_code}

        with pytest.raises(ActionError) as exc_lock2:
            rm.create_room(u1, "catan", mode="solo", visibility="private", ranked=False, max_players=3, bot_difficulty="tactical", config={})
        assert exc_lock2.value.code == "ACTIVE_MATCH_IN_PROGRESS"

        # Joining the SAME room is idempotent
        same_join = rm.join_room(u1, solo_code)
        assert same_join["player_id"] == r_solo["player_id"]

        # 3. Solo rematch starts a fresh match immediately, and abandon_match frees u1
        solo_room = rm.rooms[solo_code]
        old_match_id = solo_room.match_id
        await rm.handle_message(solo_room, r_solo["player_id"], {"type": "resign"})
        assert reg.get("connect4").is_game_over(solo_room.game)
        await rm.handle_message(solo_room, r_solo["player_id"], {"type": "rematch"})
        new_match_id = solo_room.match_id
        assert new_match_id != old_match_id
        assert not reg.get("connect4").is_game_over(solo_room.game)

        # Abandon active solo match -> removes room and allows u1 to join wait_code
        await rm.handle_message(solo_room, r_solo["player_id"], {"type": "abandon_match"})
        assert solo_code not in rm.rooms
        assert rm.get_user_active_room(u1["id"]) is None
        matches_by_id = {m["match_id"]: m for m in db.list_user_matches(u1["id"], game_id="connect4")}
        assert matches_by_id[old_match_id]["status"] == "finished"
        assert matches_by_id[new_match_id]["status"] == "abandoned"

        # 4. Ranked multiplayer: abandon_match rejected, unanimous vote_abort succeeds
        rm.join_room(u1, wait_code)
        wait_room = rm.rooms[wait_code]
        ws_u2, ws_u1 = _FakeWebSocket(), _FakeWebSocket()
        await rm.connect_socket(wait_code, u2, ws_u2)
        await rm.connect_socket(wait_code, u1, ws_u1)
        await rm.handle_message(wait_room, wait_room.host_id, {"type": "start_game"})
        assert wait_room.is_ranked is True

        p_host = wait_room.host_id
        p_guest = next(s.player_id for s in wait_room.human_seats() if s.player_id != p_host)

        # Unilateral abandon_match rejected in Ranked
        await rm.handle_message(wait_room, p_host, {"type": "abandon_match"})
        assert ws_u2.sent[-1]["type"] == "error" and ws_u2.sent[-1]["code"] == "RANKED_REQUIRES_VOTE"

        # 1st vote + withdraw + both vote -> aborts cleanly with 0 ELO change
        await rm.handle_message(wait_room, p_host, {"type": "vote_abort"})
        assert wait_code in rm.rooms and wait_room.abort_votes == {p_host}
        await rm.handle_message(wait_room, p_host, {"type": "vote_abort", "vote": False})
        assert wait_room.abort_votes == set()
        await rm.handle_message(wait_room, p_host, {"type": "vote_abort"})
        await rm.handle_message(wait_room, p_guest, {"type": "vote_abort"})
        assert wait_code not in rm.rooms
        assert any(m.get("type") == "match_abandoned" for m in ws_u1.sent)
        assert db.get_leaderboard("connect4") == []

        # 5. Ranked win -> ELO updated, multiplayer rematch returns to waiting room, auto-leave on GAME_OVER
        r_mp = rm.create_room(u1, "connect4", mode="multiplayer", visibility="public", ranked=True, max_players=2, bot_difficulty="tactical", config={"first_player": "host"})
        mp_code = r_mp["room_code"]
        rm.join_room(u2, mp_code)
        mp_room = rm.rooms[mp_code]
        ws1, ws2 = _FakeWebSocket(), _FakeWebSocket()
        await rm.connect_socket(mp_code, u1, ws1)
        await rm.connect_socket(mp_code, u2, ws2)
        await rm.handle_message(mp_room, mp_room.host_id, {"type": "start_game"})

        p1, p2 = mp_room.seats[0].player_id, mp_room.seats[1].player_id
        for _ in range(3):
            await rm.handle_message(mp_room, p1, {"type": "drop_disc", "column": 0})
            await rm.handle_message(mp_room, p2, {"type": "drop_disc", "column": 1})
        await rm.handle_message(mp_room, p1, {"type": "drop_disc", "column": 0})
        assert reg.get("connect4").is_game_over(mp_room.game)
        assert mp_room.last_elo_summary is not None
        assert mp_room.last_elo_summary["is_ranked"] is True
        assert db.get_or_init_rating(u1["id"], "connect4")["elo"] > 1000.0
        assert db.get_or_init_rating(u2["id"], "connect4")["elo"] < 1000.0

        # u2 creating another room auto-releases seat from finished mp_room
        r_u2_new = rm.create_room(u2, "connect4", mode="multiplayer", visibility="private", ranked=False, max_players=2, bot_difficulty="tactical", config={})
        assert mp_room.seat_by_user_id(u2["id"]) is None
        assert rm.rooms[r_u2_new["room_code"]].host_id == r_u2_new["player_id"]

        # Host u1 triggers multiplayer rematch -> resets room.game = None back to waiting room
        await rm.handle_message(mp_room, mp_room.host_id, {"type": "rematch"})
        assert mp_room.game is None
        assert mp_room.last_elo_summary is None
        assert len(rm.list_public_rooms("connect4")) == 1

        # 6. Background reaper abandons all-disconnected in_progress room after inactivity_ttl_sec
        r_reap = rm.create_room(u3, "connect4", mode="solo", visibility="private", ranked=False, max_players=2, bot_difficulty="casual", config={})
        reap_code = r_reap["room_code"]
        rm.startup(asyncio.get_running_loop())
        await asyncio.sleep(0.28)
        assert reap_code not in rm.rooms

        await rm.shutdown()
        db.close()

    asyncio.run(scenario())


def test_temp_bot_takeover_ranked_elo_preservation_and_downgrade(tmp_path):
    async def scenario() -> None:
        db = PlatformDB(tmp_path / "temp_bot.db")
        u1 = db.create_user("h1", "H1", "h", "#e63946")
        u2 = db.create_user("h2", "H2", "h", "#457b9d")
        reg = _make_registry()

        rm = RoomManager(reg, db, disconnect_timeout_sec=0.05, bot_step_delay_sec=0.05)

        # Case A: temp_bot enabled, u2 reconnects BEFORE GAME_OVER -> Ranked preserved
        r_a = rm.create_room(u1, "connect4", mode="multiplayer", visibility="private", ranked=True, max_players=2, bot_difficulty="tactical", config={"first_player": "host"})
        code_a = r_a["room_code"]
        rm.join_room(u2, code_a)
        room_a = rm.rooms[code_a]
        ws1, ws2 = _FakeWebSocket(), _FakeWebSocket()
        await rm.connect_socket(code_a, u1, ws1)
        await rm.connect_socket(code_a, u2, ws2)
        await rm.handle_message(room_a, r_a["player_id"], {"type": "start_game"})

        await rm.disconnect_socket(room_a, room_a.seats[1].player_id, ws2)
        await rm.handle_message(room_a, r_a["player_id"], {"type": "set_temp_bot", "player_id": room_a.seats[1].player_id, "enabled": True})
        assert room_a.seats[1].temp_bot_takeover is True
        assert room_a.is_ranked is True  # Not downgraded prematurely

        ws2_re = _FakeWebSocket()
        await rm.connect_socket(code_a, u2, ws2_re)
        assert room_a.seats[1].temp_bot_takeover is False

        await rm.handle_message(room_a, room_a.seats[1].player_id, {"type": "resign"})
        assert room_a.last_elo_summary["is_ranked"] is True
        assert db.get_or_init_rating(u1["id"], "connect4")["elo"] > 1000.0

        # Leave finished room A and play Case B: finish while temp_bot_takeover is STILL active -> downgraded to Casual
        await rm.handle_message(room_a, room_a.seats[0].player_id, {"type": "leave_room"})
        await rm.handle_message(room_a, room_a.seats[1].player_id, {"type": "leave_room"})
        assert code_a not in rm.rooms

        elo_u1_before = db.get_or_init_rating(u1["id"], "connect4")["elo"]
        r_b = rm.create_room(u1, "connect4", mode="multiplayer", visibility="private", ranked=True, max_players=2, bot_difficulty="tactical", config={"first_player": "host"})
        code_b = r_b["room_code"]
        rm.join_room(u2, code_b)
        room_b = rm.rooms[code_b]
        ws1b, ws2b = _FakeWebSocket(), _FakeWebSocket()
        await rm.connect_socket(code_b, u1, ws1b)
        await rm.connect_socket(code_b, u2, ws2b)
        await rm.handle_message(room_b, r_b["player_id"], {"type": "start_game"})

        await rm.disconnect_socket(room_b, room_b.seats[1].player_id, ws2b)
        await rm.handle_message(room_b, r_b["player_id"], {"type": "set_temp_bot", "player_id": room_b.seats[1].player_id, "enabled": True})
        # Let u1 win (or resign) while u2 is still under temp_bot_takeover
        await rm.handle_message(room_b, room_b.seats[0].player_id, {"type": "resign"})
        assert room_b.last_elo_summary["is_ranked"] is False
        assert db.get_or_init_rating(u1["id"], "connect4")["elo"] == elo_u1_before

        await rm.shutdown()
        db.close()

    asyncio.run(scenario())


def test_waiting_room_config_seat_bots_casual_abandon_failover_and_auth_codes(tmp_path):
    async def scenario() -> None:
        db = PlatformDB(tmp_path / "controls.db")
        u1 = db.create_user("host", "Host", "h", "#e63946")
        u2 = db.create_user("guest", "Guest", "h", "#457b9d")
        u3 = db.create_user("intruder", "Intruder", "h", "#2a9d8f")
        reg = _make_registry()

        rm = RoomManager(reg, db, disconnect_timeout_sec=0.05, bot_step_delay_sec=0.05)
        lobby_ws = _FakeWebSocket()
        await rm.connect_lobby_socket(lobby_ws, game_id="catan")
        sent_before_disc = len(lobby_ws.sent)
        await rm.disconnect_lobby_socket(lobby_ws)

        # Create public 4-player Catan room, add a bot (flips Ranked preview -> Casual), shrink to 3
        res = rm.create_room(u1, "catan", mode="multiplayer", visibility="public", ranked=True, max_players=4, bot_difficulty="tactical", config={})
        code = res["room_code"]
        room = rm.rooms[code]
        assert len(lobby_ws.sent) == sent_before_disc  # Disconnected lobby socket receives no more broadcasts

        ws1 = _FakeWebSocket()
        await rm.connect_socket(code, u1, ws1)

        # Reject missing room (4004) and unseated intruder (4003)
        ws_missing = _FakeWebSocket()
        assert await rm.connect_socket("NOPE-1234", u3, ws_missing) is None
        assert ws_missing.closed is not None and ws_missing.closed[0] == 4004

        ws_intruder = _FakeWebSocket()
        assert await rm.connect_socket(code, u3, ws_intruder) is None
        assert ws_intruder.closed is not None and ws_intruder.closed[0] == 4003

        # Join u2 and configure bot at seat 2 -> Ranked preview flips to False; removing bot flips back to True
        rm.join_room(u2, code)
        ws2 = _FakeWebSocket()
        await rm.connect_socket(code, u2, ws2)
        assert room.would_be_ranked() is True

        await rm.handle_message(room, res["player_id"], {"type": "set_seat_bot", "seat_index": 2, "is_bot": True, "difficulty": "casual"})
        assert room.would_be_ranked() is False
        await rm.handle_message(room, res["player_id"], {"type": "configure_room", "max_players": 3, "config": {"board_mode": "random"}})
        assert room.max_players == 3 and room.config["board_mode"] == "random"

        # Start Casual multiplayer game
        await rm.handle_message(room, res["player_id"], {"type": "start_game"})
        assert room.is_ranked is False

        # Host u1 disconnects -> after disconnect_timeout_sec, host transfers to u2 and updates DB host_user_id
        await rm.disconnect_socket(room, res["player_id"], ws1)
        await asyncio.sleep(0.10)
        p2_id = room.seat_by_user_id(u2["id"]).player_id
        assert room.host_id == p2_id
        assert db.list_in_progress_matches()[0]["host_user_id"] == u2["id"]

        # Original u1 reconnects and tries to abandon Casual match (must fail as non-host), then new host u2 abandons
        ws1_re = _FakeWebSocket()
        await rm.connect_socket(code, u1, ws1_re)
        await rm.handle_message(room, res["player_id"], {"type": "abandon_match"})
        assert ws1_re.sent[-1]["type"] == "error" and ws1_re.sent[-1]["code"] == "NOT_HOST"

        await rm.handle_message(room, p2_id, {"type": "abandon_match"})
        assert code not in rm.rooms
        assert db.list_user_matches(u2["id"], game_id="catan")[0]["status"] == "abandoned"

        await rm.shutdown()
        db.close()

    asyncio.run(scenario())


def test_bot_and_timeout_driven_game_over_deliver_final_snapshot_and_elo(tmp_path):
    async def scenario() -> None:
        db = PlatformDB(tmp_path / "gameover_tasks.db")
        u1 = db.create_user("bot_human", "BotHuman", "h", "#e63946")
        u2 = db.create_user("timer_p1", "TimerP1", "h", "#457b9d")
        u3 = db.create_user("timer_p2", "TimerP2", "h", "#2a9d8f")
        timed = _TimedTestPlugin(timeout_delay_sec=0.04)
        reg = _make_registry(timed)

        rm = RoomManager(reg, db, bot_step_delay_sec=0.02, inactivity_ttl_sec=60.0)

        # 1. Bot-driven GAME_OVER inside _run_bot_loop must NOT self-cancel before broadcasting snapshot
        solo = rm.create_room(
            u1,
            "timed_duel",
            mode="solo",
            visibility="private",
            ranked=False,
            max_players=2,
            bot_difficulty="tactical",
            config={},
        )
        solo_code = solo["room_code"]
        solo_room = rm.rooms[solo_code]
        ws_solo = _FakeWebSocket()
        await rm.connect_socket(solo_code, u1, ws_solo)

        deadline = time.time() + 1.0
        while time.time() < deadline and not any(
            msg.get("type") == "state_snapshot" and msg.get("room", {}).get("game_over") is True
            for msg in ws_solo.sent
        ):
            await asyncio.sleep(0.02)

        final_solo_snaps = [
            msg for msg in ws_solo.sent
            if msg.get("type") == "state_snapshot" and msg.get("room", {}).get("game_over") is True
        ]
        assert len(final_solo_snaps) == 1
        assert final_solo_snaps[0]["elo_summary"] is not None
        assert final_solo_snaps[0]["elo_summary"]["is_ranked"] is False
        assert final_solo_snaps[0]["events"] == [{"type": "game_over", "winner_id": solo_room.seats[1].player_id}]
        assert solo_room.bot_task is None

        # 2. Timeout-driven GAME_OVER inside _run_plugin_timeout must NOT self-cancel before broadcasting snapshot & ELO
        mp = rm.create_room(
            u2,
            "timed_duel",
            mode="multiplayer",
            visibility="private",
            ranked=True,
            max_players=2,
            bot_difficulty="tactical",
            config={},
        )
        mp_code = mp["room_code"]
        rm.join_room(u3, mp_code)
        mp_room = rm.rooms[mp_code]
        ws2, ws3 = _FakeWebSocket(), _FakeWebSocket()
        await rm.connect_socket(mp_code, u2, ws2)
        await rm.connect_socket(mp_code, u3, ws3)
        await rm.handle_message(mp_room, mp["player_id"], {"type": "start_game"})
        await rm.handle_message(mp_room, mp["player_id"], {"type": "arm_timer", "finish_on_expire": True})

        deadline = time.time() + 1.0
        while time.time() < deadline and not any(
            msg.get("type") == "state_snapshot" and msg.get("room", {}).get("game_over") is True
            for msg in ws2.sent
        ):
            await asyncio.sleep(0.02)

        final_mp_2 = [m for m in ws2.sent if m.get("room", {}).get("game_over") is True]
        final_mp_3 = [m for m in ws3.sent if m.get("room", {}).get("game_over") is True]
        assert len(final_mp_2) == 1 and len(final_mp_3) == 1
        assert final_mp_2[0]["elo_summary"] is not None
        assert final_mp_2[0]["elo_summary"]["is_ranked"] is True
        assert db.get_or_init_rating(u2["id"], "timed_duel")["elo"] > 1000.0
        assert db.get_or_init_rating(u3["id"], "timed_duel")["elo"] < 1000.0
        assert mp_room.plugin_timer_task is None

        await rm.shutdown()
        db.close()

    asyncio.run(scenario())


def test_configure_room_is_atomic_on_invalid_config_and_connect_rollback(tmp_path):
    async def scenario() -> None:
        db = PlatformDB(tmp_path / "atomic.db")
        u1 = db.create_user("atom_h", "AtomH", "h", "#e63946")
        u2 = db.create_user("atom_g", "AtomG", "h", "#457b9d")
        reg = _make_registry()

        rm = RoomManager(reg, db, disconnect_timeout_sec=0.2, bot_step_delay_sec=0.05)
        res = rm.create_room(
            u1,
            "catan",
            mode="multiplayer",
            visibility="public",
            ranked=True,
            max_players=4,
            bot_difficulty="tactical",
            config={"board_mode": "classic", "harbor_mode": "classic"},
        )
        code = res["room_code"]
        rm.join_room(u2, code)
        room = rm.rooms[code]
        ws1 = _FakeWebSocket()
        await rm.connect_socket(code, u1, ws1)

        # Put a bot in seat 3; shrinking max_players=3 alongside invalid config must roll back EVERYTHING
        await rm.handle_message(room, res["player_id"], {"type": "set_seat_bot", "seat_index": 3, "is_bot": True})
        assert room.seats[3].is_bot is True

        await rm.handle_message(
            room,
            res["player_id"],
            {
                "type": "configure_room",
                "visibility": "private",
                "ranked": False,
                "max_players": 3,
                "default_bot_difficulty": "casual",
                "config": {"board_mode": "not_a_real_mode"},
            },
        )
        assert ws1.sent[-1]["type"] == "error" and ws1.sent[-1]["code"] == "INVALID_CONFIG"
        assert room.visibility == "public"
        assert room.requested_ranked is True
        assert room.max_players == 4
        assert room.default_bot_difficulty == "tactical"
        assert room.config == {"board_mode": "classic", "harbor_mode": "classic"}
        assert room.seats[3].is_bot is True and room.seats[3].is_occupied()

        # connect_socket rollback when initial _send_snapshot raises on dead newly-accepted socket
        dead_ws = _FakeWebSocket(fail_on_send=True)
        with pytest.raises(ConnectionResetError):
            await rm.connect_socket(code, u2, dead_ws)
        guest_seat = room.seat_by_user_id(u2["id"])
        assert guest_seat is not None
        assert guest_seat.connected is False
        assert guest_seat.disconnected_at is not None
        assert guest_seat.player_id not in room.sockets
        # Host received updated state snapshot showing guest disconnected
        assert ws1.sent[-1]["type"] == "state_snapshot"
        assert ws1.sent[-1]["room"]["seats"][guest_seat.seat_index]["connected"] is False

        await rm.shutdown()
        db.close()

    asyncio.run(scenario())


def test_off_loop_create_and_join_cancel_tasks_thread_safely(tmp_path):
    async def scenario() -> None:
        db = PlatformDB(tmp_path / "threads.db")
        u1 = db.create_user("thr1", "Thr1", "h", "#e63946")
        u2 = db.create_user("thr2", "Thr2", "h", "#457b9d")
        reg = _make_registry()

        rm = RoomManager(reg, db, disconnect_timeout_sec=5.0, bot_step_delay_sec=0.05)
        rm.startup(asyncio.get_running_loop())

        r1 = rm.create_room(u1, "connect4", mode="multiplayer", visibility="public", ranked=True, max_players=2, bot_difficulty="tactical", config={})
        code1 = r1["room_code"]
        room1 = rm.rooms[code1]
        ws1 = _FakeWebSocket()
        await rm.connect_socket(code1, u1, ws1)
        await rm.disconnect_socket(room1, r1["player_id"], ws1)
        disc_task = room1.disconnect_tasks[r1["player_id"]]
        assert not disc_task.done()

        # Invoke create_room from a worker thread (auto-leaves code1 and cancels disc_task via call_soon_threadsafe)
        r2 = await asyncio.to_thread(
            rm.create_room,
            u1,
            "connect4",
            "multiplayer",
            "private",
            False,
            2,
            "tactical",
            {},
        )
        await asyncio.sleep(0.02)
        assert disc_task.done()
        assert code1 not in rm.rooms

        # Also test off-loop join_room
        joined = await asyncio.to_thread(rm.join_room, u2, r2["room_code"])
        assert joined["room_code"] == r2["room_code"]
        await asyncio.sleep(0.02)
        assert rm.rooms[r2["room_code"]].seat_by_user_id(u2["id"]) is not None

        await rm.shutdown()
        db.close()

    asyncio.run(scenario())


def test_handle_message_queued_behind_abandon_or_leave_does_not_mutate_or_append(tmp_path):
    async def scenario() -> None:
        db = PlatformDB(tmp_path / "queued_msg.db")
        u1 = db.create_user("qm1", "QM1", "h", "#e63946")
        u2 = db.create_user("qm2", "QM2", "h", "#457b9d")
        reg = _make_registry()

        rm = RoomManager(reg, db, disconnect_timeout_sec=5.0, bot_step_delay_sec=0.5)

        # 1. Solo game: drop_disc queued behind abandon_match must NOT mutate or append to match_actions
        solo = rm.create_room(
            u1,
            "connect4",
            mode="solo",
            visibility="private",
            ranked=False,
            max_players=2,
            bot_difficulty="casual",
            config={"board_size": "classic", "first_player": "host"},
        )
        code = solo["room_code"]
        room = rm.rooms[code]
        pid = solo["player_id"]
        ws1 = _FakeWebSocket()
        await rm.connect_socket(code, u1, ws1)

        await room.lock.acquire()
        abandon_task = asyncio.create_task(rm.handle_message(room, pid, {"type": "abandon_match"}))
        queued_move = asyncio.create_task(rm.handle_message(room, pid, {"type": "drop_disc", "column": 3}))
        await asyncio.sleep(0)
        room.lock.release()
        await asyncio.gather(abandon_task, queued_move)

        assert code not in rm.rooms
        assert room.action_seq == 0
        assert room.game.move_count == 0
        assert db.get_match_actions(room.match_id) == []
        assert db.list_user_matches(u1["id"], game_id="connect4")[0]["status"] == "abandoned"

        # 2. Waiting room: message queued behind leave_room must NOT execute or error after detachment
        mp = rm.create_room(
            u1,
            "connect4",
            mode="multiplayer",
            visibility="public",
            ranked=True,
            max_players=2,
            bot_difficulty="tactical",
            config={},
        )
        mp_code = mp["room_code"]
        joined = rm.join_room(u2, mp_code)
        mp_room = rm.rooms[mp_code]
        p2_id = joined["player_id"]
        ws_h, ws_g = _FakeWebSocket(), _FakeWebSocket()
        await rm.connect_socket(mp_code, u1, ws_h)
        await rm.connect_socket(mp_code, u2, ws_g)

        await mp_room.lock.acquire()
        leave_task = asyncio.create_task(rm.handle_message(mp_room, p2_id, {"type": "leave_room"}))
        stale_task = asyncio.create_task(rm.handle_message(mp_room, p2_id, {"type": "start_game"}))
        await asyncio.sleep(0)
        mp_room.lock.release()
        await asyncio.gather(leave_task, stale_task)

        assert mp_room.game is None
        assert mp_room.seat_by_player_id(p2_id) is None
        assert not any(m.get("type") == "error" for m in ws_g.sent)

        await rm.shutdown()
        db.close()

    asyncio.run(scenario())


def test_connect_socket_reverifies_room_and_seat_after_accept_and_preserves_gameover_temp_bot(tmp_path):
    async def scenario() -> None:
        db = PlatformDB(tmp_path / "connect_reverify.db")
        u1 = db.create_user("cr1", "CR1", "h", "#e63946")
        u2 = db.create_user("cr2", "CR2", "h", "#457b9d")
        reg = _make_registry()

        rm = RoomManager(reg, db, disconnect_timeout_sec=0.05, bot_step_delay_sec=0.5)

        # 1. Room abandoned/removed mid-accept -> closes 4004 and returns None
        solo = rm.create_room(
            u1,
            "connect4",
            mode="solo",
            visibility="private",
            ranked=False,
            max_players=2,
            bot_difficulty="casual",
            config={"first_player": "host"},
        )
        solo_code = solo["room_code"]
        solo_room = rm.rooms[solo_code]
        ws_room_gone = _FakeWebSocket(
            on_accept=lambda: rm.handle_message(solo_room, solo["player_id"], {"type": "abandon_match"})
        )
        res_gone = await rm.connect_socket(solo_code, u1, ws_room_gone)
        assert res_gone is None
        assert ws_room_gone.accepted is True
        assert ws_room_gone.closed is not None and ws_room_gone.closed[0] == 4004
        assert ws_room_gone.sent == []

        # 2. Seat detached mid-accept while room still exists -> closes 4003 and returns None
        wait = rm.create_room(
            u1,
            "connect4",
            mode="multiplayer",
            visibility="private",
            ranked=True,
            max_players=2,
            bot_difficulty="tactical",
            config={},
        )
        wait_code = wait["room_code"]
        joined = rm.join_room(u2, wait_code)
        wait_room = rm.rooms[wait_code]
        p2_id = joined["player_id"]
        ws_seat_gone = _FakeWebSocket(
            on_accept=lambda: rm.handle_message(wait_room, p2_id, {"type": "leave_room"})
        )
        res_seat_gone = await rm.connect_socket(wait_code, u2, ws_seat_gone)
        assert res_seat_gone is None
        assert ws_seat_gone.accepted is True
        assert ws_seat_gone.closed is not None and ws_seat_gone.closed[0] == 4003
        assert ws_seat_gone.sent == []
        assert wait_room.seat_by_user_id(u2["id"]) is None
        assert p2_id not in wait_room.sockets

        await rm.handle_message(wait_room, wait["player_id"], {"type": "leave_room"})

        # 3. Reconnecting after GAME_OVER must NOT clear match_players.temp_bot_active in DB
        mp = rm.create_room(
            u1,
            "connect4",
            mode="multiplayer",
            visibility="private",
            ranked=True,
            max_players=2,
            bot_difficulty="tactical",
            config={"first_player": "host"},
        )
        mp_code = mp["room_code"]
        j_mp = rm.join_room(u2, mp_code)
        mp_room = rm.rooms[mp_code]
        ws1, ws2 = _FakeWebSocket(), _FakeWebSocket()
        await rm.connect_socket(mp_code, u1, ws1)
        await rm.connect_socket(mp_code, u2, ws2)
        await rm.handle_message(mp_room, mp["player_id"], {"type": "start_game"})

        await rm.disconnect_socket(mp_room, j_mp["player_id"], ws2)
        await rm.handle_message(
            mp_room,
            mp["player_id"],
            {"type": "set_temp_bot", "player_id": j_mp["player_id"], "enabled": True},
        )
        await rm.handle_message(mp_room, mp["player_id"], {"type": "resign"})
        assert reg.get("connect4").is_game_over(mp_room.game)
        assert mp_room.last_elo_summary is not None
        assert mp_room.last_elo_summary["is_ranked"] is False

        ws2_post = _FakeWebSocket()
        post_conn = await rm.connect_socket(mp_code, u2, ws2_post)
        assert post_conn is not None
        finished_matches = db.list_user_matches(u2["id"], game_id="connect4")
        match_row = next(m for m in finished_matches if m["match_id"] == mp_room.match_id)
        u2_player_row = next(p for p in match_row["players"] if p["user_id"] == u2["id"])
        assert u2_player_row["temp_bot_active"] is True

        await rm.shutdown()
        db.close()

    asyncio.run(scenario())


def test_async_create_and_join_acquire_prev_room_lock_on_auto_leave(tmp_path):
    async def scenario() -> None:
        db = PlatformDB(tmp_path / "async_locks.db")
        u1 = db.create_user("al1", "AL1", "h", "#e63946")
        u2 = db.create_user("al2", "AL2", "h", "#457b9d")
        u3 = db.create_user("al3", "AL3", "h", "#2a9d8f")
        reg = _make_registry()

        rm = RoomManager(reg, db, disconnect_timeout_sec=5.0, bot_step_delay_sec=0.05)

        r1 = await rm.create_room_async(
            u1,
            "connect4",
            mode="multiplayer",
            visibility="public",
            ranked=True,
            max_players=2,
            bot_difficulty="tactical",
            config={},
        )
        code1 = r1["room_code"]
        j2 = await rm.join_room_async(u2, code1)
        room1 = rm.rooms[code1]
        ws2 = _FakeWebSocket()
        await rm.connect_socket(code1, u2, ws2)

        # 1. create_room_async must wait on room1.lock before detaching u1 and broadcasting
        await room1.lock.acquire()
        create_task = asyncio.create_task(
            rm.create_room_async(
                u1,
                "connect4",
                mode="multiplayer",
                visibility="public",
                ranked=True,
                max_players=2,
                bot_difficulty="tactical",
                config={},
            )
        )
        await asyncio.sleep(0.02)
        assert not create_task.done()
        assert room1.seat_by_user_id(u1["id"]) is not None

        room1.lock.release()
        r2 = await create_task
        assert room1.seat_by_user_id(u1["id"]) is None
        assert room1.host_id == j2["player_id"]
        assert any(
            m.get("type") == "state_snapshot" and m["room"]["human_count"] == 1
            for m in ws2.sent
        )

        # 2. join_room_async must wait on room2.lock before detaching u1 from waiting room2
        code2 = r2["room_code"]
        room2 = rm.rooms[code2]
        r3 = await rm.create_room_async(
            u3,
            "connect4",
            mode="multiplayer",
            visibility="public",
            ranked=True,
            max_players=2,
            bot_difficulty="tactical",
            config={},
        )
        code3 = r3["room_code"]
        room3 = rm.rooms[code3]

        await room2.lock.acquire()
        join_task = asyncio.create_task(rm.join_room_async(u1, code3))
        await asyncio.sleep(0.02)
        assert not join_task.done()
        assert room2.seat_by_user_id(u1["id"]) is not None
        assert room3.seat_by_user_id(u1["id"]) is None

        room2.lock.release()
        joined = await join_task
        assert code2 not in rm.rooms
        assert room3.seat_by_user_id(u1["id"]) is not None
        assert room3.seat_by_user_id(u1["id"]).player_id == joined["player_id"]

        await rm.shutdown()
        db.close()

    asyncio.run(scenario())

