"""Tests for rotating Grafana's admin password."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from phlo_grafana import rotation


class FakeContext:
    """Records commands; Grafana accepts only ``accepted`` when signing in."""

    def __init__(self, old: str, new: str, accepted: str) -> None:
        self.old, self.new, self.accepted = old, new, accepted
        self.calls: list[tuple[list[str], str]] = []

    def exec(self, argv, *, input=None):
        self.calls.append((list(argv), input))
        if argv[0] == "sh":
            ok = input == rotation._config_value(self.accepted) + "\n"
            return SimpleNamespace(returncode=0 if ok else 22)
        return SimpleNamespace(returncode=0)

    def check(self, result, what):
        if result.returncode != 0:
            raise RuntimeError(what)
        return result


def test_reset_reads_the_password_from_stdin() -> None:
    """Verify the new password reaches Grafana's CLI on stdin, never argv."""
    context = FakeContext("old", "new-pass", accepted="new-pass")
    rotation.reset_admin_password(context)
    argv, given = context.calls[0]
    assert "--password-from-stdin" in argv
    assert "new-pass" not in " ".join(argv)
    assert given == "new-pass\n"


def test_verify_accepts_new_and_refuses_old() -> None:
    """Verify sign-in passes with the new password once the old one is refused."""
    rotation.verify_admin_password(FakeContext("old", 'n"e\\w', accepted='n"e\\w'))


def test_verify_fails_when_the_new_password_is_refused() -> None:
    """Verify a refused new password fails the rotation."""
    with pytest.raises(RuntimeError, match="new admin password"):
        rotation.verify_admin_password(FakeContext("old", "new", accepted="old"))


def test_verify_fails_while_the_old_password_works() -> None:
    """Verify an old password Grafana still accepts fails the rotation."""
    context = FakeContext("same", "same", accepted="same")
    with pytest.raises(RuntimeError, match="still accepts the old"):
        rotation.verify_admin_password(context)


def test_config_value_escapes_quotes_and_backslashes() -> None:
    """Verify values are escaped for curl's quoted config syntax."""
    assert rotation._config_value('a"b\\c') == 'a\\"b\\\\c'
