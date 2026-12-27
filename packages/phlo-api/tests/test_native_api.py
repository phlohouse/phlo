"""The API as a process, and the socket by which a tool in a container reaches it."""

from __future__ import annotations

import asyncio
import os
import threading
from pathlib import Path
from typing import Any

import pytest
import requests
import uvicorn

from phlo_api import native


def _status(scope: dict[str, Any]) -> tuple[bool, list[dict[str, Any]]]:
    """Whether the request reached the API, and what was sent back before that."""
    reached: list[bool] = []
    sent: list[dict[str, Any]] = []

    async def api(_scope, _receive, _send) -> None:
        reached.append(True)

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    asyncio.run(native.readers_only_by_socket(api)(scope, receive, send))
    return bool(reached), sent


def test_the_socket_takes_only_the_token_of_a_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHLO_API_READER_CHARTS", "for-charts")
    token = [(b"authorization", b"Bearer for-charts")]
    by_socket = {"type": "http", "server": ("/run/api.sock", None), "headers": []}

    assert _status(by_socket | {"headers": token}) == (True, [])
    for headers in ([], [(b"authorization", b"Bearer other")], [(b"authorization", b"Basic x")]):
        reached, sent = _status(by_socket | {"headers": headers})
        assert not reached and sent[0]["status"] == 401
    # No tool needs a websocket, and a browser cannot send the token with one.
    reached, sent = _status(by_socket | {"type": "websocket", "headers": token})
    assert not reached and sent == [{"type": "websocket.close", "code": 1008}]
    # Whoever is at this computer is known by that.
    assert _status(by_socket | {"server": ("127.0.0.1", 4000)}) == (True, [])
    assert _status({"type": "lifespan"}) == (True, [])


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such sockets here")
def test_the_socket_replaces_the_one_of_an_earlier_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    native.SOCKET.parent.mkdir(parents=True)
    native.SOCKET.write_text("left behind")

    async def api(_scope, _receive, send) -> None:
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    config = uvicorn.Config(
        native.readers_only_by_socket(api), port=0, lifespan="off", log_level="error"
    )
    listening = config.bind_socket()
    server = uvicorn.Server(config)
    both = [listening, native._by_socket(native.SOCKET)]
    running = threading.Thread(target=server.run, kwargs={"sockets": both}, daemon=True)
    running.start()
    while not server.started:
        assert running.is_alive()
    try:
        assert native.SOCKET.is_socket()
        assert native.SOCKET.stat().st_mode & 0o777 == 0o666
        port = listening.getsockname()[1]
        assert requests.get(f"http://127.0.0.1:{port}/", timeout=10).status_code == 204
    finally:
        server.should_exit = True
        running.join(10)
