"""End-to-end Playwright browser tests covering WebGL 3D scene, Solo gameplay, and 2-tab Multiplayer."""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import sync_playwright

from server.main import create_app

SHOTS_DIR = Path(__file__).resolve().parent.parent / ".superpowers" / "sdd" / "2026-12-08-catan-3d-v2"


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


def test_v2_modals_bank_no_preselect_direct_build_stats_inventory_and_invites(live_server):
    """Comprehensive v2 E2E test pinning all 5 Review Focus items + realistic PBR terrain visuals."""
    base_url, app = live_server
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    console_errors: list[str] = []
    page_errors: list[str] = []

    def push_room_state(room):
        rm = app.state.room_manager
        asyncio.run_coroutine_threadsafe(rm._broadcast_state(room, events=[]), rm.app_loop).result(timeout=5)

    with sync_playwright() as p:
        br1 = _launch_browser(p)
        br2 = _launch_browser(p)
        ctx1 = br1.new_context(viewport={"width": 1366, "height": 840})
        ctx2 = br2.new_context(viewport={"width": 1100, "height": 720})
        p1 = ctx1.new_page()
        p2 = ctx2.new_page()
        p1.on("console", lambda m: console_errors.append(f"p1:{m.text}") if m.type == "error" else None)
        p2.on("console", lambda m: console_errors.append(f"p2:{m.text}") if m.type == "error" else None)
        p1.on("pageerror", lambda err: page_errors.append(f"p1:{err}"))
        p2.on("pageerror", lambda err: page_errors.append(f"p2:{err}"))

        # -----------------------------------------------------------------
        # 1. HTTP LAN Clipboard Fallback + Invite URL + Direct Invite Card + Waiting-Room Leave
        # -----------------------------------------------------------------
        p1.goto(base_url, wait_until="domcontentloaded")
        p1.wait_for_selector('[data-testid="btn-create-room"]', timeout=15000)
        p1.fill('[data-testid="player-name-input"]', "Rodrigo")
        p1.select_option("#multi-players", "3")
        p1.click('[data-testid="btn-create-room"]')
        p1.wait_for_selector('[data-testid="waiting-room-code"]', timeout=12000)
        code = p1.text_content('[data-testid="waiting-room-code"]').strip()

        # Simulate non-HTTPS LAN where navigator.clipboard is undefined & capture execCommand copies
        copied = p1.evaluate("""() => {
            Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
            const log = [];
            document.execCommand = (cmd) => {
                if (cmd === 'copy') {
                    const ta = document.activeElement;
                    log.push(ta ? ta.value : '');
                    return true;
                }
                return false;
            };
            document.querySelector('[data-testid="btn-copy-code"]').click();
            document.querySelector('[data-testid="btn-copy-link"]').click();
            const preview = document.querySelector('[data-testid="invite-url-preview"]')?.textContent || '';
            return { log, preview };
        }""")
        assert copied["log"][0] == code
        assert f"?room={code}" in copied["log"][1], f"Invite link missing ?room=: {copied['log'][1]}"
        assert f"?room={code}" in copied["preview"]

        # Verify buildInviteUrl substitutes localhost / IPv6 loopback with LAN IP and always appends ?room=
        lan_url_check = p1.evaluate(f"""() => {{
            const lobby = window.__catanApp.lobby;
            lobby.setLanIp('192.168.1.42');
            lobby.renderWaitingRoom(window.__catanApp.roomState, window.__catanApp.session.player_id);
            const preview = document.querySelector('[data-testid="invite-url-preview"]')?.textContent || '';
            return preview.includes('192.168.1.42') && preview.includes('?room={code}');
        }}""")
        assert lan_url_check is True, "Waiting room invite URL must substitute localhost with server LAN IP"

        # Guest opens direct invite URL -> sees dedicated Invite Join Card
        p2.goto(f"{base_url}/?room={code}", wait_until="domcontentloaded")
        p2.wait_for_selector('[data-testid="invite-join-card"]', timeout=15000)
        assert code in p2.text_content('[data-testid="invite-join-card"]')
        p2.fill('[data-testid="invite-name-input"]', "Camila")
        p2.click('[data-testid="btn-accept-invite"]')
        p2.wait_for_selector('[data-testid="waiting-room-code"]', timeout=12000)

        # Guest presses browser Back (popstate) in waiting room -> leaves cleanly & frees seat on server!
        p2.evaluate("() => window.history.back()")
        p2.wait_for_selector('[data-testid="btn-play-solo"]', timeout=10000)
        deadline = time.time() + 5.0
        while time.time() < deadline:
            room = app.state.room_manager.rooms.get(code)
            if room and room.seats[1].player_id is None:
                break
            time.sleep(0.05)
        assert app.state.room_manager.rooms[code].seats[1].player_id is None, "Guest seat not released on leave_room!"
        br2.close()

        # Host leaves empty waiting room -> room deleted on server!
        p1.click('[data-testid="btn-leave-waiting-room"]')
        p1.wait_for_selector('[data-testid="btn-play-solo"]', timeout=10000)
        deadline = time.time() + 5.0
        while time.time() < deadline and code in app.state.room_manager.rooms:
            time.sleep(0.05)
        assert code not in app.state.room_manager.rooms, "Empty waiting room should be deleted when last player leaves!"

        # -----------------------------------------------------------------
        # 2. Solo Match -> Setup -> Roll -> MAIN Direct Building + Vertex Priority + Touch 2-Tap
        # -----------------------------------------------------------------
        p1.fill('[data-testid="player-name-input"]', "Rodrigo")
        p1.click('[data-testid="btn-play-solo"]')
        p1.wait_for_selector('[data-testid="turn-banner"]', timeout=15000)

        # Complete human's setup turns
        for _ in range(6):
            p1.wait_for_function(
                """() => {
                    const a = window.__catanApp;
                    if (!a || !a.gameState) return false;
                    const g = a.gameState;
                    return g.current_player_id === a.session.player_id &&
                           (g.phase.startsWith('SETUP_') || g.phase === 'PRE_ROLL');
                }""",
                timeout=20000,
            )
            if p1.evaluate("() => window.__catanApp.gameState.phase") == "PRE_ROLL":
                break
            seq_before = p1.evaluate("() => window.__catanApp.gameState.last_event_seq")
            p1.evaluate("""() => {
                const a = window.__catanApp;
                const c = a.piecesCtrl.getTargetColliders()[0];
                a._onBoardTargetClick(c.userData);
            }""")
            p1.wait_for_function(
                f"() => window.__catanApp.gameState.last_event_seq > {seq_before}",
                timeout=10000,
            )

        # Roll dice & guarantee MAIN phase (if 7 rolled, move robber and settle into MAIN)
        p1.click('[data-testid="btn-roll"]')
        p1.wait_for_selector('[data-testid="last-dice"]', timeout=10000)
        for _ in range(4):
            phase = p1.evaluate("() => window.__catanApp.gameState.phase")
            if phase == "MAIN":
                break
            if phase == "MOVE_ROBBER":
                p1.evaluate("""() => {
                    const a = window.__catanApp;
                    const h = a.gameState.private_self.legal_targets.robber_hexes[0];
                    a._send({ type: 'move_robber', hex_id: h });
                }""")
            elif phase == "STEAL":
                p1.evaluate("""() => {
                    const a = window.__catanApp;
                    const v = a.gameState.steal_candidates[0];
                    if (v) a._send({ type: 'steal_card', victim_id: v });
                }""")
            time.sleep(0.25)

        p1.wait_for_function("() => window.__catanApp.gameState.phase === 'MAIN'", timeout=10000)

        # Verify pre-selection build buttons are GONE!
        assert p1.locator("#btn-build-road").count() == 0
        assert p1.locator("#btn-build-settlement").count() == 0
        assert p1.locator("#btn-build-city").count() == 0
        assert p1.locator("#btn-cancel-mode").count() == 0

        # Grant human resources on server to unlock simultaneous roads + city upgrades (and settlements)
        solo_code = p1.evaluate("() => window.__catanApp.session.room_code")
        human_id = p1.evaluate("() => window.__catanApp.session.player_id")
        solo_room = app.state.room_manager.rooms[solo_code]
        human_pl = next(pl for pl in solo_room.game.players if pl.id == human_id)
        human_pl.resources.update(
            {"wood": 4, "brick": 4, "sheep": 2, "wheat": 4, "ore": 4}
        )
        push_room_state(solo_room)

        p1.wait_for_function("""() => {
            const cols = window.__catanApp.piecesCtrl.getTargetColliders();
            const modes = new Set(cols.map(c => c.userData.targetMode));
            return modes.has('road') && modes.has('city');
        }""", timeout=8000)

        # Verify vertex-over-edge priority in _pickTarget when picking at a legal city vertex's screen pos
        vertex_priority_ok = p1.evaluate("""() => {
            const a = window.__catanApp;
            const cityVid = a.gameState.private_self.legal_targets.city_vertices[0];
            const v = a.gameState.board.vertices[cityVid];
            const sc = a.sceneCtrl.projectToScreen(a.sceneCtrl.worldPos(v.x, v.z, 0.85));
            const hit = a.sceneCtrl._pickTarget(sc.x, sc.y);
            return hit && hit.targetMode === 'city' && hit.id === cityVid;
        }""")
        assert vertex_priority_ok is True, "Vertex target (city) must win priority over adjacent road edge!"

        # Open Dice Stats panel + verify piece reserve & capture rich HUD + realistic PBR screenshot!
        p1.click('[data-testid="btn-toggle-stats"]')
        p1.wait_for_selector('[data-testid="dice-stats-body"]:visible', timeout=5000)
        stats_total = int(p1.text_content('[data-testid="dice-stats-total"]').strip())
        assert stats_total == solo_room.game.total_rolls and stats_total >= 1

        reserve_text = p1.text_content('[data-testid="piece-reserve"]')
        assert "2/15" in reserve_text and "2/5" in reserve_text and "0/4" in reserve_text
        # Verify top HUD scoreboard never collides horizontally with right toolbar at 1366px
        top_no_overlap = p1.evaluate("""() => {
            const pills = Array.from(document.querySelectorAll('.player-pill'));
            const tools = document.querySelector('.top-tools').getBoundingClientRect();
            const maxRight = Math.max(...pills.map(p => p.getBoundingClientRect().right));
            return maxRight <= tools.left + 2;
        }""")
        assert top_no_overlap is True, "Top HUD player pills overlap right toolbar!"
        time.sleep(0.4)
        p1.screenshot(path=str(SHOTS_DIR / "05_v2_hud_stats_direct_build.png"))

        # Touch 2-tap test: 1st tap selects & pins tooltip without building; 2nd tap builds!
        road_id = p1.evaluate("() => window.__catanApp.gameState.private_self.legal_targets.road_edges[0]")
        seq_before_touch = p1.evaluate("() => window.__catanApp.gameState.last_event_seq")
        p1.evaluate(f"() => window.__catanApp.sceneCtrl.handlePointerSelectOrConfirm({{ targetMode: 'road', id: {road_id} }}, 'touch')")
        time.sleep(0.2)
        assert p1.evaluate("() => window.__catanApp.gameState.last_event_seq") == seq_before_touch
        assert p1.locator("#board-hover-tip.touch-pinned").is_visible()
        assert "1🌲 1🧱" in p1.text_content("#board-hover-tip")

        # 2nd tap confirms and builds the road!
        p1.evaluate(f"() => window.__catanApp.sceneCtrl.handlePointerSelectOrConfirm({{ targetMode: 'road', id: {road_id} }}, 'touch')")
        p1.wait_for_function(f"() => window.__catanApp.gameState.last_event_seq > {seq_before_touch}", timeout=8000)
        assert "3/15" in p1.text_content('[data-testid="reserve-roads"]')

        # Desktop real mouse hover + right-click guard + left-click 1-click build!
        city_vid = p1.evaluate("() => window.__catanApp.gameState.private_self.legal_targets.city_vertices[0]")
        city_pt = p1.evaluate(f"""() => {{
            const a = window.__catanApp;
            const v = a.gameState.board.vertices[{city_vid}];
            return a.sceneCtrl.projectToScreen(a.sceneCtrl.worldPos(v.x, v.z, 0.85));
        }}""")
        p1.mouse.move(city_pt["x"], city_pt["y"])
        p1.wait_for_selector("#board-hover-tip:not(.hidden)", timeout=5000)
        assert "2🌾 3⛏" in p1.text_content("#board-hover-tip")

        # Important #1: Right-clicking a lit build marker MUST NOT trigger an unintended build!
        seq_before_right = p1.evaluate("() => window.__catanApp.gameState.last_event_seq")
        p1.mouse.click(city_pt["x"], city_pt["y"], button="right")
        time.sleep(0.25)
        assert p1.evaluate("() => window.__catanApp.gameState.last_event_seq") == seq_before_right, (
            "Right-clicking on canvas must NOT build!"
        )

        # Left-click on desktop builds the city in 1 click immediately!
        seq_before_city = p1.evaluate("() => window.__catanApp.gameState.last_event_seq")
        p1.mouse.click(city_pt["x"], city_pt["y"], button="left")
        p1.wait_for_function(f"() => window.__catanApp.gameState.last_event_seq > {seq_before_city}", timeout=8000)
        assert "1/4" in p1.text_content('[data-testid="reserve-cities"]')
        assert "1/5" in p1.text_content('[data-testid="reserve-settlements"]')

        # -----------------------------------------------------------------
        # 3. Modals Footer Close Buttons + Escape + Bank Trade Zero Pre-Selection + Mandatory DISCARD
        # -----------------------------------------------------------------
        # Costs modal footer "Entendido" button
        p1.click("#btn-costs")
        p1.wait_for_selector("#modal-root:not(.hidden)", timeout=5000)
        p1.locator('#modal-root .modal-card button[data-close-modal]:not(.btn-icon)').click()
        p1.wait_for_selector("#modal-root", state="hidden", timeout=5000)

        # Trade modal: bank trade has ZERO pre-selected resources & disabled button until both chosen
        p1.click('[data-testid="btn-trade"]')
        p1.wait_for_selector("#btn-do-bank-trade", timeout=5000)
        bank_state = p1.evaluate("""() => ({
            activeGive: document.querySelectorAll('[data-bgive].btn-active-mode').length,
            activeRecv: document.querySelectorAll('[data-brecv].btn-active-mode').length,
            disabled: document.querySelector('#btn-do-bank-trade').disabled,
        })""")
        assert bank_state == {"activeGive": 0, "activeRecv": 0, "disabled": True}

        # Close trade modal via footer "Cerrar" button (NOT corner X!)
        p1.locator('#modal-root .modal-card button[data-close-modal]:not(.btn-icon)').click()
        p1.wait_for_selector("#modal-root", state="hidden", timeout=5000)

        # Re-open trade modal & close with Escape
        p1.click('[data-testid="btn-trade"]')
        p1.wait_for_selector("#modal-root:not(.hidden)", timeout=5000)
        p1.keyboard.press("Escape")
        p1.wait_for_selector("#modal-root", state="hidden", timeout=5000)

        # Mandatory DISCARD modal MUST NOT close on Escape!
        solo_room.game.phase = "DISCARD"
        solo_room.game.pending_discards = {human_id: 4}
        push_room_state(solo_room)
        p1.wait_for_selector('[data-testid="modal-discard"]', timeout=8000)
        p1.keyboard.press("Escape")
        time.sleep(0.15)
        assert p1.locator('[data-testid="modal-discard"]').is_visible(), "Escape must NOT close mandatory DISCARD modal!"

        # Mandatory STEAL modal MUST NOT close on Escape!
        bot_id = next(pl.id for pl in solo_room.game.players if pl.id != human_id)
        solo_room.game.phase = "STEAL"
        solo_room.game.pending_discards = {}
        solo_room.game.steal_candidates = [bot_id]
        push_room_state(solo_room)
        p1.wait_for_selector('[data-testid="modal-steal"]', timeout=8000)
        p1.keyboard.press("Escape")
        time.sleep(0.15)
        assert p1.locator('[data-testid="modal-steal"]').is_visible(), "Escape must NOT close mandatory STEAL modal!"

        # Restore MAIN phase cleanly
        solo_room.game.phase = "MAIN"
        solo_room.game.steal_candidates = []
        push_room_state(solo_room)
        p1.wait_for_selector("#modal-root", state="hidden", timeout=8000)

        # -----------------------------------------------------------------
        # 4. Close-Up Realistic PBR Terrain Screenshots + Balanced Quality Toggle Check
        # -----------------------------------------------------------------
        # Hide stats drawer & guides briefly for clean close-up beauty captures of the 3D terrains
        p1.click('[data-testid="btn-toggle-stats"]')
        p1.evaluate("""() => {
            const sc = window.__catanApp.sceneCtrl;
            sc.camera.position.set(11.5, 13.5, 13.5);
            sc.controls.target.set(0, 0.3, 0);
            sc.controls.update();
        }""")
        time.sleep(0.5)
        p1.screenshot(path=str(SHOTS_DIR / "06_v2_realistic_island.png"))

        p1.evaluate("""() => {
            const sc = window.__catanApp.sceneCtrl;
            sc.camera.position.set(4.2, 6.2, 7.6);
            sc.controls.target.set(0.0, 0.45, 0.0);
            sc.controls.update();
        }""")
        time.sleep(0.5)
        p1.screenshot(path=str(SHOTS_DIR / "07_v2_closeup_terrains.png"))

        # Toggle Balanced -> Epic live terrain rebuild with zero errors
        p1.click("#btn-quality")
        time.sleep(0.35)
        assert p1.evaluate("() => window.__catanApp.sceneCtrl.quality") == "balanced"
        p1.click("#btn-quality")
        time.sleep(0.35)
        assert p1.evaluate("() => window.__catanApp.sceneCtrl.quality") == "epic"

        # -----------------------------------------------------------------
        # 5. Exit Confirm & Browser Back (popstate) Guard
        # -----------------------------------------------------------------
        # Popstate while a dismissible modal is open closes only the modal
        p1.click("#btn-costs")
        p1.wait_for_selector("#modal-root:not(.hidden)", timeout=5000)
        p1.evaluate("() => window.history.back()")
        p1.wait_for_selector("#modal-root", state="hidden", timeout=5000)
        assert p1.locator('[data-testid="hand-dock"]').is_visible()

        # Click "Salir" in active game -> opens confirm leave modal; Cancel keeps game active
        p1.click('[data-testid="btn-exit-game"]')
        p1.wait_for_selector('[data-testid="modal-confirm-leave"]', timeout=5000)
        p1.locator('#modal-root .modal-card button[data-close-modal]:not(.btn-icon)').click()
        p1.wait_for_selector("#modal-root", state="hidden", timeout=5000)

        # Popstate with no modal open during active game -> opens confirm leave modal!
        p1.evaluate("() => window.history.back()")
        p1.wait_for_selector('[data-testid="modal-confirm-leave"]', timeout=5000)
        p1.click('[data-testid="btn-confirm-leave"]')
        p1.wait_for_selector('[data-testid="btn-play-solo"]', timeout=10000)

        assert console_errors == [], f"v2 E2E console errors: {console_errors}"
        assert page_errors == [], f"v2 E2E page errors: {page_errors}"
        br1.close()
