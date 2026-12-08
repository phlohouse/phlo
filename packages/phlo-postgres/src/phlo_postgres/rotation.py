"""Rotate the stack's PostgreSQL password (``phlo secrets rotate POSTGRES_PASSWORD``).

PostgreSQL keeps the role's password in its data directory, so a new value in
the project's secrets alone would lock every client out. ``apply`` changes the
role's password in the running server first. It connects over the container's
local socket, which the image trusts, and sends a SCRAM verifier computed here,
so the password itself never reaches the server, its logs or a command line.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

_PSQL = 'exec psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
# Connect over the network as clients do (loopback is trusted), with the
# password read from standard input.
_LOGIN = (
    "IFS= read -r PGPASSWORD; export PGPASSWORD; "
    'exec psql -X -At -h "$(hostname -i | cut -d" " -f1)" -U "$POSTGRES_USER" '
    '-d "$POSTGRES_DB" -c "select 1"'
)
_ITERATIONS = 4096


def scram_verifier(password: str, *, salt: bytes | None = None) -> str:
    """The SCRAM-SHA-256 verifier PostgreSQL stores for ``password``."""
    salt = salt or secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()

    def encode(value: bytes) -> str:
        return base64.b64encode(value).decode("ascii")

    return f"SCRAM-SHA-256${_ITERATIONS}:{encode(salt)}${encode(stored_key)}:{encode(server_key)}"


def apply_password(context) -> None:
    """Change the stack's role password from ``context.old`` to ``context.new``."""
    statement = f"ALTER ROLE CURRENT_USER PASSWORD '{scram_verifier(context.new)}';\n"
    context.check(
        context.exec(["sh", "-c", _PSQL], input=statement),
        "changing the PostgreSQL role password",
    )
    context.check(
        context.exec(["sh", "-c", _LOGIN], input=context.new + "\n"),
        "signing in to PostgreSQL with the new password",
    )


def verify_password(context) -> None:
    """Check the restarted server accepts the new password and not the old one."""
    context.check(
        context.exec(["sh", "-c", _LOGIN], input=context.new + "\n"),
        "signing in to PostgreSQL with the new password",
    )
    if context.exec(["sh", "-c", _LOGIN], input=context.old + "\n").returncode == 0:
        raise RuntimeError("PostgreSQL still accepts the old password")
