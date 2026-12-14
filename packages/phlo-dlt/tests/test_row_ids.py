"""Row ids for staged rows: valid, unique, ordered ULIDs made without a Python object per row."""

from __future__ import annotations

import time

import pyarrow as pa
import ulid

from phlo_dlt.dlt_helpers import generate_row_ids


def test_row_ids_are_unique_ordered_ulids_of_now() -> None:
    before = int(time.time() * 1000)
    ids = generate_row_ids(5000)
    after = int(time.time() * 1000)

    assert ids.type == pa.string()
    values = ids.to_pylist()
    assert len(values) == 5000
    assert len(set(values)) == 5000
    assert values == sorted(values)
    for value in values[:50]:
        parsed = ulid.ULID.from_str(value)
        assert str(parsed) == value
        assert before <= parsed.milliseconds <= after


def test_separate_batches_do_not_collide() -> None:
    first = set(generate_row_ids(1000).to_pylist())
    second = set(generate_row_ids(1000).to_pylist())

    assert not first & second


def test_no_rows_give_an_empty_array() -> None:
    assert generate_row_ids(0).to_pylist() == []
    assert len(generate_row_ids(1)) == 1
