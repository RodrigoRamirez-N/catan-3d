"""Deterministic radius-2 pointy-top Catan board topology generator."""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass

from server.games.catan.engine.constants import (
    AXIAL_DIRECTIONS,
    CLASSIC_BOARD_HEXES,
    HARBOR_COASTAL_EDGE_INDICES,
    HARBOR_SPECS,
    INNER_RING_AXIAL,
    OUTER_RING_AXIAL,
    SPIRAL_NUMBER_TOKENS,
    TERRAIN_COUNTS,
    TERRAIN_TO_RESOURCE,
)

HEX_RADIUS = 1.0
SQRT3 = math.sqrt(3.0)


@dataclass
class HexTile:
    id: int
    q: int
    r: int
    x: float
    z: float
    terrain: str
    resource: str | None
    number: int | None
    vertices: list[int]
    edges: list[int]


@dataclass
class Vertex:
    id: int
    x: float
    z: float
    hex_ids: list[int]
    edge_ids: list[int]
    adj_vertices: list[int]
    harbor: str | None = None


@dataclass
class Edge:
    id: int
    v1: int
    v2: int
    hex_ids: list[int]
    x: float
    z: float
    angle: float


@dataclass
class Harbor:
    id: int
    kind: str
    v1: int
    v2: int
    edge_id: int
    x: float
    z: float
    angle: float


@dataclass
class Board:
    hexes: list[HexTile]
    vertices: list[Vertex]
    edges: list[Edge]
    harbors: list[Harbor]
    desert_hex_id: int

    def to_dict(self) -> dict:
        return {
            "hexes": [asdict(h) for h in self.hexes],
            "vertices": [asdict(v) for v in self.vertices],
            "edges": [asdict(e) for e in self.edges],
            "harbors": [asdict(p) for p in self.harbors],
            "desert_hex_id": self.desert_hex_id,
        }


def _axial_to_xz(q: int, r: int) -> tuple[float, float]:
    x = HEX_RADIUS * SQRT3 * (q + r / 2.0)
    z = HEX_RADIUS * 1.5 * r
    return (round(x, 6), round(z, 6))


def _hex_corner_xz(cx: float, cz: float, corner_idx: int) -> tuple[float, float]:
    # Pointy-top hex corners starting at -30 deg (-pi/6) going clockwise/ccw
    angle_rad = math.radians(60 * corner_idx - 30)
    return (
        round(cx + HEX_RADIUS * math.cos(angle_rad), 6),
        round(cz + HEX_RADIUS * math.sin(angle_rad), 6),
    )


def _has_adjacent_red_numbers(numbers_by_qr: dict[tuple[int, int], int | None]) -> bool:
    for (q, r), num in numbers_by_qr.items():
        if num in (6, 8):
            for dq, dr in AXIAL_DIRECTIONS:
                if numbers_by_qr.get((q + dq, r + dr)) in (6, 8):
                    return True
    return False


def _assign_random_terrains_and_numbers(
    rng: random.Random,
) -> list[tuple[int, int, str, int | None]]:
    coords = [(q, r) for q, r, _, _ in CLASSIC_BOARD_HEXES]
    terrains: list[str] = []
    for terrain, count in TERRAIN_COUNTS.items():
        terrains.extend([terrain] * count)
    rng.shuffle(terrains)
    terrain_by_qr = {qr: t for qr, t in zip(coords, terrains)}

    # Assign numbers in rotated official A-R spiral order, retrying rotation / safe swap if 6/8 touch
    start_corner = rng.randrange(6)
    numbers_by_qr: dict[tuple[int, int], int | None] = {}
    for attempt in range(6):
        rot = (start_corner + attempt) % 6
        outer_rot = OUTER_RING_AXIAL[rot * 2 :] + OUTER_RING_AXIAL[: rot * 2]
        inner_rot = INNER_RING_AXIAL[rot:] + INNER_RING_AXIAL[:rot]
        spiral = outer_rot + inner_rot + ((0, 0),)
        candidate: dict[tuple[int, int], int | None] = {}
        tok_idx = 0
        for qr in spiral:
            if terrain_by_qr[qr] == "desert":
                candidate[qr] = None
            else:
                candidate[qr] = SPIRAL_NUMBER_TOKENS[tok_idx]
                tok_idx += 1
        if not _has_adjacent_red_numbers(candidate):
            numbers_by_qr = candidate
            break
    else:
        # Fallback: start from spiral candidate and swap conflicting 6/8 with safe non-red hex
        numbers_by_qr = candidate
        for _ in range(50):
            if not _has_adjacent_red_numbers(numbers_by_qr):
                break
            bad_qr = None
            for (q, r), num in numbers_by_qr.items():
                if num in (6, 8):
                    if any(
                        numbers_by_qr.get((q + dq, r + dr)) in (6, 8)
                        for dq, dr in AXIAL_DIRECTIONS
                    ):
                        bad_qr = (q, r)
                        break
            if bad_qr is None:
                break
            non_red = [
                qr
                for qr, num in numbers_by_qr.items()
                if num is not None and num not in (6, 8)
            ]
            rng.shuffle(non_red)
            swapped = False
            for target_qr in non_red:
                # Check if placing red at target_qr (with bad_qr becoming non-red) avoids red neighbors
                tq, tr = target_qr
                if all(
                    (tq + dq, tr + dr) == bad_qr
                    or numbers_by_qr.get((tq + dq, tr + dr)) not in (6, 8)
                    for dq, dr in AXIAL_DIRECTIONS
                ):
                    numbers_by_qr[bad_qr], numbers_by_qr[target_qr] = (
                        numbers_by_qr[target_qr],
                        numbers_by_qr[bad_qr],
                    )
                    swapped = True
                    break
            if not swapped:
                # Random permutation fallback if local swap got stuck
                keys = [qr for qr, num in numbers_by_qr.items() if num is not None]
                vals = [numbers_by_qr[qr] for qr in keys]
                rng.shuffle(vals)
                for qr, val in zip(keys, vals):
                    numbers_by_qr[qr] = val

    return [
        (q, r, terrain_by_qr[(q, r)], numbers_by_qr[(q, r)])
        for q, r in coords
    ]


def _order_coastal_edges_perimeter(
    edges: list[Edge], vertices: list[Vertex]
) -> list[int]:
    coastal = [e for e in edges if len(e.hex_ids) == 1]
    adj_by_v: dict[int, list[int]] = {}
    for e in coastal:
        adj_by_v.setdefault(e.v1, []).append(e.id)
        adj_by_v.setdefault(e.v2, []).append(e.id)

    # Start deterministically from the topmost-left coastal edge (angle closest to -2*pi/3)
    start_edge = min(
        coastal,
        key=lambda e: (round(math.atan2(e.z, e.x), 6), e.id),
    )
    ordered = [start_edge.id]
    visited = {start_edge.id}

    # Pick walking direction that advances strictly in increasing atan2 (clockwise in screen XZ)
    v_a, v_b = vertices[start_edge.v1], vertices[start_edge.v2]
    cross = v_a.x * v_b.z - v_a.z * v_b.x
    curr_v = start_edge.v2 if cross >= 0 else start_edge.v1

    while len(ordered) < len(coastal):
        next_candidates = [eid for eid in adj_by_v[curr_v] if eid not in visited]
        if not next_candidates:
            break
        nxt_id = next_candidates[0]
        ordered.append(nxt_id)
        visited.add(nxt_id)
        nxt = edges[nxt_id]
        curr_v = nxt.v2 if nxt.v1 == curr_v else nxt.v1

    return ordered


def generate_board(
    board_mode: str = "classic",
    harbor_mode: str = "classic",
    seed: int | None = None,
) -> Board:
    """Generate a canonical 19-hex, 54-vertex, 72-edge, 9-harbor Catan board."""
    rng = random.Random(seed)

    if board_mode == "random":
        hex_specs = _assign_random_terrains_and_numbers(rng)
    elif board_mode == "classic":
        hex_specs = list(CLASSIC_BOARD_HEXES)
    else:
        raise ValueError(f"Unsupported board_mode: {board_mode}")

    vertex_key_to_id: dict[tuple[int, int], int] = {}
    vertices: list[Vertex] = []
    edge_key_to_id: dict[tuple[int, int], int] = {}
    edges: list[Edge] = []
    hexes: list[HexTile] = []
    desert_hex_id = -1

    for h_id, (q, r, terrain, number) in enumerate(hex_specs):
        cx, cz = _axial_to_xz(q, r)
        h_vids: list[int] = []
        for corner in range(6):
            vx, vz = _hex_corner_xz(cx, cz, corner)
            v_key = (round(vx * 1000), round(vz * 1000))
            if v_key not in vertex_key_to_id:
                vid = len(vertices)
                vertex_key_to_id[v_key] = vid
                vertices.append(
                    Vertex(
                        id=vid,
                        x=vx,
                        z=vz,
                        hex_ids=[],
                        edge_ids=[],
                        adj_vertices=[],
                        harbor=None,
                    )
                )
            vid = vertex_key_to_id[v_key]
            h_vids.append(vid)
            if h_id not in vertices[vid].hex_ids:
                vertices[vid].hex_ids.append(h_id)

        h_eids: list[int] = []
        for i in range(6):
            v1 = h_vids[i]
            v2 = h_vids[(i + 1) % 6]
            e_key = (min(v1, v2), max(v1, v2))
            if e_key not in edge_key_to_id:
                eid = len(edges)
                edge_key_to_id[e_key] = eid
                p1, p2 = vertices[e_key[0]], vertices[e_key[1]]
                mx = round((p1.x + p2.x) / 2.0, 6)
                mz = round((p1.z + p2.z) / 2.0, 6)
                angle = round(math.atan2(p2.z - p1.z, p2.x - p1.x), 6)
                edges.append(
                    Edge(
                        id=eid,
                        v1=e_key[0],
                        v2=e_key[1],
                        hex_ids=[],
                        x=mx,
                        z=mz,
                        angle=angle,
                    )
                )
                vertices[e_key[0]].edge_ids.append(eid)
                vertices[e_key[1]].edge_ids.append(eid)
                vertices[e_key[0]].adj_vertices.append(e_key[1])
                vertices[e_key[1]].adj_vertices.append(e_key[0])
            eid = edge_key_to_id[e_key]
            h_eids.append(eid)
            if h_id not in edges[eid].hex_ids:
                edges[eid].hex_ids.append(h_id)

        if terrain == "desert":
            desert_hex_id = h_id

        hexes.append(
            HexTile(
                id=h_id,
                q=q,
                r=r,
                x=cx,
                z=cz,
                terrain=terrain,
                resource=TERRAIN_TO_RESOURCE[terrain],
                number=number,
                vertices=h_vids,
                edges=h_eids,
            )
        )

    # Place 9 harbors evenly around the 30-edge coastal perimeter
    coastal_order = _order_coastal_edges_perimeter(edges, vertices)
    harbor_kinds = list(HARBOR_SPECS)
    if harbor_mode == "random":
        rng.shuffle(harbor_kinds)
    elif harbor_mode != "classic":
        raise ValueError(f"Unsupported harbor_mode: {harbor_mode}")

    harbors: list[Harbor] = []
    for p_id, (edge_pos, kind) in enumerate(
        zip(HARBOR_COASTAL_EDGE_INDICES, harbor_kinds)
    ):
        eid = coastal_order[edge_pos]
        edge = edges[eid]
        owner_hex = hexes[edge.hex_ids[0]]
        nx = edge.x - owner_hex.x
        nz = edge.z - owner_hex.z
        norm = math.hypot(nx, nz) or 1.0
        nx /= norm
        nz /= norm
        px = round(edge.x + nx * 0.72, 6)
        pz = round(edge.z + nz * 0.72, 6)
        angle = round(math.atan2(nz, nx), 6)
        harbors.append(
            Harbor(
                id=p_id,
                kind=kind,
                v1=edge.v1,
                v2=edge.v2,
                edge_id=eid,
                x=px,
                z=pz,
                angle=angle,
            )
        )
        vertices[edge.v1].harbor = kind
        vertices[edge.v2].harbor = kind

    return Board(
        hexes=hexes,
        vertices=vertices,
        edges=edges,
        harbors=harbors,
        desert_hex_id=desert_hex_id,
    )
