"""The API as an ordinary process, for a stack that runs without containers.

``python -m phlo_api.native`` is the ``phlo-api`` service's native command. The API listens
on loopback, and on a socket in ``.phlo/api-socket``, by which a tool in a container reaches
it. Loopback takes whoever is at this computer for its user, and a container is not at this
computer: what comes in by the socket needs the token of a tool that reads tables
(``PHLO_API_READER_<TOOL>``), whose routes are the only ones it can use.
"""

from __future__ import annotations

import socket
import sys
from pathlib import Path
from typing import Any

import uvicorn
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from phlo_api.api.authentication import reader_named

# Relative, since a socket's path is limited to about 100 characters.
SOCKET = Path(".phlo/api-socket/api.sock")


def readers_only_by_socket(app: Any) -> Any:
    """``app``, that by the socket answers only a tool with its token."""

    async def guarded(scope: Any, receive: Any, send: Any) -> None:
        # Only a TCP connection has an address with a port.
        if scope["type"] == "lifespan" or (scope.get("server") or ("", None))[1]:
            await app(scope, receive, send)
            return
        kind, _, token = Headers(scope=scope).get("authorization", "").partition(" ")
        if scope["type"] == "http" and kind.lower() == "bearer" and reader_named(token):
            await app(scope, receive, send)
        elif scope["type"] == "http":
            refusal = {"error": {"code": "unauthorized", "message": "This takes a tool's token."}}
            await JSONResponse(refusal, status_code=401)(scope, receive, send)
        else:
            await send({"type": "websocket.close", "code": 1008})

    return guarded


def _by_socket(path: Path) -> socket.socket:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listening.bind(str(path))
    # Whoever opens the socket still needs a token.
    path.parent.chmod(0o755)
    path.chmod(0o666)
    return listening


def main() -> None:
    """Serve the API on the loopback port that was given, and on the socket."""
    from phlo_api.main import app

    config = uvicorn.Config(
        readers_only_by_socket(app), host="127.0.0.1", port=int(sys.argv[1]), lifespan="on"
    )
    listening = [config.bind_socket()]
    if hasattr(socket, "AF_UNIX"):
        listening.append(_by_socket(SOCKET))
    uvicorn.Server(config).run(sockets=listening)


if __name__ == "__main__":
    main()
