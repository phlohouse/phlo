"""The API as an ordinary process, for a stack that runs without containers.

``python -m phlo_api.native`` is the ``phlo-api`` service's native command. The API listens
on loopback, and on a socket in ``.phlo/api-socket``, by which a tool in a container reaches
it. Loopback takes whoever is at this computer for its user, and a container is not at this
computer: what comes in by the socket needs a token that Phlo gave out, such as that of a tool that reads
tables (``PHLO_API_READER_<TOOL>``) or of a service account. It can do what that token may.
While ``phlo share`` gives the project an address, loopback takes nobody for its user either:
see :mod:`phlo_api.shared`.
"""

from __future__ import annotations

import socket
import sys
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from phlo_api.api.authentication import authenticate_own_token
from phlo_api.api.operation_controls import project_root
from phlo_api.shared import with_sharing

# Relative, since a socket's path is limited to about 100 characters.
SOCKET = Path(".phlo/api-socket/api.sock")


def tokens_only_by_socket(app: Any) -> Any:
    """``app``, that by the socket answers only who has a token."""

    async def guarded(scope: Any, receive: Any, send: Any) -> None:
        # Only a TCP connection has an address with a port.
        if scope["type"] == "lifespan" or (scope.get("server") or ("", None))[1]:
            await app(scope, receive, send)
            return
        if scope["type"] != "http":
            await send({"type": "websocket.close", "code": 1008})
            return
        try:
            # In a thread, since a service account's token is looked up in the database.
            known = await run_in_threadpool(authenticate_own_token, Request(scope))
        except HTTPException as exc:
            refusal = JSONResponse({"error": exc.detail}, status_code=exc.status_code)
        else:
            if known is not None:
                await app(scope, receive, send)
                return
            said = {"code": "unauthorized", "message": "This takes a token of Phlo's API."}
            refusal = JSONResponse({"error": said}, status_code=401)
        await refusal(scope, receive, send)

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
        tokens_only_by_socket(with_sharing(app, project_root())),
        host="127.0.0.1",
        port=int(sys.argv[1]),
        lifespan="on",
        # The sign-in of a shared project goes by which program is at the other end.
        proxy_headers=False,
    )
    listening = [config.bind_socket()]
    if hasattr(socket, "AF_UNIX"):
        listening.append(_by_socket(SOCKET))
    uvicorn.Server(config).run(sockets=listening)


if __name__ == "__main__":
    main()
