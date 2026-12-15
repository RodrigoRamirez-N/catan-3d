"""End-to-end Playwright browser tests covering the multi-game platform, WebGL lifecycle, live lobbies, ELO, and invites."""

from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import Page, sync_playwright

from server.main import create_app


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def live_server(tmp_path_factory: pytest.TempPathFactory):
    port = _free_port()
    db_path = tmp_path_factory.mktemp("e2e") / "platform_e2e.db"
    app = create_app(
        db_path=db_path,
        disconnect_timeout_sec=10.0,
        bot_step_delay_sec=0.12,
        bot_trade_timeout_sec=1.5,
    )
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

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


def _attach_error_listeners(
    page: Page,
    tag: str,
    console_errors: list[str],
    page_errors: list[str],
) -> None:
    page.on(
        "console",
        lambda msg: console_errors.append(f"{tag}:{msg.text}") if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: page_errors.append(f"{tag}:{err}"))


def _submit_register(page: Page, username: str, display_name: str, password: str) -> None:
    page.wait_for_selector('[data-testid="tab-register"]', timeout=15000)
    page.click('[data-testid="tab-register"]')
    page.wait_for_selector('[data-testid="auth-display-name"]', timeout=5000)
    page.fill('[data-testid="auth-username"]', username)
    page.fill('[data-testid="auth-display-name"]', display_name)
    page.fill('[data-testid="auth-password"]', password)
    page.click('[data-testid="btn-auth-submit"]')


def _register_user(
    page: Page,
    base_url: str,
    username: str,
    display_name: str,
    password: str = "secret123",
) -> None:
    page.goto(base_url, wait_until="domcontentloaded")
    _submit_register(page, username, display_name, password)
    page.wait_for_selector('[data-testid="game-card-catan"]', timeout=15000)


def _verify_catan_webgl_rendered(page: Page) -> None:
    page.wait_for_selector("#catan-canvas", timeout=15000)
    page.wait_for_function(
        """() => {
            const a = window.__catanApp;
            return Boolean(
                a &&
                a.gameState &&
                a.sceneCtrl &&
                a.sceneCtrl.hexEntries &&
                a.sceneCtrl.hexEntries.size === 19 &&
                a.sceneCtrl.oceanAndSky !== null
            );
        }""",
        timeout=15000,
    )
    webgl_check = page.evaluate(
        """() => {
            const canvas = document.getElementById('catan-canvas');
            const sc = window.__catanApp?.sceneCtrl;
            if (!canvas || !sc || !sc.renderer) return { ok: false, reason: 'missing_renderer' };
            const rect = canvas.getBoundingClientRect();
            if (rect.width < 300 || rect.height < 300) {
                return { ok: false, reason: `small_rect:${rect.width}x${rect.height}` };
            }
            const gl = sc.renderer.getContext();
            if (!gl || gl.isContextLost()) {
                return { ok: false, reason: 'context_lost' };
            }
            if (sc.quality === 'epic' && sc.composer) {
                sc.composer.render();
            } else {
                sc.renderer.render(sc.scene, sc.camera);
            }
            const w = canvas.width;
            const h = canvas.height;
            const sampleW = Math.min(32, w);
            const sampleH = Math.min(32, h);
            const sx = Math.max(0, Math.floor((w - sampleW) / 2));
            const sy = Math.max(0, Math.floor((h - sampleH) / 2));
            const pixels = new Uint8Array(sampleW * sampleH * 4);
            gl.readPixels(sx, sy, sampleW, sampleH, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
            let nonZero = 0;
            const signatures = new Set();
            for (let i = 0; i < pixels.length; i += 4) {
                const r = pixels[i];
                const g = pixels[i + 1];
                const b = pixels[i + 2];
                const a = pixels[i + 3];
                if (r + g + b > 0 && a > 0) nonZero += 1;
                signatures.add(`${r >> 4}-${g >> 4}-${b >> 4}`);
            }
            return {
                ok: nonZero > 10 && signatures.size > 2,
                nonZero,
                variants: signatures.size,
                width: w,
                height: h,
            };
        }"""
    )
    assert webgl_check["ok"] is True, f"Catán WebGL canvas appears blank or invalid: {webgl_check}"


def test_e2e_auth_catalog_catan_3d_mount_unmount_and_active_match_resume(live_server):
    base_url, _ = live_server
    console_errors: list[str] = []
    page_errors: list[str] = []

    with sync_playwright() as p:
        browser = _launch_browser(p)
        ctx = browser.new_context(viewport={"width": 1366, "height": 840})
        page = ctx.new_page()
        _attach_error_listeners(page, "solo", console_errors, page_errors)

        try:
            # 1. Register and verify multi-game Catalog (Catán 3D, Conecta 4, Próximamente)
            _register_user(page, base_url, "rodrigo_e2e", "Rodrigo")
            assert page.locator('[data-testid="game-card-catan"]').is_visible()
            assert page.locator('[data-testid="game-card-connect4"]').is_visible()
            assert page.locator('[data-testid="game-card-coming-soon"]').is_visible()

            # 2. Enter Catán 3D Hub -> launch Solo -> verify 3D WebGL scene renders
            page.click('[data-testid="game-card-catan"]')
            page.wait_for_selector('[data-testid="btn-play-solo"]', timeout=10000)
            page.click('[data-testid="btn-play-solo"]')
            page.wait_for_selector('[data-testid="turn-banner"]', timeout=15000)
            _verify_catan_webgl_rendered(page)

            # Complete 1st setup settlement + 1st setup road as human
            for expected_phase in ("SETUP_SETTLEMENT_1", "SETUP_ROAD_1"):
                page.wait_for_function(
                    f"""() => {{
                        const a = window.__catanApp;
                        if (!a || !a.gameState) return false;
                        return a.gameState.current_player_id === a.session.player_id &&
                               a.gameState.phase === '{expected_phase}';
                    }}""",
                    timeout=20000,
                )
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
                assert clicked is True, f"No legal collider for {expected_phase}"
                page.wait_for_function(
                    f"() => window.__catanApp.gameState.last_event_seq > {seq_before}",
                    timeout=10000,
                )

            catan_snapshot = page.evaluate(
                """() => {
                    const a = window.__catanApp;
                    return {
                        room_code: a.session.room_code,
                        player_id: a.session.player_id,
                        vertex_owners: a.gameState.vertex_owners,
                        edge_owners: a.gameState.edge_owners,
                        terrains: a.gameState.board.hexes.map(h => h.terrain),
                    };
                }"""
            )
            my_vertices = {
                vid: info for vid, info in catan_snapshot["vertex_owners"].items()
                if info["player_id"] == catan_snapshot["player_id"]
            }
            my_edges = {
                eid: pid for eid, pid in catan_snapshot["edge_owners"].items()
                if pid == catan_snapshot["player_id"]
            }
            assert len(my_vertices) == 1
            assert len(my_edges) == 1

            # 3. Leave temporarily -> verify Home shows active-match banner & Conecta 4 Solo is blocked
            page.click('[data-testid="btn-exit-game"]')
            page.wait_for_selector('[data-testid="modal-confirm-leave"]', timeout=5000)
            page.click('[data-testid="btn-leave-temp"]')
            page.wait_for_selector('[data-testid="banner-active-match"]', timeout=10000)

            page.click('[data-testid="btn-nav-home"]')
            page.wait_for_selector('[data-testid="game-card-connect4"]', timeout=10000)
            assert page.locator('[data-testid="banner-active-match"]').is_visible()
            assert catan_snapshot["room_code"] in page.text_content('[data-testid="banner-active-match"]')
            assert console_errors == [], f"Unexpected console errors before 409 test: {console_errors}"
            assert page_errors == [], f"Uncaught page errors before 409 test: {page_errors}"

            # Intentional HTTP 409 Conflict check: trying to start Conecta 4 Solo while Catán is active
            page.click('[data-testid="game-card-connect4"]')
            page.wait_for_selector('[data-testid="btn-play-solo"]', timeout=10000)
            page.click('[data-testid="btn-play-solo"]')
            page.wait_for_selector('[data-testid="banner-active-match"].pulse-highlight', timeout=10000)
            page.wait_for_selector('#toast-root .toast-msg.error', timeout=10000)
            assert "curso" in page.text_content('#toast-root .toast-msg.error').lower()
            assert page.evaluate("() => document.querySelector('#game-mount').innerHTML.trim()") == ""
            # Chromium logs a network-level 409 console message for the expected Conflict response; verify nothing else was logged
            assert console_errors == [
                "solo:Failed to load resource: the server responded with a status of 409 (Conflict)"
            ], f"Unexpected console errors during 409 block: {console_errors}"
            console_errors.clear()

            # 4. Resume back to exact Catán 3D board -> Abandon match -> verify clean unmount
            page.click('[data-testid="btn-resume-match"]')
            page.wait_for_selector('[data-testid="turn-banner"]', timeout=15000)
            _verify_catan_webgl_rendered(page)

            resumed_snapshot = page.evaluate(
                """() => {
                    const a = window.__catanApp;
                    return {
                        room_code: a.session.room_code,
                        player_id: a.session.player_id,
                        vertex_owners: a.gameState.vertex_owners,
                        edge_owners: a.gameState.edge_owners,
                        terrains: a.gameState.board.hexes.map(h => h.terrain),
                    };
                }"""
            )
            assert resumed_snapshot["room_code"] == catan_snapshot["room_code"]
            assert resumed_snapshot["terrains"] == catan_snapshot["terrains"]
            for vid in my_vertices:
                assert resumed_snapshot["vertex_owners"][vid]["player_id"] == catan_snapshot["player_id"]
            for eid in my_edges:
                assert resumed_snapshot["edge_owners"][eid] == catan_snapshot["player_id"]

            page.click('[data-testid="btn-exit-game"]')
            page.wait_for_selector('[data-testid="modal-confirm-leave"]', timeout=5000)
            page.click('[data-testid="btn-abandon-match"]')
            page.wait_for_selector('[data-testid="btn-play-solo"]', timeout=10000)
            assert page.locator('[data-testid="banner-active-match"]').count() == 0
            assert page.evaluate("() => document.querySelector('#game-mount').innerHTML.trim()") == ""
            assert page.evaluate("() => window.__catanApp === undefined") is True

            # 5. Enter Conecta 4 Solo, drop a disc, and abandon cleanly
            page.click('[data-testid="btn-nav-home"]')
            page.wait_for_selector('[data-testid="game-card-connect4"]', timeout=10000)
            page.click('[data-testid="game-card-connect4"]')
            page.wait_for_selector('[data-testid="btn-play-solo"]', timeout=10000)
            page.click('[data-testid="btn-play-solo"]')

            page.wait_for_selector('[data-testid="c4-col-3"]:not([disabled])', timeout=15000)
            filled_before = page.locator('[data-testid="c4-col-3"] .c4-disc.filled').count()
            page.click('[data-testid="c4-col-3"]')
            page.wait_for_function(
                f"() => document.querySelectorAll('[data-testid=\"c4-col-3\"] .c4-disc.filled').length > {filled_before}",
                timeout=10000,
            )

            page.click('[data-testid="btn-leave-game"]')
            page.wait_for_selector('[data-testid="modal-confirm-leave"]', timeout=5000)
            page.click('[data-testid="btn-abandon-match"]')
            page.wait_for_selector('[data-testid="btn-play-solo"]', timeout=10000)
            assert page.evaluate("() => document.querySelector('#game-mount').innerHTML.trim()") == ""

            # 6. Re-enter Catán 3D Solo cleanly (WebGL mount -> unmount -> Connect4 -> remount)
            page.click('[data-testid="btn-nav-home"]')
            page.wait_for_selector('[data-testid="game-card-catan"]', timeout=10000)
            page.click('[data-testid="game-card-catan"]')
            page.wait_for_selector('[data-testid="btn-play-solo"]', timeout=10000)
            page.click('[data-testid="btn-play-solo"]')
            page.wait_for_selector('[data-testid="turn-banner"]', timeout=15000)
            _verify_catan_webgl_rendered(page)
            time.sleep(0.25)

            page.click('[data-testid="btn-exit-game"]')
            page.wait_for_selector('[data-testid="modal-confirm-leave"]', timeout=5000)
            page.click('[data-testid="btn-abandon-match"]')
            page.wait_for_selector('[data-testid="btn-play-solo"]', timeout=10000)

            assert console_errors == [], f"Console errors observed: {console_errors}"
            assert page_errors == [], f"Uncaught page errors observed: {page_errors}"
        finally:
            browser.close()


def test_e2e_connect4_ranked_multiplayer_live_lobby_elo_leaderboard_and_rematch(live_server):
    base_url, _ = live_server
    console_errors: list[str] = []
    page_errors: list[str] = []

    with sync_playwright() as p:
        browser = _launch_browser(p)
        ctx_a = browser.new_context(viewport={"width": 1280, "height": 800})
        ctx_b = browser.new_context(viewport={"width": 1280, "height": 800})
        pa = ctx_a.new_page()
        pb = ctx_b.new_page()
        _attach_error_listeners(pa, "alice", console_errors, page_errors)
        _attach_error_listeners(pb, "bob", console_errors, page_errors)

        try:
            # 1. Register Alice and Bob in isolated browser contexts
            _register_user(pa, base_url, "alice", "Alice")
            _register_user(pb, base_url, "bob", "Bob")

            # 2. Bob opens Conecta 4 Hub and subscribes to live /ws/lobby
            pb.click('[data-testid="game-card-connect4"]')
            pb.wait_for_selector('[data-testid="public-rooms-list"]', timeout=10000)
            pb.wait_for_function(
                "() => window.__platformApp?.lobbyClient?.ws?.readyState === WebSocket.OPEN",
                timeout=10000,
            )

            # 3. Alice opens Conecta 4 Hub and creates a public Ranked room with first_player = "host"
            pa.click('[data-testid="game-card-connect4"]')
            pa.wait_for_selector('[data-testid="btn-create-room"]', timeout=10000)
            pa.click('[data-testid="btn-create-room"]')
            pa.wait_for_selector('[data-testid="create-room-modal"]', timeout=5000)

            pa.select_option('[data-testid="create-room-visibility"]', "public")
            ranked_box = pa.locator('[data-testid="create-room-ranked"]')
            if not ranked_box.is_checked():
                ranked_box.check()
            pa.select_option('[data-testid="create-config-first_player"]', "host")
            pa.click('[data-testid="create-room-submit"]')

            pa.wait_for_selector('[data-testid="waiting-room-code"]', timeout=10000)
            room_code = pa.text_content('[data-testid="waiting-room-code"]').strip()

            # 4. Bob sees Alice's public room appear live without reload and joins
            join_selector = f'[data-testid="btn-join-room-{room_code}"]'
            pb.wait_for_selector(join_selector, timeout=10000)
            pb.click(join_selector)
            pb.wait_for_selector('[data-testid="waiting-room-code"]', timeout=10000)
            assert pb.text_content('[data-testid="waiting-room-code"]').strip() == room_code

            # 5. Alice verifies Ranked badge is active and starts the match
            pa.wait_for_selector('[data-testid="waiting-ranked-badge"][data-ranked="true"]', timeout=10000)
            pa.wait_for_selector('[data-testid="btn-start-game"]:not([disabled])', timeout=10000)
            pa.click('[data-testid="btn-start-game"]')

            pa.wait_for_selector('[data-testid="c4-col-0"]', timeout=10000)
            pb.wait_for_selector('[data-testid="c4-col-1"]', timeout=10000)
            assert "Ranked" in pa.text_content('[data-testid="c4-mode-badge"]')
            assert "Ranked" in pb.text_content('[data-testid="c4-mode-badge"]')

            # 6. Play alternating columns (Alice plays col 0, Bob plays col 1) until Alice wins 4-in-a-row
            for turn_idx in range(3):
                pa.wait_for_selector('[data-testid="c4-col-0"]:not([disabled])', timeout=10000)
                pa.click('[data-testid="c4-col-0"]')
                pb.wait_for_selector('[data-testid="c4-col-1"]:not([disabled])', timeout=10000)
                pb.click('[data-testid="c4-col-1"]')

            pa.wait_for_selector('[data-testid="c4-col-0"]:not([disabled])', timeout=10000)
            pa.click('[data-testid="c4-col-0"]')

            # 7. Verify victory overlay & ELO ±Δ summary for both players
            pa.wait_for_selector('[data-testid="c4-victory-overlay"]', timeout=10000)
            pb.wait_for_selector('[data-testid="c4-victory-overlay"]', timeout=10000)
            pa.wait_for_selector('[data-testid="c4-elo-summary"]', timeout=10000)
            pb.wait_for_selector('[data-testid="c4-elo-summary"]', timeout=10000)

            assert pa.locator(".c4-cell.is-winning").count() == 4
            assert pb.locator(".c4-cell.is-winning").count() == 4

            elo_text_a = pa.text_content('[data-testid="c4-elo-summary"]')
            elo_text_b = pb.text_content('[data-testid="c4-elo-summary"]')
            for txt in (elo_text_a, elo_text_b):
                assert "Ranked" in txt
                assert "+16" in txt
                assert "-16" in txt

            # 8. Host clicks Rematch -> both return cleanly to Waiting Room
            pa.click('[data-testid="btn-rematch"]')
            pa.wait_for_selector('[data-testid="waiting-room-code"]', timeout=10000)
            pb.wait_for_selector('[data-testid="waiting-room-code"]', timeout=10000)
            assert pa.text_content('[data-testid="waiting-room-code"]').strip() == room_code
            assert pb.text_content('[data-testid="waiting-room-code"]').strip() == room_code
            assert pa.evaluate("() => document.querySelector('#game-mount').innerHTML.trim()") == ""
            assert pb.evaluate("() => document.querySelector('#game-mount').innerHTML.trim()") == ""

            # 9. Both leave Waiting Room -> verify Leaderboard and "Mi historial"
            pa.click('[data-testid="btn-leave-waiting"]')
            pb.click('[data-testid="btn-leave-waiting"]')
            pa.wait_for_selector('[data-testid="tab-leaderboard"]', timeout=10000)
            pb.wait_for_selector('[data-testid="tab-leaderboard"]', timeout=10000)

            pa.click('[data-testid="tab-leaderboard"]')
            pa.wait_for_selector('[data-testid="leaderboard-table"] tbody tr', timeout=10000)
            rows_a = pa.evaluate(
                """() => Array.from(document.querySelectorAll('[data-testid="leaderboard-table"] tbody tr')).map(tr => ({
                    rank: tr.children[0]?.textContent.trim(),
                    player: tr.children[1]?.textContent.trim(),
                    elo: Number(tr.children[2]?.textContent.trim()),
                }))"""
            )
            assert len(rows_a) >= 2
            assert rows_a[0]["rank"] == "#1"
            assert "alice" in rows_a[0]["player"].lower()
            assert rows_a[0]["elo"] > 1000
            assert rows_a[1]["rank"] == "#2"
            assert "bob" in rows_a[1]["player"].lower()
            assert rows_a[1]["elo"] < 1000

            pa.click('[data-testid="tab-history"]')
            pa.wait_for_selector('[data-testid="history-list"] .history-card', timeout=10000)
            hist_a = pa.text_content('[data-testid="history-list"]')
            assert room_code in hist_a
            assert "Victoria (#1)" in hist_a
            assert "1000 → 1016 (+16)" in hist_a

            pb.click('[data-testid="tab-history"]')
            pb.wait_for_selector('[data-testid="history-list"] .history-card', timeout=10000)
            hist_b = pb.text_content('[data-testid="history-list"]')
            assert room_code in hist_b
            assert "Puesto #2" in hist_b
            assert "1000 → 984 (-16)" in hist_b

            assert console_errors == [], f"Console errors observed: {console_errors}"
            assert page_errors == [], f"Uncaught page errors observed: {page_errors}"
        finally:
            browser.close()


def test_e2e_direct_invite_link_redirects_after_login(live_server):
    base_url, _ = live_server
    console_errors: list[str] = []
    page_errors: list[str] = []

    with sync_playwright() as p:
        browser = _launch_browser(p)
        ctx_a = browser.new_context(viewport={"width": 1280, "height": 800})
        ctx_b = browser.new_context(viewport={"width": 1280, "height": 800})
        pa = ctx_a.new_page()
        pb = ctx_b.new_page()
        _attach_error_listeners(pa, "host", console_errors, page_errors)
        _attach_error_listeners(pb, "charlie", console_errors, page_errors)

        try:
            # 1. User A registers and creates a private room
            _register_user(pa, base_url, "invite_host", "Anfitrión")
            pa.click('[data-testid="game-card-catan"]')
            pa.wait_for_selector('[data-testid="btn-create-room"]', timeout=10000)
            pa.click('[data-testid="btn-create-room"]')
            pa.wait_for_selector('[data-testid="create-room-modal"]', timeout=5000)
            pa.select_option('[data-testid="create-room-visibility"]', "private")
            pa.click('[data-testid="create-room-submit"]')

            pa.wait_for_selector('[data-testid="waiting-room-code"]', timeout=10000)
            room_code = pa.text_content('[data-testid="waiting-room-code"]').strip()
            invite_preview = pa.text_content('[data-testid="waiting-invite-url"]')
            assert f"?room={room_code}" in invite_preview

            # 2. Unauthenticated Browser B opens /?room=CODE -> sees invite banner -> registers charlie
            pb.goto(f"{base_url}/?room={room_code}", wait_until="domcontentloaded")
            pb.wait_for_selector('[data-testid="auth-invite-banner"]', timeout=15000)
            banner_text = pb.text_content('[data-testid="auth-invite-banner"]')
            assert room_code in banner_text
            assert "Anfitrión" in banner_text

            _submit_register(pb, "charlie", "Charlie", "secret123")

            # 3. Charlie lands automatically inside User A's Waiting Room
            pb.wait_for_selector('[data-testid="waiting-room-code"]', timeout=15000)
            assert pb.text_content('[data-testid="waiting-room-code"]').strip() == room_code
            assert f"/rooms/{room_code}" in pb.url
            pa.wait_for_function(
                "() => document.body.textContent.includes('Charlie')",
                timeout=10000,
            )

            # Cleanly exit waiting room
            pb.click('[data-testid="btn-leave-waiting"]')
            pa.click('[data-testid="btn-leave-waiting"]')
            pb.wait_for_selector('[data-testid="btn-play-solo"]', timeout=10000)
            pa.wait_for_selector('[data-testid="btn-play-solo"]', timeout=10000)

            assert console_errors == [], f"Console errors observed: {console_errors}"
            assert page_errors == [], f"Uncaught page errors observed: {page_errors}"
        finally:
            browser.close()
