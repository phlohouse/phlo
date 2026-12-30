"""A name leads to its service on this computer, for every project that runs, and for no one else."""

from __future__ import annotations

import asyncio
import contextlib
import socket
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from phlo.hostjobs import helper, names, names_process, store, usage

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable
    from pathlib import Path

BROWSER = (
    "GET /a?b=c HTTP/1.1\r\nHost: {host}\r\nConnection: keep-alive\r\nX-Forwarded-For: 9.9.9.9"
)


@pytest.fixture(autouse=True)
def _own_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))


def _project(root: Path, *, scheme: str = "http", **ports: int) -> Path:
    (root / store.RECORDS).mkdir(parents=True)
    services = [
        usage.ServiceUsage(
            service=name,
            running=True,
            mark="ok",
            page=usage.ServicePage.model_validate(
                {
                    "title": name.title(),
                    "port": port,
                    "path": "/",
                    "scheme": scheme,
                    "open_to_others": False,
                    "public_url": None,
                    "first": None,
                    "password": None,
                    "inside": False,
                    "own": False,
                }
            ),
        )
        for name, port in ports.items()
    ]
    seen = usage.Usage(seen_at=datetime.now(UTC), services=services)
    store.write_private(root / store.RECORDS / "services.json", seen.model_dump_json())
    return root


def _free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as server:
        return server.getsockname()[1]


@contextlib.asynccontextmanager
async def _service(answer: bytes) -> AsyncGenerator[tuple[int, list[bytes]]]:
    """A service that keeps what it was sent, gives one answer and then says things back."""
    heads: list[bytes] = []

    async def take(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        heads.append(await reader.readuntil(b"\r\n\r\n"))
        writer.write(answer)
        if b"Upgrade" in heads[-1]:
            writer.write((await reader.readexactly(4)).upper())
        writer.close()

    async with await asyncio.start_server(take, "127.0.0.1", 0) as server:
        yield server.sockets[0].getsockname()[1], heads


async def _ask(port: int, request: str, more: bytes = b"") -> str:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(request.encode() + b"\r\n\r\n" + more)
    answer = await asyncio.wait_for(reader.read(), 10)
    writer.close()
    return answer.decode()


def test_the_first_project_has_the_short_names(tmp_path: Path) -> None:
    shop = _project(tmp_path / "shop", observatory=1, superset=2)
    other = _project(tmp_path / "other", observatory=3)
    safe = _project(tmp_path / "safe", scheme="https", observatory=4)
    with (
        names.running(other, "My_Other", 20.0),
        names.running(shop, "shop", 10.0),
        names.running(safe, "safe", 30.0),
    ):
        assert {name: target.port for name, target in names.targets().items()} == {
            "observatory.phlo.localhost": 1,
            "observatory.shop.phlo.localhost": 1,
            "superset.phlo.localhost": 2,
            "superset.shop.phlo.localhost": 2,
            "observatory.my-other.phlo.localhost": 3,
        }
        names.serve_at(shop, 80)
        names.serve_at(other, 8880)
        assert names.addresses(shop)["superset"] == "http://superset.phlo.localhost"
        assert names.addresses(other) == {
            "observatory": "http://observatory.my-other.phlo.localhost:8880"
        }
    assert names.addresses(shop) == {}


def test_a_project_is_on_the_list_once_and_while_its_process_runs(tmp_path: Path) -> None:
    root = _project(tmp_path / "shop", observatory=1)
    with names.running(root, "shop", 1.0) as alone, names.running(root, "shop", 2.0) as again:
        assert (alone, again) == (True, False)
        assert [one.since for one in names.projects()] == [1.0]
    assert names.projects() == []


@pytest.mark.parametrize(
    ("written", "on"),
    [
        ("infrastructure: {container_backend: none}\n", True),
        ("infrastructure: {container_backend: none}\nnames: false\n", False),
        ("infrastructure: {}\n", False),
    ],
)
def test_a_puddle_has_names_unless_it_wants_none(tmp_path: Path, written: str, on: bool) -> None:
    (tmp_path / "phlo.yaml").write_text(f"name: shop\n{written}")
    assert names.are_on(tmp_path) is on


def _through_the_door(
    root: Path, monkeypatch: pytest.MonkeyPatch, ask: Callable[[int], AsyncGenerator[str]]
) -> list[str]:
    port = _free_port()
    monkeypatch.setattr(names, "PORTS", (port,))

    async def run() -> list[str]:
        door = names_process.Door()
        assert await door.look() == port
        try:
            return [answer async for answer in ask(port)]
        finally:
            await door.close()

    with names.running(root, "shop", 1.0):
        return asyncio.run(run())


def test_a_request_reaches_the_service_as_the_browser_sent_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    heads: list[bytes] = []

    async def ask(port: int) -> AsyncGenerator[str]:
        own = b"HTTP/1.1 200 OK\r\nSet-Cookie: a=b; Domain=localhost; Path=/\r\n\r\nhello"
        async with _service(own) as (charts, sent):
            _project(tmp_path / "shop", charts=charts)
            host = f"Charts.phlo.localhost:{port}"
            yield await _ask(port, BROWSER.format(host=host))
            heads.extend(sent)

    [answer] = _through_the_door(tmp_path / "shop", monkeypatch, ask)
    # A cookie for localhost would not come back to the name.
    assert answer == "HTTP/1.1 200 OK\r\nSet-Cookie: a=b; Path=/\r\n\r\nhello"
    [first, *lines] = heads[0].decode().strip().split("\r\n")
    assert first == "GET /a?b=c HTTP/1.1"
    assert lines[0].startswith("Host: Charts.phlo.localhost:")
    # What says that something else passed it on stays, and nothing is added.
    assert lines[1:] == ["X-Forwarded-For: 9.9.9.9", "Connection: close"]


def test_a_redirect_to_the_port_stays_at_the_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def ask(port: int) -> AsyncGenerator[str]:
        charts = _free_port()
        _project(tmp_path / "shop", charts=charts)

        async def take(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            path = (await reader.readuntil(b"\r\n\r\n")).split()[1].decode()
            to = {"/own": f"http://localhost:{charts}/in", "/far": f"http://localhost:{charts}0/"}
            writer.write(f"HTTP/1.1 303 See Other\r\nLocation: {to[path]}\r\n\r\n".encode())
            writer.close()

        async with await asyncio.start_server(take, "127.0.0.1", charts):
            for path in ("/own", "/far"):
                yield await _ask(port, f"GET {path} HTTP/1.1\r\nHost: charts.phlo.localhost")

    own, far = _through_the_door(tmp_path / "shop", monkeypatch, ask)
    assert "Location: http://charts.phlo.localhost/in\r\n" in own
    assert "Location: http://localhost:" in far


def test_a_web_socket_stays_open_both_ways(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def ask(port: int) -> AsyncGenerator[str]:
        async with _service(b"HTTP/1.1 101 Switching\r\n\r\n") as (charts, sent):
            _project(tmp_path / "shop", charts=charts)
            wants = "GET / HTTP/1.1\r\nHost: charts.phlo.localhost\r\nConnection: Upgrade"
            yield await _ask(port, wants, b"ping")
            assert b"Connection: Upgrade\r\n" in sent[0]

    assert _through_the_door(tmp_path / "shop", monkeypatch, ask) == [
        "HTTP/1.1 101 Switching\r\n\r\nPING"
    ]


def test_other_names_lead_nowhere(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def ask(port: int) -> AsyncGenerator[str]:
        _project(tmp_path / "shop", charts=_free_port())
        for host in ("website.example", "x.phlo.localhost", "phlo.localhost"):
            yield await _ask(port, f"GET / HTTP/1.1\r\nHost: {host}")
        assert not (tmp_path / "shop" / usage._MARK).exists()
        yield await _ask(port, "GET / HTTP/1.1\r\nHost: charts.phlo.localhost")

    website, unknown, all_of_them, down = _through_the_door(tmp_path / "shop", monkeypatch, ask)
    # It could be any page that points its own name here.
    assert website.startswith("HTTP/1.1 404") and "Charts" not in website
    assert unknown.startswith("HTTP/1.1 404") and "http://charts.phlo.localhost" in unknown
    assert all_of_them.startswith("HTTP/1.1 200") and "http://charts.phlo.localhost" in all_of_them
    assert down.startswith("HTTP/1.1 502") and "Charts does not answer" in down
    # The port may have changed, so the host reads the services again.
    assert (tmp_path / "shop" / usage._MARK).exists()


def test_someone_at_another_computer_gets_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(names_process, "is_this_computer", lambda _address: False)

    async def ask(port: int) -> AsyncGenerator[str]:
        _project(tmp_path / "shop", charts=1)
        with contextlib.suppress(ConnectionResetError):
            yield await _ask(port, "GET / HTTP/1.1\r\nHost: phlo.localhost")

    # Its first look asks at the port too, before it listens there.
    assert _through_the_door(tmp_path / "shop", monkeypatch, ask) in ([""], [])


def test_a_taken_port_is_left_alone_and_a_project_joins_one_that_serves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(names, "PORTS", (_free_port(), _free_port()))

    async def run() -> None:
        async with _service(b"HTTP/1.1 200 OK\r\n\r\n") as (taken, _):
            free = names.PORTS[1]
            monkeypatch.setattr(names, "PORTS", (taken, free))
            first, second = names_process.Door(), names_process.Door()
            assert await first.look() == free
            assert await second.look() == free
            assert (first.port, second.port) == (free, None)
            await first.close()
            await asyncio.sleep(0)
            assert await second.look() == free
            assert second.port == free
            await second.close()

    asyncio.run(run())


def test_the_helper_starts_it_again_and_ends_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".phlo").mkdir()
    started: list[list[str]] = []

    class Process:
        ended = False

        def __init__(self, command: list[str], **_: object) -> None:
            started.append(command)

        def poll(self) -> int | None:
            return 1 if self.ended else None

        def communicate(self, timeout: float) -> None:
            assert timeout
            self.ended = True

    wanted = True
    monkeypatch.setattr(names, "are_on", lambda _root: wanted)
    monkeypatch.setattr(helper.subprocess, "Popen", Process)
    monkeypatch.setattr(helper, "_NAMES_EVERY", 0.0)
    one = helper.Helper(tmp_path)
    one._keep_names()
    one._keep_names()
    assert [command[2:] for command in started] == [["phlo.hostjobs.names_process", str(tmp_path)]]
    assert isinstance(one._names, Process)
    one._names.ended = True
    one._keep_names()
    assert len(started) == 2
    wanted = False
    one._keep_names()
    assert one._names is None
