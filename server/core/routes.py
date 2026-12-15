"""Game-agnostic platform REST and WebSocket FastAPI router."""

from __future__ import annotations

import socket
from typing import Any

from fastapi import (
    APIRouter,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import BaseModel, Field

from server.core.auth import (
    SESSION_COOKIE_NAME,
    AuthService,
    clear_session_cookie,
    public_user_dict,
    set_session_cookie,
)
from server.core.db import PlatformDB
from server.core.models import ActionError
from server.core.plugin import GameRegistry
from server.core.rooms import RoomManager

_ACTION_ERROR_STATUS: dict[str, int] = {
    "USERNAME_TAKEN": 409,
    "ACTIVE_MATCH_IN_PROGRESS": 409,
    "INVALID_CREDENTIALS": 401,
    "UNAUTHORIZED": 401,
    "ROOM_NOT_FOUND": 404,
    "GAME_NOT_FOUND": 404,
    "USER_NOT_FOUND": 404,
    "GAME_NOT_AVAILABLE": 400,
}


def _detect_lan_ip() -> str:
    """Detect the host's primary LAN IPv4 address for local Wi-Fi invite links."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


def _action_http_exception(exc: ActionError) -> HTTPException:
    """Map a domain ActionError into an HTTPException with structured detail."""
    detail: dict[str, Any] = {"code": exc.code, "message": exc.message}
    if exc.extra:
        for key, value in exc.extra.items():
            detail.setdefault(key, value)
    return HTTPException(
        status_code=_ACTION_ERROR_STATUS.get(exc.code, 400),
        detail=detail,
    )


class RegisterRequest(BaseModel):
    """Payload for account registration."""

    username: str
    password: str
    display_name: str | None = None


class LoginRequest(BaseModel):
    """Payload for account login."""

    username: str
    password: str


class CreateRoomRequest(BaseModel):
    """Payload for creating a waiting room or solo match."""

    mode: str = "multiplayer"
    visibility: str = "public"
    ranked: bool = True
    max_players: int | None = None
    bot_difficulty: str = "tactical"
    config: dict[str, Any] | None = Field(default_factory=dict)


def create_platform_router(
    db: PlatformDB,
    auth: AuthService,
    registry: GameRegistry,
    room_manager: RoomManager,
) -> APIRouter:
    """Build the game-agnostic REST and WebSocket APIRouter for the platform."""
    router = APIRouter()

    def _optional_user(request: Request) -> dict[str, Any] | None:
        return auth.authenticate_token(request.cookies.get(SESSION_COOKIE_NAME))

    def _require_user(request: Request) -> dict[str, Any]:
        user = _optional_user(request)
        if user is None:
            raise _action_http_exception(
                ActionError("UNAUTHORIZED", "Debes iniciar sesión para continuar.")
            )
        return user

    def _validate_playable_game(game_id: str) -> None:
        try:
            registry.get(game_id)
        except ActionError as exc:
            raise _action_http_exception(exc) from exc

    def _auth_payload(user: dict[str, Any], active_room: dict[str, Any] | None) -> dict[str, Any]:
        return {
            "user": user,
            "ratings": db.get_user_ratings(int(user["id"])),
            "active_room": active_room,
        }

    # ------------------------------------------------------------------
    # Authentication & Profiles
    # ------------------------------------------------------------------
    @router.post("/api/auth/register")
    async def api_register(req: RegisterRequest, response: Response) -> dict[str, Any]:
        try:
            user, token = auth.register(req.username, req.password, display_name=req.display_name)
        except ActionError as exc:
            raise _action_http_exception(exc) from exc
        set_session_cookie(response, token)
        return _auth_payload(user, active_room=None)

    @router.post("/api/auth/login")
    async def api_login(req: LoginRequest, response: Response) -> dict[str, Any]:
        try:
            user, token = auth.login(req.username, req.password)
        except ActionError as exc:
            raise _action_http_exception(exc) from exc
        set_session_cookie(response, token)
        active_room = room_manager.get_user_active_room(int(user["id"]))
        return _auth_payload(user, active_room=active_room)

    @router.post("/api/auth/logout")
    async def api_logout(request: Request, response: Response) -> dict[str, bool]:
        auth.logout(request.cookies.get(SESSION_COOKIE_NAME))
        clear_session_cookie(response)
        return {"ok": True}

    @router.get("/api/auth/me")
    async def api_auth_me(request: Request) -> dict[str, Any]:
        user = _require_user(request)
        active_room = room_manager.get_user_active_room(int(user["id"]))
        return _auth_payload(user, active_room=active_room)

    @router.get("/api/users/{username}/profile")
    async def api_user_profile(username: str, request: Request) -> dict[str, Any]:
        _require_user(request)
        target = db.get_user_by_username(username)
        if target is None:
            raise _action_http_exception(
                ActionError("USER_NOT_FOUND", f"Usuario no encontrado: {username}")
            )
        target_id = int(target["id"])
        return {
            "user": public_user_dict(target),
            "ratings": db.get_user_ratings(target_id),
            "recent_matches": db.list_user_matches(target_id, game_id=None, limit=20),
        }

    # ------------------------------------------------------------------
    # Catalog, Lobbies, Leaderboards, History & Rooms
    # ------------------------------------------------------------------
    @router.get("/api/games")
    async def api_list_games(request: Request) -> dict[str, Any]:
        user = _optional_user(request)
        stats_by_game = room_manager.count_active_stats_by_game()
        ratings_by_game = (
            {r["game_id"]: r for r in db.get_user_ratings(int(user["id"]))}
            if user is not None
            else {}
        )
        games_out: list[dict[str, Any]] = []
        for meta in registry.list_catalog():
            entry = meta.to_dict()
            stats = stats_by_game.get(meta.id, {"open_public_rooms": 0, "active_players": 0})
            entry["open_public_rooms"] = int(stats["open_public_rooms"])
            entry["active_players"] = int(stats["active_players"])
            if user is not None and meta.status == "available":
                rating = ratings_by_game.get(meta.id)
                entry["my_elo"] = float(rating["elo"]) if rating is not None else 1000.0
                entry["my_games_played"] = int(rating["games_played"]) if rating is not None else 0
            else:
                entry["my_elo"] = None
                entry["my_games_played"] = None
            games_out.append(entry)
        return {"games": games_out}

    @router.get("/api/games/{game_id}/rooms")
    async def api_list_game_rooms(game_id: str) -> dict[str, Any]:
        _validate_playable_game(game_id)
        return {
            "game_id": game_id,
            "rooms": room_manager.list_public_rooms(game_id),
        }

    @router.get("/api/games/{game_id}/leaderboard")
    async def api_game_leaderboard(
        game_id: str,
        request: Request,
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        _validate_playable_game(game_id)
        user = _optional_user(request)
        entries = db.get_leaderboard(game_id, limit=limit, offset=offset)
        my_position: int | None = None
        my_rating: dict[str, Any] | None = None
        if user is not None:
            user_id = int(user["id"])
            my_position = db.get_user_leaderboard_position(game_id, user_id)
            existing = next(
                (r for r in db.get_user_ratings(user_id) if r["game_id"] == game_id),
                None,
            )
            my_rating = (
                existing
                if existing is not None
                else {
                    "user_id": user_id,
                    "game_id": game_id,
                    "elo": 1000.0,
                    "games_played": 0,
                    "wins": 0,
                    "draws": 0,
                    "losses": 0,
                    "peak_elo": 1000.0,
                    "updated_at": None,
                }
            )
        return {
            "game_id": game_id,
            "entries": entries,
            "my_position": my_position,
            "my_rating": my_rating,
        }

    @router.get("/api/games/{game_id}/my-matches")
    async def api_my_matches(
        game_id: str,
        request: Request,
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        user = _require_user(request)
        _validate_playable_game(game_id)
        matches = db.list_user_matches(
            int(user["id"]),
            game_id=game_id,
            limit=limit,
            offset=offset,
        )
        return {"game_id": game_id, "matches": matches}

    @router.post("/api/games/{game_id}/rooms")
    async def api_create_room(
        game_id: str,
        req: CreateRoomRequest,
        request: Request,
    ) -> dict[str, Any]:
        user = _require_user(request)
        try:
            return await room_manager.create_room_async(
                user=user,
                game_id=game_id,
                mode=req.mode,
                visibility=req.visibility,
                ranked=req.ranked,
                max_players=req.max_players,
                bot_difficulty=req.bot_difficulty,
                config=req.config or {},
            )
        except ActionError as exc:
            raise _action_http_exception(exc) from exc

    @router.get("/api/rooms/{code}")
    async def api_get_room(code: str) -> dict[str, Any]:
        try:
            return room_manager.get_room_summary(code)
        except ActionError as exc:
            raise _action_http_exception(exc) from exc

    @router.post("/api/rooms/{code}/join")
    async def api_join_room(code: str, request: Request) -> dict[str, Any]:
        user = _require_user(request)
        try:
            return await room_manager.join_room_async(user, code)
        except ActionError as exc:
            raise _action_http_exception(exc) from exc

    @router.get("/api/server-info")
    async def api_server_info() -> dict[str, str]:
        return {"lan_ip": _detect_lan_ip()}

    # ------------------------------------------------------------------
    # WebSockets
    # ------------------------------------------------------------------
    @router.websocket("/ws/lobby")
    async def ws_lobby(ws: WebSocket, game_id: str | None = Query(default=None)) -> None:
        user = auth.authenticate_token(ws.cookies.get(SESSION_COOKIE_NAME))
        if user is None:
            await ws.close(code=4401, reason="No autenticado")
            return
        if game_id is not None:
            try:
                registry.get(game_id)
            except ActionError:
                await ws.close(code=4004, reason="Juego no encontrado")
                return
        try:
            await room_manager.connect_lobby_socket(ws, game_id=game_id)
            while True:
                msg = await ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            await room_manager.disconnect_lobby_socket(ws)

    @router.websocket("/ws/rooms/{code}")
    async def ws_room(ws: WebSocket, code: str) -> None:
        user = auth.authenticate_token(ws.cookies.get(SESSION_COOKIE_NAME))
        if user is None:
            await ws.close(code=4401, reason="No autenticado")
            return
        connected = await room_manager.connect_socket(code, user, ws)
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
                        {
                            "type": "error",
                            "code": "INVALID_JSON",
                            "message": "Mensaje JSON inválido.",
                        }
                    )
                    continue
                if isinstance(data, dict):
                    await room_manager.handle_message(room, player_id, data)
                else:
                    await ws.send_json(
                        {
                            "type": "error",
                            "code": "INVALID_PAYLOAD",
                            "message": "Se esperaba un objeto JSON.",
                        }
                    )
        except WebSocketDisconnect:
            await room_manager.disconnect_socket(room, player_id, ws)
        except Exception:
            await room_manager.disconnect_socket(room, player_id, ws)

    return router
