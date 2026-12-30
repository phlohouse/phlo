"""What becomes of the things that an answer offered is written down once."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from phlo.asks import AskStore

if TYPE_CHECKING:
    from pathlib import Path


def _asked(store: AskStore) -> str:
    return store.begin(
        env="dev",
        kind="chat",
        person="ada",
        role=None,
        chat=None,
        given={},
        provider="own",
        model="words",
    )


def test_of_many_clicks_one_counts(tmp_path: Path) -> None:
    store = AskStore(tmp_path)
    ask = _asked(store)
    offers = [{"job": None}, {"job": None}]
    store.end(ask, "done", result={"offers": offers, "queries": []})

    with ThreadPoolExecutor(8) as threads:
        won = list(
            threads.map(lambda _: store.change_offer(ask, 1, "job", None, "asked"), range(8))
        )
    assert won.count(True) == 1

    assert store.change_offer(ask, 1, "job", "asked", "j1")
    found = store.find(ask, "ada")
    assert found is not None
    assert found.result == {"offers": [{"job": None}, {"job": "j1"}], "queries": []}
    assert not store.change_offer(ask, 2, "job", None, "asked")
    assert not store.change_offer("nothing", 0, "job", None, "asked")
