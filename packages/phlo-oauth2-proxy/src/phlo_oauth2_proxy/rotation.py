"""Rotate the sign-in client secret (``phlo secrets rotate OAUTH2_PROXY_CLIENT_SECRET``).

With phlo's local sign-in, Dex and oauth2-proxy both read the client secret
from a file when they start, so restarting them is the whole rotation. With
your own identity provider the secret is the provider's, and only it can issue
a new one, so rotation stops before changing anything.
"""

from __future__ import annotations


def require_local_sign_in(context) -> None:
    """Refuse unless phlo's own identity provider (Dex) issued the client secret."""
    if "dex" not in context.stack.running_services():
        raise RuntimeError(
            "your identity provider issued this client secret: create a new one there, "
            "then set it with phlo secrets set OAUTH2_PROXY_CLIENT_SECRET"
        )
