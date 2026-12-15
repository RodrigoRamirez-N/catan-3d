"""Exact Longest Road solver and Catan Almanac tie/split award resolver."""

from __future__ import annotations

from server.games.catan.engine.board import Board


def compute_player_longest_road(
    board: Board,
    player_id: str,
    edge_owners: dict[int, str],
    vertex_owners: dict[int, tuple[str, str]],
) -> int:
    """Compute exact length of longest simple edge trail for `player_id`.

    Trails cannot reuse edges and cannot pass *through* a vertex occupied
    by an opponent's settlement or city (though a trail may start or end at
    such a vertex).
    """
    adj: dict[int, list[tuple[int, int]]] = {}
    player_edges = [eid for eid, owner in edge_owners.items() if owner == player_id]
    if not player_edges:
        return 0

    for eid in player_edges:
        e = board.edges[eid]
        adj.setdefault(e.v1, []).append((eid, e.v2))
        adj.setdefault(e.v2, []).append((eid, e.v1))

    blocked_vertices = {
        vid for vid, (owner, _) in vertex_owners.items() if owner != player_id
    }

    best = 0
    used_edges: set[int] = set()

    def dfs(curr_v: int, length: int) -> None:
        nonlocal best
        if length > best:
            best = length
        for eid, nxt_v in adj.get(curr_v, ()):
            if eid in used_edges:
                continue
            used_edges.add(eid)
            if nxt_v in blocked_vertices:
                # May end at an opponent building, never pass through it
                if length + 1 > best:
                    best = length + 1
            else:
                dfs(nxt_v, length + 1)
            used_edges.remove(eid)

    for start_v in adj:
        dfs(start_v, 0)

    return best


def resolve_longest_road_holder(
    current_holder: str | None,
    lengths: dict[str, int],
    min_length: int = 5,
) -> tuple[str | None, int]:
    """Apply official Catan Almanac Longest Road award transfer / split rules.

    - Minimum qualifying length is `min_length` (5).
    - If `current_holder` still qualifies (>= min_length):
      - Another player takes it ONLY if strictly longer (and uniquely longest).
      - If `current_holder` is tied for longest, `current_holder` keeps it.
      - If multiple challengers strictly beat `current_holder` and tie with each
        other, the card returns to the bank (None, 0).
    - If `current_holder` is None or dropped below `min_length`:
      - Awarded only if a single unique player leads with >= `min_length`;
        otherwise returns (None, 0).
    """
    if not lengths:
        return (None, 0)

    max_len = max(lengths.values())
    if max_len < min_length:
        return (None, 0)

    leaders = [pid for pid, length in lengths.items() if length == max_len]

    if current_holder is not None and lengths.get(current_holder, 0) >= min_length:
        if current_holder in leaders:
            return (current_holder, max_len)
        # Current holder was strictly surpassed
        if len(leaders) == 1:
            return (leaders[0], max_len)
        return (None, 0)

    # No current holder or previous holder dropped below min_length
    if len(leaders) == 1:
        return (leaders[0], max_len)
    return (None, 0)
