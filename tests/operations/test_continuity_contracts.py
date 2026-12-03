"""Tests for the canonical serialization and digest helpers."""

from __future__ import annotations

from phlo.capabilities.continuity import canonical_json_bytes, sha256_bytes, sha256_file


def test_canonical_json_is_deterministic() -> None:
    assert canonical_json_bytes({"b": 1, "a": [2, "é"]}) == canonical_json_bytes(
        {"a": [2, "é"], "b": 1}
    )
    assert canonical_json_bytes({"a": 1}) == b'{"a":1}'


def test_sha256_file_matches_bytes_digest(tmp_path) -> None:
    path = tmp_path / "blob"
    path.write_bytes(b"x" * (2 * 1024 * 1024 + 3))
    assert sha256_file(path) == sha256_bytes(path.read_bytes())
