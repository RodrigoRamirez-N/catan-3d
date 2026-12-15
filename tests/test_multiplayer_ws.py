"""Comprehensive authenticated REST and WebSocket platform integration tests."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.core.auth import SESSION_COOKIE_NAME
from server.games.catan.engine.models import DevCard
from server.main import create_app


def _make_app(tmp_path: Path, name: str = "test.db"):
    return create_app(
        db_path=tmp_path / name,
        disconnect_timeout_sec=0.15,
        bot_step_delay_sec=0.02,
        bot_trade_timeout_sec=0.25,
        inactivity_ttl_sec=60.0,
    )


def _new_client(app, portal_owner: TestClient) -> TestClient:
    """Create an isolated TestClient with its own cookie jar sharing the app lifespan portal."""
    client = TestClient(app)
    client.portal = portal_owner.portal
    return client


def _register_client(
    app,
    portal_owner: TestClient,
    username: str,
    password: str = "secret123",
    display_name: str | None = None,
) -> tuple[TestClient, dict[str, Any]]:
    client = _new_client(app, portal_owner)
    payload: dict[str, Any] = {"username": username, "password": password}
    if display_name is not None:
        payload["display_name"] = display_name
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 200, res.text
    assert SESSION_COOKIE_NAME in client.cookies
    return client, res.json()


def _recv_snapshot(ws, predicate=None, max_msgs: int = 30) -> dict[str, Any]:
    for _ in range(max_msgs):
        msg = ws.receive_json()
        if msg.get("type") == "state_snapshot":
            if predicate is None or predicate(msg):
                return msg
    raise AssertionError("Expected state_snapshot not received")


def _recv_error(ws, max_msgs: int = 20) -> dict[str, Any]:
    for _ in range(max_msgs):
        msg = ws.receive_json()
        if msg.get("type") == "error":
            return msg
    raise AssertionError("Expected error message not received")


def _recv_lobby(ws, game_id: str, predicate=None, max_msgs: int = 25) -> dict[str, Any]:
    for _ in range(max_msgs):
        msg = ws.receive_json()
        if msg.get("type") == "lobby_rooms" and msg.get("game_id") == game_id:
            if predicate is None or predicate(msg):
                return msg
    raise AssertionError(f"Expected lobby_rooms for {game_id} not received")


def _complete_catan_setup(room, clients_by_pid: dict[str, Any]) -> None:
    """Play all snake-order setup settlement + road placements through WS."""
    g = room.game
    assert g is not None
    while g.phase.startswith("SETUP_"):
        pid = g.current_player_id
        ws = clients_by_pid[pid]
        seq_before = g._event_seq
        if "SETTLEMENT" in g.phase:
            vid = g.legal_settlement_vertices(pid, setup=True)[0]
            ws.send_json({"type": "place_setup_settlement", "vertex_id": vid})
            _recv_snapshot(ws, lambda m, seq=seq_before: (m["game"] or {}).get("last_event_seq", 0) > seq)
        else:
            eid = g.legal_road_edges(pid, setup_vertex=g.last_setup_vertex)[0]
            ws.send_json({"type": "place_setup_road", "edge_id": eid})
            _recv_snapshot(ws, lambda m, seq=seq_before: (m["game"] or {}).get("last_event_seq", 0) > seq)


def test_auth_cookies_unauthorized_rejection_and_catalog(tmp_path: Path):
    app = _make_app(tmp_path, "auth_catalog.db")
    with TestClient(app) as anon:
        # Unauthenticated rejections across protected REST and WS endpoints
        me_unauth = anon.get("/api/auth/me")
        assert me_unauth.status_code == 401
        assert me_unauth.json()["detail"]["code"] == "UNAUTHORIZED"

        assert anon.get("/api/users/nobody/profile").status_code == 401
        assert anon.get("/api/games/catan/my-matches").status_code == 401
        assert anon.post("/api/games/catan/rooms", json={"mode": "solo"}).status_code == 401
        assert anon.post("/api/rooms/ISLA-0000/join").status_code == 401

        with pytest.raises(WebSocketDisconnect) as exc_lobby:
            with anon.websocket_connect("/ws/lobby"):
                pass
        assert exc_lobby.value.code == 4401

        with pytest.raises(WebSocketDisconnect) as exc_room:
            with anon.websocket_connect("/ws/rooms/ISLA-0000"):
                pass
        assert exc_room.value.code == 4401

        # Public catalog works unauthenticated without user ratings
        cat_anon = anon.get("/api/games")
        assert cat_anon.status_code == 200
        games_anon = {g["id"]: g for g in cat_anon.json()["games"]}
        assert set(games_anon.keys()) >= {"catan", "connect4", "chess", "carcassonne"}
        assert games_anon["catan"]["status"] == "available"
        assert games_anon["connect4"]["status"] == "available"
        assert games_anon["chess"]["status"] == "coming_soon"
        assert games_anon["carcassonne"]["status"] == "coming_soon"
        assert games_anon["catan"]["my_elo"] is None
        assert games_anon["catan"]["my_games_played"] is None

        # Public endpoints: preview board, server-info, SPA fallback routes
        preview = anon.get("/api/games/catan/preview-board")
        assert preview.status_code == 200
        assert len(preview.json()["hexes"]) == 19

        info = anon.get("/api/server-info")
        assert info.status_code == 200
        assert isinstance(info.json().get("lan_ip"), str) and len(info.json()["lan_ip"]) > 0

        for spa_path in ("/", "/games/catan", "/rooms/ISLA-1234", "/profile"):
            assert anon.get(spa_path).status_code == 200

        # Validation + duplicate register + login error HTTP status mapping
        bad_reg = anon.post("/api/auth/register", json={"username": "ab", "password": "123"})
        assert bad_reg.status_code == 400
        assert bad_reg.json()["detail"]["code"] == "INVALID_USERNAME"

        # Register user via dedicated isolated client
        user_client = _new_client(app, anon)
        reg = user_client.post(
            "/api/auth/register",
            json={"username": "ColonoPro", "password": "secret123", "display_name": "Colono Pro"},
        )
        assert reg.status_code == 200
        reg_data = reg.json()
        assert reg_data["user"]["username"] == "ColonoPro"
        assert reg_data["user"]["display_name"] == "Colono Pro"
        assert "password_hash" not in reg_data["user"]
        assert reg_data["ratings"] == []
        assert reg_data["active_room"] is None
        assert SESSION_COOKIE_NAME in user_client.cookies
        set_cookie_hdr = reg.headers["set-cookie"].lower()
        assert "httponly" in set_cookie_hdr
        assert "samesite=lax" in set_cookie_hdr

        # Duplicate username (case-insensitive) -> 409 USERNAME_TAKEN
        dup = anon.post("/api/auth/register", json={"username": "colonopro", "password": "secret123"})
        assert dup.status_code == 409
        assert dup.json()["detail"]["code"] == "USERNAME_TAKEN"

        # Authenticated /api/auth/me, /api/games, /api/users/{username}/profile
        me = user_client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["user"]["username"] == "ColonoPro"
        assert me.json()["active_room"] is None

        cat_auth = user_client.get("/api/games")
        assert cat_auth.status_code == 200
        games_auth = {g["id"]: g for g in cat_auth.json()["games"]}
        assert games_auth["catan"]["my_elo"] == 1000.0
        assert games_auth["catan"]["my_games_played"] == 0
        assert games_auth["connect4"]["my_elo"] == 1000.0
        assert games_auth["chess"]["my_elo"] is None

        prof = user_client.get("/api/users/colonopro/profile")
        assert prof.status_code == 200
        assert prof.json()["user"]["username"] == "ColonoPro"
        assert "password_hash" not in prof.json()["user"]
        assert prof.json()["recent_matches"] == []

        assert user_client.get("/api/users/missing_user/profile").status_code == 404

        # Coming-soon and unknown game errors
        soon = user_client.post("/api/games/chess/rooms", json={"mode": "solo"})
        assert soon.status_code == 400
        assert soon.json()["detail"]["code"] == "GAME_NOT_AVAILABLE"

        unknown = user_client.post("/api/games/no_such_game/rooms", json={"mode": "solo"})
        assert unknown.status_code == 404
        assert unknown.json()["detail"]["code"] == "GAME_NOT_FOUND"

        # Logout revokes session and clears cookie
        out = user_client.post("/api/auth/logout")
        assert out.status_code == 200
        assert out.json() == {"ok": True}
        assert user_client.get("/api/auth/me").status_code == 401

        # Wrong password -> 401 INVALID_CREDENTIALS, valid login -> 200 + cookie
        bad_login = user_client.post("/api/auth/login", json={"username": "ColonoPro", "password": "wrong"})
        assert bad_login.status_code == 401
        assert bad_login.json()["detail"]["code"] == "INVALID_CREDENTIALS"

        good_login = user_client.post("/api/auth/login", json={"username": "colonopro", "password": "secret123"})
        assert good_login.status_code == 200
        assert SESSION_COOKIE_NAME in user_client.cookies
        assert user_client.get("/api/auth/me").status_code == 200


def test_catan_redacted_hands_reconnect_and_temp_bot_ranked_rules(tmp_path: Path):
    app = _make_app(tmp_path, "catan_rules.db")
    with TestClient(app) as anon:
        c1, d1 = _register_client(app, anon, "ana_catan", display_name="Ana")
        c2, d2 = _register_client(app, anon, "luis_catan", display_name="Luis")
        c3, d3 = _register_client(app, anon, "sofi_catan", display_name="Sofi")
        c4, _ = _register_client(app, anon, "intruder", display_name="Intruder")

        # Create public Ranked 3-player Catan room
        r1 = c1.post(
            "/api/games/catan/rooms",
            json={
                "mode": "multiplayer",
                "visibility": "public",
                "ranked": True,
                "max_players": 3,
                "config": {"board_mode": "classic", "harbor_mode": "classic"},
            },
        )
        assert r1.status_code == 200, r1.text
        room_data = r1.json()
        code, p1_id = room_data["room_code"], room_data["player_id"]
        assert code.startswith("ISLA-")

        # Public summary accessible unauthenticated (for direct invite landing page)
        summary = anon.get(f"/api/rooms/{code}")
        assert summary.status_code == 200
        assert summary.json()["game_id"] == "catan"
        assert summary.json()["code"] == code

        j2 = c2.post(f"/api/rooms/{code}/join")
        j3 = c3.post(f"/api/rooms/{code}/join")
        assert j2.status_code == 200 and j3.status_code == 200
        p2_id = j2.json()["player_id"]
        p3_id = j3.json()["player_id"]

        # WS room auth guards: missing room (4004) & unseated user (4003)
        with pytest.raises(WebSocketDisconnect) as exc_missing:
            with c4.websocket_connect("/ws/rooms/ISLA-NOPE"):
                pass
        assert exc_missing.value.code == 4004

        with pytest.raises(WebSocketDisconnect) as exc_unseated:
            with c4.websocket_connect(f"/ws/rooms/{code}"):
                pass
        assert exc_unseated.value.code == 4003

        # Connect seated players, start Ranked match, verify strict hand redaction
        with c1.websocket_connect(f"/ws/rooms/{code}") as ws1, \
             c2.websocket_connect(f"/ws/rooms/{code}") as ws2:
            _recv_snapshot(ws1)
            _recv_snapshot(ws2)

            with c3.websocket_connect(f"/ws/rooms/{code}") as ws3:
                _recv_snapshot(ws3)
                ws1.send_json({"type": "start_game"})
                s1 = _recv_snapshot(ws1, lambda m: m["game"] is not None)
                s2 = _recv_snapshot(ws2, lambda m: m["game"] is not None)
                s3 = _recv_snapshot(ws3, lambda m: m["game"] is not None)

                assert s1["room"]["is_ranked"] is True
                assert s1["game"]["private_self"]["player_id"] == p1_id
                assert s2["game"]["private_self"]["player_id"] == p2_id
                assert s3["game"]["private_self"]["player_id"] == p3_id
                for pl in s1["game"]["players"]:
                    assert "resources" not in pl
                    assert "dev_cards" not in pl

                # Play full snake setup via real WS actions so all 3 players own settlements
                room = app.state.room_manager.rooms[code]
                _complete_catan_setup(room, {p1_id: ws1, p2_id: ws2, p3_id: ws3})
                assert room.game.phase == "PRE_ROLL"

                # Malformed WS text & non-dict payload return errors without dropping socket
                ws2.send_text("not-json{")
                assert _recv_error(ws2)["code"] == "INVALID_JSON"
                ws2.send_json([1, 2, 3])
                assert _recv_error(ws2)["code"] == "INVALID_PAYLOAD"

            # Disconnect p1 (original host) while p2 & p3 remain; wait past disconnect_timeout_sec -> host failover to p2
            ws1.close()
            time.sleep(0.25)
            failover_snap = _recv_snapshot(ws2, lambda m: m["room"]["host_id"] == p2_id)
            assert failover_snap["room"]["host_id"] == p2_id

            # Case A: p3 is disconnected -> p2 pauses, verifies pause blocks discard, enables temp bot, resumes,
            # p3 returns BEFORE GAME_OVER -> match stays Ranked and updates ELO!
            room = app.state.room_manager.rooms[code]
            g = room.game
            g.phase = "DISCARD"
            g.pending_discards = {p3_id: 4}
            g.players_by_id[p3_id].resources = {"wood": 4, "brick": 4, "sheep": 0, "wheat": 0, "ore": 0}

            ws2.send_json({"type": "pause_room"})
            _recv_snapshot(ws2, lambda m: m["room"]["paused"] is True)

            with c3.websocket_connect(f"/ws/rooms/{code}") as ws3_paused:
                re_snap = _recv_snapshot(ws3_paused)
                assert re_snap["events"] == []
                assert re_snap["game"]["private_self"]["player_id"] == p3_id
                ws3_paused.send_json({"type": "discard_cards", "cards": {"wood": 4}})
                assert _recv_error(ws3_paused)["code"] == "ROOM_PAUSED"

            # Now p3 is offline again -> wait past disconnect_timeout_sec, enable temp bot, resume -> bot discards!
            time.sleep(0.25)
            ws2.send_json({"type": "set_temp_bot", "player_id": p3_id, "enabled": True})
            _recv_snapshot(ws2, lambda m: m["room"]["seats"][2]["temp_bot_takeover"] is True)
            assert room.is_ranked is True

            ws2.send_json({"type": "resume_room"})
            deadline = time.time() + 2.0
            while time.time() < deadline and g.phase != "MOVE_ROBBER":
                time.sleep(0.03)
            assert g.phase == "MOVE_ROBBER"

            # p3 reconnects BEFORE GAME_OVER -> temp_bot_takeover clears immediately!
            with c3.websocket_connect(f"/ws/rooms/{code}") as ws3_back, \
                 c1.websocket_connect(f"/ws/rooms/{code}") as ws1_back:
                snap3_back = _recv_snapshot(ws3_back)
                _recv_snapshot(ws1_back)
                assert snap3_back["events"] == []
                p3_view_entry = next(p for p in snap3_back["game"]["players"] if p["id"] == p3_id)
                assert p3_view_entry["temp_bot_takeover"] is False
                assert p3_view_entry["connected"] is True

                # Drive p2 to 9 VP and win via a genuine WS build_city action -> Case A finishes Ranked!
                g.phase = "MAIN"
                g.turn_index = g.turn_order.index(p2_id)
                p2_obj = g.players_by_id[p2_id]
                p2_obj.dev_cards = [
                    DevCard(id=f"vp_{i}", kind="victory_point", name="Punto de Victoria", bought_turn=1)
                    for i in range(7)
                ]
                p2_obj.resources = {"wood": 0, "brick": 0, "sheep": 0, "wheat": 2, "ore": 3}
                city_vid = g.legal_city_vertices(p2_id)[0]

                ws2.send_json({"type": "build_city", "vertex_id": city_vid})
                final_a = _recv_snapshot(ws2, lambda m: m["room"]["game_over"] is True)
                assert final_a["elo_summary"] is not None
                assert final_a["elo_summary"]["is_ranked"] is True

                lb_a = c2.get("/api/games/catan/leaderboard").json()
                assert len(lb_a["entries"]) == 3
                assert lb_a["entries"][0]["username"] == "luis_catan"
                elo_p2_after_a = lb_a["my_rating"]["elo"]
                assert elo_p2_after_a > 1000.0

                # Release seats from Case A finished room
                ws1_back.send_json({"type": "leave_room"})
                ws2.send_json({"type": "leave_room"})
                ws3_back.send_json({"type": "leave_room"})
                time.sleep(0.08)

        # Case B: new Ranked Catan match -> p3 disconnects -> host enables temp bot ->
        # match finishes WHILE temp bot is still active -> downgraded to Casual (0 ELO change)!
        r_b = c1.post(
            "/api/games/catan/rooms",
            json={"mode": "multiplayer", "visibility": "private", "ranked": True, "max_players": 3},
        )
        assert r_b.status_code == 200
        code_b = r_b.json()["room_code"]
        p1_b = r_b.json()["player_id"]
        p2_b = c2.post(f"/api/rooms/{code_b}/join").json()["player_id"]
        p3_b = c3.post(f"/api/rooms/{code_b}/join").json()["player_id"]

        with c1.websocket_connect(f"/ws/rooms/{code_b}") as ws1b, \
             c2.websocket_connect(f"/ws/rooms/{code_b}") as ws2b:
            _recv_snapshot(ws1b)
            _recv_snapshot(ws2b)
            with c3.websocket_connect(f"/ws/rooms/{code_b}") as ws3b:
                _recv_snapshot(ws3b)
                ws1b.send_json({"type": "start_game"})
                _recv_snapshot(ws1b, lambda m: m["game"] is not None)
                _recv_snapshot(ws2b, lambda m: m["game"] is not None)
                _recv_snapshot(ws3b, lambda m: m["game"] is not None)

                room_b = app.state.room_manager.rooms[code_b]
                _complete_catan_setup(room_b, {p1_b: ws1b, p2_b: ws2b, p3_b: ws3b})

            # p3 disconnected -> wait past disconnect_timeout_sec -> host enables temp bot
            time.sleep(0.25)
            ws1b.send_json({"type": "set_temp_bot", "player_id": p3_b, "enabled": True})
            _recv_snapshot(ws1b, lambda m: m["room"]["seats"][2]["temp_bot_takeover"] is True)

            # Finish game while p3 is STILL under temp bot takeover!
            gb = room_b.game
            gb.phase = "MAIN"
            gb.turn_index = gb.turn_order.index(p2_b)
            p2_b_obj = gb.players_by_id[p2_b]
            p2_b_obj.dev_cards = [
                DevCard(id=f"vp_b_{i}", kind="victory_point", name="Punto de Victoria", bought_turn=1)
                for i in range(7)
            ]
            p2_b_obj.resources = {"wood": 0, "brick": 0, "sheep": 0, "wheat": 2, "ore": 3}
            city_vid_b = gb.legal_city_vertices(p2_b)[0]

            ws2b.send_json({"type": "build_city", "vertex_id": city_vid_b})
            final_b = _recv_snapshot(ws2b, lambda m: m["room"]["game_over"] is True)
            assert final_b["elo_summary"] is not None
            assert final_b["elo_summary"]["is_ranked"] is False

            # ELO unchanged after downgraded Case B match!
            lb_b = c2.get("/api/games/catan/leaderboard").json()
            assert lb_b["my_rating"]["elo"] == elo_p2_after_a
            assert lb_b["my_rating"]["games_played"] == 1

            my_matches = c2.get("/api/games/catan/my-matches").json()["matches"]
            assert len(my_matches) == 2
            assert my_matches[0]["is_ranked"] is False
            assert my_matches[0]["elo_delta"] is None
            assert my_matches[1]["is_ranked"] is True
            assert my_matches[1]["elo_delta"] is not None


def test_connect4_ranked_elo_leaderboard_history_and_post_game_rematch(tmp_path: Path):
    app = _make_app(tmp_path, "connect4_ranked.db")
    with TestClient(app) as anon:
        c1, _ = _register_client(app, anon, "red_c4", display_name="Rojo")
        c2, _ = _register_client(app, anon, "gold_c4", display_name="Oro")

        # c2 opens /ws/lobby and observes public Connect 4 room appear live and update
        with c2.websocket_connect("/ws/lobby") as lobby_ws:
            init_c4 = _recv_lobby(lobby_ws, "connect4")
            assert init_c4["rooms"] == []

            created = c1.post(
                "/api/games/connect4/rooms",
                json={
                    "mode": "multiplayer",
                    "visibility": "public",
                    "ranked": True,
                    "max_players": 2,
                    "config": {"board_size": "classic", "first_player": "host"},
                },
            )
            assert created.status_code == 200
            code = created.json()["room_code"]
            assert code.startswith("C4-")

            appeared = _recv_lobby(lobby_ws, "connect4", lambda m: len(m["rooms"]) == 1)
            assert appeared["rooms"][0]["code"] == code
            assert appeared["rooms"][0]["occupied_seats"] == 1
            assert appeared["rooms"][0]["requested_ranked"] is True
            assert appeared["rooms"][0]["is_ranked"] is False

            rest_rooms = c2.get("/api/games/connect4/rooms")
            assert rest_rooms.status_code == 200
            assert len(rest_rooms.json()["rooms"]) == 1

            # Join room -> lobby pushes 2 occupied seats and flips preview to Ranked
            joined = c2.post(f"/api/rooms/{code}/join")
            assert joined.status_code == 200
            updated = _recv_lobby(
                lobby_ws,
                "connect4",
                lambda m: len(m["rooms"]) == 1 and m["rooms"][0]["occupied_seats"] == 2,
            )
            assert updated["rooms"][0]["occupied_seats"] == 2
            assert updated["rooms"][0]["is_ranked"] is True

            # Connect to room WS, start Ranked match -> room leaves public waiting lobby
            with c1.websocket_connect(f"/ws/rooms/{code}") as ws1, \
                 c2.websocket_connect(f"/ws/rooms/{code}") as ws2:
                _recv_snapshot(ws1)
                _recv_snapshot(ws2)

                ws1.send_json({"type": "start_game"})
                _recv_snapshot(ws1, lambda m: m["game"] is not None)
                _recv_snapshot(ws2, lambda m: m["game"] is not None)

                emptied = _recv_lobby(lobby_ws, "connect4", lambda m: m["rooms"] == [])
                assert emptied["rooms"] == []

                # Play clean 4-in-a-row win for c1 (column 0 vs column 1)
                for _ in range(3):
                    ws1.send_json({"type": "drop_disc", "column": 0})
                    _recv_snapshot(ws2, lambda m: m["game"]["current_player_id"] == joined.json()["player_id"])
                    ws2.send_json({"type": "drop_disc", "column": 1})
                    _recv_snapshot(ws1, lambda m: m["game"]["current_player_id"] == created.json()["player_id"])

                ws1.send_json({"type": "drop_disc", "column": 0})
                over1 = _recv_snapshot(ws1, lambda m: m["room"]["game_over"] is True)
                over2 = _recv_snapshot(ws2, lambda m: m["room"]["game_over"] is True)

                assert over1["elo_summary"]["is_ranked"] is True
                assert over2["elo_summary"] == over1["elo_summary"]
                by_name = {p["name"]: p for p in over1["elo_summary"]["players"]}
                assert by_name["Rojo"]["delta"] == pytest.approx(16.0)
                assert by_name["Oro"]["delta"] == pytest.approx(-16.0)

                # Leaderboard pagination + history verify idempotent ELO (1016 / 984)
                lb1 = c1.get("/api/games/connect4/leaderboard").json()
                assert lb1["my_position"] == 1
                assert lb1["my_rating"]["elo"] == pytest.approx(1016.0)
                assert lb1["my_rating"]["games_played"] == 1
                assert [e["username"] for e in lb1["entries"]] == ["red_c4", "gold_c4"]

                lb_page2 = c1.get("/api/games/connect4/leaderboard?limit=1&offset=1").json()
                assert len(lb_page2["entries"]) == 1
                assert lb_page2["entries"][0]["username"] == "gold_c4"

                lb2 = c2.get("/api/games/connect4/leaderboard").json()
                assert lb2["my_position"] == 2
                assert lb2["my_rating"]["elo"] == pytest.approx(984.0)

                hist1 = c1.get("/api/games/connect4/my-matches").json()["matches"]
                assert len(hist1) == 1
                assert hist1[0]["is_ranked"] is True
                assert hist1[0]["final_rank"] == 1
                assert hist1[0]["elo_before"] == pytest.approx(1000.0)
                assert hist1[0]["elo_after"] == pytest.approx(1016.0)
                assert hist1[0]["elo_delta"] == pytest.approx(16.0)

                prof1 = c1.get("/api/users/red_c4/profile").json()
                assert len(prof1["recent_matches"]) == 1
                assert prof1["recent_matches"][0]["elo_delta"] == pytest.approx(16.0)

                # Multiplayer rematch returns room to waiting state (game is None)
                ws1.send_json({"type": "rematch"})
                rematch1 = _recv_snapshot(ws1, lambda m: m["game"] is None and m["room"]["started"] is False)
                rematch2 = _recv_snapshot(ws2, lambda m: m["game"] is None and m["room"]["started"] is False)
                assert rematch1["elo_summary"] is None
                assert rematch2["room"]["occupied_count"] == 2

                # Play quick resign match, then leave_room in GAME_OVER releases seats cleanly
                ws1.send_json({"type": "start_game"})
                _recv_snapshot(ws1, lambda m: m["game"] is not None)
                _recv_snapshot(ws2, lambda m: m["game"] is not None)
                ws2.send_json({"type": "resign"})
                _recv_snapshot(ws1, lambda m: m["room"]["game_over"] is True)
                _recv_snapshot(ws2, lambda m: m["room"]["game_over"] is True)

                ws2.send_json({"type": "leave_room"})
                _recv_snapshot(ws1, lambda m: m["room"]["human_count"] == 1)
                assert c2.get("/api/auth/me").json()["active_room"] is None

                ws1.send_json({"type": "leave_room"})
                time.sleep(0.08)
                assert c1.get("/api/auth/me").json()["active_room"] is None
                assert anon.get(f"/api/rooms/{code}").status_code == 404

        # Disconnected lobby socket cleaned up cleanly
        time.sleep(0.05)
        assert len(app.state.room_manager.lobby_sockets) == 0


def test_single_active_room_lock_and_abort_rules(tmp_path: Path):
    app = _make_app(tmp_path, "locks_abort.db")
    with TestClient(app) as anon:
        c1, _ = _register_client(app, anon, "lock_p1", display_name="Uno")
        c2, _ = _register_client(app, anon, "lock_p2", display_name="Dos")

        # 1. User in unstarted waiting room auto-leaves when creating another room
        wait_res = c1.post(
            "/api/games/connect4/rooms",
            json={"mode": "multiplayer", "visibility": "public", "ranked": True},
        )
        assert wait_res.status_code == 200
        wait_code = wait_res.json()["room_code"]
        assert c1.get("/api/auth/me").json()["active_room"]["status"] == "waiting"

        # c2 creates a waiting room to test join-rejection later
        c2_wait = c2.post(
            "/api/games/connect4/rooms",
            json={"mode": "multiplayer", "visibility": "public", "ranked": True},
        )
        assert c2_wait.status_code == 200
        c2_code = c2_wait.json()["room_code"]

        # c1 creates a Solo room -> auto-leaves wait_code (deleted because empty)
        solo_res = c1.post(
            "/api/games/connect4/rooms",
            json={"mode": "solo", "visibility": "private", "bot_difficulty": "casual"},
        )
        assert solo_res.status_code == 200
        solo_code = solo_res.json()["room_code"]
        assert anon.get(f"/api/rooms/{wait_code}").status_code == 404
        assert c1.get("/api/auth/me").json()["active_room"]["room_code"] == solo_code
        assert c1.get("/api/auth/me").json()["active_room"]["status"] == "in_progress"

        # 2. User in in_progress match gets 409 ACTIVE_MATCH_IN_PROGRESS with active_room_code
        create_blocked = c1.post("/api/games/catan/rooms", json={"mode": "solo"})
        assert create_blocked.status_code == 409
        assert create_blocked.json()["detail"]["code"] == "ACTIVE_MATCH_IN_PROGRESS"
        assert create_blocked.json()["detail"]["active_room_code"] == solo_code

        join_blocked = c1.post(f"/api/rooms/{c2_code}/join")
        assert join_blocked.status_code == 409
        assert join_blocked.json()["detail"]["code"] == "ACTIVE_MATCH_IN_PROGRESS"
        assert join_blocked.json()["detail"]["active_room_code"] == solo_code

        # 3. Solo abandon_match frees user immediately with abandoned status
        with c1.websocket_connect(f"/ws/rooms/{solo_code}") as ws_solo:
            _recv_snapshot(ws_solo)
            ws_solo.send_json({"type": "abandon_match"})
            abandoned_msg = ws_solo.receive_json()
            while abandoned_msg.get("type") != "match_abandoned":
                abandoned_msg = ws_solo.receive_json()
            assert abandoned_msg["room_code"] == solo_code

        assert c1.get("/api/auth/me").json()["active_room"] is None
        assert anon.get(f"/api/rooms/{solo_code}").status_code == 404
        solo_hist = c1.get("/api/games/connect4/my-matches").json()["matches"]
        assert solo_hist[0]["status"] == "abandoned"

        # 4. Ranked multiplayer vote_abort requires unanimous human votes (0 ELO change)
        j1 = c1.post(f"/api/rooms/{c2_code}/join")
        assert j1.status_code == 200
        with c2.websocket_connect(f"/ws/rooms/{c2_code}") as ws2, \
             c1.websocket_connect(f"/ws/rooms/{c2_code}") as ws1:
            _recv_snapshot(ws2)
            _recv_snapshot(ws1)
            ws2.send_json({"type": "start_game"})
            _recv_snapshot(ws2, lambda m: m["game"] is not None)
            _recv_snapshot(ws1, lambda m: m["game"] is not None)

            # Unilateral abandon_match & active-game leave_room rejected in Ranked
            ws2.send_json({"type": "abandon_match"})
            assert _recv_error(ws2)["code"] == "RANKED_REQUIRES_VOTE"
            ws2.send_json({"type": "leave_room"})
            assert _recv_error(ws2)["code"] == "GAME_IN_PROGRESS"

            # Joining already-started room fails with 400 GAME_ALREADY_STARTED
            c3, _ = _register_client(app, anon, "lock_p3", display_name="Tres")
            assert c3.post(f"/api/rooms/{c2_code}/join").status_code == 400
            assert c3.post("/api/rooms/C4-NOPE/join").status_code == 404

            # 1 of 2 vote_abort does NOT abort
            ws2.send_json({"type": "vote_abort"})
            v1_snap = _recv_snapshot(ws1, lambda m: len(m["room"]["abort_votes"]) == 1)
            assert v1_snap["room"]["abort_votes"] == [c2_wait.json()["player_id"]]
            assert anon.get(f"/api/rooms/{c2_code}").status_code == 200

            # 2 of 2 vote_abort unanimously aborts -> 0 ELO change, both users freed
            ws1.send_json({"type": "vote_abort"})
            msg2 = ws2.receive_json()
            while msg2.get("type") != "match_abandoned":
                msg2 = ws2.receive_json()
            msg1 = ws1.receive_json()
            while msg1.get("type") != "match_abandoned":
                msg1 = ws1.receive_json()

        assert anon.get(f"/api/rooms/{c2_code}").status_code == 404
        assert c1.get("/api/auth/me").json()["active_room"] is None
        assert c2.get("/api/auth/me").json()["active_room"] is None
        assert c1.get("/api/games/connect4/leaderboard").json()["entries"] == []
        c2_hist = c2.get("/api/games/connect4/my-matches").json()["matches"]
        assert len(c2_hist) == 1 and c2_hist[0]["status"] == "abandoned"
