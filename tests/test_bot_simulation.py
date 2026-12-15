from server.games.catan.ai.bot import CatanBot, execute_action
from server.games.catan.engine.constants import RESOURCES
from server.games.catan.engine.game import CatanGame


def test_20_full_bot_games_reach_10_vp_without_deadlock():
    bot = CatanBot()
    for seed in range(20):
        n_players = 3 if seed % 2 == 0 else 4
        players = [
            {
                "id": f"b{i}",
                "name": f"Bot {i}",
                "is_bot": True,
                "bot_difficulty": "casual" if (seed % 3 == 0 and i == 0) else "tactical",
            }
            for i in range(n_players)
        ]
        g = CatanGame(players, board_mode="random", harbor_mode="random", seed=seed)
        steps = 0
        while g.phase != "GAME_OVER" and steps < 4000:
            if g.phase == "DISCARD":
                for pid in list(g.pending_discards.keys()):
                    diff = g.players_by_id[pid].bot_difficulty
                    action = bot.choose_action(
                        g, pid, difficulty=diff, allow_human_trade=False
                    )
                    assert action is not None
                    execute_action(g, pid, action)
                    steps += 1
            else:
                pid = g.current_player_id
                diff = g.players_by_id[pid].bot_difficulty
                action = bot.choose_action(
                    g, pid, difficulty=diff, allow_human_trade=False
                )
                assert action is not None, f"Bot returned None in phase {g.phase}"
                execute_action(g, pid, action)
                steps += 1
        assert g.phase == "GAME_OVER", f"Seed {seed} stalled after {steps} steps (phase={g.phase})"
        assert g.winner_id is not None
        assert g.total_vp(g.winner_id) >= 10


def test_bot_rejects_kingmaking_trade_for_9vp_human_and_accepts_good_early_trade():
    bot = CatanBot()
    players = [
        {"id": "h0", "name": "Humano", "is_bot": False},
        {"id": "b1", "name": "Bot 1", "is_bot": True, "bot_difficulty": "tactical"},
        {"id": "b2", "name": "Bot 2", "is_bot": True, "bot_difficulty": "tactical"},
    ]
    g = CatanGame(players, board_mode="classic", harbor_mode="classic", seed=99)
    # Complete setup with bot heuristics
    while g.phase.startswith("SETUP_"):
        pid = g.current_player_id
        execute_action(g, pid, bot.choose_action(g, pid, allow_human_trade=False))

    # Advance to human's turn
    while g.current_player_id != "h0":
        pid = g.current_player_id
        if g.phase == "DISCARD":
            for dpid in list(g.pending_discards.keys()):
                execute_action(g, dpid, bot.choose_action(g, dpid, allow_human_trade=False))
        else:
            execute_action(g, pid, bot.choose_action(g, pid, allow_human_trade=False))
    g.roll_dice("h0", forced_roll=(2, 3))

    # Early game (2 VP human): Bot b1 has surplus brick and needs wheat for a city/settlement
    g.players_by_id["h0"].resources = {"wood": 0, "brick": 0, "sheep": 0, "wheat": 2, "ore": 0}
    g.players_by_id["b1"].resources = {"wood": 0, "brick": 3, "sheep": 0, "wheat": 0, "ore": 3}
    offer = g.propose_trade("h0", {"wheat": 2}, {"brick": 1}, target_ids=["b1"])
    resp = bot.choose_trade_response(g, "b1", difficulty="tactical")
    assert resp is not None and resp["action"] == "accept"
    g.cancel_trade("h0")

    # Late game: put human at 9 visible VP -> bot MUST reject even an attractive trade!
    g.vertex_owners.clear()
    placed = []
    for v in g.board.vertices:
        if all(v.id not in g.board.vertices[pv].adj_vertices for pv in placed):
            g.vertex_owners[v.id] = ("h0", "city" if len(placed) < 4 else "settlement")
            placed.append(v.id)
            if len(placed) == 5:
                break
    assert g.visible_vp("h0") == 9
    g.propose_trade("h0", {"wheat": 2}, {"brick": 1}, target_ids=["b1"])
    resp_late = bot.choose_trade_response(g, "b1", difficulty="tactical")
    assert resp_late is not None and resp_late["action"] == "reject"
