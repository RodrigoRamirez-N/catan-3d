"""Generalized 2..N player pairwise ELO rating calculation engine."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

DEFAULT_ELO: float = 1000.0
MIN_ELO: float = 100.0
K_NEW: float = 32.0
K_ESTABLISHED: float = 20.0
K_THRESHOLD_GAMES: int = 30

EloOutcome = Literal["win", "draw", "loss"]


@dataclass(frozen=True)
class EloEntry:
    """Input participant record for an ELO calculation."""

    user_id: int
    rating: float
    games_played: int
    rank: int


@dataclass(frozen=True)
class EloUpdate:
    """Computed ELO rating change and match outcome for a single participant."""

    user_id: int
    before: float
    after: float
    delta: float
    outcome: EloOutcome


def k_factor(games_played: int) -> float:
    """Return the K-factor for a player based on completed ranked games."""
    return K_NEW if games_played < K_THRESHOLD_GAMES else K_ESTABLISHED


def _pairwise_score(rank_i: int, rank_j: int) -> float:
    if rank_i < rank_j:
        return 1.0
    if rank_i == rank_j:
        return 0.5
    return 0.0


def _expected_score(rating_i: float, rating_j: float) -> float:
    return 1.0 / (1.0 + 10.0 ** ((rating_j - rating_i) / 400.0))


def compute_elo_updates(entries: list[EloEntry]) -> dict[int, EloUpdate]:
    """Compute pairwise ELO updates for 2..N players ordered by rank (1 = best).

    Raises ValueError if fewer than 2 entries are provided or if any user_id is duplicated.
    """
    n = len(entries)
    if n < 2:
        raise ValueError(f"At least 2 entries are required to compute ELO updates, got {n}")

    seen_ids: set[int] = set()
    for entry in entries:
        if entry.user_id in seen_ids:
            raise ValueError(f"Duplicate user_id in ELO entries: {entry.user_id}")
        seen_ids.add(entry.user_id)

    ranks = {entry.rank for entry in entries}
    all_tied = len(ranks) == 1
    min_rank = min(ranks)

    updates: dict[int, EloUpdate] = {}
    for entry in entries:
        pairwise_diff_sum = sum(
            _pairwise_score(entry.rank, other.rank)
            - _expected_score(entry.rating, other.rating)
            for other in entries
            if other.user_id != entry.user_id
        )
        raw_delta = (k_factor(entry.games_played) / (n - 1)) * pairwise_diff_sum
        before = float(entry.rating)
        after = max(MIN_ELO, before + raw_delta)
        delta = after - before

        if all_tied:
            outcome: EloOutcome = "draw"
        elif entry.rank == min_rank:
            outcome = "win"
        else:
            outcome = "loss"

        updates[entry.user_id] = EloUpdate(
            user_id=entry.user_id,
            before=before,
            after=after,
            delta=delta,
            outcome=outcome,
        )

    return updates
