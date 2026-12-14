"""Tests for Conecta 4 engine, bot, and GamePlugin contract."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from server.core.models import ActionError, PlayerRanking
from server.core.plugin import GameRegistry
from server.games.connect4.plugin import Connect4Plugin


def _make_players(p2_is_bot: bool = False, difficulty: str = "tactical") -> list[dict]:
    return [
        {"id": "p1", "name": "Rojo", "is_bot": False},
        {
            "id": "p2",
            "name": "Oro",
            "is_bot": p2_is_bot,
            "bot_difficulty": difficulty,
        },
    ]


def test_connect4_win_draw_resign_and_illegal_moves():
    plugin = Connect4Plugin()
    players = _make_players()
    cfg = plugin.validate_config({"board_size": "classic", "first_player": "host"}, max_players=2)
    g = plugin.create_game(players, cfg, seed=1)
    assert g.current_player_id == "p1"
    assert g.rows == 6 and g.cols == 7

    # Wrong turn
    with pytest.raises(ActionError):
        plugin.execute_action(g, "p2", {"type": "drop_disc", "column": 0})

    # Invalid column (out of range and bool/non-int)
    with pytest.raises(ActionError):
        plugin.execute_action(g, "p1", {"type": "drop_disc", "column": -1})
    with pytest.raises(ActionError):
        plugin.execute_action(g, "p1", {"type": "drop_disc", "column": 7})
    with pytest.raises(ActionError):
        plugin.execute_action(g, "p1", {"type": "drop_disc", "column": True})

    # Check player views during play
    v1 = plugin.get_player_view(g, "p1")
    assert v1["game_id"] == "connect4"
    assert v1["phase"] == "PLAYING"
    assert v1["private_self"] == {
        "player_id": "p1",
        "can_drop": True,
        "legal_columns": [0, 1, 2, 3, 4, 5, 6],
        "can_resign": True,
    }
    v2 = plugin.get_player_view(g, "p2")
    assert v2["private_self"] == {
        "player_id": "p2",
        "can_drop": False,
        "legal_columns": [],
        "can_resign": True,
    }
    v_spec = plugin.get_player_view(g, None)
    assert v_spec["private_self"] is None

    # p1 builds vertical 4 in col 0 while p2 drops in col 1
    for _ in range(3):
        plugin.execute_action(g, "p1", {"type": "drop_disc", "column": 0})
        plugin.execute_action(g, "p2", {"type": "drop_disc", "column": 1})
    plugin.execute_action(g, "p1", {"type": "drop_disc", "column": 0})

    assert plugin.is_game_over(g)
    assert g.winner_id == "p1"
    assert g.is_draw is False
    assert len(g.winning_cells) == 4
    assert sorted(g.winning_cells) == [[2, 0], [3, 0], [4, 0], [5, 0]]
    ranks = {r.player_id: (r.rank, r.score) for r in plugin.get_rankings(g)}
    assert ranks == {"p1": (1, 1.0), "p2": (2, 0.0)}

    # Cannot act or resign after game over
    with pytest.raises(ActionError):
        plugin.execute_action(g, "p2", {"type": "drop_disc", "column": 2})
    with pytest.raises(ActionError):
        plugin.execute_action(g, "p2", {"type": "resign"})

    # Full column error check
    g_full = plugin.create_game(players, cfg, seed=3)
    # Fill column 3 alternating p1, p2 (3 each -> no 4-in-a-row)
    for _ in range(3):
        plugin.execute_action(g_full, "p1", {"type": "drop_disc", "column": 3})
        plugin.execute_action(g_full, "p2", {"type": "drop_disc", "column": 3})
    with pytest.raises(ActionError):
        plugin.execute_action(g_full, "p1", {"type": "drop_disc", "column": 3})

    # Diagonal win check (p1 wins diagonally: (5,0), (4,1), (3,2), (2,3))
    g_diag = plugin.create_game(players, cfg, seed=4)
    diag_moves = [
        ("p1", 0),  # (5,0) p1
        ("p2", 1),  # (5,1) p2
        ("p1", 1),  # (4,1) p1
        ("p2", 2),  # (5,2) p2
        ("p1", 2),  # (4,2) p1
        ("p2", 3),  # (5,3) p2
        ("p1", 2),  # (3,2) p1
        ("p2", 3),  # (4,3) p2
        ("p1", 4),  # (5,4) p1 (filler)
        ("p2", 3),  # (3,3) p2
        ("p1", 3),  # (2,3) p1 -> diagonal 4!
    ]
    for pid, col in diag_moves:
        plugin.execute_action(g_diag, pid, {"type": "drop_disc", "column": col})
    assert plugin.is_game_over(g_diag)
    assert g_diag.winner_id == "p1"
    assert sorted(g_diag.winning_cells) == [[2, 3], [3, 2], [4, 1], [5, 0]]

    # Horizontal win check (p1 wins on bottom row cols 1..4)
    g_horiz = plugin.create_game(players, cfg, seed=5)
    for c_p1, c_p2 in [(1, 0), (2, 0), (3, 0)]:
        plugin.execute_action(g_horiz, "p1", {"type": "drop_disc", "column": c_p1})
        plugin.execute_action(g_horiz, "p2", {"type": "drop_disc", "column": c_p2})
    plugin.execute_action(g_horiz, "p1", {"type": "drop_disc", "column": 4})
    assert plugin.is_game_over(g_horiz)
    assert g_horiz.winner_id == "p1"
    assert g_horiz.winning_cells == [[5, 1], [5, 2], [5, 3], [5, 4]]

    # Resign test (both active and non-active seated player can resign while PLAYING)
    g_res = plugin.create_game(players, cfg, seed=2)
    events = plugin.execute_action(g_res, "p1", {"type": "resign"})
    assert plugin.is_game_over(g_res)
    assert g_res.winner_id == "p2"
    assert [e["type"] for e in events] == ["player_resigned", "game_over"]
    assert {r.player_id: (r.rank, r.score) for r in plugin.get_rankings(g_res)} == {
        "p2": (1, 1.0),
        "p1": (2, 0.0),
    }

    g_res2 = plugin.create_game(players, cfg, seed=2)
    plugin.execute_action(g_res2, "p2", {"type": "resign"})
    assert plugin.is_game_over(g_res2) and g_res2.winner_id == "p1"


def test_connect4_draw_returns_tied_rank_1():
    plugin = Connect4Plugin()
    players = _make_players()
    cfg = plugin.validate_config({"board_size": "classic", "first_player": "host"}, max_players=2)
    g = plugin.create_game(players, cfg, seed=10)

    # Deterministic 42-move draw sequence on 7x6:
    # Fill column pairs (0,1), (2,3), (4,5) with inverted [X,O,O,X,X,O] / [O,X,X,O,O,X] bottom->top,
    # then fill column 6 bottom->top with alternating [X,O,X,O,X,O].
    # Horizontal runs <= 2, vertical runs <= 2, diagonal runs <= 2.
    moves: list[tuple[str, int]] = []
    for c_even, c_odd in ((0, 1), (2, 3), (4, 5)):
        # Bottom-to-top row pattern for even col: X, O, O, X, X, O
        for x_col, o_col in (
            (c_even, c_odd),
            (c_odd, c_even),
            (c_odd, c_even),
            (c_even, c_odd),
            (c_even, c_odd),
            (c_odd, c_even),
        ):
            moves.append(("p1", x_col))
            moves.append(("p2", o_col))
    for _ in range(3):
        moves.append(("p1", 6))
        moves.append(("p2", 6))

    assert len(moves) == 42
    for pid, col in moves:
        plugin.execute_action(g, pid, {"type": "drop_disc", "column": col})

    assert plugin.is_game_over(g)
    assert g.is_draw is True
    assert g.winner_id is None
    assert g.winning_cells == []
    assert g.move_count == 42

    ranks = plugin.get_rankings(g)
    assert all(isinstance(r, PlayerRanking) for r in ranks)
    assert {(r.player_id, r.rank, r.score) for r in ranks} == {
        ("p1", 1, 0.5),
        ("p2", 1, 0.5),
    }


def test_connect4_tactical_bot_blocks_and_is_fast_and_deterministic():
    plugin = Connect4Plugin()
    players = _make_players(p2_is_bot=True, difficulty="tactical")
    cfg = plugin.validate_config({"board_size": "classic", "first_player": "host"}, max_players=2)
    g = plugin.create_game(players, cfg, seed=99)

    # Give p1 3 in a row horizontally on bottom row: cols 0, 1, 2
    for c_p1, c_p2 in [(0, 6), (1, 6), (2, 5)]:
        plugin.execute_action(g, "p1", {"type": "drop_disc", "column": c_p1})
        if c_p1 < 2:
            plugin.execute_action(g, "p2", {"type": "drop_disc", "column": c_p2})

    bot_ctx = plugin.create_bot_context(seed=99)
    t0 = time.perf_counter()
    pid, act = plugin.get_pending_bot_action(g, lambda pid_: (pid_ == "p2", "tactical"), bot_ctx)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert pid == "p2" and act == {"type": "drop_disc", "column": 3}
    assert elapsed_ms < 250.0

    # Wide 9x6 tactical bot also blocks within budget
    cfg_wide = plugin.validate_config({"board_size": "wide", "first_player": "host"}, max_players=2)
    g_wide = plugin.create_game(players, cfg_wide, seed=77)
    for c_p1, c_p2 in [(1, 8), (2, 8), (3, 7)]:
        plugin.execute_action(g_wide, "p1", {"type": "drop_disc", "column": c_p1})
        if c_p1 < 3:
            plugin.execute_action(g_wide, "p2", {"type": "drop_disc", "column": c_p2})
    t1 = time.perf_counter()
    pid_w, act_w = plugin.get_pending_bot_action(
        g_wide, lambda pid_: (pid_ == "p2", "tactical"), plugin.create_bot_context(seed=77)
    )
    elapsed_wide_ms = (time.perf_counter() - t1) * 1000
    assert pid_w == "p2" and act_w["column"] in (0, 4)
    assert elapsed_wide_ms < 250.0

    # Full bot-vs-bot deterministic replay from seed
    all_bots = [
        {"id": "p1", "name": "Bot 1", "is_bot": True, "bot_difficulty": "casual"},
        {"id": "p2", "name": "Bot 2", "is_bot": True, "bot_difficulty": "tactical"},
    ]
    cfg_rand = plugin.validate_config({"board_size": "classic", "first_player": "random"}, max_players=2)
    g1 = plugin.create_game(all_bots, cfg_rand, seed=2026)
    ctx1 = plugin.create_bot_context(seed=2026)
    trace1 = []
    while not plugin.is_game_over(g1):
        step = plugin.get_pending_bot_action(
            g1,
            lambda pid_: (True, "casual" if pid_ == "p1" else "tactical"),
            ctx1,
        )
        assert step is not None
        plugin.execute_action(g1, step[0], step[1])
        trace1.append(step)

    g2 = plugin.create_game(all_bots, cfg_rand, seed=2026)
    ctx2 = plugin.create_bot_context(seed=2026)
    trace2 = []
    while not plugin.is_game_over(g2):
        step = plugin.get_pending_bot_action(
            g2,
            lambda pid_: (True, "casual" if pid_ == "p1" else "tactical"),
            ctx2,
        )
        assert step is not None
        plugin.execute_action(g2, step[0], step[1])
        trace2.append(step)

    assert trace1 == trace2
    assert plugin.get_player_view(g1, "p1") == plugin.get_player_view(g2, "p1")


def test_connect4_plugin_metadata_config_events_and_sync_flags():
    plugin = Connect4Plugin()
    meta = plugin.metadata()
    assert meta.id == "connect4"
    assert meta.name == "Conecta 4"
    assert meta.code_prefix == "C4"
    assert meta.min_players == 2
    assert meta.max_players == 2
    assert meta.default_players == 2
    assert meta.status == "available"
    assert meta.bot_difficulties == [("casual", "Casual"), ("tactical", "Táctico")]
    assert [f.key for f in meta.config_schema] == ["board_size", "first_player"]
    assert meta.tagline and meta.description

    reg = GameRegistry()
    reg.register(plugin)
    assert reg.get("connect4") is plugin

    with pytest.raises(ActionError) as exc_mp:
        plugin.validate_config({}, max_players=3)
    assert exc_mp.value.code == "INVALID_MAX_PLAYERS"

    with pytest.raises(ActionError) as exc_cfg:
        plugin.validate_config({"board_size": "giant"}, max_players=2)
    assert exc_cfg.value.code == "INVALID_CONFIG"

    players = _make_players(p2_is_bot=True)
    cfg = plugin.validate_config({"board_size": "wide", "first_player": "host"}, max_players=2)
    g = plugin.create_game(players, cfg, seed=5)
    assert g.rows == 6 and g.cols == 9
    assert [p.color_hex for p in g.players] == ["#e04a3f", "#f0b840"]

    init_events = plugin.get_initial_events(g)
    assert len(init_events) == 1
    assert init_events[0]["seq"] == 1
    assert init_events[0]["type"] == "game_started"

    ev_drop = plugin.execute_action(g, "p1", {"type": "drop_disc", "column": 4})
    assert len(ev_drop) == 1
    assert ev_drop[0]["seq"] == 2
    assert ev_drop[0]["type"] == "disc_dropped"
    assert g.pop_events_since(1) == ev_drop

    # sync_player_flags supports dict and object seats
    plugin.sync_player_flags(
        g,
        [
            {"player_id": "p1", "is_bot": False, "connected": False, "temp_bot_takeover": True},
            SimpleNamespace(player_id="p2", is_bot=True, connected=False, temp_bot_takeover=False),
        ],
    )
    assert g.players_by_id["p1"].connected is False
    assert g.players_by_id["p1"].temp_bot_takeover is True
    assert g.players_by_id["p2"].connected is True

    # Fallback bot action returns a legal drop on active player's turn
    assert plugin.get_fallback_bot_action(g, "p2") == {"type": "drop_disc", "column": 0}
    assert plugin.get_fallback_bot_action(g, "p1") is None
