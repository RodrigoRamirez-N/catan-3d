"""Single-command launcher for Catán 3D (prints localhost and local Wi-Fi URLs)."""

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
    host = os.environ.get("CATAN_HOST", "0.0.0.0")
    port = int(os.environ.get("CATAN_PORT", "8000"))
    lan_ip = _get_lan_ip()
    print("=" * 58)
    print("  CATAN 3D — Servidor multijugador y solitario listo")
    print(f"  Local:   http://localhost:{port}")
    print(f"  Wi-Fi:   http://{lan_ip}:{port}")
    print("=" * 58)
    uvicorn.run("server.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
