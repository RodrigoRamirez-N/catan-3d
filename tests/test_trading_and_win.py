import pytest

from server.games.catan.engine.constants import RESOURCES
from server.games.catan.engine.game import CatanGame
from server.games.catan.engine.models import ActionError


def _setup_game(seed: int = 51) -> CatanGame:
    players = [{"id": f"p{i}", "name": f"Jugador {i}", "is_bot": False} for i in range(3)]
    g = CatanGame(players, board_mode="classic", harbor_mode="classic", seed=seed)
    while g.phase.startswith("SETUP_"):
        pid = g.current_player_id
        if g.phase in ("SETUP_SETTLEMENT_1", "SETUP_SETTLEMENT_2"):
            g.place_setup_settlement(pid, g.legal_settlement_vertices(pid, setup=True)[0])
        else:
            g.place_setup_road(pid, g.legal_road_edges(pid, setup_vertex=g.last_setup_vertex)[0])
    return g


def test_maritime_trade_4_to_1_3_to_1_and_2_to_1_ports():
    g = _setup_game(seed=51)
    p0 = g.current_player_id
    g.roll_dice(p0, forced_roll=(2, 3))
    g.vertex_owners.clear()
    me = g.players_by_id[p0]
    me.resources = {"wood": 6, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}

    # No ports -> 4:1
    assert g.player_maritime_rates(p0)["wood"] == 4
    g.bank_trade(p0, "wood", "ore", count=1)
    assert me.resources["wood"] == 2
    assert me.resources["ore"] == 1

    # Give p0 a 3:1 generic harbor vertex -> 3:1
    generic_v = next(v.id for v in g.board.vertices if v.harbor == "3:1")
    g.vertex_owners[generic_v] = (p0, "settlement")
    assert g.player_maritime_rates(p0)["wood"] == 3
    me.resources["wood"] = 3
    g.bank_trade(p0, "wood", "wheat", count=1)
    assert me.resources["wood"] == 0
    assert me.resources["wheat"] == 1

    # Give p0 the 2:1 wood harbor vertex -> 2:1 for wood, 3:1 for others
    wood_v = next(v.id for v in g.board.vertices if v.harbor == "wood")
    g.vertex_owners[wood_v] = (p0, "settlement")
    assert g.player_maritime_rates(p0)["wood"] == 2
    assert g.player_maritime_rates(p0)["brick"] == 3
    me.resources["wood"] = 4
    g.bank_trade(p0, "wood", "sheep", count=2)
    assert me.resources["wood"] == 0
    assert me.resources["sheep"] == 2


def test_p2p_trade_accept_confirm_and_reject():
    g = _setup_game(seed=53)
    p0, p1, p2 = g.turn_order
    g.roll_dice(p0, forced_roll=(2, 3))
    g.players_by_id[p0].resources = {"wood": 2, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
    g.players_by_id[p1].resources = {"wood": 0, "brick": 1, "sheep": 0, "wheat": 0, "ore": 0}
    g.players_by_id[p2].resources = {"wood": 0, "brick": 2, "sheep": 0, "wheat": 0, "ore": 0}

    # Empty side or same resource on both sides rejected
    with pytest.raises(ActionError):
        g.propose_trade(p0, {"wood": 1}, {})
    with pytest.raises(ActionError):
        g.propose_trade(p0, {"wood": 1}, {"wood": 1})

    offer = g.propose_trade(p0, {"wood": 1}, {"brick": 1})
    g.respond_trade(p1, offer.id, "reject")
    g.respond_trade(p2, offer.id, "accept")

    # Cannot confirm with p1 who rejected
    with pytest.raises(ActionError):
        g.confirm_trade(p0, offer.id, p1)

    g.confirm_trade(p0, offer.id, p2)
    assert g.active_trade_offer is None
    assert g.players_by_id[p0].resources["wood"] == 1
    assert g.players_by_id[p0].resources["brick"] == 1
    assert g.players_by_id[p2].resources["wood"] == 1
    assert g.players_by_id[p2].resources["brick"] == 1


def test_counteroffer_privacy_and_auto_cancel_on_spend():
    """Review Focus #5: Counteroffer hides proposer hand; spending offered cards auto-cancels."""
    g = _setup_game(seed=59)
    p0, p1, p2 = g.turn_order
    g.roll_dice(p0, forced_roll=(2, 3))
    g.players_by_id[p0].resources = {"wood": 1, "brick": 1, "sheep": 0, "wheat": 0, "ore": 0}
    g.players_by_id[p1].resources = {"wood": 0, "brick": 0, "sheep": 2, "wheat": 0, "ore": 0}

    offer = g.propose_trade(p0, {"wood": 1}, {"sheep": 1})

    # p1 submits counteroffer asking p0 for 3 ore (p0 has 0 ore!)
    # MUST succeed without leaking whether p0 has 3 ore
    g.respond_trade(
        p1,
        offer.id,
        "counter",
        counter_give={"sheep": 1},
        counter_want={"ore": 3},
    )

    # p1's view must NOT contain `can_afford` on the counteroffer; p0's view DOES (False)
    p1_view = g.get_player_view(p1)
    assert "can_afford" not in p1_view["active_trade_offer"]["counteroffers"][p1]
    p0_view = g.get_player_view(p0)
    assert p0_view["active_trade_offer"]["counteroffers"][p1]["can_afford"] is False

    # p0 trying to confirm the unaffordable counteroffer fails
    with pytest.raises(ActionError):
        g.confirm_trade(p0, offer.id, p1, use_counter=True)

    # p0 spends their 1 wood + 1 brick building a road -> active trade offer MUST auto-cancel!
    seq_before = g.events[-1].seq
    edge = g.legal_road_edges(p0)[0]
    g.build_road(p0, edge)
    assert g.active_trade_offer is None
    new_events = g.pop_events_since(seq_before)
    assert any(e["type"] == "trade_cancelled" for e in new_events)

    # Late response from p2 fails cleanly
    with pytest.raises(ActionError):
        g.respond_trade(p2, offer.id, "accept")
