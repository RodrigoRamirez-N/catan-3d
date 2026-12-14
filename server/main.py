"""FastAPI application serving REST lobby APIs, WebSockets, and the 3D web client."""

from __future__ import annotations

import asyncio
import socket
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from server.games.catan.engine.board import generate_board
from server.games.catan.engine.models import ActionError
from server.rooms import RoomManager

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


class CreateRoomRequest(BaseModel):
    host_name: str = Field(default="Colono", max_length=24)
    mode: Literal["solo", "multiplayer"] = "multiplayer"
    max_players: int = Field(default=4, ge=3, le=4)
    board_mode: Literal["classic", "random"] = "classic"
    harbor_mode: Literal["classic", "random"] = "classic"
    bot_difficulty: Literal["casual", "tactical"] = "tactical"


class JoinRoomRequest(BaseModel):
    name: str = Field(default="Colono", max_length=24)


def _detect_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


def create_app(
    disconnect_timeout_sec: float = 60.0,
    bot_step_delay_sec: float = 0.85,
    bot_trade_timeout_sec: float = 12.0,
) -> FastAPI:
    room_manager = RoomManager(
        disconnect_timeout_sec=disconnect_timeout_sec,
        bot_step_delay_sec=bot_step_delay_sec,
        bot_trade_timeout_sec=bot_trade_timeout_sec,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        room_manager.app_loop = asyncio.get_running_loop()
        yield
        await room_manager.shutdown()

    app = FastAPI(title="Catán 3D", version="1.0.0", lifespan=lifespan)
    app.state.room_manager = room_manager

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    async def index():
        idx = STATIC_DIR / "index.html"
        if not idx.exists():
            return {"status": "ok", "app": "Catán 3D"}
        return FileResponse(str(idx))

    @app.get("/favicon.ico")
    async def favicon():
        return Response(status_code=204)

    @app.get("/api/preview-board")
    async def api_preview_board():
        return generate_board("classic", "classic", seed=1).to_dict()

    @app.get("/api/server-info")
    async def api_server_info():
        return {"lan_ip": _detect_lan_ip()}

    @app.post("/api/rooms")
    async def api_create_room(req: CreateRoomRequest):
        try:
            return room_manager.create_room(
                host_name=req.host_name,
                mode=req.mode,
                max_players=req.max_players,
                board_mode=req.board_mode,
                harbor_mode=req.harbor_mode,
                bot_difficulty=req.bot_difficulty,
            )
        except ActionError as exc:
            raise HTTPException(status_code=400, detail={"code": exc.code, "message": exc.message})

    @app.get("/api/rooms/{code}")
    async def api_get_room(code: str):
        try:
            return room_manager.get_room_summary(code)
        except ActionError as exc:
            raise HTTPException(status_code=404, detail={"code": exc.code, "message": exc.message})

    @app.post("/api/rooms/{code}/join")
    async def api_join_room(code: str, req: JoinRoomRequest):
        try:
            return room_manager.join_room(code, req.name)
        except ActionError as exc:
            status = 404 if exc.code == "ROOM_NOT_FOUND" else 400
            raise HTTPException(status_code=status, detail={"code": exc.code, "message": exc.message})

    @app.websocket("/ws/{code}")
    async def ws_room(ws: WebSocket, code: str, token: str = Query(...)):
        connected = await room_manager.connect_socket(code, token, ws)
        if connected is None:
            return
        room, seat = connected
        player_id = seat.player_id
        assert player_id is not None
        try:
            while True:
                try:
                    data = await ws.receive_json()
                except ValueError:
                    await ws.send_json(
                        {"type": "error", "code": "INVALID_JSON", "message": "Mensaje JSON inválido."}
                    )
                    continue
                if isinstance(data, dict):
                    await room_manager.handle_message(room, player_id, data)
                else:
                    await ws.send_json(
                        {"type": "error", "code": "INVALID_PAYLOAD", "message": "Se esperaba un objeto JSON."}
                    )
        except WebSocketDisconnect:
            await room_manager.disconnect_socket(room, player_id, ws)
        except Exception:
            await room_manager.disconnect_socket(room, player_id, ws)

    return app


app = create_app()
