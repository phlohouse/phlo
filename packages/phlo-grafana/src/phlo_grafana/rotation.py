"""Rotate Grafana's admin password (``phlo secrets rotate GRAFANA_ADMIN_PASSWORD``).

Grafana reads ``GF_SECURITY_ADMIN_PASSWORD`` only when it creates its database;
afterwards the admin's password lives in that database. So ``apply`` resets it
in the running container with Grafana's own CLI, reading the password from
standard input. The check signs in through curl, whose config (with the
password) it also reads from standard input.
"""

from __future__ import annotations

_RESET = ["grafana", "cli", "admin", "reset-admin-password", "--password-from-stdin"]

_SIGN_IN = (
    "IFS= read -r password; "
    'printf \'user = "%s:%s"\\n\' "${GF_SECURITY_ADMIN_USER:-admin}" "$password" '
    "| curl -sf -o /dev/null -K - http://127.0.0.1:3000/api/user"
)


def _config_value(value: str) -> str:
    # curl's config syntax: backslash and double quote are escaped in a quoted value.
    return value.replace("\\", "\\\\").replace('"', '\\"')


def reset_admin_password(context) -> None:
    """Set Grafana's admin password to ``context.new``."""
    context.check(
        context.exec(_RESET, input=context.new + "\n"),
        "changing the Grafana admin password",
    )


def verify_admin_password(context) -> None:
    """The restarted Grafana accepts the new admin password and not the old one."""
    context.check(
        context.exec(["sh", "-c", _SIGN_IN], input=_config_value(context.new) + "\n"),
        "signing in to Grafana with the new admin password",
    )
    if (
        context.exec(["sh", "-c", _SIGN_IN], input=_config_value(context.old) + "\n").returncode
        == 0
    ):
        raise RuntimeError("Grafana still accepts the old admin password")
