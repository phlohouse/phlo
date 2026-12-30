"""Pytest plugin that shuffles test file order while keeping each file's tests together.

Enable with ``-p scripts.pytest_shuffle --shuffle-files`` (and optionally
``--shuffle-seed=<int>`` to reproduce a failing order). Grouping by file path
preserves module-scoped fixtures while exposing cross-file state leaks and
order dependencies.
"""

from __future__ import annotations

import os
import random
from collections import defaultdict
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

_SEED_KEY = pytest.StashKey[int]()
_SEED_ENV = "PHLO_PYTEST_SHUFFLE_SEED"


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("shuffle")
    group.addoption(
        "--shuffle-files",
        action="store_true",
        default=False,
        help="Randomize test file execution order (preserves order within each file).",
    )
    group.addoption(
        "--shuffle-seed",
        type=int,
        default=None,
        help="Integer seed for --shuffle-files (prints a generated seed when omitted).",
    )


def pytest_configure(config: pytest.Config) -> None:
    if not config.getoption("--shuffle-files"):
        return
    seed = config.getoption("--shuffle-seed")
    if seed is None:
        inherited = os.environ.get(_SEED_ENV)
        if inherited is not None:
            seed = int(inherited)
        else:
            seed = random.SystemRandom().randrange(1, 2**31)
            # Propagate to xdist workers spawned by the controller so every worker
            # computes the identical collection order and the header seed reproduces it.
            os.environ[_SEED_ENV] = str(seed)
    config.stash[_SEED_KEY] = seed


def pytest_report_header(config: pytest.Config) -> str | None:
    seed = config.stash.get(_SEED_KEY, None)
    if seed is None:
        return None
    return f"pytest_shuffle: file order shuffled with --shuffle-seed={seed}"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    seed = config.stash.get(_SEED_KEY, None)
    if seed is None or len(items) < 2:
        return
    grouped: dict[Path, list[pytest.Item]] = defaultdict(list)
    for item in items:
        grouped[item.path].append(item)
    paths = list(grouped.keys())
    random.Random(seed).shuffle(paths)
    items[:] = [item for path in paths for item in grouped[path]]
