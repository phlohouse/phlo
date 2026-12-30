"""Ollama as phlo's model server: finds it, and has it get and prepare a model.

https://docs.ollama.com/api
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from phlo.capabilities.model_servers import (
    LocalModel,
    ModelServerError,
    Progress,
    ServerTooOldError,
)
from phlo.logging import get_logger

from phlo_core.ollama import program

if TYPE_CHECKING:
    from collections.abc import Iterator

logger = get_logger(__name__)

_TRIES = 5
# Loading a model from a slow disk can take minutes.
_PATIENCE = httpx.Timeout(30.0, read=600.0)
_PRISM = "hf.co/flintglass/Gemma-4-E4B-PrismSQL-DuckDB-GGUF:Q4_K_M"
MODELS = (
    LocalModel(
        name=_PRISM,
        title="PrismSQL-DuckDB",
        about="Small, and tuned for DuckDB. It had 37 of 48 questions about a shop right.",
        download_bytes=5_302_268_608,
        memory_bytes=6_000_000_000,
        engines=("duckdb",),
    ),
    LocalModel(
        name="qwen3.5:9b",
        title="Qwen3.5 9B",
        about="Knows more kinds of SQL. It had 32 of 48 questions about a shop right.",
        download_bytes=6_550_825_373,
        memory_bytes=8_000_000_000,
    ),
)


class Ollama:
    """Ollama on this computer."""

    title = "Ollama"
    service = "ollama"
    port_setting = "OLLAMA_PORT"
    # Beside Ollama's own, 11434, which someone's own Ollama has.
    port = 11435
    stack_address = "http://ollama:11434"
    models = MODELS

    @property
    def model_folder(self) -> Path:
        """Where Ollama keeps models, also those of the app."""
        return Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")

    def running(self) -> str | None:
        """The address of an Ollama that someone runs here."""
        address = "http://localhost:11434"
        return address if self.answers(address) else None

    def answers(self, address: str) -> bool:
        """Whether an Ollama answers there."""
        try:
            with _client(address, timeout=3) as client:
                return "version" in client.get("/api/version").raise_for_status().json()
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            return False

    def program(self) -> Path | None:
        """The program, when there is one that is new enough."""
        return program.find()

    def program_bytes(self) -> int:
        """The size of the release for this computer."""
        found = program.release()
        return found.bytes if found else 0

    def get_program(self, progress: Progress) -> Path:
        """Get the release that phlo knows."""
        return program.get(progress)

    def has(self, address: str, model: str) -> bool:
        """Whether it has the model."""
        with _client(address) as client:
            return _asked(client, "/api/show", {"model": model}).status_code == 200

    def keeps(self, model: str) -> bool:
        """Whether the model was downloaded here before."""
        name, _, tag = model.partition(":")
        # Ollama leaves its own library out of a name.
        path = name if "/" in name else f"registry.ollama.ai/library/{name}"
        return (self.model_folder / "manifests" / path / (tag or "latest")).is_file()

    def get(self, address: str, model: str, progress: Progress) -> None:
        """Get a model. What came in before a broken connection is kept."""
        for left in reversed(range(_TRIES)):
            try:
                self._get(address, model, progress)
            except httpx.HTTPError as exc:
                if not left:
                    raise ModelServerError(
                        "The download of the model broke off. Try again: it goes on where it "
                        "stopped."
                    ) from exc
                progress("The connection broke off. Going on with the download")
                time.sleep(2)
            else:
                return

    def _get(self, address: str, model: str, progress: Progress) -> None:
        parts: dict[str, tuple[int, int]] = {}
        said = -5
        with (
            _client(address) as client,
            client.stream("POST", "/api/pull", json={"model": model}) as answer,
        ):
            if answer.status_code != 200:
                raise _refusal(answer.read())
            for event in _events(answer):
                if event.get("error"):
                    raise _refusal(json.dumps(event).encode())
                if (total := event.get("total")) and (digest := event.get("digest")):
                    parts[digest] = (event.get("completed") or 0, total)
                    done, whole = (sum(sizes) for sizes in zip(*parts.values(), strict=True))
                    if (percent := done * 100 // whole) >= said + 5 or percent < said:
                        said = percent - percent % 5
                        progress(f"Getting the model: {said}% of {whole / 1e9:.1f} GB")
                if event.get("status") == "success":
                    return
        raise httpx.RemoteProtocolError("The download ended before the model was complete.")

    def reads(self, address: str, model: str, tokens: int, progress: Progress) -> str:
        """The model itself where Ollama lets it read enough, or else a copy that does.

        How much Ollama lets a model read by itself depends on the graphics memory: 4,096
        tokens with little of it. A copy shares the model's files, and changes nothing for
        other programs that use the same Ollama.
        """
        progress("Starting the model")
        with _client(address) as client:
            _done(_asked(client, "/api/generate", {"model": model, "stream": False}))
            loaded = _done(client.get("/api/ps")).get("models") or []
            reads = next((one.get("context_length") for one in loaded if _same(one, model)), None)
            if reads and reads >= tokens:
                return model
            copy = f"phlo-{_plain(model)}"
            progress(f"Letting it read {tokens:,} tokens at a time")
            _done(
                _asked(
                    client,
                    "/api/create",
                    {
                        "model": copy,
                        "from": model,
                        "parameters": {"num_ctx": tokens},
                        "stream": False,
                    },
                )
            )
            # Out of memory, because the copy is loaded next and would not fit beside it.
            _asked(client, "/api/generate", {"model": model, "keep_alive": 0, "stream": False})
        return copy

    def delete(self, address: str, model: str) -> None:
        """Delete the model, and the one it is a copy of."""
        with _client(address) as client:
            names = [model]
            if model.startswith("phlo-"):
                listed = _done(client.get("/api/tags")).get("models") or []
                names += [
                    one["name"] for one in listed if f"phlo-{_plain(one['name'])}" == _bare(model)
                ]
            for name in names:
                answer = client.request("DELETE", "/api/delete", json={"model": name})
                if answer.status_code not in (200, 404):
                    raise _refusal(answer.content)


def _client(address: str, timeout: Any = _PATIENCE) -> httpx.Client:
    # Never through a proxy: it is this computer.
    return httpx.Client(base_url=address, timeout=timeout, trust_env=False)


def _asked(client: httpx.Client, path: str, body: dict[str, Any]) -> httpx.Response:
    try:
        return client.post(path, json=body)
    except httpx.HTTPError as exc:
        raise ModelServerError("Ollama stopped answering.") from exc


def _done(answer: httpx.Response) -> dict[str, Any]:
    if answer.status_code != 200:
        raise _refusal(answer.content)
    return answer.json()


def _events(answer: httpx.Response) -> Iterator[dict[str, Any]]:
    for line in answer.iter_lines():
        if line.strip():
            yield json.loads(line)


def _refusal(body: bytes) -> ModelServerError:
    try:
        said = str(json.loads(body).get("error") or "")
    except (ValueError, AttributeError):
        said = ""
    said = " ".join(said.split())[:300]
    if "newer version" in said:
        return ServerTooOldError("The Ollama on this computer is too old for this model.")
    return ModelServerError(f"Ollama said: {said}" if said else "Ollama did not do it.")


def _bare(name: str) -> str:
    return name.removesuffix(":latest")


def _same(loaded: dict[str, Any], model: str) -> bool:
    return _bare(model) in {_bare(str(loaded.get(key) or "")) for key in ("name", "model")}


def _plain(model: str) -> str:
    """A model's name as part of another: ``qwen3.5:9b`` becomes ``qwen3.5-9b``."""
    return re.sub(r"[^a-z0-9.]+", "-", _bare(model).rpartition("/")[2].lower()).strip("-")
