import time
from fastapi.testclient import TestClient

from server.main import create_app


def _make_app():
    return create_app(
        disconnect_timeout_sec=0.15,
        bot_step_delay_sec=0.02,
        bot_trade_timeout_sec=0.25,
    )


def _recv_snapshot(ws):
    for _ in range(25):
        msg = ws.receive_json()
        if msg["type"] == "state_snapshot":
            return msg
    raise AssertionError("No state_snapshot received")


def test_room_creation_join_redacted_hands_and_reconnect():
    app = _make_app()
    with TestClient(app) as client:
        r1 = client.post(
            "/api/rooms",
            json={
                "host_name": "Ana",
                "mode": "multiplayer",
                "max_players": 3,
                "board_mode": "classic",
                "harbor_mode": "classic",
            },
        )
        assert r1.status_code == 200
        d1 = r1.json()
        code, p1_id, p1_tok = d1["room_code"], d1["player_id"], d1["player_token"]

        r2 = client.post(f"/api/rooms/{code}/join", json={"name": "Luis"})
        assert r2.status_code == 200
        d2 = r2.json()
        p2_id, p2_tok = d2["player_id"], d2["player_token"]

        with client.websocket_connect(f"/ws/{code}?token={p1_tok}") as ws1:
            snap1 = _recv_snapshot(ws1)
            assert snap1["room"]["host_id"] == p1_id
            with client.websocket_connect(f"/ws/{code}?token={p2_tok}") as ws2:
                _recv_snapshot(ws2)
                ws1.send_json({"type": "set_seat_bot", "seat_index": 2, "is_bot": True, "difficulty": "tactical"})
                _recv_snapshot(ws1)
                _recv_snapshot(ws2)
                ws1.send_json({"type": "start_game"})

                g1 = None
                for _ in range(10):
                    m = _recv_snapshot(ws1)
                    if m["game"] is not None:
                        g1 = m["game"]
                        break
                g2 = None
                for _ in range(10):
                    m = _recv_snapshot(ws2)
                    if m["game"] is not None:
                        g2 = m["game"]
                        break
                assert g1 is not None and g2 is not None
                assert g1["private_self"]["player_id"] == p1_id
                assert g2["private_self"]["player_id"] == p2_id
                for pl in g1["players"]:
                    assert "resources" not in pl
                    assert "dev_cards" not in pl

        # Reconnect p1 with saved token -> receives fresh full snapshot with events == []
        with client.websocket_connect(f"/ws/{code}?token={p1_tok}") as ws1_re:
            re_snap = _recv_snapshot(ws1_re)
            assert re_snap["game"] is not None
            assert re_snap["game"]["private_self"]["player_id"] == p1_id
            assert re_snap["events"] == []


def test_host_disconnect_failover_transfers_host_after_timeout():
    app = _make_app()
    with TestClient(app) as client:
        d1 = client.post(
            "/api/rooms",
            json={"host_name": "Host", "mode": "multiplayer", "max_players": 3},
        ).json()
        code, p1_id, p1_tok = d1["room_code"], d1["player_id"], d1["player_token"]
        d2 = client.post(f"/api/rooms/{code}/join", json={"name": "Guest"}).json()
        p2_id, p2_tok = d2["player_id"], d2["player_token"]

        with client.websocket_connect(f"/ws/{code}?token={p2_tok}") as ws2:
            _recv_snapshot(ws2)
            with client.websocket_connect(f"/ws/{code}?token={p1_tok}") as ws1:
                _recv_snapshot(ws1)
                _recv_snapshot(ws2)
            # Host socket closed! Wait slightly past disconnect_timeout_sec (0.15s)
            time.sleep(0.30)
            transferred = False
            for _ in range(10):
                snap = _recv_snapshot(ws2)
                if snap["room"]["host_id"] == p2_id:
                    transferred = True
                    break
            assert transferred


def test_pause_blocks_discard_and_temp_bot_unblocks_after_resume():
    """Review Focus #4: Pause locks 7-discard; temp_bot_takeover unblocks; reconnect restores human."""
    app = _make_app()
    with TestClient(app) as client:
        d1 = client.post(
            "/api/rooms",
            json={"host_name": "Ana", "mode": "multiplayer", "max_players": 3},
        ).json()
        code, p1_id, p1_tok = d1["room_code"], d1["player_id"], d1["player_token"]
        d2 = client.post(f"/api/rooms/{code}/join", json={"name": "Luis"}).json()
        p2_id, p2_tok = d2["player_id"], d2["player_token"]
        d3 = client.post(f"/api/rooms/{code}/join", json={"name": "Sofi"}).json()
        p3_id, p3_tok = d3["player_id"], d3["player_token"]

        with client.websocket_connect(f"/ws/{code}?token={p1_tok}") as ws1, \
             client.websocket_connect(f"/ws/{code}?token={p3_tok}") as ws3:
            _recv_snapshot(ws1)
            _recv_snapshot(ws3)
            with client.websocket_connect(f"/ws/{code}?token={p2_tok}") as ws2:
                _recv_snapshot(ws2)
                ws1.send_json({"type": "start_game"})
                _recv_snapshot(ws1)
                _recv_snapshot(ws2)
                _recv_snapshot(ws3)

                room = app.state.room_manager.rooms[code]
                g = room.game
                assert g is not None
                g.phase = "DISCARD"
                g.pending_discards = {p2_id: 4}
                g.players_by_id[p2_id].resources = {"wood": 4, "brick": 4, "sheep": 0, "wheat": 0, "ore": 0}

                ws1.send_json({"type": "pause_room"})
                paused_ok = False
                for _ in range(10):
                    snap = _recv_snapshot(ws1)
                    if snap["room"]["paused"] is True:
                        paused_ok = True
                        break
                assert paused_ok

                ws2.send_json({"type": "discard_cards", "cards": {"wood": 4}})
                err = None
                for _ in range(10):
                    m = ws2.receive_json()
                    if m["type"] == "error":
                        err = m
                        break
                assert err is not None and err["code"] == "ROOM_PAUSED"

            # p2 disconnects (> 0.15s) -> host enables temp_bot_takeover for p2 and resumes!
            time.sleep(0.25)
            ws1.send_json({"type": "set_temp_bot", "player_id": p2_id, "enabled": True})
            ws1.send_json({"type": "resume_room"})

            unblocked = False
            deadline = time.time() + 1.5
            while time.time() < deadline:
                if g.phase == "MOVE_ROBBER":
                    unblocked = True
                    break
                time.sleep(0.05)
            assert unblocked, f"Expected MOVE_ROBBER after temp bot discard, got {g.phase}"

            # p2 reconnects -> temp_bot_takeover MUST clear automatically immediately!
            with client.websocket_connect(f"/ws/{code}?token={p2_tok}") as ws2_back:
                snap_back = _recv_snapshot(ws2_back)
                p2_entry = next(p for p in snap_back["game"]["players"] if p["id"] == p2_id)
                assert p2_entry["temp_bot_takeover"] is False
                assert p2_entry["connected"] is True


def test_solo_quick_start_runs_bot_turns_automatically():
    app = _make_app()
    with TestClient(app) as client:
        res = client.post(
            "/api/rooms",
            json={
                "host_name": "SoloHero",
                "mode": "solo",
                "max_players": 3,
                "board_mode": "classic",
                "harbor_mode": "classic",
                "bot_difficulty": "tactical",
            },
        )
        assert res.status_code == 200
        data = res.json()
        code, p_id, tok = data["room_code"], data["player_id"], data["player_token"]

        with client.websocket_connect(f"/ws/{code}?token={tok}") as ws:
            snap = _recv_snapshot(ws)
            assert snap["game"] is not None
            room = app.state.room_manager.rooms[code]
            deadline = time.time() + 1.5
            while time.time() < deadline:
                if room.game.current_player_id == p_id:
                    break
                time.sleep(0.03)
            assert room.game.current_player_id == p_id


def test_bot_trade_offer_auto_expires_and_bot_continues_turn():
    app = _make_app()
    with TestClient(app) as client:
        res = client.post(
            "/api/rooms",
            json={"host_name": "Humano", "mode": "solo", "max_players": 3},
        ).json()
        code, p_id, tok = res["room_code"], res["player_id"], res["player_token"]
        room = app.state.room_manager.rooms[code]

        with client.websocket_connect(f"/ws/{code}?token={tok}") as ws:
            _recv_snapshot(ws)
            g = room.game
            bot_id = next(p.id for p in g.players if p.is_bot)
            g.phase = "MAIN"
            g.turn_number = 3
            g.turn_index = g.turn_order.index(bot_id)
            g.players_by_id[bot_id].resources = {"wood": 2, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
            g.players_by_id[p_id].resources = {"wood": 0, "brick": 1, "sheep": 0, "wheat": 0, "ore": 0}
            g.propose_trade(
                bot_id,
                {"wood": 1},
                {"brick": 1},
                target_ids=[p_id],
                expires_at=time.time() + 0.20,
                is_bot_offer=True,
            )
            app.state.room_manager.schedule_bot_trade_expiry(room, g.active_trade_offer.id, 0.20)

            deadline = time.time() + 1.5
            while time.time() < deadline:
                if g.active_trade_offer is None and g.current_player_id != bot_id:
                    break
                time.sleep(0.05)
            assert g.active_trade_offer is None
            assert g.current_player_id != bot_id


def test_pause_during_bot_trade_offer_resumes_and_expires_cleanly():
    """Review Critical #2: Pausing past bot trade expiry must not permanently deadlock bot on resume."""
    app = _make_app()
    with TestClient(app) as client:
        res = client.post(
            "/api/rooms",
            json={"host_name": "Ana", "mode": "solo", "max_players": 3},
        ).json()
        code, p_id, tok = res["room_code"], res["player_id"], res["player_token"]
        room = app.state.room_manager.rooms[code]

        with client.websocket_connect(f"/ws/{code}?token={tok}") as ws:
            _recv_snapshot(ws)
            g = room.game
            bot_id = next(p.id for p in g.players if p.is_bot)
            g.phase = "MAIN"
            g.turn_number = 3
            g.turn_index = g.turn_order.index(bot_id)
            g.players_by_id[bot_id].resources = {"wood": 2, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
            g.players_by_id[p_id].resources = {"wood": 0, "brick": 1, "sheep": 0, "wheat": 0, "ore": 0}
            g.propose_trade(
                bot_id,
                {"wood": 1},
                {"brick": 1},
                target_ids=[p_id],
                expires_at=time.time() + 0.15,
                is_bot_offer=True,
            )
            app.state.room_manager.schedule_bot_trade_expiry(room, g.active_trade_offer.id, 0.15)

            # Pause immediately and hold pause longer than the 0.15s trade timeout
            ws.send_json({"type": "pause_room"})
            time.sleep(0.28)
            # Offer must still be alive while paused
            assert g.active_trade_offer is not None

            # Resume -> remaining trade timer must resume, expire cleanly, and let bot finish turn!
            ws.send_json({"type": "resume_room"})
            deadline = time.time() + 1.5
            while time.time() < deadline:
                if g.active_trade_offer is None and g.current_player_id != bot_id:
                    break
                time.sleep(0.05)
            assert g.active_trade_offer is None
            assert g.current_player_id != bot_id


def test_broadcast_send_failure_marks_disconnected_and_triggers_failover():
    """Review Critical #3: Dead socket send error during broadcast must mark seat offline & trigger failover."""
    app = _make_app()
    with TestClient(app) as client:
        d1 = client.post(
            "/api/rooms",
            json={"host_name": "Host", "mode": "multiplayer", "max_players": 3},
        ).json()
        code, p1_id, p1_tok = d1["room_code"], d1["player_id"], d1["player_token"]
        d2 = client.post(f"/api/rooms/{code}/join", json={"name": "Guest"}).json()
        p2_id, p2_tok = d2["player_id"], d2["player_token"]

        class _BrokenWS:
            async def send_json(self, _payload):
                raise RuntimeError("Simulated abrupt TCP drop")

        with client.websocket_connect(f"/ws/{code}?token={p2_tok}") as ws2:
            _recv_snapshot(ws2)
            with client.websocket_connect(f"/ws/{code}?token={p1_tok}") as ws1:
                _recv_snapshot(ws1)
                _recv_snapshot(ws2)
                room = app.state.room_manager.rooms[code]
                # Replace host's socket entry with a broken socket right before a broadcast
                room.sockets[p1_id] = _BrokenWS()
                # Trigger a broadcast via p2 or room message (p1 triggers config error? Use p1 via handle or p2 join)
                # Sending a valid configure_room from p1 triggers _broadcast_state which hits _BrokenWS!
                ws1.send_json({"type": "configure_room", "board_mode": "random"})

                # Wait past disconnect_timeout_sec (0.15s) -> p1 must be offline AND host transferred to p2!
                deadline = time.time() + 1.0
                while time.time() < deadline:
                    if room.host_id == p2_id and room.seats[0].connected is False:
                        break
                    time.sleep(0.03)
                assert room.seats[0].connected is False
                assert room.host_id == p2_id


def test_late_reconnect_promotes_to_host_when_original_host_expired():
    """Review Important #4: If all humans were disconnected past timeout, next returning human becomes host."""
    app = _make_app()
    with TestClient(app) as client:
        d1 = client.post(
            "/api/rooms",
            json={"host_name": "Host", "mode": "multiplayer", "max_players": 3},
        ).json()
        code, p1_id, p1_tok = d1["room_code"], d1["player_id"], d1["player_token"]
        d2 = client.post(f"/api/rooms/{code}/join", json={"name": "Guest"}).json()
        p2_id, p2_tok = d2["player_id"], d2["player_token"]

        with client.websocket_connect(f"/ws/{code}?token={p1_tok}") as ws1, \
             client.websocket_connect(f"/ws/{code}?token={p2_tok}") as ws2:
            _recv_snapshot(ws1)
            _recv_snapshot(ws2)

        # Both humans disconnected past disconnect_timeout_sec (0.15s)
        time.sleep(0.28)
        # Only non-host reconnects -> MUST be promoted to host immediately!
        with client.websocket_connect(f"/ws/{code}?token={p2_tok}") as ws2_back:
            snap = _recv_snapshot(ws2_back)
            assert snap["room"]["host_id"] == p2_id


def test_malformed_ws_payload_returns_error_without_dropping_socket():
    """Review Important #6: Malformed WS payloads return INVALID_PAYLOAD error while keeping socket alive."""
    app = _make_app()
    with TestClient(app) as client:
        d1 = client.post(
            "/api/rooms",
            json={"host_name": "Solo", "mode": "solo", "max_players": 3},
        ).json()
        code, tok = d1["room_code"], d1["player_token"]

        with client.websocket_connect(f"/ws/{code}?token={tok}") as ws:
            _recv_snapshot(ws)
            # Send malformed build_road missing edge_id + bad int type
            ws.send_json({"type": "build_road"})
            err1 = None
            for _ in range(10):
                m = ws.receive_json()
                if m["type"] == "error":
                    err1 = m
                    break
            assert err1 is not None and err1["code"] == "INVALID_PAYLOAD"

            # Socket MUST still be open and responsive to subsequent valid commands!
            ws.send_json({"type": "pause_room"})
            paused = False
            for _ in range(10):
                m = ws.receive_json()
                if m["type"] == "state_snapshot" and m["room"]["paused"] is True:
                    paused = True
                    break
            assert paused is True


def test_leave_room_in_waiting_room_frees_seat_transfers_host_and_deletes_empty():
    """Review Focus #3: Leaving waiting room frees seat, transfers host, and deletes empty room."""
    app = _make_app()
    with TestClient(app) as client:
        d1 = client.post(
            "/api/rooms",
            json={"host_name": "Host", "mode": "multiplayer", "max_players": 3},
        ).json()
        code, p1_id, p1_tok = d1["room_code"], d1["player_id"], d1["player_token"]
        d2 = client.post(f"/api/rooms/{code}/join", json={"name": "Guest"}).json()
        p2_id, p2_tok = d2["player_id"], d2["player_token"]

        with client.websocket_connect(f"/ws/{code}?token={p2_tok}") as ws2:
            _recv_snapshot(ws2)
            with client.websocket_connect(f"/ws/{code}?token={p1_tok}") as ws1:
                _recv_snapshot(ws1)
                _recv_snapshot(ws2)
                # Host voluntarily leaves waiting room
                ws1.send_json({"type": "leave_room"})
                transferred = False
                for _ in range(10):
                    snap = _recv_snapshot(ws2)
                    if snap["room"]["host_id"] == p2_id and snap["room"]["seats"][0]["player_id"] is None:
                        transferred = True
                        break
                assert transferred is True

            # Seat 0 is now genuinely open for a new player!
            d3 = client.post(f"/api/rooms/{code}/join", json={"name": "Nuevo"}).json()
            p3_tok = d3["player_token"]
            assert d3["room"]["seats"][0]["name"] == "Nuevo"

            with client.websocket_connect(f"/ws/{code}?token={p3_tok}") as ws3:
                _recv_snapshot(ws3)
                ws3.send_json({"type": "leave_room"})
            ws2.send_json({"type": "leave_room"})
            time.sleep(0.1)

        # No humans left -> room deleted cleanly!
        assert client.get(f"/api/rooms/{code}").status_code == 404


def test_leave_room_rejected_after_game_started_and_server_info_endpoint():
    app = _make_app()
    with TestClient(app) as client:
        info = client.get("/api/server-info")
        assert info.status_code == 200
        assert isinstance(info.json().get("lan_ip"), str) and len(info.json()["lan_ip"]) > 0

        d1 = client.post(
            "/api/rooms",
            json={"host_name": "Solo", "mode": "solo", "max_players": 3},
        ).json()
        code, tok = d1["room_code"], d1["player_token"]

        with client.websocket_connect(f"/ws/{code}?token={tok}") as ws:
            _recv_snapshot(ws)
            ws.send_json({"type": "leave_room"})
            err = None
            for _ in range(10):
                m = ws.receive_json()
                if m["type"] == "error":
                    err = m
                    break
            assert err is not None and err["code"] == "GAME_IN_PROGRESS"

        # After the solo human disconnects (zero sockets left), the bot loop must exit cleanly!
        room = app.state.room_manager.rooms[code]
        deadline = time.time() + 3.0
        while time.time() < deadline:
            if room.bot_task is None or room.bot_task.done():
                break
            time.sleep(0.05)
        assert room.bot_task is None or room.bot_task.done(), "Solo bot loop must stop when no sockets remain"
