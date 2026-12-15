"""Tests for CatanPlugin implementing the platform GamePlugin contract."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from server.core.models import ActionError as CoreActionError
from server.core.models import PlayerRanking, ScheduledTimeout
from server.core.plugin import GameRegistry
from server.games.catan.engine.models import ActionError as CatanActionError
from server.games.catan.plugin import CatanPlugin


def _make_players(n: int = 4, bots_from: int = 1) -> list[dict]:
    return [
        {
            "id": f"p{i + 1}",
            "name": f"Jugador {i + 1}",
            "is_bot": i >= bots_from,
            "bot_difficulty": "tactical",
        }
        for i in range(n)
    ]


def _finish_setup_with_bots(plugin: CatanPlugin, game, bot_ctx) -> None:
    while game.phase.startswith("SETUP_"):
        step = plugin.get_pending_bot_action(game, lambda _pid: (True, "tactical"), bot_ctx)
        assert step is not None
        plugin.execute_action(game, step[0], step[1])


def test_catan_plugin_metadata_registry_and_unified_action_error():
    assert CatanActionError is CoreActionError

    plugin = CatanPlugin(bot_trade_timeout_sec=12.0)
    meta = plugin.metadata()
    assert meta.id == "catan"
    assert meta.name == "Catán 3D"
    assert meta.code_prefix == "ISLA"
    assert meta.min_players == 3
    assert meta.max_players == 4
    assert meta.default_players == 4
    assert meta.status == "available"
    assert meta.bot_difficulties == [("casual", "Casual"), ("tactical", "Táctico")]
    assert [f.key for f in meta.config_schema] == ["board_mode", "harbor_mode"]
    assert meta.tagline and meta.description

    reg = GameRegistry()
    reg.register(plugin)
    assert reg.get("catan") is plugin

    meta_dict = meta.to_dict()
    assert meta_dict["id"] == "catan"
    assert meta_dict["code_prefix"] == "ISLA"
    assert meta_dict["bot_difficulties"] == [
        {"value": "casual", "label": "Casual"},
        {"value": "tactical", "label": "Táctico"},
    ]


def test_catan_plugin_validate_config_defaults_options_and_player_bounds():
    plugin = CatanPlugin()
    assert plugin.validate_config({}, max_players=3) == {
        "board_mode": "classic",
        "harbor_mode": "classic",
    }
    assert plugin.validate_config(
        {"board_mode": "random", "harbor_mode": "random"}, max_players=4
    ) == {"board_mode": "random", "harbor_mode": "random"}

    for bad_max in (2, 5, True):
        with pytest.raises(CoreActionError) as exc:
            plugin.validate_config({}, max_players=bad_max)
        assert exc.value.code == "INVALID_MAX_PLAYERS"

    with pytest.raises(CoreActionError) as exc_cfg:
        plugin.validate_config({"board_mode": "hexgrid"}, max_players=4)
    assert exc_cfg.value.code == "INVALID_CONFIG"


def test_catan_plugin_deterministic_replay_and_initial_events():
    plugin = CatanPlugin(bot_trade_timeout_sec=12.0)
    cfg = plugin.validate_config({}, max_players=3)
    players = _make_players(3, bots_from=0)

    g1 = plugin.create_game(players, cfg, seed=12345)
    init_events = plugin.get_initial_events(g1)
    assert len(init_events) == 1
    assert init_events[0]["type"] == "game_started"
    assert plugin.is_game_over(g1) is False

    bot_ctx1 = plugin.create_bot_context(seed=12345)
    recorded = []
    for _ in range(120):
        if plugin.is_game_over(g1):
            break
        step = plugin.get_pending_bot_action(g1, lambda _pid: (True, "tactical"), bot_ctx1)
        assert step is not None
        pid, act = step
        plugin.execute_action(g1, pid, act)
        recorded.append((pid, act))

    # Replay from exact seed + recorded actions must yield identical player views and events
    g2 = plugin.create_game(players, cfg, seed=12345)
    for pid, act in recorded:
        plugin.execute_action(g2, pid, act)

    assert plugin.get_player_view(g1, "p1") == plugin.get_player_view(g2, "p1")
    assert plugin.get_initial_events(g1) == plugin.get_initial_events(g2)

    # Fresh bot run with identical seed must produce identical action trace
    g3 = plugin.create_game(players, cfg, seed=12345)
    bot_ctx3 = plugin.create_bot_context(seed=12345)
    recorded3 = []
    for _ in range(len(recorded)):
        step3 = plugin.get_pending_bot_action(g3, lambda _pid: (True, "tactical"), bot_ctx3)
        assert step3 is not None
        plugin.execute_action(g3, step3[0], step3[1])
        recorded3.append(step3)
    assert recorded3 == recorded

    with pytest.raises(CoreActionError):
        plugin.execute_action(g1, "unknown_player", {"type": "roll_dice"})


def test_catan_plugin_sync_player_flags_supports_dicts_and_objects():
    plugin = CatanPlugin()
    players = _make_players(3, bots_from=2)  # p1, p2 human; p3 bot
    g = plugin.create_game(players, {}, seed=7)

    # Dict-style seats
    plugin.sync_player_flags(
        g,
        [
            {"player_id": "p1", "is_bot": False, "connected": False, "temp_bot_takeover": True},
            {"player_id": "p2", "is_bot": False, "connected": True, "temp_bot_takeover": False},
            {"player_id": "p3", "is_bot": True, "connected": False, "temp_bot_takeover": False},
        ],
    )
    assert g.players_by_id["p1"].connected is False
    assert g.players_by_id["p1"].temp_bot_takeover is True
    assert g.players_by_id["p2"].connected is True
    assert g.players_by_id["p2"].temp_bot_takeover is False
    assert g.players_by_id["p3"].connected is True

    # Object-style seats (like Seat dataclass)
    plugin.sync_player_flags(
        g,
        [
            SimpleNamespace(player_id="p1", is_bot=False, connected=True, temp_bot_takeover=False),
            SimpleNamespace(player_id="p2", is_bot=False, connected=False, temp_bot_takeover=False),
            SimpleNamespace(player_id="p3", is_bot=True, connected=False, temp_bot_takeover=False),
        ],
    )
    assert g.players_by_id["p1"].connected is True
    assert g.players_by_id["p1"].temp_bot_takeover is False
    assert g.players_by_id["p2"].connected is False
    assert g.players_by_id["p3"].connected is True


def test_catan_plugin_get_rankings_winner_first_and_competition_ties():
    plugin = CatanPlugin()
    players = _make_players(4, bots_from=0)
    g = plugin.create_game(players, {}, seed=11)

    # Clear board and set up controlled rankings scenario:
    # p2 is winner_id -> rank 1 even if p1 also has high VP
    # p3 and p4 have identical (total_vp=4, buildings_on_board=2, resource_total=3) -> tie at rank 2
    # p1 has lower (total_vp=2, buildings_on_board=2, resource_total=1) -> rank 4 (1, 2, 2, 4)
    g.vertex_owners.clear()
    g.longest_road_holder = None
    g.largest_army_holder = None
    for p in g.players:
        p.resources = {"wood": 0, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
        p.dev_cards.clear()
        p.played_vp_cards.clear()

    # p2: 1 city + 1 settlement = 3 VP? Give p2 5 cities = 10 VP
    g.vertex_owners[0] = ("p2", "city")
    g.vertex_owners[2] = ("p2", "city")
    g.vertex_owners[4] = ("p2", "city")
    g.vertex_owners[6] = ("p2", "city")
    g.vertex_owners[8] = ("p2", "city")

    # p3: 2 cities = 4 VP, 2 buildings, 3 resources
    g.vertex_owners[10] = ("p3", "city")
    g.vertex_owners[12] = ("p3", "city")
    g.players_by_id["p3"].resources["wood"] = 3

    # p4: 2 cities = 4 VP, 2 buildings, 3 resources (exact tie with p3)
    g.vertex_owners[14] = ("p4", "city")
    g.vertex_owners[16] = ("p4", "city")
    g.players_by_id["p4"].resources["brick"] = 3

    # p1: 2 settlements = 2 VP, 2 buildings, 1 resource
    g.vertex_owners[18] = ("p1", "settlement")
    g.vertex_owners[20] = ("p1", "settlement")
    g.players_by_id["p1"].resources["ore"] = 1

    g.phase = "GAME_OVER"
    g.winner_id = "p2"

    ranks = plugin.get_rankings(g)
    assert all(isinstance(r, PlayerRanking) for r in ranks)
    assert [(r.player_id, r.rank, r.score) for r in ranks] == [
        ("p2", 1, 10.0),
        ("p3", 2, 4.0),
        ("p4", 2, 4.0),
        ("p1", 4, 2.0),
    ]

    # Break tie between p3 and p4 via buildings_on_board (same VP=4, p4 gets 4 settlements vs p3's 2 cities)
    g.vertex_owners[14] = ("p4", "settlement")
    g.vertex_owners[16] = ("p4", "settlement")
    g.vertex_owners[22] = ("p4", "settlement")
    g.vertex_owners[24] = ("p4", "settlement")
    ranks_buildings = plugin.get_rankings(g)
    assert [(r.player_id, r.rank, r.score) for r in ranks_buildings] == [
        ("p2", 1, 10.0),
        ("p4", 2, 4.0),
        ("p3", 3, 4.0),
        ("p1", 4, 2.0),
    ]

    # Break tie via resource_total when VP & buildings_on_board match
    del g.vertex_owners[22]
    del g.vertex_owners[24]
    g.vertex_owners[14] = ("p4", "city")
    g.vertex_owners[16] = ("p4", "city")
    g.players_by_id["p4"].resources["brick"] = 5
    ranks_resources = plugin.get_rankings(g)
    assert [(r.player_id, r.rank, r.score) for r in ranks_resources] == [
        ("p2", 1, 10.0),
        ("p4", 2, 4.0),
        ("p3", 3, 4.0),
        ("p1", 4, 2.0),
    ]

    # Winner stays rank 1 even if a non-winner holds >=10 VP off-turn with more resources
    g.longest_road_holder = "p4"  # p4 now at 6 VP; give p4 two more cities -> 10 VP
    g.vertex_owners[22] = ("p4", "city")
    g.vertex_owners[24] = ("p4", "city")
    ranks_offturn = plugin.get_rankings(g)
    assert [(r.player_id, r.rank, r.score) for r in ranks_offturn] == [
        ("p2", 1, 10.0),
        ("p4", 2, 10.0),
        ("p3", 3, 4.0),
        ("p1", 4, 2.0),
    ]


def test_catan_plugin_pending_bot_action_priorities_fallback_and_timeout():
    plugin = CatanPlugin(bot_trade_timeout_sec=12.0)
    players = _make_players(3, bots_from=1)  # p1 human, p2/p3 bots
    g = plugin.create_game(players, {}, seed=42)
    bot_ctx = plugin.create_bot_context(seed=42)
    _finish_setup_with_bots(plugin, g, bot_ctx)

    # Advance until human p1 is in MAIN phase
    while not (g.current_player_id == "p1" and g.phase in ("PRE_ROLL", "MAIN")):
        step = plugin.get_pending_bot_action(g, lambda pid: (pid != "p1", "tactical"), bot_ctx)
        assert step is not None
        plugin.execute_action(g, step[0], step[1])
    if g.phase == "PRE_ROLL":
        g.roll_dice("p1", forced_roll=(2, 3))

    assert plugin.get_fallback_bot_action(g, "p1") == {"type": "end_turn"}
    assert plugin.get_fallback_bot_action(g, "p2") is None
    assert plugin.get_scheduled_timeout(g) is None

    # Priority 1: DISCARD phase
    g.phase = "DISCARD"
    g.pending_discards = {"p1": 4, "p2": 4}
    g.players_by_id["p2"].resources = {"wood": 4, "brick": 4, "sheep": 0, "wheat": 0, "ore": 0}
    step_disc = plugin.get_pending_bot_action(g, lambda pid: (pid != "p1", "tactical"), bot_ctx)
    assert step_disc is not None
    assert step_disc[0] == "p2" and step_disc[1]["type"] == "discard_cards"

    # Only human pending discard -> None (does not fall through)
    g.pending_discards = {"p1": 4}
    assert plugin.get_pending_bot_action(g, lambda pid: (pid != "p1", "tactical"), bot_ctx) is None

    # Priority 2: Non-active bots responding to open human trade offer in MAIN
    g.pending_discards = {}
    g.phase = "MAIN"
    g.players_by_id["p1"].resources = {"wood": 2, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
    offer = g.propose_trade("p1", {"wood": 1}, {"brick": 1}, target_ids=["p2", "p3"], is_bot_offer=False)
    assert plugin.get_scheduled_timeout(g) is None  # Human offer -> no bot timeout

    step_resp = plugin.get_pending_bot_action(g, lambda pid: (pid != "p1", "tactical"), bot_ctx)
    assert step_resp is not None
    assert step_resp[0] in ("p2", "p3") and step_resp[1]["type"] == "respond_trade"
    assert step_resp[1]["offer_id"] == offer.id
    g.cancel_trade("p1")

    # Priority 3 + bot trade timeout + no expires_at mutation for determinism
    g.end_turn("p1")
    while g.current_player_id == "p1":
        g.end_turn(g.current_player_id)
    bot_pid = g.current_player_id
    assert bot_pid in ("p2", "p3")
    assert plugin.get_fallback_bot_action(g, bot_pid) is None  # PRE_ROLL, not MAIN
    g.roll_dice(bot_pid, forced_roll=(2, 3))
    assert plugin.get_fallback_bot_action(g, bot_pid) == {"type": "end_turn"}

    # Give bot exact surplus for a human trade proposal (city missing 1 ore, surplus wood)
    g.vertex_owners.clear()
    g.vertex_owners[0] = (bot_pid, "settlement")
    g.players_by_id[bot_pid].resources = {"wood": 2, "brick": 0, "sheep": 0, "wheat": 2, "ore": 2}
    g.players_by_id["p1"].resources = {"wood": 0, "brick": 0, "sheep": 0, "wheat": 0, "ore": 1}
    g.players_by_id["p1"].connected = True
    g.players_by_id["p1"].temp_bot_takeover = False

    step_prop = plugin.get_pending_bot_action(g, lambda pid: (pid != "p1", "tactical"), bot_ctx)
    assert step_prop is not None
    assert step_prop[0] == bot_pid
    assert step_prop[1]["type"] == "propose_trade"
    assert step_prop[1]["is_bot_offer"] is True
    assert "expires_at" not in step_prop[1]

    plugin.execute_action(g, bot_pid, step_prop[1])
    timeout = plugin.get_scheduled_timeout(g)
    assert isinstance(timeout, ScheduledTimeout)
    assert timeout.timer_key == f"trade:{g.active_trade_offer.id}"
    assert timeout.delay_sec == 12.0
    assert timeout.acting_player_id == bot_pid
    assert timeout.action == {"type": "cancel_trade", "reason": "timeout"}

    # Timeout action executes cleanly and clears scheduled timeout
    plugin.execute_action(g, timeout.acting_player_id, timeout.action)
    assert plugin.get_scheduled_timeout(g) is None
