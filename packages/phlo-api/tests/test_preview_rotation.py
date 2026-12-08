"""Tests for rotating the generated query preview passwords."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from phlo_api import rotation


class FakeContext:
    def __init__(self, returncode: int = 0) -> None:
        self.old, self.new, self.returncode = "old-key", "new-key", returncode
        self.calls: list[tuple[list[str], str | None]] = []

    def run(self, argv, *, input=None):
        self.calls.append((list(argv), input))
        return SimpleNamespace(returncode=self.returncode)

    def check(self, result, what):
        if result.returncode != 0:
            raise RuntimeError(what)
        return result


def test_rederive_passes_the_new_key_on_stdin() -> None:
    """Verify the key reaches the one-off API container on stdin, never argv."""
    context = FakeContext()
    rotation.rederive_query_preview_passwords(context)
    argv, given = context.calls[0]
    assert argv[-1] == "--rotate"
    assert "new-key" not in " ".join(argv)
    assert given == "new-key\n"


def test_verify_signs_in_with_both_keys_on_stdin() -> None:
    """Verify the check gets the old and new keys on stdin and its failure fails the run."""
    context = FakeContext()
    rotation.verify_query_preview_passwords(context)
    assert context.calls[0][1] == "old-key\nnew-key\n"
    with pytest.raises(RuntimeError, match="query preview"):
        rotation.verify_query_preview_passwords(FakeContext(returncode=1))
