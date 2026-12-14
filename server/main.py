"""FastAPI application assembly for the multi-game boardgame platform."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from server.core.auth import AuthService
from server.core.db import PlatformDB
from server.core.models import GameMetadata
from server.core.plugin import GameRegistry
from server.core.rooms import RoomManager
from server.core.routes import create_platform_router
from server.games.catan.engine.board import generate_board
from server.games.catan.plugin import CatanPlugin
from server.games.connect4.plugin import Connect4Plugin

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


def _coming_soon_entries() -> tuple[GameMetadata, ...]:
    """Return catalog metadata cards for upcoming non-playable games."""
    return (
        GameMetadata(
            id="chess",
            name="Ajedrez",
            tagline="Duelo clásico de estrategia pura en tablero 8×8.",
            description=(
                "Partidas rápidas o clásicas para 2 jugadores con reloj configurable, "
                "bot de práctica y clasificación ELO independiente."
            ),
            icon="♟️",
            accent_color="#7c98b3",
            min_players=2,
            max_players=2,
            default_players=2,
            status="coming_soon",
            bot_difficulties=[],
            config_schema=[],
            code_prefix="AJ",
        ),
        GameMetadata(
            id="carcassonne",
            name="Carcassonne",
            tagline="Coloca losetas medievales y reclama ciudades, caminos y abadías.",
            description=(
                "Construye el mapa loseta a loseta con 2–5 jugadores, gestiona tus seguidores "
                "y domina los territorios de la región."
            ),
            icon="🏰",
            accent_color="#52b788",
            min_players=2,
            max_players=5,
            default_players=4,
            status="coming_soon",
            bot_difficulties=[],
            config_schema=[],
            code_prefix="CARC",
        ),
    )


def create_app(
    db_path: str | Path | None = None,
    disconnect_timeout_sec: float = 60.0,
    bot_step_delay_sec: float = 0.85,
    bot_trade_timeout_sec: float = 12.0,
    inactivity_ttl_sec: float = 1800.0,
) -> FastAPI:
    """Create and wire the FastAPI boardgame platform application."""
    target_db: str | Path = (BASE_DIR / "data" / "platform.db") if db_path is None else db_path
    db = PlatformDB(target_db)
    auth = AuthService(db)
    registry = GameRegistry()
    registry.register(CatanPlugin(bot_trade_timeout_sec=bot_trade_timeout_sec))
    registry.register(Connect4Plugin())
    for upcoming in _coming_soon_entries():
        registry.register_coming_soon(upcoming)

    room_manager = RoomManager(
        registry=registry,
        db=db,
        disconnect_timeout_sec=disconnect_timeout_sec,
        bot_step_delay_sec=bot_step_delay_sec,
        inactivity_ttl_sec=inactivity_ttl_sec,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        room_manager.startup(asyncio.get_running_loop())
        yield
        await room_manager.shutdown()
        db.close()

    app = FastAPI(title="Mesa de Juegos — Plataforma", version="2.0.0", lifespan=lifespan)
    app.state.db = db
    app.state.auth = auth
    app.state.registry = registry
    app.state.room_manager = room_manager

    app.include_router(
        create_platform_router(
            db=db,
            auth=auth,
            registry=registry,
            room_manager=room_manager,
        )
    )

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> Response:
        return Response(status_code=204)

    @app.get("/api/games/catan/preview-board")
    async def api_catan_preview_board():
        """Return a deterministic classic Catan board for preview rendering."""
        return generate_board("classic", "classic", seed=1).to_dict()

    async def _serve_spa():
        idx = STATIC_DIR / "index.html"
        if not idx.exists():
            return {"status": "ok", "app": "Mesa de Juegos"}
        return FileResponse(str(idx))

    for spa_route in ("/", "/games/{game_id}", "/rooms/{code}", "/profile"):
        app.add_api_route(spa_route, _serve_spa, methods=["GET"], include_in_schema=False)

    return app


app = create_app()
