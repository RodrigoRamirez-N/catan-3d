import pytest

from server.games.catan.engine.constants import RESOURCES
from server.games.catan.engine.game import CatanGame
from server.games.catan.engine.models import ActionError, DevCard


def _setup_game(seed: int = 31, n: int = 3) -> CatanGame:
    players = [{"id": f"p{i}", "name": f"Jugador {i}", "is_bot": False} for i in range(n)]
    g = CatanGame(players, board_mode="classic", harbor_mode="classic", seed=seed)
    while g.phase.startswith("SETUP_"):
        pid = g.current_player_id
        if g.phase in ("SETUP_SETTLEMENT_1", "SETUP_SETTLEMENT_2"):
            g.place_setup_settlement(pid, g.legal_settlement_vertices(pid, setup=True)[0])
        else:
            g.place_setup_road(pid, g.legal_road_edges(pid, setup_vertex=g.last_setup_vertex)[0])
    return g


def test_roll_7_simultaneous_discard_move_and_steal():
    g = _setup_game(seed=31)
    p0, p1, p2 = g.turn_order
    # p0 has 7 cards (no discard), p1 has 8 (discards 4), p2 has 9 (discards 4)
    g.players_by_id[p0].resources = {"wood": 7, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
    g.players_by_id[p1].resources = {"wood": 4, "brick": 4, "sheep": 0, "wheat": 0, "ore": 0}
    g.players_by_id[p2].resources = {"wood": 5, "brick": 4, "sheep": 0, "wheat": 0, "ore": 0}

    g.roll_dice(p0, forced_roll=(3, 4))
    assert g.phase == "DISCARD"
    assert g.pending_discards == {p1: 4, p2: 4}

    # Wrong count rejected
    with pytest.raises(ActionError):
        g.discard_cards(p1, {"wood": 3})

    # p2 can discard BEFORE p1 (simultaneous!)
    g.discard_cards(p2, {"wood": 2, "brick": 2})
    assert g.phase == "DISCARD"
    assert p2 not in g.pending_discards

    g.discard_cards(p1, {"wood": 4})
    assert g.phase == "MOVE_ROBBER"

    # Cannot leave robber on current hex
    with pytest.raises(ActionError):
        g.move_robber(p0, g.robber_hex)

    # Pick a hex touching p1 (and not current robber hex)
    target_hex = next(
        h.id
        for h in g.board.hexes
        if h.id != g.robber_hex
        and any(g.vertex_owners.get(v, (None, None))[0] == p1 for v in h.vertices)
    )
    g.move_robber(p0, target_hex)
    assert g.robber_hex == target_hex
    assert g.phase == "STEAL"
    assert p1 in g.steal_candidates

    p0_before = g.players_by_id[p0].resource_total
    p1_before = g.players_by_id[p1].resource_total
    g.steal_card(p0, p1)
    assert g.phase == "MAIN"
    assert g.players_by_id[p0].resource_total == p0_before + 1
    assert g.players_by_id[p1].resource_total == p1_before - 1


def test_dev_card_same_turn_lock_one_per_turn_and_pre_roll_knight():
    g = _setup_game(seed=33)
    p0, p1, p2 = g.turn_order
    g.roll_dice(p0, forced_roll=(2, 3))
    me = g.players_by_id[p0]
    me.resources = {r: 10 for r in RESOURCES}

    # Force a knight on top of dev_deck, buy it, verify cannot play same turn
    g.dev_deck.append(DevCard(id="k_new", kind="knight", name="Caballero", bought_turn=-1))
    g.buy_dev_card(p0)
    with pytest.raises(ActionError):
        g.play_knight(p0)

    # Give p0 3 knights bought in earlier turns -> test pre-roll Knight & Largest Army
    me.dev_cards.append(DevCard(id="k1", kind="knight", name="Caballero", bought_turn=0))
    me.dev_cards.append(DevCard(id="k2", kind="knight", name="Caballero", bought_turn=0))
    me.dev_cards.append(DevCard(id="k3", kind="knight", name="Caballero", bought_turn=0))
    me.dev_cards.append(DevCard(id="m1", kind="monopoly", name="Monopolio", bought_turn=0))

    # End p0's turn, advance back to p0's next turn
    g.end_turn(p0)
    for pid in (p1, p2):
        g.roll_dice(pid, forced_roll=(2, 3))
        g.end_turn(pid)

    assert g.current_player_id == p0
    assert g.phase == "PRE_ROLL"

    # Play knight BEFORE rolling dice!
    g.play_knight(p0)
    assert me.played_knights == 1
    assert g.phase == "MOVE_ROBBER"
    # Move robber to an empty-of-opponents hex or steal then return to PRE_ROLL
    other_hex = next(h.id for h in g.board.hexes if h.id != g.robber_hex)
    g.move_robber(p0, other_hex)
    if g.phase == "STEAL":
        g.steal_card(p0, g.steal_candidates[0])
    assert g.phase == "PRE_ROLL"

    # Cannot play a second non-VP dev card in the same turn (even after rolling)
    g.roll_dice(p0, forced_roll=(2, 3))
    with pytest.raises(ActionError):
        g.play_monopoly(p0, "wood")

    # Play 2 more knights across 2 turns -> Largest Army (+2 VP)
    for _ in range(2):
        g.end_turn(p0)
        for pid in (p1, p2):
            g.roll_dice(pid, forced_roll=(2, 3))
            g.end_turn(pid)
        g.play_knight(p0)
        nxt = next(h.id for h in g.board.hexes if h.id != g.robber_hex)
        g.move_robber(p0, nxt)
        if g.phase == "STEAL":
            g.steal_card(p0, g.steal_candidates[0])
        g.roll_dice(p0, forced_roll=(2, 3))

    assert me.played_knights == 3
    assert g.largest_army_holder == p0
    assert g.largest_army_size == 3

    # Buying a VP card at 9 VP wins immediately on the same turn!
    # Give p0 enough VP to sit at 9 (currently 2 setup settlements + 2 largest army = 4 -> add 5 VP cards)
    for i in range(5):
        me.dev_cards.append(DevCard(id=f"vp_{i}", kind="victory_point", name="Biblioteca", bought_turn=0))
    assert g.total_vp(p0) == 9
    g.dev_deck.append(DevCard(id="vp_win", kind="victory_point", name="Universidad", bought_turn=-1))
    me.resources = {r: 5 for r in RESOURCES}
    g.buy_dev_card(p0)
    assert g.phase == "GAME_OVER"
    assert g.winner_id == p0


def test_road_building_with_one_piece_remaining_exits_cleanly():
    """Review Focus #1: Playing road_building with 1 road piece left places 1 road and returns to MAIN."""
    g = _setup_game(seed=37)
    p0 = g.current_player_id
    g.roll_dice(p0, forced_roll=(2, 3))
    me = g.players_by_id[p0]
    me.dev_cards.append(DevCard(id="rb1", kind="road_building", name="Construcción de Carreteras", bought_turn=0))
    me.roads_left = 1

    g.play_road_building(p0)
    assert g.phase == "ROAD_BUILDING"
    assert g.free_roads_remaining == 1

    edge = g.legal_road_edges(p0)[0]
    g.place_free_road(p0, edge)
    assert g.phase == "MAIN"
    assert g.free_roads_remaining == 0
    assert me.roads_left == 0

    # With 0 roads left, playing another road_building next turn raises ActionError
    me.dev_cards.append(DevCard(id="rb2", kind="road_building", name="Construcción de Carreteras", bought_turn=0))
    g.dev_card_played_this_turn = False
    with pytest.raises(ActionError):
        g.play_road_building(p0)


def test_year_of_plenty_respects_bank_stock_and_monopoly_collects_all():
    """Review Focus #3 + Monopoly."""
    g = _setup_game(seed=41)
    p0, p1, p2 = g.turn_order
    g.roll_dice(p0, forced_roll=(2, 3))
    me = g.players_by_id[p0]
    me.dev_cards.append(DevCard(id="yop", kind="year_of_plenty", name="Año de Abundancia", bought_turn=0))
    me.dev_cards.append(DevCard(id="mon", kind="monopoly", name="Monopolio", bought_turn=0))

    # Bank has only 1 ore -> taking 2 ore rejected!
    g.bank["ore"] = 1
    with pytest.raises(ActionError):
        g.play_year_of_plenty(p0, "ore", "ore")

    # Taking 1 ore + 1 wheat succeeds
    ore_before = me.resources["ore"]
    wheat_before = me.resources["wheat"]
    g.play_year_of_plenty(p0, "ore", "wheat")
    assert me.resources["ore"] == ore_before + 1
    assert me.resources["wheat"] == wheat_before + 1
    assert g.bank["ore"] == 0

    # Next turn: play Monopoly on brick -> steals all brick from p1 and p2
    g.end_turn(p0)
    for pid in (p1, p2):
        g.roll_dice(pid, forced_roll=(2, 3))
        g.end_turn(pid)
    g.players_by_id[p0].resources["brick"] = 1
    g.players_by_id[p1].resources["brick"] = 3
    g.players_by_id[p2].resources["brick"] = 2
    g.roll_dice(p0, forced_roll=(2, 3))
    g.play_monopoly(p0, "brick")
    assert g.players_by_id[p0].resources["brick"] == 6
    assert g.players_by_id[p1].resources["brick"] == 0
    assert g.players_by_id[p2].resources["brick"] == 0
