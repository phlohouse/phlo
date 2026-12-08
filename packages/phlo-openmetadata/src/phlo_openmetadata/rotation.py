"""Rotate OpenMetadata's generated credentials (``phlo secrets rotate``).

All three live in OpenMetadata's own data, not just its configuration:

- ``OPENMETADATA_DB_ROOT_PASSWORD`` and ``OPENMETADATA_DB_PASSWORD``: MySQL
  accounts, changed with ``ALTER USER`` while signed in with the old password.
- ``OPENMETADATA_PASSWORD``: the admin user, changed through OpenMetadata's
  API by ``SecureAdmin.java`` in a one-off openmetadata-admin-setup container.

Passwords travel on standard input, never a command line.
"""

from __future__ import annotations

# Signs in to MySQL over the container's socket with the password on the first
# line of standard input and runs the SQL that follows.
_MYSQL = 'IFS= read -r MYSQL_PWD; export MYSQL_PWD; exec mysql -u "$0" --batch --skip-column-names'
# The image creates root only for local connections; a remote root may be added.
_ROOT_ACCOUNTS = ("root'@'localhost", "root'@'%")


def _sql_string(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"


def _signs_in(context, user: str, password: str) -> bool:
    return (
        context.exec(["sh", "-c", _MYSQL, user], input=f"{password}\nSELECT 1;\n").returncode == 0
    )


def _mysql(context, user: str, password: str, sql: str, what: str) -> None:
    context.check(
        context.exec(["sh", "-c", _MYSQL, user], input=f"{password}\n{sql}\n"),
        what,
    )


def _app_user(context) -> str:
    result = context.exec(["sh", "-c", 'printf %s "${MYSQL_USER:-openmetadata_user}"'])
    return result.stdout.strip() or "openmetadata_user"


def apply_root_password(context) -> None:
    """Change MySQL's root password from ``context.old`` to ``context.new``."""
    if _signs_in(context, "root", context.new):
        return  # already changed: an interrupted run being undone
    statements = "".join(
        f"ALTER USER IF EXISTS '{account}' IDENTIFIED BY {_sql_string(context.new)};\n"
        for account in _ROOT_ACCOUNTS
    )
    _mysql(context, "root", context.old, statements, "changing the MySQL root password")
    _mysql(context, "root", context.new, "SELECT 1;", "signing in to MySQL as root")


def apply_app_password(context) -> None:
    """Change OpenMetadata's MySQL account password from ``context.old`` to ``context.new``."""
    user = _app_user(context)
    if _signs_in(context, user, context.new):
        return  # already changed: an interrupted run being undone
    _mysql(
        context,
        user,
        context.old,
        f"ALTER USER CURRENT_USER() IDENTIFIED BY {_sql_string(context.new)};",
        "changing OpenMetadata's MySQL password",
    )
    _mysql(context, user, context.new, "SELECT 1;", "signing in to MySQL as OpenMetadata")


def apply_admin_password(context) -> None:
    """Change the OpenMetadata admin's password through its API."""
    context.check(
        context.run(
            ["-c", "exec java /opt/phlo-openmetadata/SecureAdmin.java rotate"],
            input=f"{context.old}\n{context.new}\n",
            service="openmetadata-admin-setup",
        ),
        "changing the OpenMetadata admin password",
    )
