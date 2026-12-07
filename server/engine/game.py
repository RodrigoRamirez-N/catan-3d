"""Authoritative Base Catan (3-4 players) rules engine and state machine."""

from __future__ import annotations

import random
from typing import Any

from server.engine.board import Board, generate_board
from server.engine.constants import (
    BANK_INITIAL_PER_RESOURCE,
    BUILD_COSTS,
    DEV_CARD_LABELS_ES,
    DEV_DECK_COUNTS,
    PIECE_LIMITS,
    PLAYER_COLORS,
    RESOURCES,
    VP_CARD_NAMES,
)
from server.engine.longest_road import (
    compute_player_longest_road,
    resolve_longest_road_holder,
)
from server.engine.models import (
    ActionError,
    DevCard,
    GameEvent,
    PlayerState,
    TradeOffer,
    serialize_player_view,
)


class CatanGame:
    """Complete deterministic state machine enforcing official Base Catan rules."""

    def __init__(
        self,
        players: list[dict[str, Any]],
        board_mode: str = "classic",
        harbor_mode: str = "classic",
        seed: int | None = None,
    ):
        if not (3 <= len(players) <= 4):
            raise ValueError("Base Catan requires 3 or 4 players")

        self.seed = seed
        self.rng = random.Random(seed)
        board_seed = self.rng.randint(0, 2**31 - 1)
        self.board: Board = generate_board(
            board_mode=board_mode, harbor_mode=harbor_mode, seed=board_seed
        )
        self.board_mode = board_mode
        self.harbor_mode = harbor_mode

        self.players: list[PlayerState] = []
        self.players_by_id: dict[str, PlayerState] = {}
        for idx, p_cfg in enumerate(players):
            color_spec = PLAYER_COLORS[idx]
            ps = PlayerState(
                id=p_cfg["id"],
                name=p_cfg["name"],
                color=color_spec["id"],
                color_hex=color_spec["hex"],
                color_accent=color_spec["accent"],
                is_bot=bool(p_cfg.get("is_bot", False)),
                bot_difficulty=p_cfg.get("bot_difficulty", "tactical"),
                connected=bool(p_cfg.get("connected", True)),
                temp_bot_takeover=bool(p_cfg.get("temp_bot_takeover", False)),
            )
            self.players.append(ps)
            self.players_by_id[ps.id] = ps

        self.turn_order: list[str] = [p.id for p in self.players]
        self.rng.shuffle(self.turn_order)
        self.turn_index: int = 0
        self.turn_number: int = 0
        self.phase: str = "SETUP_SETTLEMENT_1"
        self.last_setup_vertex: int | None = None

        self.bank: dict[str, int] = {r: BANK_INITIAL_PER_RESOURCE for r in RESOURCES}
        self.dev_deck: list[DevCard] = self._build_dev_deck()

        # vertex_id -> (player_id, "settlement" | "city")
        self.vertex_owners: dict[int, tuple[str, str]] = {}
        # edge_id -> player_id
        self.edge_owners: dict[int, str] = {}

        self.robber_hex: int = self.board.desert_hex_id
        self.robber_return_phase: str = "MAIN"
        self.pending_discards: dict[str, int] = {}
        self.steal_candidates: list[str] = []

        self.last_dice: tuple[int, int] | None = None
        self.dev_card_played_this_turn: bool = False
        self.free_roads_remaining: int = 0

        self.longest_road_holder: str | None = None
        self.longest_road_length: int = 0
        self.largest_army_holder: str | None = None
        self.largest_army_size: int = 0

        self.active_trade_offer: TradeOffer | None = None
        self._trade_counter: int = 0
        self.winner_id: str | None = None

        self._event_seq: int = 0
        self.events: list[GameEvent] = []
        self._emit(
            "game_started",
            {
                "turn_order": list(self.turn_order),
                "board_mode": board_mode,
                "harbor_mode": harbor_mode,
            },
        )

    def _build_dev_deck(self) -> list[DevCard]:
        deck: list[DevCard] = []
        cid = 0
        for kind, count in DEV_DECK_COUNTS.items():
            for i in range(count):
                cid += 1
                name = (
                    VP_CARD_NAMES[i]
                    if kind == "victory_point"
                    else DEV_CARD_LABELS_ES[kind]
                )
                deck.append(
                    DevCard(id=f"dev_{cid}", kind=kind, name=name, bought_turn=-1)
                )
        self.rng.shuffle(deck)
        return deck

    @property
    def current_player_id(self) -> str:
        return self.turn_order[self.turn_index]

    def _emit(self, event_type: str, payload: dict[str, Any]) -> GameEvent:
        self._event_seq += 1
        ev = GameEvent(seq=self._event_seq, type=event_type, payload=payload)
        self.events.append(ev)
        return ev

    def pop_events_since(self, seq: int) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self.events if e.seq > seq]

    def get_player_view(self, viewer_id: str | None) -> dict[str, Any]:
        return serialize_player_view(self, viewer_id)

    def visible_vp(self, player_id: str) -> int:
        vp = 0
        for owner, kind in self.vertex_owners.values():
            if owner == player_id:
                vp += 2 if kind == "city" else 1
        if self.longest_road_holder == player_id:
            vp += 2
        if self.largest_army_holder == player_id:
            vp += 2
        return vp

    def total_vp(self, player_id: str) -> int:
        p = self.players_by_id[player_id]
        vp_cards = sum(1 for c in p.dev_cards if c.kind == "victory_point") + len(
            p.played_vp_cards
        )
        return self.visible_vp(player_id) + vp_cards

    def _require_turn(self, player_id: str, allowed_phases: tuple[str, ...]) -> PlayerState:
        if self.phase == "GAME_OVER":
            raise ActionError("GAME_OVER", "La partida ya terminó.")
        if player_id not in self.players_by_id:
            raise ActionError("UNKNOWN_PLAYER", "Jugador desconocido.")
        if self.phase not in allowed_phases:
            raise ActionError(
                "INVALID_PHASE",
                f"Acción no permitida en la fase actual ({self.phase}).",
            )
        if player_id != self.current_player_id:
            raise ActionError("NOT_YOUR_TURN", "No es tu turno.")
        return self.players_by_id[player_id]

    def _pay_cost(self, player: PlayerState, cost: dict[str, int]) -> None:
        if not player.has_resources(cost):
            raise ActionError("INSUFFICIENT_RESOURCES", "No tienes recursos suficientes.")
        for res, amt in cost.items():
            player.resources[res] -= amt
            self.bank[res] += amt
        self._invalidate_trade_if_unaffordable()

    def _invalidate_trade_if_unaffordable(self) -> None:
        if self.active_trade_offer is None:
            return
        proposer = self.players_by_id[self.active_trade_offer.proposer_id]
        if not proposer.has_resources(self.active_trade_offer.give):
            offer_id = self.active_trade_offer.id
            self.active_trade_offer = None
            self._emit(
                "trade_cancelled",
                {"offer_id": offer_id, "reason": "resources_spent"},
            )

    def _recompute_longest_road(self) -> None:
        lengths: dict[str, int] = {}
        for p in self.players:
            length = compute_player_longest_road(
                self.board, p.id, self.edge_owners, self.vertex_owners
            )
            p.longest_road_length = length
            lengths[p.id] = length

        old_holder = self.longest_road_holder
        new_holder, new_len = resolve_longest_road_holder(old_holder, lengths)
        self.longest_road_holder = new_holder
        self.longest_road_length = new_len
        if new_holder != old_holder:
            self._emit(
                "award_changed",
                {
                    "award": "longest_road",
                    "previous_holder": old_holder,
                    "new_holder": new_holder,
                    "length": new_len,
                },
            )

    def _check_active_victory(self) -> bool:
        """Victory can ONLY happen on the active player's own turn."""
        if self.phase == "GAME_OVER" or self.phase.startswith("SETUP_"):
            return False
        pid = self.current_player_id
        if self.total_vp(pid) >= 10:
            self.winner_id = pid
            self.phase = "GAME_OVER"
            self.active_trade_offer = None
            # Reveal VP cards across all players for final summary
            revealed = {
                p.id: [c.to_dict() for c in p.dev_cards if c.kind == "victory_point"]
                for p in self.players
            }
            self._emit(
                "game_won",
                {
                    "winner_id": pid,
                    "total_vp": self.total_vp(pid),
                    "revealed_vp_cards": revealed,
                },
            )
            return True
        return False

    # ------------------------------------------------------------------
    # Legal Placement Queries
    # ------------------------------------------------------------------
    def _vertex_obeys_distance_rule(self, vertex_id: int) -> bool:
        if vertex_id in self.vertex_owners:
            return False
        v = self.board.vertices[vertex_id]
        return all(adj not in self.vertex_owners for adj in v.adj_vertices)

    def legal_settlement_vertices(self, player_id: str, setup: bool = False) -> list[int]:
        legal: list[int] = []
        for v in self.board.vertices:
            if not self._vertex_obeys_distance_rule(v.id):
                continue
            if setup:
                legal.append(v.id)
            else:
                if any(self.edge_owners.get(eid) == player_id for eid in v.edge_ids):
                    legal.append(v.id)
        return legal

    def legal_road_edges(
        self, player_id: str, setup_vertex: int | None = None
    ) -> list[int]:
        if setup_vertex is not None:
            v = self.board.vertices[setup_vertex]
            return [eid for eid in v.edge_ids if eid not in self.edge_owners]

        legal: list[int] = []
        for e in self.board.edges:
            if e.id in self.edge_owners:
                continue
            can_connect = False
            for vid in (e.v1, e.v2):
                owner_info = self.vertex_owners.get(vid)
                if owner_info is not None:
                    if owner_info[0] == player_id:
                        can_connect = True
                        break
                    # Blocked by opponent settlement/city
                    continue
                if any(
                    self.edge_owners.get(other_eid) == player_id
                    for other_eid in self.board.vertices[vid].edge_ids
                ):
                    can_connect = True
                    break
            if can_connect:
                legal.append(e.id)
        return legal

    def legal_city_vertices(self, player_id: str) -> list[int]:
        return [
            vid
            for vid, (owner, kind) in self.vertex_owners.items()
            if owner == player_id and kind == "settlement"
        ]

    def player_maritime_rates(self, player_id: str) -> dict[str, int]:
        rates = {r: 4 for r in RESOURCES}
        has_generic = False
        for vid, (owner, _) in self.vertex_owners.items():
            if owner != player_id:
                continue
            harbor = self.board.vertices[vid].harbor
            if harbor == "3:1":
                has_generic = True
            elif harbor in rates:
                rates[harbor] = 2
        if has_generic:
            for r in RESOURCES:
                rates[r] = min(rates[r], 3)
        return rates

    # ------------------------------------------------------------------
    # Setup Phase (Snake Order 1 -> N -> N -> 1)
    # ------------------------------------------------------------------
    def place_setup_settlement(self, player_id: str, vertex_id: int) -> None:
        player = self._require_turn(
            player_id, ("SETUP_SETTLEMENT_1", "SETUP_SETTLEMENT_2")
        )
        if not (0 <= vertex_id < len(self.board.vertices)):
            raise ActionError("INVALID_VERTEX", "Vértice fuera de rango.")
        if vertex_id not in self.legal_settlement_vertices(player_id, setup=True):
            raise ActionError(
                "ILLEGAL_SETTLEMENT",
                "No puedes construir ahí (regla de distancia).",
            )
        self.vertex_owners[vertex_id] = (player_id, "settlement")
        player.settlements_left -= 1
        self.last_setup_vertex = vertex_id
        self._emit(
            "settlement_built",
            {"player_id": player_id, "vertex_id": vertex_id, "setup": True},
        )

        if self.phase == "SETUP_SETTLEMENT_2":
            payouts: list[dict[str, Any]] = []
            for hid in self.board.vertices[vertex_id].hex_ids:
                hx = self.board.hexes[hid]
                if hx.resource is not None and self.bank[hx.resource] > 0:
                    self.bank[hx.resource] -= 1
                    player.resources[hx.resource] += 1
                    payouts.append(
                        {
                            "hex_id": hid,
                            "vertex_id": vertex_id,
                            "player_id": player_id,
                            "resource": hx.resource,
                            "amount": 1,
                        }
                    )
            if payouts:
                self._emit(
                    "resources_produced",
                    {"roll": None, "setup": True, "payouts": payouts},
                )
            self.phase = "SETUP_ROAD_2"
        else:
            self.phase = "SETUP_ROAD_1"

    def place_setup_road(self, player_id: str, edge_id: int) -> None:
        player = self._require_turn(player_id, ("SETUP_ROAD_1", "SETUP_ROAD_2"))
        if self.last_setup_vertex is None:
            raise ActionError("INVALID_STATE", "Falta el poblado inicial.")
        if edge_id not in self.legal_road_edges(
            player_id, setup_vertex=self.last_setup_vertex
        ):
            raise ActionError(
                "ILLEGAL_ROAD",
                "El camino inicial debe tocar tu poblado recién colocado.",
            )
        self.edge_owners[edge_id] = player_id
        player.roads_left -= 1
        self.last_setup_vertex = None
        self._emit(
            "road_built",
            {"player_id": player_id, "edge_id": edge_id, "setup": True},
        )
        self._recompute_longest_road()

        n = len(self.turn_order)
        if self.phase == "SETUP_ROAD_1":
            if self.turn_index < n - 1:
                self.turn_index += 1
                self.phase = "SETUP_SETTLEMENT_1"
            else:
                # Same last player starts Round 2 in reverse!
                self.phase = "SETUP_SETTLEMENT_2"
        else:
            if self.turn_index > 0:
                self.turn_index -= 1
                self.phase = "SETUP_SETTLEMENT_2"
            else:
                # Setup complete -> Turn 1 begins for turn_order[0]
                self.turn_number = 1
                self.phase = "PRE_ROLL"
                self.dev_card_played_this_turn = False

    # ------------------------------------------------------------------
    # Dice Roll & Resource Production (with Official Bank Shortage Rule)
    # ------------------------------------------------------------------
    def roll_dice(
        self, player_id: str, forced_roll: tuple[int, int] | None = None
    ) -> tuple[int, int]:
        self._require_turn(player_id, ("PRE_ROLL",))
        if forced_roll is not None:
            d1, d2 = forced_roll
            if not (1 <= d1 <= 6 and 1 <= d2 <= 6):
                raise ActionError("INVALID_DICE", "Dados fuera de rango.")
        else:
            d1 = self.rng.randint(1, 6)
            d2 = self.rng.randint(1, 6)

        total = d1 + d2
        self.last_dice = (d1, d2)
        self._emit(
            "dice_rolled",
            {"player_id": player_id, "d1": d1, "d2": d2, "total": total},
        )

        if total == 7:
            self.robber_return_phase = "MAIN"
            self.pending_discards = {
                p.id: p.resource_total // 2
                for p in self.players
                if p.resource_total > 7
            }
            if self.pending_discards:
                self.phase = "DISCARD"
                self._emit(
                    "discard_required",
                    {"pending": dict(self.pending_discards)},
                )
            else:
                self.phase = "MOVE_ROBBER"
            return (d1, d2)

        # Compute resource demands per resource type across all matching unblocked hexes
        demands_by_res: dict[str, list[dict[str, Any]]] = {r: [] for r in RESOURCES}
        totals_by_res_player: dict[str, dict[str, int]] = {r: {} for r in RESOURCES}

        for hx in self.board.hexes:
            if hx.number != total or hx.id == self.robber_hex or hx.resource is None:
                continue
            for vid in hx.vertices:
                owner_info = self.vertex_owners.get(vid)
                if owner_info is None:
                    continue
                owner_id, kind = owner_info
                amt = 2 if kind == "city" else 1
                demands_by_res[hx.resource].append(
                    {
                        "hex_id": hx.id,
                        "vertex_id": vid,
                        "player_id": owner_id,
                        "resource": hx.resource,
                        "amount": amt,
                    }
                )
                totals_by_res_player[hx.resource][owner_id] = (
                    totals_by_res_player[hx.resource].get(owner_id, 0) + amt
                )

        payouts: list[dict[str, Any]] = []
        shortages: list[str] = []

        for res in RESOURCES:
            entries = demands_by_res[res]
            if not entries:
                continue
            player_totals = totals_by_res_player[res]
            total_needed = sum(player_totals.values())
            available = self.bank[res]

            if available >= total_needed:
                for entry in entries:
                    self.bank[res] -= entry["amount"]
                    self.players_by_id[entry["player_id"]].resources[res] += entry[
                        "amount"
                    ]
                    payouts.append(entry)
            elif len(player_totals) == 1 and available > 0:
                # Official Almanac rule: single player owed gets whatever remains
                remaining = available
                for entry in entries:
                    if remaining <= 0:
                        break
                    give_amt = min(entry["amount"], remaining)
                    self.bank[res] -= give_amt
                    self.players_by_id[entry["player_id"]].resources[res] += give_amt
                    remaining -= give_amt
                    payouts.append({**entry, "amount": give_amt})
            else:
                shortages.append(res)

        if payouts or shortages:
            self._emit(
                "resources_produced",
                {
                    "roll": total,
                    "setup": False,
                    "payouts": payouts,
                    "shortages": shortages,
                },
            )

        self.phase = "MAIN"
        return (d1, d2)

    # ------------------------------------------------------------------
    # Building Actions & Turn End
    # ------------------------------------------------------------------
    def build_road(self, player_id: str, edge_id: int) -> None:
        player = self._require_turn(player_id, ("MAIN",))
        if player.roads_left <= 0:
            raise ActionError("NO_PIECES", "No te quedan caminos disponibles.")
        if not (0 <= edge_id < len(self.board.edges)):
            raise ActionError("INVALID_EDGE", "Arista fuera de rango.")
        if edge_id not in self.legal_road_edges(player_id):
            raise ActionError("ILLEGAL_ROAD", "No puedes construir un camino ahí.")
        self._pay_cost(player, BUILD_COSTS["road"])
        self.edge_owners[edge_id] = player_id
        player.roads_left -= 1
        self._emit(
            "road_built",
            {"player_id": player_id, "edge_id": edge_id, "setup": False},
        )
        self._recompute_longest_road()
        self._check_active_victory()

    def build_settlement(self, player_id: str, vertex_id: int) -> None:
        player = self._require_turn(player_id, ("MAIN",))
        if player.settlements_left <= 0:
            raise ActionError("NO_PIECES", "No te quedan poblados disponibles.")
        if not (0 <= vertex_id < len(self.board.vertices)):
            raise ActionError("INVALID_VERTEX", "Vértice fuera de rango.")
        if vertex_id not in self.legal_settlement_vertices(player_id, setup=False):
            raise ActionError(
                "ILLEGAL_SETTLEMENT",
                "Debes conectar con tu camino y respetar la regla de distancia.",
            )
        self._pay_cost(player, BUILD_COSTS["settlement"])
        self.vertex_owners[vertex_id] = (player_id, "settlement")
        player.settlements_left -= 1
        self._emit(
            "settlement_built",
            {"player_id": player_id, "vertex_id": vertex_id, "setup": False},
        )
        # Building a settlement can split an opponent's Longest Road!
        self._recompute_longest_road()
        self._check_active_victory()

    def build_city(self, player_id: str, vertex_id: int) -> None:
        player = self._require_turn(player_id, ("MAIN",))
        if player.cities_left <= 0:
            raise ActionError("NO_PIECES", "No te quedan ciudades disponibles.")
        if vertex_id not in self.legal_city_vertices(player_id):
            raise ActionError(
                "ILLEGAL_CITY", "Solo puedes mejorar uno de tus poblados existentes."
            )
        self._pay_cost(player, BUILD_COSTS["city"])
        self.vertex_owners[vertex_id] = (player_id, "city")
        player.cities_left -= 1
        player.settlements_left += 1
        self._emit(
            "city_built",
            {"player_id": player_id, "vertex_id": vertex_id},
        )
        self._check_active_victory()

    def buy_dev_card(self, player_id: str) -> DevCard:
        player = self._require_turn(player_id, ("MAIN",))
        if not self.dev_deck:
            raise ActionError("EMPTY_DECK", "No quedan cartas de desarrollo en el mazo.")
        self._pay_cost(player, BUILD_COSTS["dev_card"])
        card = self.dev_deck.pop()
        card.bought_turn = self.turn_number
        player.dev_cards.append(card)
        self._emit(
            "dev_card_bought",
            {"player_id": player_id, "deck_remaining": len(self.dev_deck)},
        )
        # Buying a Victory Point card CAN immediately win the game on the same turn!
        self._check_active_victory()
        return card

    def end_turn(self, player_id: str) -> None:
        self._require_turn(player_id, ("MAIN",))
        if self.active_trade_offer is not None:
            offer_id = self.active_trade_offer.id
            self.active_trade_offer = None
            self._emit("trade_cancelled", {"offer_id": offer_id, "reason": "turn_ended"})
        self.turn_index = (self.turn_index + 1) % len(self.turn_order)
        self.turn_number += 1
        self.phase = "PRE_ROLL"
        self.dev_card_played_this_turn = False
        self.free_roads_remaining = 0
        self._emit(
            "turn_changed",
            {
                "player_id": self.current_player_id,
                "turn_number": self.turn_number,
            },
        )
        # Official Almanac: if next player reached >=10 VP off-turn (e.g. via Longest Road split),
        # they win immediately upon the start of their own turn!
        self._check_active_victory()
