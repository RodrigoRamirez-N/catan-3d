"""Tests for Platform Shell SPA routes, static assets, and decoupling constraints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from server.main import create_app

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def test_spa_routes_and_platform_assets_serve_ok(tmp_path: Path) -> None:
    """Verify SPA fallback routes and all Platform Shell JS/CSS assets serve 200 OK."""
    app = create_app(db_path=tmp_path / "ui.db")
    with TestClient(app) as client:
        for path in ("/", "/games/catan", "/games/connect4", "/rooms/ISLA-ABCD", "/profile"):
            res = client.get(path)
            assert res.status_code == 200, f"Failed SPA route {path}"
            assert 'id="platform-root"' in res.text
            assert 'id="game-mount"' in res.text
            assert 'id="toast-root"' in res.text
            assert "/static/css/styles.css" in res.text
            assert "/static/css/platform.css" in res.text
            assert "/static/platform/app.js" in res.text
            assert "/static/vendor/three/three.module.min.js" in res.text

        for asset in (
            "/static/css/platform.css",
            "/static/platform/app.js",
            "/static/platform/api.js",
            "/static/platform/registry.js",
            "/static/platform/roomClient.js",
            "/static/platform/ui/shared.js",
            "/static/platform/ui/AuthUI.js",
            "/static/platform/ui/CatalogUI.js",
            "/static/platform/ui/GameHubUI.js",
            "/static/platform/ui/WaitingRoomUI.js",
            "/static/platform/ui/ProfileUI.js",
        ):
            res = client.get(asset)
            assert res.status_code == 200, f"Missing {asset}"


def test_game_adapters_and_assets_serve_ok(tmp_path: Path) -> None:
    """Verify Catán 3D and Conecta 4 frontend adapters/assets serve 200 OK and legacy main.js is removed."""
    app = create_app(db_path=tmp_path / "ui_games.db")
    with TestClient(app) as client:
        for asset in (
            "/static/games/catan/adapter.js",
            "/static/games/catan/audio.js",
            "/static/games/catan/scene/CatanScene.js",
            "/static/games/catan/scene/PiecesBuilder.js",
            "/static/games/catan/scene/Dice3D.js",
            "/static/games/catan/scene/Animations.js",
            "/static/games/catan/scene/HexBuilder.js",
            "/static/games/catan/scene/OceanAndSky.js",
            "/static/games/catan/scene/TerrainMaterials.js",
            "/static/games/catan/ui/HudUI.js",
            "/static/games/catan/ui/ModalsUI.js",
            "/static/games/connect4/adapter.js",
            "/static/games/connect4/connect4.css",
        ):
            res = client.get(asset)
            assert res.status_code == 200, f"Missing {asset}"

        for legacy in ("/static/js/main.js", "/static/js/ui/LobbyUI.js"):
            res = client.get(legacy)
            assert res.status_code == 404, f"Legacy file should be removed: {legacy}"

    assert not (STATIC_DIR / "js" / "main.js").exists()
    assert not (STATIC_DIR / "js" / "ui" / "LobbyUI.js").exists()


def test_game_adapters_implement_lifecycle_and_contract_testids() -> None:
    """Verify both game adapters export createGameAdapter/lifecycle hooks and required testids."""
    catan_dir = STATIC_DIR / "games" / "catan"
    connect4_dir = STATIC_DIR / "games" / "connect4"

    catan_adapter = (catan_dir / "adapter.js").read_text(encoding="utf-8")
    catan_scene = (catan_dir / "scene" / "CatanScene.js").read_text(encoding="utf-8")
    catan_modals = (catan_dir / "ui" / "ModalsUI.js").read_text(encoding="utf-8")
    catan_hud = (catan_dir / "ui" / "HudUI.js").read_text(encoding="utf-8")
    c4_adapter = (connect4_dir / "adapter.js").read_text(encoding="utf-8")

    for src in (catan_adapter, c4_adapter):
        assert "export function createGameAdapter()" in src
        assert "mount(" in src
        assert "onState(" in src
        assert "unmount(" in src

    assert "dispose()" in catan_scene
    assert "_boundResize" in catan_scene
    assert "removeEventListener" in catan_scene
    assert "cancelAnimationFrame" in catan_scene
    assert "this.outputPass" in catan_scene
    assert "composer?.passes" in catan_scene
    assert "dispose()" in catan_hud
    assert "s.avatar_color" in catan_modals
    assert "isResignation" in c4_adapter

    styles_css = (STATIC_DIR / "css" / "styles.css").read_text(encoding="utf-8")
    assert ".catan-view .catan-view" not in styles_css

    for hook in ("btn-stay-game", "btn-leave-temp", "btn-abandon-match", "btn-vote-abort", "btn-back-hub", "btn-rematch"):
        assert hook in catan_modals, f"Missing Catán modal hook: {hook}"
        assert hook in c4_adapter, f"Missing Conecta 4 hook: {hook}"

    for hook in ("c4-col-", "btn-resign", "btn-leave-game", "c4-elo-summary", "btn-banner-vote-abort"):
        assert hook in c4_adapter, f"Missing Conecta 4 hook: {hook}"

    assert "ev.ctrlKey || ev.metaKey || ev.altKey" in c4_adapter



def test_platform_shell_has_no_game_specific_branches() -> None:
    """Verify platform shell core & UI components contain zero game-specific conditionals."""
    platform_dir = STATIC_DIR / "platform"
    assert platform_dir.exists(), "static/platform directory missing"

    non_registry_files = [
        platform_dir / "app.js",
        platform_dir / "api.js",
        platform_dir / "roomClient.js",
        platform_dir / "ui" / "shared.js",
        platform_dir / "ui" / "AuthUI.js",
        platform_dir / "ui" / "CatalogUI.js",
        platform_dir / "ui" / "GameHubUI.js",
        platform_dir / "ui" / "WaitingRoomUI.js",
        platform_dir / "ui" / "ProfileUI.js",
    ]
    for js_file in non_registry_files:
        assert js_file.exists(), f"Missing {js_file}"
        text = js_file.read_text(encoding="utf-8").lower()
        assert "catan" not in text, f"Found game-specific reference in {js_file}"
        assert "connect4" not in text, f"Found game-specific reference in {js_file}"


def test_platform_shell_contains_required_testids() -> None:
    """Verify all contract data-testid hooks exist in the Platform Shell UI modules."""
    ui_dir = STATIC_DIR / "platform" / "ui"
    combined = "\n".join(p.read_text(encoding="utf-8") for p in ui_dir.glob("*.js"))
    required_testids = (
        "auth-username",
        "auth-password",
        "auth-display-name",
        "btn-auth-submit",
        "tab-register",
        "tab-login",
        "auth-invite-banner",
        "banner-active-match",
        "btn-resume-match",
        "btn-logout",
        "btn-nav-profile",
        "btn-nav-home",
        "game-card-",
        "game-card-coming-soon",
        "tab-rooms",
        "tab-leaderboard",
        "tab-history",
        "btn-play-solo",
        "btn-create-room",
        "btn-join-code",
        "input-join-code",
        "public-rooms-list",
        "create-room-modal",
        "create-room-visibility",
        "create-room-ranked",
        "create-room-submit",
        "leaderboard-table",
        "history-list",
        "btn-join-room-",
        "waiting-room-code",
        "waiting-ranked-badge",
        "btn-copy-invite",
        "btn-start-game",
        "btn-leave-waiting",
    )
    for testid in required_testids:
        assert testid in combined, f"Missing data-testid hook: {testid}"


def test_platform_shell_lifecycle_and_concurrency_guards() -> None:
    """Verify boot/auth route guards, clean waiting-room disconnect, and request guards."""
    platform_dir = STATIC_DIR / "platform"
    app_js = (platform_dir / "app.js").read_text(encoding="utf-8")
    room_client_js = (platform_dir / "roomClient.js").read_text(encoding="utf-8")
    game_hub_js = (platform_dir / "ui" / "GameHubUI.js").read_text(encoding="utf-8")

    assert "view: 'boot'" in app_js
    assert "view: 'auth'" in app_js
    assert "_navGeneration" in app_js
    assert "_leaveCurrentRoomIfNeeded" in app_js
    assert "disconnectAndWait" in app_js
    assert "disconnectAndWait" in room_client_js
    assert "_runActionWithGuard" in game_hub_js

