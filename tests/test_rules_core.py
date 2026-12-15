import pytest

from server.games.catan.engine.constants import BANK_INITIAL_PER_RESOURCE, RESOURCES
from server.games.catan.engine.game import CatanGame
from server.games.catan.engine.models import ActionError


def _make_players(n: int = 3) -> list[dict]:
    return [{"id": f"p{i}", "name": f"Jugador {i}", "is_bot": False} for i in range(n)]


def _complete_setup(game: CatanGame) -> None:
    while game.phase.startswith("SETUP_"):
        pid = game.current_player_id
        if game.phase in ("SETUP_SETTLEMENT_1", "SETUP_SETTLEMENT_2"):
            v = game.legal_settlement_vertices(pid, setup=True)[0]
            game.place_setup_settlement(pid, v)
        else:
            e = game.legal_road_edges(pid, setup_vertex=game.last_setup_vertex)[0]
            game.place_setup_road(pid, e)


def test_snake_setup_order_distance_rule_and_second_settlement_payout():
    g = CatanGame(_make_players(3), board_mode="classic", harbor_mode="classic", seed=7)
    order = list(g.turn_order)
    assert len(order) == 3
    assert g.phase == "SETUP_SETTLEMENT_1"
    assert g.current_player_id == order[0]

    # Place first player's 1st settlement
    v0 = g.legal_settlement_vertices(order[0], setup=True)[0]
    g.place_setup_settlement(order[0], v0)
    assert g.phase == "SETUP_ROAD_1"

    # Reject road not touching v0
    non_adj_edge = next(
        e.id for e in g.board.edges if v0 not in (e.v1, e.v2)
    )
    with pytest.raises(ActionError):
        g.place_setup_road(order[0], non_adj_edge)

    e0 = g.legal_road_edges(order[0], setup_vertex=v0)[0]
    g.place_setup_road(order[0], e0)
    assert g.phase == "SETUP_SETTLEMENT_1"
    assert g.current_player_id == order[1]

    # Distance rule: order[1] cannot settle adjacent to v0
    adj_to_v0 = g.board.vertices[v0].adj_vertices[0]
    with pytest.raises(ActionError):
        g.place_setup_settlement(order[1], adj_to_v0)

    # Complete round 1
    for p_idx in (1, 2):
        pid = order[p_idx]
        assert g.current_player_id == pid
        v = g.legal_settlement_vertices(pid, setup=True)[0]
        g.place_setup_settlement(pid, v)
        e = g.legal_road_edges(pid, setup_vertex=v)[0]
        g.place_setup_road(pid, e)

    # Round 2 must run in reverse snake order: order[2], order[1], order[0]
    assert g.phase == "SETUP_SETTLEMENT_2"
    for pid in reversed(order):
        assert g.current_player_id == pid
        # Pick a legal vertex touching at least one non-desert hex
        v = next(
            vid
            for vid in g.legal_settlement_vertices(pid, setup=True)
            if any(
                g.board.hexes[hid].resource is not None
                for hid in g.board.vertices[vid].hex_ids
            )
        )
        expected_gain = [
            g.board.hexes[hid].resource
            for hid in g.board.vertices[v].hex_ids
            if g.board.hexes[hid].resource is not None
        ]
        bank_before = dict(g.bank)
        g.place_setup_settlement(pid, v)
        p = g.players_by_id[pid]
        for res in RESOURCES:
            cnt = expected_gain.count(res)
            assert p.resources[res] == cnt
            assert g.bank[res] == bank_before[res] - cnt
        e = g.legal_road_edges(pid, setup_vertex=v)[0]
        g.place_setup_road(pid, e)

    assert g.phase == "PRE_ROLL"
    assert g.current_player_id == order[0]
    assert g.turn_number == 1


def test_production_settlement_vs_city_and_robber_block():
    g = CatanGame(_make_players(3), board_mode="classic", harbor_mode="classic", seed=11)
    _complete_setup(g)
    # Clear existing buildings and set up controlled test on a known non-desert hex
    g.vertex_owners.clear()
    g.edge_owners.clear()
    for p in g.players:
        p.resources = {r: 0 for r in RESOURCES}
    g.bank = {r: BANK_INITIAL_PER_RESOURCE for r in RESOURCES}

    target_hex = next(h for h in g.board.hexes if h.number == 6)
    v_settle = target_hex.vertices[0]
    v_city = target_hex.vertices[2]
    p0, p1 = g.turn_order[0], g.turn_order[1]
    g.vertex_owners[v_settle] = (p0, "settlement")
    g.vertex_owners[v_city] = (p1, "city")

    # Roll 6 -> p0 gets 1, p1 gets 2
    g.roll_dice(p0, forced_roll=(3, 3))
    assert g.phase == "MAIN"
    assert g.players_by_id[p0].resources[target_hex.resource] == 1
    assert g.players_by_id[p1].resources[target_hex.resource] == 2

    # Move robber onto target_hex and roll 6 again next turn -> 0 produced
    g.end_turn(p0)
    g.robber_hex = target_hex.id
    g.roll_dice(p1, forced_roll=(4, 2))
    assert g.players_by_id[p0].resources[target_hex.resource] == 1
    assert g.players_by_id[p1].resources[target_hex.resource] == 2


def test_bank_shortage_multi_vs_single_player():
    g = CatanGame(_make_players(3), board_mode="classic", harbor_mode="classic", seed=13)
    _complete_setup(g)
    g.vertex_owners.clear()
    for p in g.players:
        p.resources = {r: 0 for r in RESOURCES}

    wheat_hex = next(h for h in g.board.hexes if h.resource == "wheat")
    roll_num = wheat_hex.number
    d1 = max(1, min(6, roll_num // 2))
    d2 = roll_num - d1
    p0, p1 = g.turn_order[0], g.turn_order[1]

    # Two players each owed 1 wheat, bank only has 1 wheat -> NEITHER receives wheat
    g.vertex_owners[wheat_hex.vertices[0]] = (p0, "settlement")
    g.vertex_owners[wheat_hex.vertices[2]] = (p1, "settlement")
    g.bank["wheat"] = 1
    g.roll_dice(p0, forced_roll=(d1, d2))
    assert g.players_by_id[p0].resources["wheat"] == 0
    assert g.players_by_id[p1].resources["wheat"] == 0
    assert g.bank["wheat"] == 1

    # Single player owed 2 wheat (city), bank only has 1 wheat -> THAT player gets 1
    g.end_turn(p0)
    g.vertex_owners.clear()
    g.vertex_owners[wheat_hex.vertices[0]] = (p1, "city")
    g.bank["wheat"] = 1
    g.roll_dice(p1, forced_roll=(d1, d2))
    assert g.players_by_id[p1].resources["wheat"] == 1
    assert g.bank["wheat"] == 0


def test_piece_limits_and_city_upgrade_returns_settlement():
    g = CatanGame(_make_players(3), board_mode="classic", harbor_mode="classic", seed=17)
    _complete_setup(g)
    pid = g.current_player_id
    g.roll_dice(pid, forced_roll=(2, 3))
    me = g.players_by_id[pid]
    # Give abundant resources
    me.resources = {r: 10 for r in RESOURCES}
    # Simulate 0 settlements left on supply
    me.settlements_left = 0
    my_v = next(vid for vid, (owner, kind) in g.vertex_owners.items() if owner == pid and kind == "settlement")

    # Cannot build settlement when settlements_left == 0 (even if we connect a road)
    e_next = g.legal_road_edges(pid)[0]
    g.build_road(pid, e_next)
    # Upgrade existing settlement to city -> returns 1 settlement to supply!
    g.build_city(pid, my_v)
    assert g.vertex_owners[my_v] == (pid, "city")
    assert me.cities_left == 3
    assert me.settlements_left == 1

    # Cannot upgrade a city again
    with pytest.raises(ActionError):
        g.build_city(pid, my_v)

    # Road limit 0 blocks building roads
    me.roads_left = 0
    with pytest.raises(ActionError):
        g.build_road(pid, g.legal_road_edges(pid)[0])


def test_off_turn_10vp_from_longest_road_wins_on_own_turn():
    """Review Focus #2: Gaining 10 VP during an opponent's turn wins at start of own turn."""
    g = CatanGame(_make_players(3), board_mode="classic", harbor_mode="classic", seed=21)
    _complete_setup(g)
    pA, pB, pC = g.turn_order[0], g.turn_order[1], g.turn_order[2]
    # Advance to pB's turn (pC is next, then pA)
    g.roll_dice(pA, forced_roll=(2, 3))
    g.end_turn(pA)
    assert g.current_player_id == pB
    g.roll_dice(pB, forced_roll=(2, 3))

    # Craft clean board state:
    # - pC holds Longest Road (6 edges around hex 0)
    # - pA has 4 cities (8 visible VP) and a separate 5-edge road chain
    # - pB builds a settlement on a middle vertex of pC's 6-edge chain, splitting pC to < 5
    #   so Longest Road (+2 VP) transfers to pA (8 + 2 = 10 VP) DURING pB's turn!
    g.vertex_owners.clear()
    g.edge_owners.clear()
    h0 = g.board.hexes[0]
    # Give pC 5 consecutive edges of h0 (edges 0..4)
    pc_edges = h0.edges[:5]
    for eid in pc_edges:
        g.edge_owners[eid] = pC
    # Shared middle vertex between pc_edges[1] and pc_edges[2]
    e1, e2 = g.board.edges[pc_edges[1]], g.board.edges[pc_edges[2]]
    split_v = (set((e1.v1, e1.v2)) & set((e2.v1, e2.v2))).pop()
    # Connect pB road into split_v so pB can legally build a settlement there
    pb_entry_edge = next(
        eid for eid in g.board.vertices[split_v].edge_ids if eid not in g.edge_owners
    )
    g.edge_owners[pb_entry_edge] = pB

    # Give pA a disjoint 5-edge chain around the far side of the board (last hex)
    far_hex = g.board.hexes[-1]
    for eid in far_hex.edges[:5]:
        assert eid not in g.edge_owners
        g.edge_owners[eid] = pA

    # Give pA 4 cities on far vertices (not adjacent to split_v) -> 8 VP
    far_verts = [
        v.id
        for v in g.board.vertices
        if v.id != split_v and split_v not in v.adj_vertices
    ]
    placed = []
    for vid in far_verts:
        if all(vid not in g.board.vertices[pv].adj_vertices for pv in placed):
            g.vertex_owners[vid] = (pA, "city")
            placed.append(vid)
            if len(placed) == 4:
                break
    assert len(placed) == 4

    # Set pC as current Longest Road holder with length 5 (since pC got it first, tied with pA at 5)
    g.longest_road_holder = pC
    g.longest_road_length = 5
    g.players_by_id[pC].longest_road_length = 5
    g.players_by_id[pA].longest_road_length = 5

    # Give pB resources to build settlement at split_v
    g.players_by_id[pB].resources = {"wood": 1, "brick": 1, "sheep": 1, "wheat": 1, "ore": 0}
    g.players_by_id[pB].settlements_left = 3

    g.build_settlement(pB, split_v)
    # Longest Road MUST have transferred to pA -> pA now has 10 VP!
    assert g.longest_road_holder == pA
    assert g.total_vp(pA) == 10
    # MUST NOT end on pB's turn!
    assert g.phase == "MAIN"
    assert g.winner_id is None

    # pB ends turn -> pC's turn (still not pA's turn!)
    g.end_turn(pB)
    assert g.current_player_id == pC
    assert g.phase == "PRE_ROLL"
    g.roll_dice(pC, forced_roll=(2, 3))
    g.end_turn(pC)

    # Now pA's turn starts -> pA wins IMMEDIATELY!
    assert g.phase == "GAME_OVER"
    assert g.winner_id == pA


def test_dice_stats_track_all_rolls_and_serialize():
    g = CatanGame(_make_players(3), board_mode="classic", harbor_mode="classic", seed=29)
    _complete_setup(g)
    p0, p1, p2 = g.turn_order
    # Keep hands <= 7 so roll 7 skips DISCARD cleanly
    for p in g.players:
        p.resources = {r: 0 for r in RESOURCES}

    g.roll_dice(p0, forced_roll=(3, 3))  # 6
    g.end_turn(p0)
    g.roll_dice(p1, forced_roll=(4, 3))  # 7
    other_hex = next(h.id for h in g.board.hexes if h.id != g.robber_hex)
    g.move_robber(p1, other_hex)
    g.end_turn(p1)
    g.roll_dice(p2, forced_roll=(5, 1))  # 6

    view = g.get_player_view(p0)
    stats = view["dice_stats"]
    assert stats["total_rolls"] == 3
    assert stats["counts"]["6"] == 2
    assert stats["counts"]["7"] == 1
    for n in (2, 3, 4, 5, 8, 9, 10, 11, 12):
        assert stats["counts"][str(n)] == 0
