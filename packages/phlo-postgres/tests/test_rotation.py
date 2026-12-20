"""The PostgreSQL password rotation sends a SCRAM verifier, never the password."""

from __future__ import annotations

import base64
import hashlib
import hmac

from phlo.upgrade.engine import CommandResult

from phlo_postgres.rotation import apply_password, scram_verifier


def test_scram_verifier_matches_the_rfc_7677_derivation():
    salt = b"0123456789abcdef"
    verifier = scram_verifier("pencil", salt=salt)
    method, rest = verifier.split("$", 1)
    iterations_salt, keys = rest.split("$")
    iterations, encoded_salt = iterations_salt.split(":")
    stored_key, server_key = (base64.b64decode(part) for part in keys.split(":"))
    salted = hashlib.pbkdf2_hmac("sha256", b"pencil", salt, 4096)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()

    assert method == "SCRAM-SHA-256"
    assert iterations == "4096"
    assert base64.b64decode(encoded_salt) == salt
    assert stored_key == hashlib.sha256(client_key).digest()
    assert server_key == hmac.new(salted, b"Server Key", hashlib.sha256).digest()


class _Context:
    old = "old-secret"
    new = "new-secret"

    def __init__(self):
        self.commands: list[tuple[list[str], str | None]] = []

    def exec(self, argv, *, input=None, **_):
        self.commands.append((list(argv), input))
        return CommandResult(0)

    def check(self, result, what):
        return result


def test_apply_keeps_the_password_off_command_lines_and_out_of_the_sql():
    context = _Context()
    apply_password(context)

    (alter_argv, alter_sql), (login_argv, login_input) = context.commands
    assert "ALTER ROLE CURRENT_USER PASSWORD 'SCRAM-SHA-256$4096:" in alter_sql
    assert "new-secret" not in alter_sql
    assert all("secret" not in part for part in alter_argv + login_argv)
    assert login_input == "new-secret\n"
