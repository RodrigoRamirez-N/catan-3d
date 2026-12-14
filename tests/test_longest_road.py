from server.games.catan.engine.board import generate_board
from server.games.catan.engine.longest_road import (
    compute_player_longest_road,
    resolve_longest_road_holder,
)


def test_linear_branched_and_cycle_longest_road():
    b = generate_board("classic", "classic", seed=1)
    h0 = b.hexes[0]
    edge_owners = {eid: "p1" for eid in h0.edges}
    assert compute_player_longest_road(b, "p1", edge_owners, {}) == 6

    # Adding a tail edge off one vertex of the 6-cycle yields length 7
    v_attach = h0.vertices[0]
    extra = next(e for e in b.vertices[v_attach].edge_ids if e not in edge_owners)
    edge_owners[extra] = "p1"
    assert compute_player_longest_road(b, "p1", edge_owners, {}) == 7

    # Adding a second branch at the same vertex still cannot reuse the cycle's entry edge:
    # longest simple trail uses tail1 -> 6-cycle -> stops (length 7) or tail1 -> tail2 (2)
    other_v = b.edges[extra].v2 if b.edges[extra].v1 == v_attach else b.edges[extra].v1
    extra2 = next(e for e in b.vertices[other_v].edge_ids if e not in edge_owners)
    edge_owners[extra2] = "p1"
    assert compute_player_longest_road(b, "p1", edge_owners, {}) == 8


def test_opponent_settlement_breaks_road_continuity():
    b = generate_board("classic", "classic", seed=1)
    h0 = b.hexes[0]
    cycle_edges = h0.edges[:5]
    edge_owners = {eid: "p1" for eid in cycle_edges}
    assert compute_player_longest_road(b, "p1", edge_owners, {}) == 5

    # Shared vertex between edge[1] and edge[2] splits the 5-edge chain into 2 + 3
    e1, e2 = b.edges[cycle_edges[1]], b.edges[cycle_edges[2]]
    mid_v = (set((e1.v1, e1.v2)) & set((e2.v1, e2.v2))).pop()

    # Own settlement does NOT break road
    assert (
        compute_player_longest_road(b, "p1", edge_owners, {mid_v: ("p1", "settlement")})
        == 5
    )
    # Opponent settlement DOES break road into 2 and 3 -> max 3
    assert (
        compute_player_longest_road(b, "p1", edge_owners, {mid_v: ("p2", "settlement")})
        == 3
    )
    # Opponent city ALSO breaks road
    assert (
        compute_player_longest_road(b, "p1", edge_owners, {mid_v: ("p2", "city")}) == 3
    )


def test_longest_road_holder_tie_and_split_almanac_rules():
    assert resolve_longest_road_holder(None, {"p1": 4, "p2": 4}) == (None, 0)
    assert resolve_longest_road_holder(None, {"p1": 5, "p2": 4}) == ("p1", 5)
    # Tie does NOT take away from current holder
    assert resolve_longest_road_holder("p1", {"p1": 5, "p2": 5}) == ("p1", 5)
    # Strict overtake transfers
    assert resolve_longest_road_holder("p1", {"p1": 5, "p2": 6}) == ("p2", 6)
    # Split drops p1 below 5; tie between p2 & p3 returns card to bank!
    assert resolve_longest_road_holder("p1", {"p1": 3, "p2": 5, "p3": 5}) == (None, 0)
    # Split drops p1 below 5; single leader p2>=5 receives it
    assert resolve_longest_road_holder("p1", {"p1": 3, "p2": 5, "p3": 4}) == ("p2", 5)
    # Split drops p1 to tie with p2 (>=5); former holder p1 keeps it
    assert resolve_longest_road_holder("p1", {"p1": 5, "p2": 5, "p3": 3}) == ("p1", 5)
    # No holder yet + two players tied at 5 -> nobody gets it until unique leader
    assert resolve_longest_road_holder(None, {"p1": 5, "p2": 5}) == (None, 0)
