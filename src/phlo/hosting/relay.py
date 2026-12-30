"""Carry connections to a port on the machine over the input and output of one command.

``phlo host open`` listens on this computer and starts this module on the machine through the
host's own way to run commands. So nothing on the machine listens to a network, and whoever
gets in has the right to run commands there anyway.

A frame is a connection's number, what kind it is, the length, and the bytes. A side sends at
most :data:`WINDOW` bytes of a connection before the other says that it passed them on, so a
page that reads slowly holds up no other.
"""

from __future__ import annotations

import asyncio
import contextlib
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

# What the machine says first. Whatever the way there prints comes before it.
HELLO = b"\x00phlo-relay-1\x00\n"
WINDOW = 1024 * 1024
_HEAD = struct.Struct(">IBI")
_CHUNK = 64 * 1024
_OPEN, _DATA, _END, _GONE, _TAKEN, _THERE = range(6)
# Each side says this often that it is there, and gives up after a longer silence.
THERE_SECONDS = 15.0
SILENT_SECONDS = 60.0


@dataclass
class _Connection:
    writer: asyncio.StreamWriter | None = None
    waiting: asyncio.Queue[bytes | None] = field(default_factory=asyncio.Queue)
    may_send: int = WINDOW
    room: asyncio.Event = field(default_factory=asyncio.Event)
    tasks: list[asyncio.Task[None]] = field(default_factory=list)


class Relay:
    """One end. ``dial`` opens a connection for the other end, on the side that has the port."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        dial: Callable[[], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]
        | None = None,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._dial = dial
        self._connections: dict[int, _Connection] = {}
        self._newest = 0

    async def run(self) -> None:
        """Carry until the other end is gone."""
        there = asyncio.create_task(self._say_there())
        try:
            while True:
                async with asyncio.timeout(SILENT_SECONDS):
                    number, kind, length = _HEAD.unpack(await self._reader.readexactly(_HEAD.size))
                    data = await self._reader.readexactly(length)
                await self._take(number, kind, data)
        except (asyncio.IncompleteReadError, ConnectionError, TimeoutError):
            return
        finally:
            there.cancel()
            for number in list(self._connections):
                self._drop(number)

    async def accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Take a connection that was made to this end."""
        self._newest += 1
        number = self._newest
        connection = self._connections[number] = _Connection(writer)
        await self._send(number, _OPEN)
        self._carry(number, connection, reader)

    def _carry(self, number: int, connection: _Connection, reader: asyncio.StreamReader) -> None:
        connection.tasks += [
            asyncio.create_task(self._from_socket(number, connection, reader)),
            asyncio.create_task(self._to_socket(number, connection)),
        ]

    async def _send(self, number: int, kind: int, data: bytes = b"") -> None:
        self._writer.write(_HEAD.pack(number, kind, len(data)) + data)
        await self._writer.drain()

    async def _say_there(self) -> None:
        with contextlib.suppress(ConnectionError):
            while True:
                await self._send(0, _THERE)
                await asyncio.sleep(THERE_SECONDS)

    async def _take(self, number: int, kind: int, data: bytes) -> None:
        if kind == _OPEN and self._dial is not None:
            connection = self._connections[number] = _Connection()
            connection.tasks.append(asyncio.create_task(self._answer(number, connection)))
            return
        connection = self._connections.get(number)
        if connection is None:
            return
        if kind == _DATA:
            connection.waiting.put_nowait(data)
        elif kind == _END:
            connection.waiting.put_nowait(None)
        elif kind == _TAKEN:
            connection.may_send += struct.unpack(">I", data)[0]
            connection.room.set()
        elif kind == _GONE:
            self._drop(number)

    async def _answer(self, number: int, connection: _Connection) -> None:
        assert self._dial is not None
        try:
            reader, connection.writer = await self._dial()
        except OSError:
            self._connections.pop(number, None)
            await self._send(number, _GONE)
            return
        self._carry(number, connection, reader)

    async def _from_socket(
        self, number: int, connection: _Connection, reader: asyncio.StreamReader
    ) -> None:
        try:
            while data := await reader.read(_CHUNK):
                while connection.may_send < len(data):
                    connection.room.clear()
                    await connection.room.wait()
                connection.may_send -= len(data)
                await self._send(number, _DATA, data)
            await self._send(number, _END)
        except ConnectionError:
            await self._lost(number)

    async def _to_socket(self, number: int, connection: _Connection) -> None:
        writer = connection.writer
        assert writer is not None
        try:
            while (data := await connection.waiting.get()) is not None:
                writer.write(data)
                await writer.drain()
                await self._send(number, _TAKEN, struct.pack(">I", len(data)))
            writer.write_eof()
        except (ConnectionError, OSError):
            await self._lost(number)
            return
        # The other half may still have something to say.
        await connection.tasks[-2]
        self._drop(number)

    async def _lost(self, number: int) -> None:
        if number in self._connections:
            with contextlib.suppress(ConnectionError):
                await self._send(number, _GONE)
            self._drop(number)

    def _drop(self, number: int) -> None:
        connection = self._connections.pop(number, None)
        if connection is None:
            return
        if connection.writer is not None:
            connection.writer.close()
        current = asyncio.current_task()
        for task in connection.tasks:
            if task is not current:
                task.cancel()


async def wait_for_hello(reader: asyncio.StreamReader) -> None:
    """Read past what came before the relay. Raises ConnectionError when none follows."""
    try:
        await reader.readuntil(HELLO)
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError) as exc:
        raise ConnectionError("the machine did not answer") from exc


async def serve(port: int) -> None:
    """The machine's end: its standard input and output are the way to the other."""
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer)
    transport, protocol = await loop.connect_write_pipe(
        lambda: asyncio.StreamReaderProtocol(asyncio.StreamReader()), sys.stdout.buffer
    )
    writer = asyncio.StreamWriter(transport, protocol, None, loop)
    writer.write(HELLO)
    await Relay(reader, writer, lambda: asyncio.open_connection("127.0.0.1", port)).run()


if __name__ == "__main__":
    from phlo.infrastructure.sign_in import observatory_port

    asyncio.run(serve(observatory_port(Path.cwd())))
