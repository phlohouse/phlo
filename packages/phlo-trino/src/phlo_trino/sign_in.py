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

With ``query_auth.identity_provider.enabled`` Trino also accepts the identity
provider oauth2-proxy uses: OAuth 2.0 for people (the web UI and the Trino
CLI's ``--external-authentication``) and JWT for tools that send its tokens.
The token claim ``principal`` names the user; the people listed under
``identity_provider.people`` get read or write access through the same group
file, and anyone else who signs in may do nothing. Trino reads no groups from
the token, so access is granted per person. The provider's settings reach
Trino as ``PHLO_QUERY_OIDC_*`` variables (service.yaml) and the client secret
as a file the entrypoint reads.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from phlo.config.query_auth import project_query_auth_enabled
from phlo.plugins.compose.query_auth import project_identity_provider

from phlo_trino.guardrails import CONFIG_PROPERTIES, bundled_config_properties

if TYPE_CHECKING:
    from collections.abc import Mapping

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
    provider = project_identity_provider(project_config)
    result[CONFIG_PROPERTIES] = (
        config.rstrip("\n")
        + "\n\n# Sign-in from phlo.yaml query_auth.\n"
        + (
            identity_provider_properties(provider)
            if provider is not None
            else "http-server.authentication.type=PASSWORD\n"
        )
    )
    result[PASSWORD_AUTHENTICATOR] = _AUTHENTICATOR
    result[GROUP_PROVIDER] = _GROUPS
    return result


def identity_provider_properties(provider: Mapping[str, Any]) -> str:
    """Trino's OAuth 2.0 and JWT sign-in, next to the stack identities' passwords."""
    principal = str(provider.get("principal") or "email")
    lines = [
        "# People sign in through the identity provider (query_auth.identity_provider):",
        "# OAuth 2.0 in the browser and the Trino CLI, JWT for tools with its tokens.",
        "http-server.authentication.type=PASSWORD,OAUTH2,JWT",
        "web-ui.authentication.type=oauth2",
        "http-server.authentication.oauth2.issuer=${ENV:PHLO_QUERY_OIDC_ISSUER}",
        "http-server.authentication.oauth2.client-id=${ENV:PHLO_QUERY_OIDC_CLIENT_ID}",
        "http-server.authentication.oauth2.client-secret=${ENV:PHLO_QUERY_OIDC_CLIENT_SECRET}",
        "http-server.authentication.oauth2.scopes=openid,email,profile",
        f"http-server.authentication.oauth2.principal-field={principal}",
    ]
    if provider.get("discovery") is True:
        lines.append("http-server.authentication.oauth2.oidc.discovery=true")
    else:
        lines += [
            "http-server.authentication.oauth2.oidc.discovery=false",
            "http-server.authentication.oauth2.auth-url=${ENV:PHLO_QUERY_OIDC_AUTH_URL}",
            "http-server.authentication.oauth2.token-url=${ENV:PHLO_QUERY_OIDC_TOKEN_URL}",
            "http-server.authentication.oauth2.jwks-url=${ENV:PHLO_QUERY_OIDC_JWKS_URL}",
        ]
    lines += [
        "http-server.authentication.jwt.key-file=${ENV:PHLO_QUERY_OIDC_JWKS_URL}",
        "http-server.authentication.jwt.required-issuer=${ENV:PHLO_QUERY_OIDC_ISSUER}",
        "http-server.authentication.jwt.required-audience=${ENV:PHLO_QUERY_OIDC_CLIENT_ID}",
        f"http-server.authentication.jwt.principal-field={principal}",
    ]
    return "\n".join(lines) + "\n"
