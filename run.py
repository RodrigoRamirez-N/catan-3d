"""Single-command launcher for the Boardgame Platform (prints localhost and local Wi-Fi URLs)."""

from __future__ import annotations

import os
import socket

import uvicorn


def _get_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


def main() -> None:
    host = os.environ.get("PLATFORM_HOST") or os.environ.get("CATAN_HOST") or "0.0.0.0"
    port = int(os.environ.get("PLATFORM_PORT") or os.environ.get("CATAN_PORT") or "8000")
    lan_ip = _get_lan_ip()
    print("=" * 62)
    print("  MESA DE JUEGOS — Plataforma multi-juego lista")
    print(f"  Local:   http://localhost:{port}")
    print(f"  Wi-Fi:   http://{lan_ip}:{port}")
    print("=" * 62)
    uvicorn.run("server.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
