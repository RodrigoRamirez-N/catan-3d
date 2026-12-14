from collections import Counter
from server.games.catan.engine.board import generate_board
from server.games.catan.engine.constants import RESOURCES


def test_classic_board_exact_topology_and_counts():
    b = generate_board("classic", "classic", seed=1)
    assert len(b.hexes) == 19
    assert len(b.vertices) == 54
    assert len(b.edges) == 72
    assert len(b.harbors) == 9
    assert Counter(h.terrain for h in b.hexes) == {
        "forest": 4,
        "pasture": 4,
        "fields": 4,
        "hills": 3,
        "mountains": 3,
        "desert": 1,
    }
    numbers = Counter(h.number for h in b.hexes if h.number is not None)
    assert numbers == {2: 1, 3: 2, 4: 2, 5: 2, 6: 2, 8: 2, 9: 2, 10: 2, 11: 2, 12: 1}
    assert b.hexes[b.desert_hex_id].terrain == "desert"
    assert b.hexes[b.desert_hex_id].number is None
    assert b.hexes[b.desert_hex_id].resource is None
    harbor_counts = Counter(p.kind for p in b.harbors)
    assert harbor_counts == {
        "3:1": 4,
        "wood": 1,
        "brick": 1,
        "sheep": 1,
        "wheat": 1,
        "ore": 1,
    }
    assert all(len(h.vertices) == 6 and len(h.edges) == 6 for h in b.hexes)
    assert all(2 <= len(v.adj_vertices) <= 3 for v in b.vertices)
    coastal_edges = [e for e in b.edges if len(e.hex_ids) == 1]
    assert len(coastal_edges) == 30
    for p in b.harbors:
        assert len(b.edges[p.edge_id].hex_ids) == 1
        assert b.vertices[p.v1].harbor == p.kind
        assert b.vertices[p.v2].harbor == p.kind
    # Verify vertices have unique harbor assignments (no 2 harbors share a vertex)
    harbor_vertices = [v.id for v in b.vertices if v.harbor is not None]
    assert len(harbor_vertices) == 18


def test_random_boards_never_place_adjacent_6_and_8():
    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, -1), (-1, 1)]
    for seed in range(100):
        b = generate_board("random", "random", seed=seed)
        assert len(b.hexes) == 19
        assert len(b.vertices) == 54
        assert len(b.edges) == 72
        assert len(b.harbors) == 9
        hex_by_qr = {(h.q, h.r): h for h in b.hexes}
        for h in b.hexes:
            if h.number in (6, 8):
                for dq, dr in dirs:
                    nb = hex_by_qr.get((h.q + dq, h.r + dr))
                    if nb is not None:
                        assert nb.number not in (6, 8), f"Adjacent 6/8 on seed {seed}"
        # Every non-desert hex has a valid resource and number
        for h in b.hexes:
            if h.terrain == "desert":
                assert h.resource is None and h.number is None
            else:
                assert h.resource in RESOURCES
                assert h.number in (2, 3, 4, 5, 6, 8, 9, 10, 11, 12)
