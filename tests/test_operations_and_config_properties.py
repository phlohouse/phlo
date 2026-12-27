"""Property-based invariants for env parsing, full-refresh planning, stack digests, and CI sharding."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from phlo.config.env import parse_project_env_file
from phlo.operations.generated_stack import digest as stack_digest
from phlo.orchestrators.asset_selection import SelectionError, plan_full_refresh

_CI_SHARD_SPEC = importlib.util.spec_from_file_location(
    "ci_shard_prop", Path(__file__).resolve().parents[1] / "scripts/ci_shard.py"
)
assert _CI_SHARD_SPEC is not None and _CI_SHARD_SPEC.loader is not None
_ci_shard = importlib.util.module_from_spec(_CI_SHARD_SPEC)
_CI_SHARD_SPEC.loader.exec_module(_ci_shard)


# -- config.env ---------------------------------------------------------------


_ENV_KEY = st.from_regex(r"[A-Z][A-Z0-9_]{0,20}", fullmatch=True)
_ENV_VAL = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_:/.-",
    min_size=0,
    max_size=32,
)


@given(entries=st.dictionaries(_ENV_KEY, _ENV_VAL, max_size=12))
def test_parse_project_env_file_roundtrips_plain_and_export_entries(
    tmp_path_factory: pytest.TempPathFactory, entries: dict[str, str]
) -> None:
    folder = tmp_path_factory.mktemp("env-prop")
    env_file = folder / ".env"
    lines = ["# header comment", ""]
    for idx, (key, value) in enumerate(entries.items()):
        prefix = "export " if idx % 2 == 0 else ""
        lines.append(f"{prefix}{key}={value}")
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    parsed = parse_project_env_file(env_file)
    assert parsed == entries


# -- orchestrators.asset_selection --------------------------------------------


_ASSET_NAME = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_.", min_size=1, max_size=16)


@given(
    selected=st.lists(_ASSET_NAME, min_size=1, max_size=8, unique=True),
    extra_supported=st.sets(_ASSET_NAME, max_size=5),
)
def test_plan_full_refresh_accepts_supported_subsets_and_refuses_unsupported(
    selected: list[str], extra_supported: set[str]
) -> None:
    supported = set(selected) | extra_supported
    tags = plan_full_refresh(selected, supported)
    assert tags

    # Removing any one selected asset from `supported` must be refused.
    reduced = supported - {selected[0]}
    with pytest.raises(SelectionError):
        plan_full_refresh(selected, reduced)


# -- operations.generated_stack -----------------------------------------------


@given(payload=st.binary(min_size=0, max_size=256))
def test_stack_digest_is_deterministic_and_sensitive_to_changes(payload: bytes) -> None:
    first = stack_digest(payload)
    assert first == stack_digest(payload)
    assert len(first) == 64
    assert first != stack_digest(payload + b"x")


# -- scripts/ci_shard.balanced_shards -----------------------------------------


@given(
    weights=st.dictionaries(
        st.text(alphabet="abcdefghijklmnopqrstuvwxyz_/", min_size=1, max_size=24),
        st.floats(min_value=0.1, max_value=100.0, allow_nan=False, allow_infinity=False),
        min_size=1,
        max_size=40,
    ),
    count=st.integers(min_value=1, max_value=8),
)
def test_balanced_shards_is_order_independent_and_covers_every_file(
    weights: dict[str, float], count: int
) -> None:
    plan = _ci_shard.balanced_shards(weights, count)
    reversed_plan = _ci_shard.balanced_shards(dict(reversed(list(weights.items()))), count)

    assert plan == reversed_plan
    assert set(plan) == set(weights)
    assert all(0 <= shard < count for shard in plan.values())
