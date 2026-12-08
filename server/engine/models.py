"""Core dataclasses, error type, and strict redacted player-view serializer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from server.engine.constants import (
    BUILD_COSTS,
    DEV_CARD_LABELS_ES,
    PIECE_LIMITS,
    RESOURCES,
)

if TYPE_CHECKING:
    from server.engine.game import CatanGame


class ActionError(Exception):
    """Raised whenever a player or bot attempts an illegal Catan action."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class DevCard:
    id: str
    kind: str
    name: str
    bought_turn: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "label": DEV_CARD_LABELS_ES.get(self.kind, self.kind),
            "bought_turn": self.bought_turn,
        }


@dataclass
class CounterOffer:
    player_id: str
    give: dict[str, int]
    want: dict[str, int]


@dataclass
class TradeOffer:
    id: str
    proposer_id: str
    give: dict[str, int]
    want: dict[str, int]
    target_ids: list[str] | None = None
    responses: dict[str, str] = field(default_factory=dict)
    counteroffers: dict[str, CounterOffer] = field(default_factory=dict)
    expires_at: float | None = None
    is_bot_offer: bool = False


@dataclass
class PlayerState:
    id: str
    name: str
    color: str
    color_hex: str
    color_accent: str
    is_bot: bool = False
    bot_difficulty: str = "tactical"
    resources: dict[str, int] = field(
        default_factory=lambda: {r: 0 for r in RESOURCES}
    )
    dev_cards: list[DevCard] = field(default_factory=list)
    played_knights: int = 0
    played_vp_cards: list[DevCard] = field(default_factory=list)
    settlements_left: int = PIECE_LIMITS["settlement"]
    cities_left: int = PIECE_LIMITS["city"]
    roads_left: int = PIECE_LIMITS["road"]
    longest_road_length: int = 0
    connected: bool = True
    temp_bot_takeover: bool = False

    @property
    def resource_total(self) -> int:
        return sum(self.resources.values())

    def has_resources(self, cost: dict[str, int]) -> bool:
        return all(self.resources.get(r, 0) >= amt for r, amt in cost.items())


@dataclass
class GameEvent:
    seq: int
    type: str
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"seq": self.seq, "type": self.type, "payload": self.payload}


def _serialize_trade_offer(
    game: CatanGame, viewer_id: str | None
) -> dict[str, Any] | None:
    offer = game.active_trade_offer
    if offer is None:
        return None
    proposer = game.players_by_id[offer.proposer_id]
    counters_out: dict[str, dict[str, Any]] = {}
    for pid, co in offer.counteroffers.items():
        # Counteroffer `give` = what responder gives to proposer;
        # `want` = what responder wants FROM proposer.
        # Only reveal `can_afford` to the proposer (never leak proposer's hand to responder!).
        entry: dict[str, Any] = {
            "player_id": co.player_id,
            "give": dict(co.give),
            "want": dict(co.want),
        }
        if viewer_id == offer.proposer_id:
            entry["can_afford"] = proposer.has_resources(co.want)
        counters_out[pid] = entry

    return {
        "id": offer.id,
        "proposer_id": offer.proposer_id,
        "give": dict(offer.give),
        "want": dict(offer.want),
        "target_ids": list(offer.target_ids) if offer.target_ids is not None else None,
        "responses": dict(offer.responses),
        "counteroffers": counters_out,
        "expires_at": offer.expires_at,
        "is_bot_offer": offer.is_bot_offer,
    }


def serialize_player_view(game: CatanGame, viewer_id: str | None) -> dict[str, Any]:
    """Serialize full authoritative state with strict private-hand redaction."""
    is_game_over = game.phase == "GAME_OVER"

    players_out: list[dict[str, Any]] = []
    for p in game.players:
        is_self = viewer_id is not None and p.id == viewer_id
        entry: dict[str, Any] = {
            "id": p.id,
            "name": p.name,
            "color": p.color,
            "color_hex": p.color_hex,
            "color_accent": p.color_accent,
            "is_bot": p.is_bot,
            "bot_difficulty": p.bot_difficulty,
            "connected": p.connected,
            "temp_bot_takeover": p.temp_bot_takeover,
            "resource_count": p.resource_total,
            "dev_card_count": len(p.dev_cards),
            "played_knights": p.played_knights,
            "longest_road_length": p.longest_road_length,
            "settlements_left": p.settlements_left,
            "cities_left": p.cities_left,
            "roads_left": p.roads_left,
            "visible_vp": game.visible_vp(p.id),
            "has_longest_road": game.longest_road_holder == p.id,
            "has_largest_army": game.largest_army_holder == p.id,
        }
        if is_self or is_game_over:
            entry["total_vp"] = game.total_vp(p.id)
        if is_game_over:
            entry["revealed_vp_cards"] = [
                c.to_dict() for c in p.dev_cards if c.kind == "victory_point"
            ] + [c.to_dict() for c in p.played_vp_cards]
        players_out.append(entry)

    private_self: dict[str, Any] | None = None
    if viewer_id is not None and viewer_id in game.players_by_id:
        me = game.players_by_id[viewer_id]
        is_my_turn = game.current_player_id == viewer_id and not is_game_over
        can_play_dev_now = (
            is_my_turn
            and game.phase in ("PRE_ROLL", "MAIN")
            and not game.dev_card_played_this_turn
        )
        dev_cards_out = []
        for card in me.dev_cards:
            cd = card.to_dict()
            playable = (
                can_play_dev_now
                and card.kind != "victory_point"
                and card.bought_turn < game.turn_number
            )
            if card.kind == "road_building" and playable:
                playable = (
                    me.roads_left > 0
                    and len(game.legal_road_edges(viewer_id)) > 0
                )
            cd["playable"] = playable
            dev_cards_out.append(cd)

        # Compute server-authoritative legal targets for the viewer
        legal_targets: dict[str, list[int]] = {
            "settlement_vertices": [],
            "road_edges": [],
            "city_vertices": [],
            "robber_hexes": [],
        }
        if is_my_turn:
            if game.phase in ("SETUP_SETTLEMENT_1", "SETUP_SETTLEMENT_2"):
                legal_targets["settlement_vertices"] = game.legal_settlement_vertices(
                    viewer_id, setup=True
                )
            elif game.phase in ("SETUP_ROAD_1", "SETUP_ROAD_2"):
                legal_targets["road_edges"] = game.legal_road_edges(
                    viewer_id, setup_vertex=game.last_setup_vertex
                )
            elif game.phase == "ROAD_BUILDING":
                legal_targets["road_edges"] = game.legal_road_edges(viewer_id)
            elif game.phase == "MOVE_ROBBER":
                legal_targets["robber_hexes"] = [
                    h.id for h in game.board.hexes if h.id != game.robber_hex
                ]
            elif game.phase == "MAIN":
                if me.roads_left > 0 and me.has_resources(BUILD_COSTS["road"]):
                    legal_targets["road_edges"] = game.legal_road_edges(viewer_id)
                if me.settlements_left > 0 and me.has_resources(
                    BUILD_COSTS["settlement"]
                ):
                    legal_targets["settlement_vertices"] = (
                        game.legal_settlement_vertices(viewer_id, setup=False)
                    )
                if me.cities_left > 0 and me.has_resources(BUILD_COSTS["city"]):
                    legal_targets["city_vertices"] = game.legal_city_vertices(
                        viewer_id
                    )

        private_self = {
            "player_id": me.id,
            "resources": dict(me.resources),
            "dev_cards": dev_cards_out,
            "total_vp": game.total_vp(me.id),
            "maritime_rates": game.player_maritime_rates(me.id),
            "must_discard": game.pending_discards.get(me.id, 0),
            "can_buy_dev_card": (
                is_my_turn
                and game.phase == "MAIN"
                and len(game.dev_deck) > 0
                and me.has_resources(BUILD_COSTS["dev_card"])
            ),
            "can_roll": is_my_turn and game.phase == "PRE_ROLL",
            "can_end_turn": is_my_turn and game.phase == "MAIN",
            "legal_targets": legal_targets,
        }

    return {
        "board": game.board.to_dict(),
        "phase": game.phase,
        "turn_number": game.turn_number,
        "turn_order": list(game.turn_order),
        "current_player_id": game.current_player_id,
        "last_dice": list(game.last_dice) if game.last_dice else None,
        "dice_stats": {
            "counts": {str(n): game.dice_counts.get(n, 0) for n in range(2, 13)},
            "total_rolls": game.total_rolls,
        },
        "robber_hex": game.robber_hex,
        "robber_return_phase": game.robber_return_phase,
        "free_roads_remaining": game.free_roads_remaining,
        "pending_discards": dict(game.pending_discards),
        "steal_candidates": list(game.steal_candidates),
        "bank": dict(game.bank),
        "dev_deck_remaining": len(game.dev_deck),
        "vertex_owners": {
            str(vid): {"player_id": pid, "kind": kind}
            for vid, (pid, kind) in game.vertex_owners.items()
        },
        "edge_owners": {str(eid): pid for eid, pid in game.edge_owners.items()},
        "longest_road_holder": game.longest_road_holder,
        "longest_road_length": game.longest_road_length,
        "largest_army_holder": game.largest_army_holder,
        "largest_army_size": game.largest_army_size,
        "active_trade_offer": _serialize_trade_offer(game, viewer_id),
        "winner_id": game.winner_id,
        "players": players_out,
        "private_self": private_self,
        "last_event_seq": game.events[-1].seq if game.events else 0,
    }
