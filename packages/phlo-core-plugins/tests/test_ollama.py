"""phlo's Ollama: the program it gets, and what it asks of the server."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tarfile
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import httpx
import pytest
import zstandard
from phlo.capabilities.model_servers import (
    ModelServer,
    ModelServerError,
    ServerTooOldError,
    model_for,
)

from phlo_core.ollama import program, serve
from phlo_core.ollama.server import MODELS, Ollama

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

SMALL = "hf.co/someone/Tiny-GGUF:Q4_K_M"
COPY = "phlo-tiny-gguf-q4-k-m"


@dataclass
class Fake:
    """An Ollama with some models, which remembers what it was asked."""

    address: str = ""
    models: dict[str, int] = field(default_factory=dict)
    # How much it reads of a model that says nothing about it.
    default: int = 4096
    loaded: str = ""
    asked: list[str] = field(default_factory=list)
    # What each download answers, in order. The last one is used again.
    pulls: list[list[dict[str, Any]]] = field(default_factory=list)

    def answer(self, path: str, body: dict[str, Any]) -> tuple[int, list[Any]]:
        model = body.get("model", "")
        if path == "/api/version":
            return 200, [{"version": "0.40.26"}]
        if path == "/api/tags":
            return 200, [{"models": [{"name": f"{name}"} for name in self.models]}]
        if path == "/api/ps":
            reads = self.models.get(self.loaded)
            return 200, [{"models": [{"name": self.loaded, "context_length": reads}]}]
        if path == "/api/pull":
            events = self.pulls.pop(0) if len(self.pulls) > 1 else self.pulls[0]
            if events[-1].get("status") == "success":
                self.models[model] = self.default
            return 200, events
        if path == "/api/create":
            self.models[model + ":latest"] = body["parameters"]["num_ctx"]
            return 200, [{"status": "success"}]
        if model not in self.models and f"{model}:latest" not in self.models:
            return 404, [{"error": "model not found"}]
        if path == "/api/delete":
            self.models.pop(model, None)
            self.models.pop(f"{model}:latest", None)
        elif path == "/api/generate":
            self.loaded = model
        return 200, [{}]


@pytest.fixture
def ollama() -> Iterator[Fake]:
    fake = Fake(pulls=[[{"status": "success"}]])

    class Handler(BaseHTTPRequestHandler):
        def _answer(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
            fake.asked.append(self.path)
            status, lines = fake.answer(self.path, body)
            said = "\n".join(json.dumps(line) for line in lines).encode()
            self.send_response(status)
            self.send_header("content-length", str(len(said)))
            self.end_headers()
            self.wfile.write(said)

        do_GET = do_POST = do_DELETE = _answer

        def log_message(self, format: str, *args: Any) -> None:
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, args=(0.01,), daemon=True).start()
    fake.address = f"http://127.0.0.1:{http.server_port}"
    yield fake
    http.shutdown()
    http.server_close()


def _quiet(_said: str) -> None:
    """Nobody reads it."""


def test_it_is_a_model_server_with_a_model_for_every_engine() -> None:
    assert isinstance(Ollama(), ModelServer)
    assert model_for(Ollama(), "duckdb").title == "PrismSQL-DuckDB"
    assert model_for(Ollama(), "trino") == model_for(Ollama(), None) == MODELS[1]


def test_a_model_is_downloaded_with_its_progress(ollama: Fake) -> None:
    layer = {"digest": "a", "total": 1_000_000_000}
    ollama.pulls = [
        [
            {"status": "pulling manifest"},
            *({**layer, "completed": part * 10_000_000} for part in (1, 2, 50, 100)),
            {"status": "success"},
        ]
    ]
    said: list[str] = []
    assert not Ollama().has(ollama.address, SMALL)
    Ollama().get(ollama.address, SMALL, said.append)
    assert Ollama().has(ollama.address, SMALL)
    assert said == [f"Getting the model: {part}% of 1.0 GB" for part in (0, 50, 100)]


def test_a_download_that_breaks_off_goes_on(ollama: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "phlo_core.ollama.server.time", SimpleNamespace(sleep=lambda _seconds: None)
    )
    ollama.pulls = [[{"status": "pulling manifest"}], [{"status": "success"}]]
    Ollama().get(ollama.address, SMALL, _quiet)
    assert ollama.asked.count("/api/pull") == 2

    ollama.pulls = [[{"status": "pulling manifest"}]]
    with pytest.raises(ModelServerError, match="goes on where it stopped"):
        Ollama().get(ollama.address, SMALL, _quiet)


@pytest.mark.parametrize(
    ("said", "kind", "words"),
    [
        ("pull model manifest: 412: requires a newer version", ServerTooOldError, "too old"),
        ("file does not exist", ModelServerError, "Ollama said: file does not exist"),
    ],
)
def test_a_download_that_is_refused_says_why(
    ollama: Fake, said: str, kind: type[Exception], words: str
) -> None:
    ollama.pulls = [[{"error": said}]]
    with pytest.raises(kind, match=words):
        Ollama().get(ollama.address, SMALL, _quiet)
    assert ollama.asked.count("/api/pull") == 1


def test_a_model_reads_enough_and_someones_own_stays_as_it_is(ollama: Fake) -> None:
    ollama.models[SMALL] = 4096
    assert Ollama().reads(ollama.address, SMALL, 16_384, _quiet) == COPY
    assert ollama.models == {SMALL: 4096, f"{COPY}:latest": 16_384}

    # A graphics card with a lot of memory reads enough by itself.
    ollama.models[SMALL] = 32_768
    assert Ollama().reads(ollama.address, SMALL, 16_384, _quiet) == SMALL


def test_deleting_the_copy_deletes_what_was_downloaded(ollama: Fake) -> None:
    ollama.models = {SMALL: 4096, f"{COPY}:latest": 16_384, "someones-own:latest": 4096}
    Ollama().delete(ollama.address, COPY)
    assert set(ollama.models) == {"someones-own:latest"}


def test_what_is_no_ollama(ollama: Fake) -> None:
    assert Ollama().answers(ollama.address)
    assert not Ollama().answers("http://127.0.0.1:9")
    with pytest.raises(ModelServerError, match="stopped answering"):
        Ollama().has("http://127.0.0.1:9", SMALL)


def test_a_model_is_known_while_no_server_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path))
    for path in ("hf.co/someone/Tiny-GGUF/Q4_K_M", "registry.ollama.ai/library/qwen3.5/9b"):
        (tmp_path / "manifests" / path).parent.mkdir(parents=True)
        (tmp_path / "manifests" / path).touch()
    assert Ollama().keeps(SMALL)
    assert Ollama().keeps("qwen3.5:9b")
    assert not Ollama().keeps("qwen3.5")


# --- the program ------------------------------------------------------------------


def _archive(version: str) -> bytes:
    plain = io.BytesIO()
    with tarfile.open(fileobj=plain, mode="w") as tar:
        script = f"#!/bin/sh\necho ollama version is {version}\n".encode()
        for name, data in (
            ("bin/ollama", script),
            ("lib/ollama/cpu.so", b"small"),
            ("lib/ollama/cuda_v13/large.so", b"large"),
        ):
            member = tarfile.TarInfo(name)
            member.size, member.mode = len(data), 0o755
            tar.addfile(member, io.BytesIO(data))
    return zstandard.compress(plain.getvalue())


@pytest.fixture
def computer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A Linux computer without Ollama, and the release that it would get."""
    data = _archive(program.VERSION)
    release = program.Release("ollama.tar.zst", hashlib.sha256(data).hexdigest(), len(data))
    monkeypatch.setattr(program, "RELEASES", {("linux", "x86_64"): release})
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(program.platform, "machine", lambda: "x86_64")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("PATH", str(tmp_path / "bin") + os.pathsep + "/usr/bin:/bin")
    (tmp_path / "bin").mkdir()
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, content=data))

    def stream(method: str, url: str, **_more: Any) -> Any:
        assert url.startswith("https://github.com/ollama/ollama/releases/download/")
        return httpx.Client(transport=transport).stream(method, url)

    monkeypatch.setattr(program.httpx, "stream", stream)
    return tmp_path


def _install(computer: Path, version: str) -> Path:
    place = computer / "bin" / "ollama"
    # Without a server it first says so, and then its own version.
    place.write_text(f"#!/bin/sh\necho Warning: no server\necho client version is {version}\n")
    place.chmod(0o755)
    return place


def test_the_release_is_got_once_and_without_what_only_nvidia_needs(computer: Path) -> None:
    assert Ollama().program() is None
    assert Ollama().program_bytes() > 0
    found = Ollama().get_program(_quiet)
    assert found == program.folder() / "bin" / "ollama"
    assert (program.folder() / "lib/ollama/cpu.so").is_file()
    assert not (program.folder() / "lib/ollama/cuda_v13").exists()
    assert Ollama().program() == found


def test_a_file_that_is_not_the_release_is_thrown_away(
    computer: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = program.Release("ollama.tar.zst", "0" * 64, 1)
    monkeypatch.setattr(program, "RELEASES", {("linux", "x86_64"): other})
    with pytest.raises(ModelServerError, match="not the Ollama release phlo knows"):
        program.get(_quiet)
    assert list(program.folder().parent.iterdir()) == []


@pytest.mark.parametrize(("version", "used"), [("0.21.1", True), ("0.9.0", False)])
def test_someones_own_ollama_is_used_when_it_is_new_enough(
    computer: Path, version: str, used: bool
) -> None:
    own = _install(computer, version)
    assert program.find() == (own if used else None)


def test_a_computer_without_a_release_is_told_what_to_do(
    computer: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(program, "RELEASES", {})
    assert Ollama().program_bytes() == 0
    with pytest.raises(ModelServerError, match="ollama.com/download"):
        program.get(_quiet)
    with pytest.raises(SystemExit, match="ollama.com/download"):
        serve.main()


def test_the_service_becomes_ollama(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    own = _install(computer, program.VERSION)
    ran: list[Any] = []
    monkeypatch.setattr(serve.os, "execv", lambda *given: ran.append(given))
    serve.main()
    assert ran == [(own, [str(own), "serve"])]


@pytest.mark.parametrize("kind", sorted(program.RELEASES))
def test_every_kind_of_computer_has_a_release(
    kind: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    system, machine = kind
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setattr(program.platform, "machine", lambda: machine)
    found = program.release()
    assert found and len(found.sha256) == 64
