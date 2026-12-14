"""Tests for the generalized 2..N player ELO calculation engine."""

import pytest

from server.core.elo import (
    DEFAULT_ELO,
    K_ESTABLISHED,
    K_NEW,
    K_THRESHOLD_GAMES,
    MIN_ELO,
    EloEntry,
    compute_elo_updates,
    k_factor,
)


def test_elo_1v1_equal_ratings_win_and_draw():
    res = compute_elo_updates([
        EloEntry(user_id=1, rating=1000.0, games_played=0, rank=1),
        EloEntry(user_id=2, rating=1000.0, games_played=0, rank=2),
    ])
    assert res[1].delta == pytest.approx(16.0, abs=1e-6)
    assert res[2].delta == pytest.approx(-16.0, abs=1e-6)
    assert res[1].before == 1000.0 and res[1].after == pytest.approx(1016.0, abs=1e-6)
    assert res[2].before == 1000.0 and res[2].after == pytest.approx(984.0, abs=1e-6)
    assert res[1].outcome == "win" and res[2].outcome == "loss"

    draw = compute_elo_updates([
        EloEntry(user_id=1, rating=1200.0, games_played=5, rank=1),
        EloEntry(user_id=2, rating=1000.0, games_played=5, rank=1),
    ])
    assert draw[1].delta < 0 and draw[2].delta > 0
    assert draw[1].delta + draw[2].delta == pytest.approx(0.0, abs=1e-6)
    assert draw[1].outcome == "draw" and draw[2].outcome == "draw"


def test_elo_4_player_pairwise_ordering_ties_k_factor_and_floor():
    res = compute_elo_updates([
        EloEntry(user_id=1, rating=1000.0, games_played=0, rank=1),
        EloEntry(user_id=2, rating=1000.0, games_played=0, rank=2),
        EloEntry(user_id=3, rating=1000.0, games_played=0, rank=2),
        EloEntry(user_id=4, rating=1000.0, games_played=0, rank=4),
    ])
    assert res[1].delta == pytest.approx(16.0, abs=1e-6)
    assert res[2].delta == pytest.approx(0.0, abs=1e-6)
    assert res[3].delta == pytest.approx(0.0, abs=1e-6)
    assert res[4].delta == pytest.approx(-16.0, abs=1e-6)
    assert sum(u.delta for u in res.values()) == pytest.approx(0.0, abs=1e-6)
    assert res[1].outcome == "win"
    assert res[2].outcome == "loss"
    assert res[3].outcome == "loss"
    assert res[4].outcome == "loss"

    # K drops to 20 at >= 30 games, and rating never drops below MIN_ELO (100.0)
    low = compute_elo_updates([
        EloEntry(user_id=10, rating=1000.0, games_played=30, rank=1),
        EloEntry(user_id=11, rating=105.0, games_played=0, rank=2),
    ])
    assert low[10].delta < 10.0  # K=20 against much weaker opponent
    assert low[11].after >= MIN_ELO


def test_elo_floor_clamps_after_and_delta():
    res = compute_elo_updates([
        EloEntry(user_id=1, rating=105.0, games_played=0, rank=1),
        EloEntry(user_id=2, rating=105.0, games_played=0, rank=2),
    ])
    assert res[1].delta == pytest.approx(16.0, abs=1e-6)
    assert res[2].after == MIN_ELO
    assert res[2].delta == pytest.approx(MIN_ELO - 105.0, abs=1e-6)


def test_elo_constants_and_k_factor_threshold():
    assert DEFAULT_ELO == 1000.0
    assert MIN_ELO == 100.0
    assert K_NEW == 32.0
    assert K_ESTABLISHED == 20.0
    assert K_THRESHOLD_GAMES == 30

    assert k_factor(0) == K_NEW
    assert k_factor(29) == K_NEW
    assert k_factor(30) == K_ESTABLISHED
    assert k_factor(150) == K_ESTABLISHED


def test_elo_validation_errors():
    with pytest.raises(ValueError):
        compute_elo_updates([])

    with pytest.raises(ValueError):
        compute_elo_updates([EloEntry(user_id=1, rating=1000.0, games_played=0, rank=1)])

    with pytest.raises(ValueError):
        compute_elo_updates([
            EloEntry(user_id=1, rating=1000.0, games_played=0, rank=1),
            EloEntry(user_id=1, rating=1000.0, games_played=0, rank=2),
        ])


def test_elo_multiplayer_all_draw_and_shared_first_outcomes():
    all_draw = compute_elo_updates([
        EloEntry(user_id=1, rating=1000.0, games_played=10, rank=1),
        EloEntry(user_id=2, rating=1000.0, games_played=10, rank=1),
        EloEntry(user_id=3, rating=1000.0, games_played=10, rank=1),
    ])
    assert all(u.outcome == "draw" for u in all_draw.values())
    assert all(u.delta == pytest.approx(0.0, abs=1e-6) for u in all_draw.values())

    shared_win = compute_elo_updates([
        EloEntry(user_id=1, rating=1000.0, games_played=0, rank=1),
        EloEntry(user_id=2, rating=1000.0, games_played=0, rank=1),
        EloEntry(user_id=3, rating=1000.0, games_played=0, rank=3),
    ])
    assert shared_win[1].outcome == "win"
    assert shared_win[2].outcome == "win"
    assert shared_win[3].outcome == "loss"
    assert shared_win[1].delta == pytest.approx(8.0, abs=1e-6)
    assert shared_win[2].delta == pytest.approx(8.0, abs=1e-6)
    assert shared_win[3].delta == pytest.approx(-16.0, abs=1e-6)
