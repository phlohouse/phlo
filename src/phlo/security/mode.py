"""Regulated mode detection.

Checks the PHLO_REGULATED environment variable and optional config file
setting to determine whether regulated mode is active.
"""

from __future__ import annotations

import threading

from phlo.config.process import get_process_settings
from phlo.logging_context import get_logger

logger = get_logger(__name__)

PHLO_REGULATED_ENV = "PHLO_REGULATED"
_REMOVED_REGULATED_MODE_ENV = "PHLO_REGULATED_MODE"

PHLO_ENVIRONMENT_ENV = "PHLO_ENVIRONMENT"
# Environments that require HTTP authorization independently of regulated
# mode (ADR 0047 decision 2). Development, test, blank, and absent values
# stay opt-in.
_PRODUCTION_HTTP_ENVIRONMENTS = frozenset({"prod", "production", "staging", "regulated"})


_OPT_OUT_WARNED = False
_OPT_OUT_LOCK = threading.Lock()


def explicit_authorization_opt_out() -> bool:
    """Return whether the user explicitly chose ``optional`` authorization.

    Reads ``PHLO_AUTHORIZATION_MODE``, then the phlo-api ``authorization.mode``
    in phlo.yaml. An unset mode is not an opt-out: it resolves to ``required``
    in production.
    """
    mode = get_process_settings().phlo_authorization_mode
    if mode is not None and not mode.strip():
        mode = None
    if mode is None:
        from phlo.config.project import get_api_authorization_config

        config = get_api_authorization_config()
        mode = config.mode if config is not None else None
    return mode is not None and mode.strip().lower() == "optional"


def _warn_authorization_opt_out_once(environment: str, *, regulated: bool = False) -> None:
    global _OPT_OUT_WARNED
    with _OPT_OUT_LOCK:
        if _OPT_OUT_WARNED:
            return
        _OPT_OUT_WARNED = True
    if regulated:
        logger.warning(
            "regulated_authorization_opted_out",
            environment=environment,
            mode="optional",
            message=(
                "PHLO_AUTHORIZATION_MODE is explicitly 'optional' while regulated mode is "
                "active: HTTP access control is NOT enforced, which regulated deployments "
                "do not support. Unset the mode or set 'required' to enforce it."
            ),
        )
        return
    logger.warning(
        "production_authorization_opted_out",
        environment=environment,
        mode="optional",
        message=(
            "PHLO_AUTHORIZATION_MODE is explicitly 'optional' while PHLO_ENVIRONMENT "
            "is a production environment: HTTP access control is NOT enforced. "
            "Anyone who can reach this service can use it. Unset the mode or set "
            "'required' to enforce it."
        ),
    )


def requires_http_authorization() -> bool:
    """Return whether production HTTP authorization is required.

    True for ``PHLO_ENVIRONMENT`` values ``prod``, ``production``,
    ``staging``, or ``regulated``, and whenever regulated mode is active.
    Development, test, blank, and absent values are false. An explicit
    ``optional`` authorization mode is the user's choice to opt out of the
    environment-based requirement: it is honoured with a one-time warning
    per process, also under regulated mode (which otherwise always requires it).

    This is the production access-control predicate and is deliberately
    separate from :func:`is_regulated`: production must fail closed without
    claiming every regulated-compliance feature.
    """
    environment = get_process_settings().phlo_environment
    if is_regulated():
        if explicit_authorization_opt_out():
            _warn_authorization_opt_out_once((environment or "").strip().lower(), regulated=True)
            return False
        return True
    if environment is None or environment.strip().lower() not in _PRODUCTION_HTTP_ENVIRONMENTS:
        return False
    if explicit_authorization_opt_out():
        _warn_authorization_opt_out_once(environment.strip().lower())
        return False
    return True


def is_regulated(config_regulated: bool | None = None) -> bool:
    """Return whether regulated mode is enabled, resolving in precedence order:
    PHLO_REGULATED env var, then config_regulated from phlo.yaml, then the
    config file default, otherwise False. Raises when the removed
    PHLO_REGULATED_MODE variable would otherwise have decided the result."""
    env_value = get_process_settings().phlo_regulated
    if env_value is not None:
        return env_value

    if config_regulated is not None:
        return config_regulated

    # Fail closed: a stale removed variable must not silently disable regulated mode.
    if (get_process_settings().phlo_regulated_mode or "").strip():
        raise RuntimeError(
            f"{_REMOVED_REGULATED_MODE_ENV} was removed in 0.19.0; set {PHLO_REGULATED_ENV} instead"
        )

    from phlo.config.project import get_regulated_config

    configured_value = get_regulated_config()
    if configured_value is not None:
        return configured_value

    return False


def audit_enabled() -> bool:
    """Return whether the API records durable, tamper-evident access audit.

    Audit is opt-in hardening, off by default in every mode: ``api.audit: true``
    in phlo.yaml turns it on, and regulated mode (itself opt-in) implies it.
    An unreadable phlo.yaml raises rather than silently switching audit off.
    """
    if is_regulated():
        return True
    from phlo.config.project import get_api_audit_config

    return get_api_audit_config()


def needs_second_factor() -> bool:
    """Return whether signing, rolling back and refreshing in full need a second sign-in factor.

    Regulated mode always does; any other project chooses it with ``api.second_factor``.
    """
    from phlo.config.project import get_second_factor_config

    return is_regulated() or get_second_factor_config()
