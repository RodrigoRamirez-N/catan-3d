"""Official Base Catan (3-4 player) constants, costs, limits, and board data."""

from __future__ import annotations

RESOURCES: tuple[str, ...] = ("wood", "brick", "sheep", "wheat", "ore")

RESOURCE_LABELS_ES: dict[str, str] = {
    "wood": "Madera",
    "brick": "Ladrillo",
    "sheep": "Lana",
    "wheat": "Trigo",
    "ore": "Mineral",
}

TERRAIN_LABELS_ES: dict[str, str] = {
    "forest": "Bosque",
    "hills": "Colinas",
    "pasture": "Pastos",
    "fields": "Campos",
    "mountains": "Montañas",
    "desert": "Desierto",
}

TERRAIN_TO_RESOURCE: dict[str, str | None] = {
    "forest": "wood",
    "hills": "brick",
    "pasture": "sheep",
    "fields": "wheat",
    "mountains": "ore",
    "desert": None,
}

TERRAIN_COUNTS: dict[str, int] = {
    "forest": 4,
    "pasture": 4,
    "fields": 4,
    "hills": 3,
    "mountains": 3,
    "desert": 1,
}

BUILD_COSTS: dict[str, dict[str, int]] = {
    "road": {"wood": 1, "brick": 1},
    "settlement": {"wood": 1, "brick": 1, "sheep": 1, "wheat": 1},
    "city": {"wheat": 2, "ore": 3},
    "dev_card": {"sheep": 1, "wheat": 1, "ore": 1},
}

PIECE_LIMITS: dict[str, int] = {
    "settlement": 5,
    "city": 4,
    "road": 15,
}

BANK_INITIAL_PER_RESOURCE: int = 19

DEV_DECK_COUNTS: dict[str, int] = {
    "knight": 14,
    "victory_point": 5,
    "road_building": 2,
    "year_of_plenty": 2,
    "monopoly": 2,
}

DEV_CARD_LABELS_ES: dict[str, str] = {
    "knight": "Caballero",
    "victory_point": "Punto de Victoria",
    "road_building": "Construcción de Carreteras",
    "year_of_plenty": "Año de Abundancia",
    "monopoly": "Monopolio",
}

VP_CARD_NAMES: tuple[str, ...] = (
    "Biblioteca",
    "Mercado",
    "Gran Salón",
    "Capilla",
    "Universidad",
)

PLAYER_COLORS: tuple[dict[str, str], ...] = (
    {"id": "red", "label": "Rojo Carmesí", "hex": "#d63b3b", "accent": "#ff8f7a"},
    {"id": "blue", "label": "Azul Zafiro", "hex": "#2d74da", "accent": "#85c2ff"},
    {"id": "white", "label": "Marfil Perla", "hex": "#ebe4d6", "accent": "#ffffff"},
    {"id": "orange", "label": "Ámbar Real", "hex": "#e8871e", "accent": "#ffd07b"},
)

NUMBER_PIPS: dict[int, int] = {
    2: 1,
    3: 2,
    4: 3,
    5: 4,
    6: 5,
    8: 5,
    9: 4,
    10: 3,
    11: 2,
    12: 1,
}

# Official A-R spiral number token sequence (18 tokens, skipping desert)
SPIRAL_NUMBER_TOKENS: tuple[int, ...] = (
    5, 2, 6, 3, 8, 10, 9, 12, 11, 4, 8, 10, 9, 4, 5, 6, 3, 11
)

# Axial directions for pointy-top hex neighbors
AXIAL_DIRECTIONS: tuple[tuple[int, int], ...] = (
    (1, 0),
    (1, -1),
    (0, -1),
    (-1, 0),
    (-1, 1),
    (0, 1),
)

# Outer 12-ring in counter-clockwise order, inner 6-ring, then center (0, 0)
OUTER_RING_AXIAL: tuple[tuple[int, int], ...] = (
    (0, -2),
    (1, -2),
    (2, -2),
    (2, -1),
    (2, 0),
    (1, 1),
    (0, 2),
    (-1, 2),
    (-2, 2),
    (-2, 1),
    (-2, 0),
    (-1, -1),
)

INNER_RING_AXIAL: tuple[tuple[int, int], ...] = (
    (0, -1),
    (1, -1),
    (1, 0),
    (0, 1),
    (-1, 1),
    (-1, 0),
)

SPIRAL_AXIAL_ORDER: tuple[tuple[int, int], ...] = (
    OUTER_RING_AXIAL + INNER_RING_AXIAL + ((0, 0),)
)

# Official Base Catan beginner board: (q, r, terrain, number)
CLASSIC_BOARD_HEXES: tuple[tuple[int, int, str, int | None], ...] = (
    # r = -2
    (0, -2, "mountains", 10),
    (1, -2, "pasture", 2),
    (2, -2, "forest", 9),
    # r = -1
    (-1, -1, "fields", 12),
    (0, -1, "hills", 6),
    (1, -1, "pasture", 4),
    (2, -1, "hills", 10),
    # r = 0
    (-2, 0, "fields", 9),
    (-1, 0, "forest", 11),
    (0, 0, "desert", None),
    (1, 0, "forest", 3),
    (2, 0, "mountains", 8),
    # r = 1
    (-2, 1, "forest", 8),
    (-1, 1, "mountains", 3),
    (0, 1, "fields", 4),
    (1, 1, "pasture", 5),
    # r = 2
    (-2, 2, "hills", 5),
    (-1, 2, "fields", 6),
    (0, 2, "pasture", 11),
)

# 9 Official harbor kinds in perimeter order (4 generic 3:1 + 5 specialized 2:1)
HARBOR_SPECS: tuple[str, ...] = (
    "3:1",
    "wheat",
    "ore",
    "3:1",
    "sheep",
    "3:1",
    "3:1",
    "brick",
    "wood",
)

# Evenly spaced coastal edge indices around the 30-edge perimeter (gaps: 3,4,3,3,4,3,3,4,3)
HARBOR_COASTAL_EDGE_INDICES: tuple[int, ...] = (0, 3, 7, 10, 13, 17, 20, 23, 27)
