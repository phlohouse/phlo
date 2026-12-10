"""Rotate Superset's secret key, admin password and Trino password (``phlo secrets rotate``).

Superset keeps both in its metadata database: the admin user's password hash,
and database connection secrets encrypted with ``SECRET_KEY``. So ``apply``
changes them in the running container before it restarts: it resets the admin
password, or re-encrypts the stored secrets under the new key (Superset's own
``re-encrypt-secrets``). Each step runs in a one-off Superset container on the
same data, so it works even while the service itself is unhealthy (undoing a
failed rotation). Values travel on standard input, never a command line.
"""

from __future__ import annotations

# The service's entrypoint is /bin/sh (behind phlo's secret_env loader).
_PYTHON = ["-c", 'exec /app/.venv/bin/python -c "$1"', "phlo-rotation"]

_PRELUDE = """
import os, sys
old, new = sys.stdin.read().split("\\n")[:2]
"""

_REENCRYPT = (
    _PRELUDE
    + """
os.environ["SUPERSET_SECRET_KEY"] = new
from superset.app import create_app
app = create_app()
with app.app_context():
    # Superset's CLI imports every model, which registers their encrypted columns.
    import superset.cli.main  # noqa: F401
    from sqlalchemy_utils import EncryptedType
    from superset.extensions import db
    from superset.models.core import Database
    from superset.utils.encrypt import SecretsMigrator

    class Migrator(SecretsMigrator):
        # Superset 6's models live on their own metadata, not db.metadata, so
        # the stock discovery (and `superset re-encrypt-secrets`) finds nothing.
        def discover_encrypted_fields(self):
            found = {}
            for metadata in (self._db.metadata, Database.metadata):
                for table_name, table in metadata.tables.items():
                    for column_name, column in table.columns.items():
                        if isinstance(column.type, EncryptedType):
                            found.setdefault(table_name, {})[column_name] = column.type
            return found

    # Already under the new key (an interrupted run being undone): nothing to do.
    try:
        for database in db.session.query(Database).all():
            database.password, database.encrypted_extra
    except Exception:
        db.session.rollback()
    else:
        sys.exit(0)
    migrator = Migrator(previous_secret_key=old)
    if "dbs" not in migrator.discover_encrypted_fields():
        sys.exit("found no encrypted columns to re-encrypt")
    migrator.run()
"""
)

_CHECK_KEY = """
from superset.app import create_app
app = create_app()
with app.app_context():
    from superset.extensions import db
    from superset.models.core import Database
    for database in db.session.query(Database).all():
        database.password, database.encrypted_extra
"""

_RESET_PASSWORD = (
    _PRELUDE
    + """
from superset.app import create_app
app = create_app()
with app.app_context():
    from superset import security_manager
    name = os.environ.get("SUPERSET_ADMIN_USER") or "admin"
    user = security_manager.find_user(username=name)
    if user is None:
        sys.exit(f"Superset has no user {name}")
    security_manager.reset_password(user.id, new)
    if security_manager.auth_user_db(name, new) is None:
        sys.exit("Superset does not accept the new admin password")
"""
)

_CHECK_PASSWORD = (
    _PRELUDE
    + """
from superset.app import create_app
app = create_app()
with app.app_context():
    from superset import security_manager
    name = os.environ.get("SUPERSET_ADMIN_USER") or "admin"
    if security_manager.auth_user_db(name, new) is None:
        sys.exit("Superset does not accept the new admin password")
    if security_manager.auth_user_db(name, old) is not None:
        sys.exit("Superset still accepts the old admin password")
"""
)


_SET_TRINO_PASSWORD = (
    _PRELUDE
    + """
from superset.app import create_app
app = create_app()
with app.app_context():
    from superset.extensions import db
    from superset.models.core import Database
    changed = 0
    for database in db.session.query(Database).all():
        if database.backend == "trino" and database.password == old:
            database.password = new
            changed += 1
    db.session.commit()
    print(f"updated {changed} Trino connection(s)")
"""
)


def _stdin(context) -> str:
    return f"{context.old}\n{context.new}\n"


def reencrypt_secrets(context) -> None:
    """Re-encrypt Superset's stored connection secrets from the old key to the new one."""
    context.check(
        context.run([*_PYTHON, _REENCRYPT], input=_stdin(context)),
        "re-encrypting Superset's stored secrets",
    )


def verify_secret_key(context) -> None:
    """The restarted Superset decrypts every stored connection secret with the new key."""
    context.check(
        context.run([*_PYTHON, _CHECK_KEY]),
        "reading Superset's stored secrets with the new key",
    )


def reset_admin_password(context) -> None:
    """Set the Superset admin user's password to ``context.new``."""
    context.check(
        context.run([*_PYTHON, _RESET_PASSWORD], input=_stdin(context)),
        "changing the Superset admin password",
    )


def verify_admin_password(context) -> None:
    """The restarted Superset accepts the new admin password and not the old one."""
    context.check(
        context.run([*_PYTHON, _CHECK_PASSWORD], input=_stdin(context)),
        "signing in to Superset with the new admin password",
    )


def set_trino_password(context) -> None:
    """Give Superset's stored Trino connections the new password of its query identity."""
    context.check(
        context.run([*_PYTHON, _SET_TRINO_PASSWORD], input=_stdin(context)),
        "changing the Trino password Superset's connections use",
    )
