"""Trino side of the opt-in query sign-in (``query_auth`` in phlo.yaml).

Off unless ``phlo.yaml`` has ``query_auth: {enabled: true}``; without it nothing
is rendered and stale files are removed, so a plain project keeps the bundled
files exactly. With it Trino:

* accepts only passwords (``http-server.authentication.type=PASSWORD``), which
  Trino allows only over HTTPS, so query sign-in needs the stack's TLS;
* checks them against ``/run/phlo-query-auth/password.db``, which the
  entrypoint writes from the identities file (``QueryIdentities.java``);
* puts each identity in ``phlo_read`` or ``phlo_write`` through a file group
  provider, which the access rules (``access_control.signed_in_rules``) use.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from phlo.config.query_auth import project_query_auth_enabled
from phlo_trino.guardrails import CONFIG_PROPERTIES, bundled_config_properties

PASSWORD_AUTHENTICATOR = "trino/password-authenticator.properties"
GROUP_PROVIDER = "trino/group-provider.properties"
AUTH_DIR = "/run/phlo-query-auth"

_AUTHENTICATOR = f"""\
# Generated from phlo.yaml query_auth: the stack's identities, hashed at start-up.
password-authenticator.name=file
file.password-file={AUTH_DIR}/password.db
"""

_GROUPS = f"""\
# Generated from phlo.yaml query_auth: phlo_read and phlo_write, by declared access.
group-provider.name=file
file.group-file={AUTH_DIR}/groups.txt
"""


def with_query_auth(
    project_config: Mapping[str, Any], generated: Mapping[str, str | None]
) -> dict[str, str | None]:
    """Layer password sign-in over the main Trino files already generated."""
    result = dict(generated)
    if not project_query_auth_enabled(project_config):
        result[PASSWORD_AUTHENTICATOR] = None
        result[GROUP_PROVIDER] = None
        return result
    config = result.get(CONFIG_PROPERTIES) or bundled_config_properties(project_config)
    result[CONFIG_PROPERTIES] = (
        config.rstrip("\n")
        + "\n\n# Sign-in from phlo.yaml query_auth: only the stack's identities.\n"
        + "http-server.authentication.type=PASSWORD\n"
    )
    result[PASSWORD_AUTHENTICATOR] = _AUTHENTICATOR
    result[GROUP_PROVIDER] = _GROUPS
    return result
