"""Provider-owned trino security advisor checks (read-only).

Reads only the project environment; reports Trino hardening left off.
"""

from __future__ import annotations

from collections.abc import Sequence

from phlo.security.advisor import (
    AdvisorCheck,
    AdvisorContext,
    AdvisorState,
    finding,
    not_applicable,
    ok,
)

from phlo_trino.guardrails import parse_guardrails
from phlo_trino.query_audit import parse_audit_log

_SOURCE = "trino"


class TrinoSecurityAdvisor:
    """Reports Trino sign-in, HTTPS and query guardrails left off."""

    def advise(self, context: AdvisorContext) -> Sequence[AdvisorCheck]:
        if "trino" not in context.services:
            return [
                not_applicable(
                    "trino.authentication", "trino is not part of this stack.", source=_SOURCE
                )
            ]
        results: list[AdvisorCheck] = []
        auth_type = (context.env.get("TRINO_AUTH_TYPE") or "").strip()
        if auth_type:
            results.append(
                ok("trino.authentication", f"Trino authentication is {auth_type}.", source=_SOURCE)
            )
        else:
            results.append(
                finding(
                    "trino.authentication",
                    context.severity_by_exposure(),
                    "Trino accepts queries without authentication.",
                    "Set TRINO_AUTH_TYPE (PASSWORD, OAUTH2, JWT, CERTIFICATE or KERBEROS) and its "
                    "matching TRINO_* settings under env: in phlo.yaml.",
                    source=_SOURCE,
                )
            )
        on = {"true", "1", "yes", "on"}
        if (context.env.get("TRINO_HTTPS_ENABLED") or "").strip().lower() in on or (
            context.env.get("PHLO_TLS_ENABLED") or ""
        ).strip().lower() in on:
            results.append(ok("trino.https", "Trino serves HTTPS.", source=_SOURCE))
        else:
            results.append(
                finding(
                    "trino.https",
                    AdvisorState.INFO,
                    "Trino serves plain HTTP.",
                    "Run `phlo services init --tls` (records `tls: {enabled: true}` in phlo.yaml), or set "
                    "TRINO_HTTPS_ENABLED: 'true' and TRINO_HTTPS_KEYSTORE_PATH under env: in phlo.yaml.",
                    source=_SOURCE,
                )
            )
        results.append(_guardrails_check(context))
        results.append(_audit_log_check(context))
        return results


def _guardrails_check(context: AdvisorContext) -> AdvisorCheck:
    try:
        configured = parse_guardrails(context.project)
    except ValueError as exc:
        return finding(
            "trino.query_guardrails",
            AdvisorState.WARN,
            f"The Trino query guardrails in phlo.yaml are invalid: {exc}",
            "Fix the trino.guardrails block in phlo.yaml, then run phlo services init.",
            source=_SOURCE,
        )
    limited = configured is not None and any(
        (
            configured.query_max_run_time,
            configured.query_max_memory,
            configured.query_max_memory_per_node,
            configured.resource_groups,
        )
    )
    if limited:
        return ok(
            "trino.query_guardrails", "Trino query guardrails are configured.", source=_SOURCE
        )
    return finding(
        "trino.query_guardrails",
        AdvisorState.INFO,
        "No query guardrails configured: one runaway query can take all of Trino's time "
        "and memory from scheduled pipelines.",
        "Add trino.guardrails (query_max_run_time, query_max_memory, resource_groups) to "
        "phlo.yaml, then run phlo services init.",
        source=_SOURCE,
    )


def _audit_log_check(context: AdvisorContext) -> AdvisorCheck:
    try:
        configured = parse_audit_log(context.project)
    except ValueError as exc:
        return finding(
            "trino.query_audit_log",
            AdvisorState.WARN,
            f"The Trino query audit log in phlo.yaml is invalid: {exc}",
            "Fix the trino.audit_log block in phlo.yaml, then run phlo services init.",
            source=_SOURCE,
        )
    if configured is not None:
        return ok(
            "trino.query_audit_log",
            "Trino query audit log is on: read it with phlo audit queries.",
            source=_SOURCE,
        )
    return finding(
        "trino.query_audit_log",
        AdvisorState.INFO,
        "No query audit log: nothing records who ran which SQL against the lakehouse.",
        "Add trino.audit_log (optionally retention_days) to phlo.yaml, then run "
        "phlo services init.",
        source=_SOURCE,
    )
