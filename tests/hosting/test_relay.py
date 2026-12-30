"""`phlo host open`: connections carried over one command's input and output."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from phlo.hosting import relay

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable


@pytest.fixture(autouse=True)
def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    for name in ("OBSERVATORY_PORT", "PHLO_PROJECT_PATH"):
        monkeypatch.delenv(name, raising=False)


async def _open(port: int) -> tuple[asyncio.subprocess.Process, asyncio.Server, int]:
    # A project may have its Observatory anywhere, and only the machine has its settings.
    Path("phlo.yaml").write_text(f'name: shop\nenv:\n  OBSERVATORY_PORT: "{port}"\n')
    there = await asyncio.create_subprocess_exec(
        *(sys.executable, "-m", "phlo.hosting.relay"),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    assert there.stdin is not None and there.stdout is not None
    await relay.wait_for_hello(there.stdout)
    here = relay.Relay(there.stdout, there.stdin)
    server = await asyncio.start_server(here.accept, "127.0.0.1", 0)
    server.carrying = asyncio.create_task(here.run())  # type: ignore[attr-defined]  # reason: kept so that it is not collected
    return there, server, server.sockets[0].getsockname()[1]


def _with_relay(
    talk: Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]],
    use: Callable[[int], Awaitable[None]],
) -> None:
    async def main() -> None:
        async with asyncio.timeout(30):
            service = await asyncio.start_server(talk, "127.0.0.1", 0)
            there, server, port = await _open(service.sockets[0].getsockname()[1])
            try:
                await use(port)
            finally:
                server.close()
                service.close()
                assert there.stdin is not None
                there.stdin.close()
                await there.wait()

    asyncio.run(main())


async def _echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    writer.close()


def test_many_connections_at_once_each_get_their_own_bytes() -> None:
    async def one(port: int, number: int) -> None:
        # More than a window, so that both sides have to wait for each other.
        sent = bytes([number]) * (relay.WINDOW * 2 + number)
        reader, writer = await asyncio.open_connection("127.0.0.1", port)

        async def send() -> None:
            writer.write(sent)
            await writer.drain()
            writer.write_eof()

        _, got = await asyncio.gather(send(), reader.read())
        assert got == sent
        writer.close()

    async def use(port: int) -> None:
        await asyncio.gather(*(one(port, number) for number in range(1, 9)))

    _with_relay(_echo, use)


def test_one_that_does_not_read_holds_up_no_other() -> None:
    async def talk(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if (await reader.readexactly(1)) == b"a":
            writer.write(b"x" * (relay.WINDOW * 20))
        else:
            writer.write(b"hello")
        await writer.drain()
        writer.close()

    async def use(port: int) -> None:
        _slow, slow_writer = await asyncio.open_connection("127.0.0.1", port)
        slow_writer.write(b"a")
        await slow_writer.drain()
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"b")
        assert await reader.read() == b"hello"
        slow_writer.close()
        writer.close()

    _with_relay(talk, use)


def test_a_port_nobody_listens_on_closes_the_connection() -> None:
    async def main() -> None:
        async with asyncio.timeout(30):
            free = await asyncio.start_server(_echo, "127.0.0.1", 0)
            port = free.sockets[0].getsockname()[1]
            free.close()
            await free.wait_closed()
            there, server, here = await _open(port)
            reader, writer = await asyncio.open_connection("127.0.0.1", here)
            assert await reader.read() == b""
            writer.close()
            server.close()
            assert there.stdin is not None
            there.stdin.close()
            await there.wait()

    asyncio.run(main())


def test_it_ends_when_the_machine_goes_silent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(relay, "SILENT_SECONDS", 0.05)

    async def main() -> None:
        async with asyncio.timeout(10):
            _server_side, client = await asyncio.open_connection("127.0.0.1", silent_port)
            await relay.Relay(asyncio.StreamReader(), client).run()
            client.close()

    async def with_server() -> None:
        nonlocal silent_port
        server = await asyncio.start_server(_echo, "127.0.0.1", 0)
        silent_port = server.sockets[0].getsockname()[1]
        await main()
        server.close()

    silent_port = 0
    asyncio.run(with_server())


def test_what_is_said_before_the_relay_starts_is_skipped() -> None:
    async def main() -> None:
        reader = asyncio.StreamReader()
        reader.feed_data(b"Connecting to fdaa::1...\r\n" + relay.HELLO + b"rest")
        await relay.wait_for_hello(reader)
        assert await reader.readexactly(4) == b"rest"
        other = asyncio.StreamReader()
        other.feed_data(b"error: no such machine\n")
        other.feed_eof()
        with pytest.raises(ConnectionError):
            await relay.wait_for_hello(other)

    asyncio.run(main())
