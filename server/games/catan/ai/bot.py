"""Strategic AI Bot (Casual & Tactical) and shared action dispatcher."""

from __future__ import annotations

import random
from typing import Any

from server.games.catan.engine.constants import BUILD_COSTS, NUMBER_PIPS, RESOURCES
from server.games.catan.engine.game import CatanGame
from server.games.catan.engine.longest_road import compute_player_longest_road
from server.games.catan.engine.models import ActionError


def execute_action(
    game: CatanGame, player_id: str, action: dict[str, Any]
) -> list[dict[str, Any]]:
    """Validate and execute a structured client/bot action dict against `CatanGame`."""
    seq_before = game.events[-1].seq if game.events else 0
    atype = action.get("type")

    try:
        if atype == "place_setup_settlement":
            game.place_setup_settlement(player_id, int(action["vertex_id"]))
        elif atype == "place_setup_road":
            game.place_setup_road(player_id, int(action["edge_id"]))
        elif atype == "roll_dice":
            game.roll_dice(player_id)
        elif atype == "discard_cards":
            game.discard_cards(player_id, action.get("cards", {}))
        elif atype == "move_robber":
            game.move_robber(player_id, int(action["hex_id"]))
        elif atype == "steal_card":
            game.steal_card(player_id, str(action["victim_id"]))
        elif atype == "build_road":
            game.build_road(player_id, int(action["edge_id"]))
        elif atype == "build_settlement":
            game.build_settlement(player_id, int(action["vertex_id"]))
        elif atype == "build_city":
            game.build_city(player_id, int(action["vertex_id"]))
        elif atype == "buy_dev_card":
            game.buy_dev_card(player_id)
        elif atype == "play_knight":
            game.play_knight(player_id)
        elif atype == "play_road_building":
            game.play_road_building(player_id)
        elif atype == "place_free_road":
            game.place_free_road(player_id, int(action["edge_id"]))
        elif atype == "play_year_of_plenty":
            game.play_year_of_plenty(
                player_id, str(action["res1"]), str(action["res2"])
            )
        elif atype == "play_monopoly":
            game.play_monopoly(player_id, str(action["resource"]))
        elif atype == "bank_trade":
            game.bank_trade(
                player_id,
                str(action["give_resource"]),
                str(action["receive_resource"]),
                int(action.get("count", 1)),
            )
        elif atype == "propose_trade":
            game.propose_trade(
                player_id,
                action.get("give", {}),
                action.get("want", {}),
                target_ids=action.get("target_ids"),
                expires_at=action.get("expires_at"),
                is_bot_offer=bool(action.get("is_bot_offer", False)),
            )
        elif atype == "respond_trade":
            game.respond_trade(
                player_id,
                str(action["offer_id"]),
                str(action["action"]),
                counter_give=action.get("counter_give"),
                counter_want=action.get("counter_want"),
            )
        elif atype == "confirm_trade":
            game.confirm_trade(
                player_id,
                str(action["offer_id"]),
                str(action["partner_id"]),
                use_counter=bool(action.get("use_counter", False)),
            )
        elif atype == "cancel_trade":
            game.cancel_trade(player_id, reason=str(action.get("reason", "cancelled")))
        elif atype == "end_turn":
            game.end_turn(player_id)
        else:
            raise ActionError("UNKNOWN_ACTION", f"Acción desconocida: {atype}")
    except (KeyError, TypeError, ValueError) as exc:
        raise ActionError("INVALID_PAYLOAD", "Parámetros de acción inválidos.") from exc

    return game.pop_events_since(seq_before)


class CatanBot:
    """Heuristic AI player supporting `casual` and `tactical` playstyles."""

    def __init__(self, seed: int | None = None):
        self._rng = random.Random(seed)
        # Tracks (id(game), turn_number, player_id) so a bot proposes at most 1 trade per turn
        self._trade_proposed_turn: dict[tuple[int, str], int] = {}

    # ------------------------------------------------------------------
    # Scoring Helpers
    # ------------------------------------------------------------------
    def _owned_resource_pips(self, game: CatanGame, player_id: str) -> dict[str, int]:
        pips = {r: 0 for r in RESOURCES}
        for vid, (owner, kind) in game.vertex_owners.items():
            if owner != player_id:
                continue
            mult = 2 if kind == "city" else 1
            for hid in game.board.vertices[vid].hex_ids:
                hx = game.board.hexes[hid]
                if hx.resource is not None and hx.number is not None:
                    pips[hx.resource] += NUMBER_PIPS[hx.number] * mult
        return pips

    def _score_vertex(
        self,
        game: CatanGame,
        player_id: str,
        vid: int,
        difficulty: str,
        is_setup: bool = False,
    ) -> float:
        v = game.board.vertices[vid]
        owned_pips = self._owned_resource_pips(game, player_id)
        score = 0.0
        seen_on_v: set[str] = set()

        for hid in v.hex_ids:
            hx = game.board.hexes[hid]
            if hx.resource is None or hx.number is None:
                continue
            p = NUMBER_PIPS[hx.number]
            score += p * 2.1
            if owned_pips[hx.resource] == 0 and hx.resource not in seen_on_v:
                # High bonus for filling missing resource types
                score += 4.2 if is_setup else 2.5
                if is_setup and hx.resource in ("wood", "brick", "wheat"):
                    score += 1.4
            elif hx.resource not in seen_on_v:
                score += 1.0
            seen_on_v.add(hx.resource)

        if v.harbor == "3:1":
            score += 2.2
        elif v.harbor in RESOURCES:
            score += 1.4 + owned_pips[v.harbor] * 0.45

        if difficulty == "casual":
            score += self._rng.uniform(-2.4, 2.4)
        else:
            score += self._rng.uniform(-0.15, 0.15)
        return score

    def _score_road_edge(
        self,
        game: CatanGame,
        player_id: str,
        eid: int,
        difficulty: str,
    ) -> float:
        e = game.board.edges[eid]
        score = 0.0

        # Value reaching open legal settlement vertices (1 hop or 2 hops away)
        for vid in (e.v1, e.v2):
            if game._vertex_obeys_distance_rule(vid):
                score += self._score_vertex(game, player_id, vid, "tactical") * 1.15
            else:
                for adj_v in game.board.vertices[vid].adj_vertices:
                    if game._vertex_obeys_distance_rule(adj_v):
                        score += (
                            self._score_vertex(game, player_id, adj_v, "tactical")
                            * 0.45
                        )

        # Value extending Longest Road
        sim_edges = dict(game.edge_owners)
        sim_edges[eid] = player_id
        new_len = compute_player_longest_road(
            game.board, player_id, sim_edges, game.vertex_owners
        )
        cur_len = game.players_by_id[player_id].longest_road_length
        if new_len > cur_len:
            score += 4.5
            if new_len >= 5 and (
                game.longest_road_holder != player_id
                and new_len > game.longest_road_length
            ):
                score += 16.0  # Immediate +2 VP takeover!

        if difficulty == "casual":
            score += self._rng.uniform(-3.0, 3.0)
        return score

    def _primary_goal_cost(self, game: CatanGame, player_id: str) -> dict[str, int]:
        me = game.players_by_id[player_id]
        if me.cities_left > 0 and game.legal_city_vertices(player_id):
            if me.resources["ore"] + me.resources["wheat"] >= 2 or me.settlements_left <= 1:
                return BUILD_COSTS["city"]
        if me.settlements_left > 0 and game.legal_settlement_vertices(player_id, setup=False):
            return BUILD_COSTS["settlement"]
        if me.roads_left > 0 and game.legal_road_edges(player_id):
            return BUILD_COSTS["road"]
        if game.dev_deck:
            return BUILD_COSTS["dev_card"]
        return BUILD_COSTS["city"]

    def _missing_for(self, resources: dict[str, int], cost: dict[str, int]) -> list[str]:
        missing: list[str] = []
        for r, need in cost.items():
            diff = need - resources.get(r, 0)
            if diff > 0:
                missing.extend([r] * diff)
        return missing

    def _choose_discard(self, game: CatanGame, player_id: str) -> dict[str, int]:
        me = game.players_by_id[player_id]
        to_discard = game.pending_discards[player_id]
        goal = self._primary_goal_cost(game, player_id)
        temp = dict(me.resources)
        discarded = {r: 0 for r in RESOURCES}

        for _ in range(to_discard):
            # Prefer shedding cards in excess of primary goal, highest count first
            candidates = [r for r in RESOURCES if temp[r] > 0]
            best_r = max(
                candidates,
                key=lambda r: (
                    temp[r] - goal.get(r, 0),
                    temp[r],
                    1 if r == "sheep" else 0,
                ),
            )
            temp[best_r] -= 1
            discarded[best_r] += 1

        return {r: c for r, c in discarded.items() if c > 0}

    def _choose_robber_hex(
        self, game: CatanGame, player_id: str, difficulty: str
    ) -> int:
        max_opp_vp = max(
            (game.visible_vp(p.id) for p in game.players if p.id != player_id),
            default=0,
        )
        best_hex = None
        best_score = -1e9
        for hx in game.board.hexes:
            if hx.id == game.robber_hex:
                continue
            pip = NUMBER_PIPS.get(hx.number or 0, 0)
            score = 0.0
            for vid in hx.vertices:
                owner_info = game.vertex_owners.get(vid)
                if owner_info is None:
                    continue
                owner, kind = owner_info
                weight = 2.0 if kind == "city" else 1.0
                if owner == player_id:
                    score -= pip * weight * 3.2
                else:
                    vp_mult = 1.6 if game.visible_vp(owner) >= max_opp_vp else 1.0
                    has_cards_bonus = 1.5 if game.players_by_id[owner].resource_total > 0 else 0.0
                    score += pip * weight * vp_mult + has_cards_bonus
            if difficulty == "casual":
                score += self._rng.uniform(-2.0, 2.0)
            if score > best_score:
                best_score = score
                best_hex = hx.id
        assert best_hex is not None
        return best_hex

    def _choose_steal_victim(self, game: CatanGame) -> str:
        return max(
            game.steal_candidates,
            key=lambda pid: (
                game.visible_vp(pid),
                game.players_by_id[pid].resource_total,
            ),
        )

    # ------------------------------------------------------------------
    # Trade Evaluation (Responding to Human Offers)
    # ------------------------------------------------------------------
    def choose_trade_response(
        self, game: CatanGame, player_id: str, difficulty: str = "tactical"
    ) -> dict[str, Any] | None:
        offer = game.active_trade_offer
        if offer is None or offer.proposer_id == player_id:
            return None
        if offer.target_ids is not None and player_id not in offer.target_ids:
            return None
        if player_id in offer.responses:
            return None

        me = game.players_by_id[player_id]
        # Cannot accept if we don't have what proposer wants
        if not me.has_resources(offer.want):
            return {"type": "respond_trade", "offer_id": offer.id, "action": "reject"}

        # Anti-kingmaking: refuse trading with an opponent sitting at >= 8 visible VP
        proposer_vp = game.visible_vp(offer.proposer_id)
        if proposer_vp >= 8 and difficulty == "tactical":
            return {"type": "respond_trade", "offer_id": offer.id, "action": "reject"}
        if proposer_vp >= 9:
            return {"type": "respond_trade", "offer_id": offer.id, "action": "reject"}

        # Compare distance to our best affordable/near build before vs after trade
        goal = self._primary_goal_cost(game, player_id)
        before_missing = len(self._missing_for(me.resources, goal))
        after_res = dict(me.resources)
        for r, amt in offer.want.items():
            after_res[r] -= amt
        for r, amt in offer.give.items():
            after_res[r] += amt
        after_missing = len(self._missing_for(after_res, goal))

        give_total = sum(offer.give.values())
        want_total = sum(offer.want.values())

        accept = False
        if after_missing < before_missing and give_total >= want_total:
            accept = True
        elif after_missing == 0 and before_missing > 0 and want_total <= give_total + 1:
            accept = True
        elif give_total > want_total and after_missing <= before_missing:
            accept = True
        elif difficulty == "casual" and give_total >= want_total and self._rng.random() < 0.35:
            accept = True

        return {
            "type": "respond_trade",
            "offer_id": offer.id,
            "action": "accept" if accept else "reject",
        }

    # ------------------------------------------------------------------
    # Main Decision Entrypoint
    # ------------------------------------------------------------------
    def choose_action(
        self,
        game: CatanGame,
        player_id: str,
        difficulty: str = "tactical",
        allow_human_trade: bool = True,
    ) -> dict[str, Any] | None:
        if game.phase == "GAME_OVER":
            return None

        if game.phase == "DISCARD":
            if player_id in game.pending_discards:
                return {
                    "type": "discard_cards",
                    "cards": self._choose_discard(game, player_id),
                }
            return None

        if player_id != game.current_player_id:
            # Non-active bot responds to open human trade offers
            if game.phase == "MAIN" and game.active_trade_offer is not None:
                return self.choose_trade_response(game, player_id, difficulty)
            return None

        me = game.players_by_id[player_id]

        # Setup phases
        if game.phase in ("SETUP_SETTLEMENT_1", "SETUP_SETTLEMENT_2"):
            verts = game.legal_settlement_vertices(player_id, setup=True)
            best_v = max(
                verts,
                key=lambda vid: self._score_vertex(
                    game, player_id, vid, difficulty, is_setup=True
                ),
            )
            return {"type": "place_setup_settlement", "vertex_id": best_v}

        if game.phase in ("SETUP_ROAD_1", "SETUP_ROAD_2"):
            edges = game.legal_road_edges(player_id, setup_vertex=game.last_setup_vertex)
            best_e = max(
                edges,
                key=lambda eid: self._score_road_edge(game, player_id, eid, difficulty),
            )
            return {"type": "place_setup_road", "edge_id": best_e}

        # Robber / Steal / Road Building subphases
        if game.phase == "MOVE_ROBBER":
            return {
                "type": "move_robber",
                "hex_id": self._choose_robber_hex(game, player_id, difficulty),
            }

        if game.phase == "STEAL":
            return {"type": "steal_card", "victim_id": self._choose_steal_victim(game)}

        if game.phase == "ROAD_BUILDING":
            edges = game.legal_road_edges(player_id)
            best_e = max(
                edges,
                key=lambda eid: self._score_road_edge(game, player_id, eid, difficulty),
            )
            return {"type": "place_free_road", "edge_id": best_e}

        # Pre-roll phase: consider playing Knight to unblock own strong hex or win/claim Army
        if game.phase == "PRE_ROLL":
            if self._has_playable_dev(game, me, "knight"):
                robber_hx = game.board.hexes[game.robber_hex]
                blocks_me = any(
                    game.vertex_owners.get(v, (None, None))[0] == player_id
                    for v in robber_hx.vertices
                )
                robber_pip = NUMBER_PIPS.get(robber_hx.number or 0, 0)
                claims_army = (
                    me.played_knights + 1 >= 3
                    and game.largest_army_holder != player_id
                    and me.played_knights + 1 > game.largest_army_size
                )
                if (blocks_me and robber_pip >= 3) or claims_army:
                    return {"type": "play_knight"}
            return {"type": "roll_dice"}

        # MAIN phase
        if game.phase != "MAIN":
            return None

        # If bot has an active trade offer open, evaluate responses first
        if game.active_trade_offer is not None and game.active_trade_offer.proposer_id == player_id:
            offer = game.active_trade_offer
            for pid, resp in offer.responses.items():
                if resp == "accept" and game.players_by_id[pid].has_resources(offer.want):
                    return {
                        "type": "confirm_trade",
                        "offer_id": offer.id,
                        "partner_id": pid,
                        "use_counter": False,
                    }
            # Evaluate any 1-step counteroffer immediately
            goal = self._primary_goal_cost(game, player_id)
            for pid, co in offer.counteroffers.items():
                if not me.has_resources(co.want):
                    continue
                if game.visible_vp(pid) >= 8:
                    continue
                after_res = dict(me.resources)
                for r, amt in co.want.items():
                    after_res[r] -= amt
                for r, amt in co.give.items():
                    after_res[r] += amt
                if len(self._missing_for(after_res, goal)) < len(
                    self._missing_for(me.resources, goal)
                ) and sum(co.give.values()) >= sum(co.want.values()):
                    return {
                        "type": "confirm_trade",
                        "offer_id": offer.id,
                        "partner_id": pid,
                        "use_counter": True,
                    }
            targets = offer.target_ids or [
                p.id for p in game.players if p.id != player_id
            ]
            if all(tid in offer.responses for tid in targets):
                return {"type": "cancel_trade", "reason": "all_responded"}
            # Wait for human responses (RoomManager enforces 12s bot trade timeout)
            return None

        # 1. Build City
        city_verts = game.legal_city_vertices(player_id)
        if me.cities_left > 0 and city_verts and me.has_resources(BUILD_COSTS["city"]):
            best_v = max(
                city_verts,
                key=lambda vid: sum(
                    NUMBER_PIPS.get(game.board.hexes[hid].number or 0, 0)
                    for hid in game.board.vertices[vid].hex_ids
                ),
            )
            return {"type": "build_city", "vertex_id": best_v}

        # 2. Build Settlement
        settle_verts = game.legal_settlement_vertices(player_id, setup=False)
        if (
            me.settlements_left > 0
            and settle_verts
            and me.has_resources(BUILD_COSTS["settlement"])
        ):
            best_v = max(
                settle_verts,
                key=lambda vid: self._score_vertex(game, player_id, vid, difficulty),
            )
            return {"type": "build_settlement", "vertex_id": best_v}

        # 3. Play helpful Development Cards
        dev_action = self._choose_main_dev_card(game, me)
        if dev_action is not None:
            return dev_action

        # 4. Build Road (expand toward open settlement, contest Longest Road, or spend surplus)
        road_edges = game.legal_road_edges(player_id)
        if me.roads_left > 0 and road_edges and me.has_resources(BUILD_COSTS["road"]):
            need_expansion = me.settlements_left > 0 and not settle_verts
            can_take_longest = (
                game.longest_road_holder != player_id
                and me.longest_road_length >= max(4, game.longest_road_length)
            )
            has_surplus = me.resource_total >= 6 or (
                me.resources["wood"] >= 2 and me.resources["brick"] >= 2
            )
            if need_expansion or can_take_longest or has_surplus or game.turn_number <= 12:
                best_e = max(
                    road_edges,
                    key=lambda eid: self._score_road_edge(
                        game, player_id, eid, difficulty
                    ),
                )
                return {"type": "build_road", "edge_id": best_e}

        # 5. Buy Development Card
        if game.dev_deck and me.has_resources(BUILD_COSTS["dev_card"]):
            # Buy dev card freely unless 1 card away from a city we can afford next
            if not (city_verts and me.cities_left > 0 and me.resources["ore"] >= 3):
                return {"type": "buy_dev_card"}

        # 6. Smart Maritime / Bank Trade toward immediate build or >7 safety
        bank_action = self._choose_bank_trade(game, me)
        if bank_action is not None:
            return bank_action

        # 7. Occasional 1-for-1 trade proposal to human players (once per turn max)
        if allow_human_trade:
            prop_action = self._choose_human_trade_proposal(game, me)
            if prop_action is not None:
                return prop_action

        return {"type": "end_turn"}

    def _has_playable_dev(self, game: CatanGame, me, kind: str) -> bool:
        if game.dev_card_played_this_turn:
            return False
        return any(
            c.kind == kind and c.bought_turn < game.turn_number for c in me.dev_cards
        )

    def _choose_main_dev_card(self, game: CatanGame, me) -> dict[str, Any] | None:
        if game.dev_card_played_this_turn:
            return None

        if self._has_playable_dev(game, me, "road_building"):
            if me.roads_left > 0 and game.legal_road_edges(me.id):
                return {"type": "play_road_building"}

        if self._has_playable_dev(game, me, "year_of_plenty"):
            goal = self._primary_goal_cost(game, me.id)
            missing = self._missing_for(me.resources, goal)
            picks: list[str] = []
            sim_bank = dict(game.bank)
            for r in missing:
                if sim_bank[r] > 0:
                    picks.append(r)
                    sim_bank[r] -= 1
                    if len(picks) == 2:
                        break
            for r in ("ore", "wheat", "wood", "brick", "sheep"):
                while len(picks) < 2 and sim_bank[r] > 0:
                    picks.append(r)
                    sim_bank[r] -= 1
            if len(picks) == 2:
                return {"type": "play_year_of_plenty", "res1": picks[0], "res2": picks[1]}

        if self._has_playable_dev(game, me, "monopoly"):
            # Fair public-info Monopoly heuristic: estimated cards in circulation held by others
            best_r = max(
                RESOURCES,
                key=lambda r: (19 - game.bank[r] - me.resources[r]),
            )
            if (19 - game.bank[best_r] - me.resources[best_r]) >= 2:
                return {"type": "play_monopoly", "resource": best_r}

        if self._has_playable_dev(game, me, "knight"):
            return {"type": "play_knight"}

        return None

    def _choose_bank_trade(self, game: CatanGame, me) -> dict[str, Any] | None:
        rates = game.player_maritime_rates(me.id)
        targets: list[dict[str, int]] = []
        if me.cities_left > 0 and game.legal_city_vertices(me.id):
            targets.append(BUILD_COSTS["city"])
        if me.settlements_left > 0 and game.legal_settlement_vertices(me.id, setup=False):
            targets.append(BUILD_COSTS["settlement"])
        if me.roads_left > 0 and game.legal_road_edges(me.id):
            targets.append(BUILD_COSTS["road"])
        if game.dev_deck:
            targets.append(BUILD_COSTS["dev_card"])

        for cost in targets:
            missing = self._missing_for(me.resources, cost)
            if not missing:
                continue
            need_r = missing[0]
            if game.bank[need_r] < 1:
                continue
            for give_r in RESOURCES:
                if give_r == need_r:
                    continue
                rate = rates[give_r]
                keep = cost.get(give_r, 0)
                if me.resources[give_r] >= keep + rate:
                    return {
                        "type": "bank_trade",
                        "give_resource": give_r,
                        "receive_resource": need_r,
                        "count": 1,
                    }

        # Shed cards when > 7 to avoid robber halving
        if me.resource_total > 7:
            goal = self._primary_goal_cost(game, me.id)
            missing = self._missing_for(me.resources, goal)
            for give_r in sorted(RESOURCES, key=lambda r: me.resources[r], reverse=True):
                rate = rates[give_r]
                if me.resources[give_r] >= rate:
                    preferred = [r for r in missing if r != give_r and game.bank[r] > 0]
                    fallback = [r for r in RESOURCES if r != give_r and game.bank[r] > 0]
                    pool = preferred or fallback
                    if pool:
                        return {
                            "type": "bank_trade",
                            "give_resource": give_r,
                            "receive_resource": pool[0],
                            "count": 1,
                        }
        return None

    def _choose_human_trade_proposal(self, game: CatanGame, me) -> dict[str, Any] | None:
        key = (id(game), me.id)
        if self._trade_proposed_turn.get(key) == game.turn_number:
            return None
        humans = [
            p.id
            for p in game.players
            if p.id != me.id and not p.is_bot and not p.temp_bot_takeover and p.connected and p.resource_total > 0
        ]
        if not humans:
            return None

        goal = self._primary_goal_cost(game, me.id)
        missing = self._missing_for(me.resources, goal)
        if len(missing) != 1:
            return None
        need_r = missing[0]
        # Find a surplus resource we can spare without breaking our own goal
        surplus = [
            r
            for r in RESOURCES
            if r != need_r and me.resources[r] >= goal.get(r, 0) + 1
        ]
        if not surplus:
            return None
        give_r = max(surplus, key=lambda r: me.resources[r] - goal.get(r, 0))
        self._trade_proposed_turn[key] = game.turn_number
        return {
            "type": "propose_trade",
            "give": {give_r: 1},
            "want": {need_r: 1},
            "target_ids": humans,
            "is_bot_offer": True,
        }
