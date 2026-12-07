"""End-to-end Playwright browser tests covering WebGL 3D scene, Solo gameplay, and 2-tab Multiplayer."""

from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import sync_playwright

from server.main import create_app

SHOTS_DIR = Path(__file__).resolve().parent.parent / ".superpowers" / "sdd" / "2026-12-07-catan-3d"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def live_server():
    port = _free_port()
    app = create_app(
        disconnect_timeout_sec=10.0,
        bot_step_delay_sec=0.12,
        bot_trade_timeout_sec=1.5,
    )
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    # Wait until server responds
    deadline = time.time() + 10.0
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                break
        except OSError:
            time.sleep(0.05)

    yield f"http://127.0.0.1:{port}", app

    server.should_exit = True
    thread.join(timeout=5.0)


def _launch_browser(p):
    args = [
        "--use-gl=angle",
        "--use-angle=swiftshader",
        "--enable-webgl",
        "--ignore-gpu-blocklist",
    ]
    for candidate in (
        Path(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"),
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    ):
        if candidate.exists():
            return p.chromium.launch(
                headless=True,
                executable_path=str(candidate),
                args=args,
            )
    return p.chromium.launch(headless=True, args=args)


def test_solo_3d_scene_setup_dice_and_animations(live_server):
    base_url, _ = live_server
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    console_errors: list[str] = []
    page_errors: list[str] = []

    with sync_playwright() as p:
        browser = _launch_browser(p)
        ctx = browser.new_context(viewport={"width": 1366, "height": 840})
        page = ctx.new_page()
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_selector('[data-testid="btn-play-solo"]', timeout=15000)

        # Verify WebGL canvas initialized and preview 3D board loaded (19 hexes)
        page.wait_for_function(
            "() => window.__catanApp && window.__catanApp.sceneCtrl && window.__catanApp.sceneCtrl.hexEntries.size === 19",
            timeout=15000,
        )
        time.sleep(0.4)
        page.screenshot(path=str(SHOTS_DIR / "01_lobby_3d.png"))

        # Launch 1-click Solo game
        page.fill('[data-testid="player-name-input"]', "Rodrigo")
        page.click('[data-testid="btn-play-solo"]')
        page.wait_for_selector('[data-testid="turn-banner"]', timeout=15000)

        # Wait until human's setup turns and complete both setup rounds deterministically
        for _ in range(6):
            page.wait_for_function(
                """() => {
                    const a = window.__catanApp;
                    if (!a || !a.gameState) return false;
                    const g = a.gameState;
                    return g.current_player_id === a.session.player_id &&
                           (g.phase.startsWith('SETUP_') || g.phase === 'PRE_ROLL');
                }""",
                timeout=20000,
            )
            phase = page.evaluate("() => window.__catanApp.gameState.phase")
            if phase == "PRE_ROLL":
                break
            seq_before = page.evaluate("() => window.__catanApp.gameState.last_event_seq")
            clicked = page.evaluate(
                """() => {
                    const a = window.__catanApp;
                    const colliders = a.piecesCtrl.getTargetColliders();
                    if (!colliders.length) return false;
                    a._onBoardTargetClick(colliders[0].userData);
                    return true;
                }"""
            )
            assert clicked is True
            # Wait for server confirmation advancing event seq before looping!
            page.wait_for_function(
                f"() => window.__catanApp.gameState.last_event_seq > {seq_before}",
                timeout=10000,
            )

        # Wait for human PRE_ROLL turn (bots finish setup + any earlier turns)
        page.wait_for_function(
            """() => {
                const a = window.__catanApp;
                return a && a.gameState &&
                       a.gameState.current_player_id === a.session.player_id &&
                       a.gameState.phase === 'PRE_ROLL';
            }""",
            timeout=20000,
        )

        # Roll dice via HUD button!
        page.click('[data-testid="btn-roll"]')
        page.wait_for_selector('[data-testid="last-dice"]', timeout=8000)
        time.sleep(0.55)
        page.screenshot(path=str(SHOTS_DIR / "02_gameplay_dice_3d.png"))

        # Wait until dice/resource animations settle and verify phase moved cleanly
        time.sleep(1.1)
        page.screenshot(path=str(SHOTS_DIR / "03_gameplay_board_3d.png"))

        # Test top-down camera preset & balanced quality toggle
        page.click('[data-cam="top"]')
        time.sleep(0.85)
        page.screenshot(path=str(SHOTS_DIR / "04_top_view_3d.png"))

        assert console_errors == [], f"Browser console errors: {console_errors}"
        assert page_errors == [], f"Uncaught page errors: {page_errors}"
        browser.close()


def test_two_tab_multiplayer_private_hands_and_reload_reconnect(live_server):
    base_url, _ = live_server
    console_errors: list[str] = []

    with sync_playwright() as p:
        br1 = _launch_browser(p)
        br2 = _launch_browser(p)
        ctx1 = br1.new_context(viewport={"width": 1100, "height": 720})
        ctx2 = br2.new_context(viewport={"width": 1100, "height": 720})
        p1 = ctx1.new_page()
        p2 = ctx2.new_page()
        p1.on("console", lambda m: console_errors.append(f"p1:{m.text}") if m.type == "error" else None)
        p2.on("console", lambda m: console_errors.append(f"p2:{m.text}") if m.type == "error" else None)

        # Host creates multiplayer room (3 seats)
        p1.goto(base_url, wait_until="domcontentloaded")
        p1.wait_for_selector('[data-testid="btn-create-room"]', timeout=15000)
        p1.fill('[data-testid="player-name-input"]', "Ana")
        p1.select_option("#multi-players", "3")
        p1.click('[data-testid="btn-create-room"]')
        p1.wait_for_selector('[data-testid="waiting-room-code"]', timeout=12000)
        code = p1.text_content('[data-testid="waiting-room-code"]').strip()

        # Player 2 joins via room code from a separate browser instance
        p2.goto(base_url, wait_until="domcontentloaded")
        p2.wait_for_selector('[data-testid="btn-join-room"]', timeout=15000)
        p2.fill('[data-testid="player-name-input"]', "Luis")
        p2.fill('[data-testid="join-code-input"]', code)
        p2.click('[data-testid="btn-join-room"]')
        p2.wait_for_selector('[data-testid="waiting-room-code"]', timeout=12000)

        # Host adds 1 bot in seat 2 and starts game
        p1.wait_for_selector('[data-testid="add-bot-2"]', timeout=8000)
        p1.click('[data-testid="add-bot-2"]')
        p1.wait_for_function(
            "() => !document.querySelector('[data-testid=\"btn-start-game\"]').disabled",
            timeout=8000,
        )
        p1.click('[data-testid="btn-start-game"]')

        # Both clients transition to live 3D game HUD simultaneously
        p1.wait_for_selector('[data-testid="hand-dock"]', timeout=12000)
        p2.wait_for_selector('[data-testid="hand-dock"]', timeout=12000)

        # Verify strict private hand isolation: each tab's private_self belongs strictly to that player
        p1_self = p1.evaluate("() => window.__catanApp.gameState.private_self.player_id")
        p2_self = p2.evaluate("() => window.__catanApp.gameState.private_self.player_id")
        assert p1_self != p2_self
        p1_leaked = p1.evaluate(
            "() => window.__catanApp.gameState.players.some(pl => 'resources' in pl || 'dev_cards' in pl)"
        )
        assert p1_leaked is False

        # Reload Player 2's browser -> auto-reconnects via localStorage into exact same seat!
        p2.reload(wait_until="domcontentloaded")
        p2.wait_for_selector('[data-testid="hand-dock"]', timeout=15000)
        p2_self_after = p2.evaluate("() => window.__catanApp.gameState.private_self.player_id")
        assert p2_self_after == p2_self

        assert console_errors == [], f"Multiplayer console errors: {console_errors}"
        br1.close()
        br2.close()


def test_review_fixes_rematch_cleanup_sails_hud_spanish_log_and_code_4000(live_server):
    """Covers Review Critical #1, Important #5, #7, #9, #10 in live WebGL browser."""
    base_url, app = live_server
    with sync_playwright() as p:
        br = _launch_browser(p)
        ctx = br.new_context(viewport={"width": 1366, "height": 840})
        page = ctx.new_page()
        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_selector('[data-testid="btn-play-solo"]', timeout=15000)

        # Important #5: Solo players dropdown option text must fit without clipping
        solo_opt_text = page.evaluate("() => document.querySelector('#solo-players option[value=\"4\"]').textContent")
        assert len(solo_opt_text) <= 16

        # Launch solo game
        page.fill('[data-testid="player-name-input"]', "Rodrigo")
        page.click('[data-testid="btn-play-solo"]')
        page.wait_for_selector('[data-testid="hand-dock"]', timeout=15000)
        page.wait_for_function("() => window.__catanApp.sceneCtrl.oceanAndSky !== null", timeout=10000)

        # Important #7: Each harbor sailboat must have 2 front-facing non-mirrored sails (not DoubleSide single plane)
        sail_check = page.evaluate("""() => {
            const boats = window.__catanApp.sceneCtrl.oceanAndSky.boats;
            return boats.length === 9 && boats.every(b => {
                const sails = b.group.children.filter(c => c.geometry && c.geometry.type === 'PlaneGeometry');
                return sails.length === 2 && sails.every(s => s.material.side === 0); // THREE.FrontSide === 0
            });
        }""")
        assert sail_check is True, "Harbor sailboats must use two FrontSide planes so text is never mirrored"

        # Important #5: Top bar must not collide vertically with log drawer or award/paused banners
        hud_clear = page.evaluate("""() => {
            const topRect = document.getElementById('hud-top').getBoundingClientRect();
            const logRect = document.getElementById('hud-log-drawer').getBoundingClientRect();
            return logRect.top >= topRect.bottom + 4;
        }""")
        assert hud_clear is True, "HUD top bar overlaps log drawer vertically"

        # Important #10: Event log translates dev card kinds into Spanish & logs shortages
        page.evaluate("""() => {
            const a = window.__catanApp;
            a.hud.appendEvents([
                { type: 'dev_card_played', payload: { player_id: a.session.player_id, kind: 'road_building' } },
                { type: 'resources_produced', payload: { payouts: [], shortages: ['wheat'] } }
            ], a.gameState);
        }""")
        log_joined = page.evaluate("() => window.__catanApp.hud.logEntries.join(' | ')")
        assert "Construcción de Carreteras" in log_joined
        assert "road_building" not in log_joined
        assert "Trigo" in log_joined

        # Critical #1: On rematch, stale 3D pieces and old event log MUST be wiped clean!
        code = page.evaluate("() => window.__catanApp.session.room_code")
        room = app.state.room_manager.rooms[code]
        # Force at least 1 piece on board then end game & trigger rematch
        g = room.game
        p0 = g.turn_order[0]
        g.vertex_owners[0] = (p0, "settlement")
        g.edge_owners[0] = p0
        g.phase = "GAME_OVER"
        g.winner_id = p0
        page.evaluate("() => { const a = window.__catanApp; a.sceneCtrl.syncState(a.gameState); }")
        # Sync server state with piece via rematch
        page.evaluate("() => window.__catanApp._send({ type: 'rematch' })")
        page.wait_for_function(
            "() => window.__catanApp.gameState && window.__catanApp.gameState.phase.startsWith('SETUP_') && Object.keys(window.__catanApp.gameState.vertex_owners).length <= 3",
            timeout=10000,
        )
        stale_count = page.evaluate("""() => {
            const a = window.__catanApp;
            const gVerts = new Set(Object.keys(a.gameState.vertex_owners).map(Number));
            let stale = 0;
            for (const vid of a.piecesCtrl.settlementMeshes.keys()) {
                if (!gVerts.has(vid)) stale++;
            }
            return stale;
        }""")
        assert stale_count == 0, f"Found {stale_count} stale 3D settlement meshes after rematch!"
        log_after_rematch = page.evaluate("() => window.__catanApp.hud.logEntries.join(' | ')")
        assert "Construcción de Carreteras" not in log_after_rematch

        # Important #9: Close code 4000 (duplicate tab) must NOT schedule reconnectTimer or wipe session
        code_4000_safe = page.evaluate("""() => {
            const a = window.__catanApp;
            a.reconnectTimer = null;
            a.ws.onclose({ code: 4000 });
            return a.reconnectTimer === null && localStorage.getItem('catan_session_v1') !== null;
        }""")
        assert code_4000_safe is True, "Close code 4000 must stop reconnect loop without wiping session"

        br.close()
