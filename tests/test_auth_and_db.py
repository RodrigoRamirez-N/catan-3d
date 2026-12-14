"""Tests for SQLite PlatformDB layer (and later AuthService)."""

import time

import pytest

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
