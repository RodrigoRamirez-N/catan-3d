"""Tests for SQLite PlatformDB layer (and later AuthService)."""

import time

import pytest
from fastapi import Response

from server.core.auth import (
    AVATAR_PALETTE,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    AuthService,
    clear_session_cookie,
    hash_password,
    hash_session_token,
    public_user_dict,
    set_session_cookie,
    verify_password,
)
from server.core.db import PlatformDB
from server.core.models import ActionError, PlayerRanking


def test_db_users_case_insensitive_unique_and_sessions(tmp_path):
    db = PlatformDB(tmp_path / "test.db")
    u1 = db.create_user("Alice", "Alice", "hash1", "#d7a64d")
    assert u1["username"] == "Alice"
    assert db.get_user_by_username("ALICE")["id"] == u1["id"]
    assert db.get_user_by_id(u1["id"])["display_name"] == "Alice"

    with pytest.raises(ActionError) as exc:
        db.create_user("alice", "alice", "hash2", "#d7a64d")
    assert exc.value.code == "USERNAME_TAKEN"

    now = time.time()
    db.create_session("tok_ok", u1["id"], now + 60)
    db.create_session("tok_exp", u1["id"], now - 1)
    assert db.get_session_user("tok_ok", now)["id"] == u1["id"]
    assert db.get_session_user("tok_exp", now) is None
    # Expired session should have been deleted from DB
    assert db.get_session_user("tok_exp", now - 10) is None

    db.delete_session("tok_ok")
    assert db.get_session_user("tok_ok", now) is None
    db.close()


def test_db_match_actions_idempotent_finalize_and_stale_cleanup(tmp_path):
    db = PlatformDB(tmp_path / "test.db")
    u1 = db.create_user("p1user", "P1", "h", "#e63946")
    u2 = db.create_user("p2user", "P2", "h", "#457b9d")
    t0 = 1000.0
    seats = [
        {
            "seat_index": 0,
            "player_id": "p1",
            "user_id": u1["id"],
            "player_name": "P1",
            "is_bot": False,
            "bot_difficulty": "tactical",
        },
        {
            "seat_index": 1,
            "player_id": "p2",
            "user_id": u2["id"],
            "player_name": "P2",
            "is_bot": False,
            "bot_difficulty": "tactical",
        },
    ]
    db.create_match(
        "m1",
        "C4-AAAA",
        "connect4",
        True,
        42,
        {"board_size": "classic"},
        u1["id"],
        seats,
        t0,
    )
    db.append_match_action("m1", 1, "p1", {"type": "drop_disc", "column": 3}, t0 + 1)
    actions = db.get_match_actions("m1")
    assert len(actions) == 1
    assert actions[0]["action"] == {"type": "drop_disc", "column": 3}

    rankings = [
        {"player_id": "p1", "rank": 1, "score": 1.0},
        {"player_id": "p2", "rank": 2, "score": 0.0},
    ]
    elo_updates = {
        u1["id"]: {"before": 1000.0, "after": 1016.0, "delta": 16.0, "outcome": "win"},
        u2["id"]: {"before": 1000.0, "after": 984.0, "delta": -16.0, "outcome": "loss"},
    }
    assert db.finalize_match("m1", True, rankings, elo_updates, t0 + 10) is True
    assert db.finalize_match("m1", True, rankings, elo_updates, t0 + 11) is False

    lb = db.get_leaderboard("connect4")
    assert [r["username"] for r in lb] == ["p1user", "p2user"]
    assert [r["position"] for r in lb] == [1, 2]
    assert round(lb[0]["elo"]) == 1016
    assert db.get_user_leaderboard_position("connect4", u1["id"]) == 1
    assert db.get_user_leaderboard_position("connect4", u2["id"]) == 2

    u1_matches = db.list_user_matches(u1["id"], game_id="connect4")
    assert len(u1_matches) == 1
    assert u1_matches[0]["match_id"] == "m1"
    assert u1_matches[0]["is_ranked"] is True
    assert u1_matches[0]["final_rank"] == 1
    assert u1_matches[0]["elo_delta"] == 16.0
    assert len(u1_matches[0]["players"]) == 2

    db.create_match("m_stale", "C4-BBBB", "connect4", False, 7, {}, u1["id"], seats, t0)
    in_prog = db.list_in_progress_matches()
    assert [m["match_id"] for m in in_prog] == ["m_stale"]
    abandoned = db.abandon_stale_in_progress_matches(cutoff_ts=t0 + 100, now=t0 + 2000)
    assert abandoned == ["m_stale"]
    assert db.list_in_progress_matches() == []
    db.close()


def test_db_casual_finalize_temp_bot_abandon_and_ratings(tmp_path):
    db = PlatformDB(tmp_path / "nested" / "test.db")
    u1 = db.create_user("hero", "Hero", "h1", "#111111")
    u2 = db.create_user("rival", "Rival", "h2", "#222222")

    # Initial rating defaults
    r1 = db.get_or_init_rating(u1["id"], "catan")
    assert r1["elo"] == 1000.0
    assert r1["games_played"] == 0
    assert r1["peak_elo"] == 1000.0
    assert db.get_leaderboard("catan") == []
    assert db.get_user_leaderboard_position("catan", u1["id"]) is None

    seats = [
        {
            "seat_index": 0,
            "player_id": "p1",
            "user_id": u1["id"],
            "player_name": "Hero",
            "is_bot": False,
            "bot_difficulty": "tactical",
        },
        {
            "seat_index": 1,
            "player_id": "p2",
            "user_id": u2["id"],
            "player_name": "Rival",
            "is_bot": False,
            "bot_difficulty": "tactical",
        },
    ]
    t0 = 2000.0
    db.create_match("m_casual", "C4-CAS1", "connect4", True, 99, {}, u1["id"], seats, t0)
    db.set_temp_bot_active("m_casual", 1, True)
    db.update_match_host("m_casual", u2["id"])

    in_prog = db.list_in_progress_matches()
    assert len(in_prog) == 1
    assert in_prog[0]["host_user_id"] == u2["id"]
    assert in_prog[0]["players"][1]["temp_bot_active"] is True

    rankings = [
        {"player_id": "p1", "rank": 1, "score": 1.0},
        {"player_id": "p2", "rank": 2, "score": 0.0},
    ]
    # Effective ranked becomes False because of temp bot takeover at game over
    assert db.finalize_match("m_casual", False, rankings, {}, t0 + 50) is True
    assert db.get_leaderboard("connect4") == []

    history = db.list_user_matches(u1["id"])
    assert len(history) == 1
    assert history[0]["is_ranked"] is False
    assert history[0]["final_rank"] == 1
    assert history[0]["elo_delta"] is None

    # Explicit abandon_match is idempotent
    db.create_match("m_ab", "C4-AB1", "connect4", False, 10, {}, u1["id"], seats, t0 + 60)
    assert db.abandon_match("m_ab", t0 + 70) is True
    assert db.abandon_match("m_ab", t0 + 75) is False
    assert db.finalize_match("m_ab", False, rankings, {}, t0 + 80) is False

    ratings = db.get_user_ratings(u1["id"])
    assert len(ratings) == 1
    assert ratings[0]["game_id"] == "catan"
    db.close()


def test_db_memory_draws_peak_elo_and_pagination():
    db = PlatformDB(":memory:")
    u1 = db.create_user("alpha", "Alpha", "h1", "#111111")
    u2 = db.create_user("beta", "Beta", "h2", "#222222")
    seats = [
        {"seat_index": 0, "player_id": "p1", "user_id": u1["id"], "player_name": "Alpha", "is_bot": False},
        {"seat_index": 1, "player_id": "p2", "user_id": u2["id"], "player_name": "Beta", "is_bot": False},
    ]

    # Match 1: u1 wins (peak_elo -> 1016.0)
    db.create_match("m1", "C4-1", "connect4", True, 1, {}, u1["id"], seats, 100.0)
    db.finalize_match(
        "m1",
        True,
        [PlayerRanking("p1", 1, 1.0), PlayerRanking("p2", 2, 0.0)],
        {
            u1["id"]: {"before": 1000.0, "after": 1016.0, "delta": 16.0, "outcome": "win"},
            u2["id"]: {"before": 1000.0, "after": 984.0, "delta": -16.0, "outcome": "loss"},
        },
        110.0,
    )

    # Match 2: draw (u1 drops to 1014.5, peak_elo remains 1016.0)
    db.create_match("m2", "C4-2", "connect4", True, 2, {}, u1["id"], seats, 120.0)
    db.finalize_match(
        "m2",
        True,
        [PlayerRanking("p1", 1, 0.5), PlayerRanking("p2", 1, 0.5)],
        {
            u1["id"]: {"before": 1016.0, "after": 1014.5, "delta": -1.5, "outcome": "draw"},
            u2["id"]: {"before": 984.0, "after": 985.5, "delta": 1.5, "outcome": "draw"},
        },
        130.0,
    )

    r1 = db.get_or_init_rating(u1["id"], "connect4")
    assert r1["games_played"] == 2
    assert r1["wins"] == 1
    assert r1["draws"] == 1
    assert r1["losses"] == 0
    assert r1["elo"] == 1014.5
    assert r1["peak_elo"] == 1016.0

    # Leaderboard pagination
    page2 = db.get_leaderboard("connect4", limit=1, offset=1)
    assert len(page2) == 1
    assert page2[0]["position"] == 2
    assert page2[0]["username"] == "beta"

    # Match history ordering (newest first) + pagination
    hist_page1 = db.list_user_matches(u1["id"], game_id="connect4", limit=1, offset=0)
    hist_page2 = db.list_user_matches(u1["id"], game_id="connect4", limit=1, offset=1)
    assert [m["match_id"] for m in hist_page1] == ["m2"]
    assert [m["match_id"] for m in hist_page2] == ["m1"]
    db.close()


def test_auth_register_login_logout_and_password_hashing(tmp_path):
    db = PlatformDB(tmp_path / "auth.db")
    auth = AuthService(db)

    h1 = hash_password("secret123")
    h2 = hash_password("secret123")
    assert h1.startswith("scrypt$")
    assert h1 != h2
    assert "secret123" not in h1
    assert verify_password("secret123", h1) is True
    assert verify_password("wrong123", h1) is False
    assert verify_password("secret123", "malformed") is False

    user, tok1 = auth.register("  Jugador_1  ", "clave-segura")
    assert user["username"] == "Jugador_1"
    assert user["display_name"] == "Jugador_1"
    assert user["avatar_color"] in AVATAR_PALETTE
    assert "password_hash" not in user

    raw_row = db.get_user_by_username("Jugador_1")
    assert raw_row is not None
    assert raw_row["password_hash"].startswith("scrypt$")
    assert raw_row["password_hash"] != "clave-segura"

    # Case-insensitive login
    logged_user, tok2 = auth.login("jugador_1", "clave-segura")
    assert logged_user["id"] == user["id"]
    assert "password_hash" not in logged_user
    assert tok2 != tok1

    # Wrong password & unknown user
    with pytest.raises(ActionError) as exc_bad_pw:
        auth.login("Jugador_1", "otra-clave")
    assert exc_bad_pw.value.code == "INVALID_CREDENTIALS"

    with pytest.raises(ActionError) as exc_no_user:
        auth.login("nadie", "clave-segura")
    assert exc_no_user.value.code == "INVALID_CREDENTIALS"

    # Token authentication (valid, None, empty, tampered, expired)
    authed = auth.authenticate_token(tok1)
    assert authed is not None
    assert authed["id"] == user["id"]
    assert "password_hash" not in authed

    assert auth.authenticate_token(None) is None
    assert auth.authenticate_token("") is None
    assert auth.authenticate_token(tok1 + "tampered") is None
    assert auth.authenticate_token("unknown-token") is None

    db.create_session(hash_session_token("expired-raw-token"), user["id"], time.time() - 10)
    assert auth.authenticate_token("expired-raw-token") is None

    # Logout invalidates tok1 without affecting tok2
    auth.logout(None)
    auth.logout(tok1)
    assert auth.authenticate_token(tok1) is None
    assert auth.authenticate_token(tok2)["id"] == user["id"]
    db.close()


def test_auth_validation_rejects_bad_username_and_short_password(tmp_path):
    db = PlatformDB(tmp_path / "auth_val.db")
    auth = AuthService(db)

    for bad_username in ["ab", "bad name!", "a" * 21, "user@mail", ""]:
        with pytest.raises(ActionError) as exc:
            auth.register(bad_username, "password123")
        assert exc.value.code == "INVALID_USERNAME"

    for bad_password in ["12345", "", "x" * 129]:
        with pytest.raises(ActionError) as exc:
            auth.register("Valid_User", bad_password)
        assert exc.value.code == "INVALID_PASSWORD"

    user, _ = auth.register("Jugador_1", "password123", display_name="  Nombre Muy Largo Que Excede Veinticuatro  ")
    assert len(user["display_name"]) == 24
    assert user["display_name"] == "Nombre Muy Largo Que Exc"

    user_blank_dn, _ = auth.register("Jugador_2", "password123", display_name="   ")
    assert user_blank_dn["display_name"] == "Jugador_2"

    # Case-insensitive duplicate username rejected with USERNAME_TAKEN
    with pytest.raises(ActionError) as exc_dup:
        auth.register("JUGADOR_1", "password123")
    assert exc_dup.value.code == "USERNAME_TAKEN"
    db.close()


def test_auth_cookie_helpers_and_public_user_dict():
    sanitized = public_user_dict(
        {
            "id": 7,
            "username": "alice",
            "display_name": "Alice",
            "password_hash": "scrypt$abc$def",
            "avatar_color": "#d7a64d",
            "created_at": 1234.5,
        }
    )
    assert "password_hash" not in sanitized
    assert sanitized == {
        "id": 7,
        "username": "alice",
        "display_name": "Alice",
        "avatar_color": "#d7a64d",
        "created_at": 1234.5,
    }

    resp = Response()
    set_session_cookie(resp, "raw-tok-123")
    set_cookie_header = resp.headers["set-cookie"]
    assert f"{SESSION_COOKIE_NAME}=raw-tok-123" in set_cookie_header
    assert "httponly" in set_cookie_header.lower()
    assert "samesite=lax" in set_cookie_header.lower()
    assert "path=/" in set_cookie_header.lower()
    assert f"max-age={SESSION_TTL_SECONDS}" in set_cookie_header.lower()

    resp_clear = Response()
    clear_session_cookie(resp_clear)
    clear_header = resp_clear.headers["set-cookie"]
    assert f"{SESSION_COOKIE_NAME}=" in clear_header
    assert "max-age=0" in clear_header.lower()
    assert "path=/" in clear_header.lower()
