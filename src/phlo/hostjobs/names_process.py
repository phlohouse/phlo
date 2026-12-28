"""The process that takes requests for a name to the service that has it.

The host helper starts one for each puddle. Whichever gets the port serves the names of
all of them, and the others wait to take over when it ends.

It answers this computer only, and passes on what the browser sent as it came. It adds no
header that says so, because nobody else can come through here. What another proxy in front
of it added stays, so a page can still tell that it is open to others.
"""

from __future__ import annotations

import asyncio
import contextlib
import html
import re
import socket
import sys
import threading
import time
from pathlib import Path

from phlo.hostjobs import names, usage
from phlo.hostjobs.reach import is_this_computer
from phlo.infrastructure.utils import get_project_name
from phlo.logging import get_logger

logger = get_logger(__name__)

_LOOK_EVERY = 2.0
_HEAD_WITHIN = 30.0
_MAX_HEAD = 64 * 1024
_BLOCK = 64 * 1024
_MARK = "Phlo-Names"
_COOKIE_FOR_LOCALHOST = re.compile(
    rb"(?im)^(set-cookie:[^\r\n]*?);[ \t]*domain=(?:localhost|127\.0\.0\.1)(?=[;\r])"
)
_LOOPBACK = ("127.0.0.1", "::1")
# One request to a connection, so that each of them is looked at.
_ABOUT_THE_CONNECTION = {"connection", "keep-alive", "proxy-connection"}


class Door:
    """Listens at one port, and leads each request to the service it names."""

    def __init__(self) -> None:
        self.port: int | None = None
        self._servers: list[asyncio.Server] = []

    async def look(self) -> int | None:
        """The port at which the names answer: here, or at another project of this user."""
        if self.port:
            return self.port
        for port in names.PORTS:
            answers = await _who_answers(port)
            if answers == names.mark():
                return port
            if answers is None and await self._listen(port):
                self.port = port
                logger.info("names_served", port=port)
                return port
        return None

    async def _listen(self, port: int) -> bool:
        for listening in _sockets(port):
            self._servers.append(
                await asyncio.start_server(self._take, sock=listening, limit=_MAX_HEAD)
            )
        return bool(self._servers)

    async def close(self) -> None:
        """Stop listening."""
        for server in self._servers:
            server.close()

    async def _take(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            # macOS gives a low port only to one who listens at every address.
            if is_this_computer(str(writer.get_extra_info("peername")[0]).partition("%")[0]):
                await self._lead(reader, writer)
        except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass  # The browser went, or what came is no request.
        finally:
            writer.close()

    async def _lead(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), _HEAD_WITHIN)
        first, *lines = head[:-4].split(b"\r\n")
        host = _said(lines, b"host").rpartition(":")[0] or _said(lines, b"host")
        known = await asyncio.to_thread(names.targets)
        target = known.get(host.lower().rstrip("."))
        if target is None:
            writer.write(_no_such_name(host, known, self.port or 80))
            await writer.drain()
            return
        try:
            there, onward = await asyncio.open_connection("127.0.0.1", target.port, limit=_MAX_HEAD)
        except OSError:
            usage.someone_looks(target.root)
            writer.write(_no_answer(target))
            await writer.drain()
            return
        try:
            onward.write(b"\r\n".join([first, *_onward(lines)]) + b"\r\n\r\n")
            ways = [
                asyncio.create_task(_pass(reader, onward)),
                asyncio.create_task(_answer(there, writer, target.port, _said(lines, b"host"))),
            ]
            _, still = await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
            for way in still:
                way.cancel()
            await asyncio.gather(*ways, return_exceptions=True)
        finally:
            onward.close()


async def _answer(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, port: int, host: str
) -> None:
    """Pass the answer back.

    A redirect to the service's own port stays at the name, and so does a cookie for localhost.
    """
    try:
        head = await reader.readuntil(b"\r\n\r\n")
    except asyncio.IncompleteReadError as cut_off:
        writer.write(cut_off.partial)
        return
    except asyncio.LimitOverrunError:
        head = b""
    itself = rb"(?im)^(location:[ \t]*)http://(?:localhost|127\.0\.0\.1):%d(?=[/?#\r])" % port
    named = b"http://" + host.encode("latin-1")
    head = re.sub(itself, lambda found: found[1] + named, head)
    writer.write(_COOKIE_FOR_LOCALHOST.sub(rb"\1", head))
    await _pass(reader, writer)


async def _pass(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while block := await reader.read(_BLOCK):
        writer.write(block)
        await writer.drain()


def _said(lines: list[bytes], header: bytes) -> str:
    for line in lines:
        name, _, value = line.partition(b":")
        if name.lower() == header:
            return value.strip().decode("latin-1")
    return ""


def _onward(lines: list[bytes]) -> list[bytes]:
    """The headers for the service. One that asks for a web socket keeps its connection."""
    if "upgrade" in _said(lines, b"connection").lower():
        return lines
    kept = [
        line
        for line in lines
        if line.partition(b":")[0].decode("latin-1").lower() not in _ABOUT_THE_CONNECTION
    ]
    return [*kept, b"Connection: close"]


def _no_such_name(host: str, known: dict[str, names.Target], port: int) -> bytes:
    """What has a name now. A website that points a name of its own here learns nothing."""
    asked = host.lower().rstrip(".")
    said = "" if asked == names.DOMAIN else "<p>Nothing has this name now.</p>"
    links: dict[names.Target, str] = {}
    if asked.endswith(names.DOMAIN):
        at = "" if port == 80 else f":{port}"
        for name, target in known.items():
            title = html.escape(target.title)
            # The short name comes first.
            links.setdefault(target, f'<li><a href="http://{name}{at}/">{title}</a> {name}</li>')
    body = f"{said}<ul>{''.join(links.values())}</ul>" if links else said
    return _page("404 Not Found" if said else "200 OK", body)


def _no_answer(target: names.Target) -> bytes:
    title = html.escape(target.title)
    return _page(
        "502 Bad Gateway",
        f"<p>{title} does not answer. It may still be starting, or someone stopped it.</p>"
        "<p>This page tries again by itself.</p>",
        "Refresh: 3\r\n",
    )


def _page(status: str, body: str, more: str = "") -> bytes:
    text = (
        '<!doctype html><meta charset="utf-8"><title>phlo</title>'
        f'<body style="font:15px system-ui;margin:3rem">{body}'
    ).encode()
    return (
        f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\n"
        f"Content-Length: {len(text)}\r\n{_MARK}: {names.mark()}\r\n{more}"
        "Cache-Control: no-store\r\nConnection: close\r\n\r\n"
    ).encode() + text


async def _who_answers(port: int) -> str | None:
    """The mark of the names at this port, "" for another program, or None when it is free."""
    for address in _LOOPBACK:
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(address, port), 2)
        except TimeoutError:
            return ""
        except OSError:
            continue
        try:
            writer.write(f"GET / HTTP/1.1\r\nHost: {names.DOMAIN}\r\n\r\n".encode())
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2)
            return _said(head.split(b"\r\n"), _MARK.lower().encode())
        except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            return ""
        finally:
            writer.close()
    return None


def _sockets(port: int) -> list[socket.socket]:
    """Open sockets at this port, or none when it is not to be had."""
    # macOS lets everyone have a low port, but only at all addresses together.
    everywhere = sys.platform == "darwin" and port < 1024
    found = []
    for family, address in (
        (socket.AF_INET, "" if everywhere else "127.0.0.1"),
        (socket.AF_INET6, "::" if everywhere else "::1"),
    ):
        with contextlib.suppress(OSError):
            listening = socket.socket(family, socket.SOCK_STREAM)
            try:
                if sys.platform != "win32":
                    listening.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                if family == socket.AF_INET6:
                    listening.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                listening.bind((address, port))
                listening.setblocking(False)
            except OSError:
                listening.close()
                raise
            found.append(listening)
    if found and found[0].family != socket.AF_INET:
        # Someone else has half of it.
        found[0].close()
        return []
    return found


async def serve(root: Path, gone: asyncio.Event) -> None:
    """Keep the names of this project served until its helper has gone."""
    door = Door()
    at: int | None = None
    while not gone.is_set():
        port = await door.look()
        if port and port != at:
            names.serve_at(root, port)
        elif at and not port:
            logger.warning("names_not_served", tried=names.PORTS)
        at = port or at
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(gone.wait(), _LOOK_EVERY)
    await door.close()


async def _until_the_helper_ends(root: Path) -> None:
    gone, loop = asyncio.Event(), asyncio.get_running_loop()

    def wait() -> None:
        # Its end of this pipe closes with it, however it ends.
        sys.stdin.buffer.read()
        loop.call_soon_threadsafe(gone.set)

    threading.Thread(target=wait, daemon=True).start()
    await serve(root, gone)


def main() -> int:
    """Entry point of the process."""
    root = Path(sys.argv[1]).resolve()
    with names.running(root, get_project_name(), time.time()) as alone:
        if alone:
            asyncio.run(_until_the_helper_ends(root))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
