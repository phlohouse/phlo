"""What the providers share: one request, its events, and what a failure means."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

import httpx

from phlo.capabilities.model_providers import ModelEndpoint, ModelUnavailable

_SAID = 300
# How Claude and OpenAI say that the account may not spend more. The status differs.
_SPENT = re.compile(r"usage limits|credit balance|exceeded your current quota", re.IGNORECASE)


class RefusedByServerError(ModelUnavailable):
    """The server understood the request and does not take it."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


def _timeout(endpoint: ModelEndpoint) -> httpx.Timeout:
    # A model on a small computer can take minutes to read a question before its first word.
    return httpx.Timeout(30.0, connect=10.0, read=endpoint.patience)


def _without_key(text: str, endpoint: ModelEndpoint) -> str:
    return text.replace(endpoint.key, "(the key)") if endpoint.key else text


def _reason(body: bytes, endpoint: ModelEndpoint) -> str:
    """What the server said, without the key that some servers repeat."""
    try:
        said: Any = json.loads(body)
    except ValueError:
        return ""
    while isinstance(said, dict):
        said = said.get("error", said.get("message"))
    if not isinstance(said, str) or not said.strip():
        return ""
    return _without_key(" ".join(said.split()), endpoint)[:_SAID]


def refusal(status: int, body: bytes, endpoint: ModelEndpoint) -> RefusedByServerError:
    """An answer other than 200, in words."""
    said = _reason(body, endpoint)
    if _SPENT.search(said):
        plain = "The account that pays for the model has reached its limit, or has no credit left."
    elif status in (401, 403):
        plain = "The model's server did not accept the key."
    elif status == 404:
        plain = "The model's server does not have that model, or its address is not right."
    elif status == 429:
        plain = "The model's server says there were too many questions, or no credit is left."
    elif status >= 500:
        plain = "The model's server had a problem of its own."
    else:
        plain = "The model's server did not take the question."
    return RefusedByServerError(f"{plain} It said: {said}" if said else plain, status)


def stopped(event: Mapping[str, Any], endpoint: ModelEndpoint) -> ModelUnavailable:
    """An answer that broke off with an error, in words."""
    said = _reason(json.dumps(event).encode(), endpoint)
    return ModelUnavailable(f"The model stopped. It said: {said}" if said else "The model stopped.")


@asynccontextmanager
async def _reached(endpoint: ModelEndpoint) -> AsyncGenerator[httpx.AsyncClient]:
    try:
        # Never to another address than the one that was given, because the key goes along.
        async with httpx.AsyncClient(timeout=_timeout(endpoint), follow_redirects=False) as client:
            yield client
    except httpx.ConnectError as exc:
        raise ModelUnavailable(f"Nothing answers at {shown(endpoint.address)}.") from exc
    except httpx.TimeoutException as exc:
        raise ModelUnavailable("The model took too long to answer.") from exc
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise ModelUnavailable("The connection to the model broke off.") from exc


def shown(address: str) -> str:
    """An address without a user or password in it."""
    try:
        url = httpx.URL(address)
    except httpx.InvalidURL:
        return "that address"
    return str(url.copy_with(username=None, password=None, query=None, fragment=None))


async def fetch(endpoint: ModelEndpoint, path: str, headers: Mapping[str, str]) -> Any:
    """One answer in JSON."""
    async with _reached(endpoint) as client:
        answer = await client.get(f"{endpoint.address.rstrip('/')}{path}", headers=dict(headers))
    if answer.status_code != 200:
        raise refusal(answer.status_code, answer.content, endpoint)
    try:
        return answer.json()
    except ValueError as exc:
        raise ModelUnavailable("What answers there is not a model server.") from exc


async def events(
    endpoint: ModelEndpoint, path: str, headers: Mapping[str, str], body: Mapping[str, Any]
) -> AsyncIterator[dict[str, Any]]:
    """The answer to one question, piece by piece."""
    async with (
        _reached(endpoint) as client,
        client.stream(
            "POST", f"{endpoint.address.rstrip('/')}{path}", headers=dict(headers), json=dict(body)
        ) as answer,
    ):
        if answer.status_code != 200:
            raise refusal(answer.status_code, await answer.aread(), endpoint)
        async for line in answer.aiter_lines():
            data = line.removeprefix("data:").strip() if line.startswith("data:") else ""
            if not data or data == "[DONE]":
                continue
            try:
                event = json.loads(data)
            except ValueError as exc:
                raise ModelUnavailable("The model's answer could not be read.") from exc
            if isinstance(event, dict):
                if event.get("error"):
                    raise stopped(event, endpoint)
                yield event


def given(text: str) -> dict[str, Any]:
    """What a call was given. Nothing, when the model wrote something unreadable."""
    try:
        value = json.loads(text or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def names(found: Any) -> list[str]:
    """The names in a list of models."""
    listed = found.get("data") if isinstance(found, dict) else None
    return [
        item["id"]
        for item in (listed if isinstance(listed, list) else [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]
