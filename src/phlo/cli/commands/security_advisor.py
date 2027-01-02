"""Security advisor runner: gathers project facts, runs checks, renders the report.

Core checks read only the generated project files; provider checks come from the
``security_advisor`` capability family. A check that raises is reported as an info
result and never aborts the report. Imported by ``phlo doctor --security``.
"""

from __future__ import annotations

import stat
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from phlo.cli import show
from phlo.config.env import load_project_env, parse_project_config_env
from phlo.config.layout import env_secrets_path
from phlo.config.project_file import settings_or_empty
from phlo.config.project_secrets import ProjectSecretsError, secrets_form
from phlo.config.sharing import RECORD
from phlo.docs_links import docs_url
from phlo.security.advisor import (
    AdvisorCheck,
    AdvisorContext,
    AdvisorState,
    finding,
    not_applicable,
    ok,
)
from phlo.yaml_reader import load_yaml

_SECURE_THE_STACK = docs_url("guides/secure-the-stack")

# Values the project shipped before it generated per-project credentials.
BUNDLED_DEFAULT_PASSWORDS = {
    "POSTGRES_PASSWORD": "phlo",
    "MINIO_ROOT_PASSWORD": "minio123",
}

_LOOPBACK_HOSTS = ("127.0.0.1:", "[::1]:", "localhost:")


def _port_is_loopback(port: Any) -> bool:
    if isinstance(port, Mapping):
        return str(port.get("host_ip", "")) in ("127.0.0.1", "::1", "localhost")
    return str(port).startswith(_LOOPBACK_HOSTS)


def _published_beyond_loopback(compose: Mapping[str, Any]) -> dict[str, tuple[str, ...]]:
    exposed: dict[str, tuple[str, ...]] = {}
    for name, service in (compose.get("services") or {}).items():
        ports = [p for p in (service or {}).get("ports") or [] if not _port_is_loopback(p)]
        if ports:
            exposed[str(name)] = tuple(str(p) for p in ports)
    return exposed


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        loaded = load_yaml(path.read_text())
    except (OSError, yaml.YAMLError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def build_context(project_root: Path | None = None) -> AdvisorContext:
    """Collect the project facts; absent files give empty facts, never errors."""
    from phlo.security.mode import is_regulated

    root = (project_root or Path.cwd()).resolve()
    phlo_dir = root / ".phlo"
    compose = _read_yaml(phlo_dir / "docker-compose.yml")
    project = settings_or_empty(root)
    try:
        regulated = is_regulated(project.get("regulated"))
    except (RuntimeError, ValueError):
        regulated = False
    try:
        env = load_project_env(root)
    except ProjectSecretsError:
        # Secrets this machine cannot read; secrets.plaintext_at_rest reports why.
        env = parse_project_config_env(root)
    return AdvisorContext(
        project_root=root,
        phlo_dir=phlo_dir,
        services=frozenset(str(name) for name in (compose.get("services") or {})),
        compose=compose,
        env=env,
        exposed_ports=_published_beyond_loopback(compose),
        regulated=regulated,
        project=project,
        secrets_path=env_secrets_path(phlo_dir),
    )


def _secrets_encrypt_available() -> bool:
    """Return whether the running phlo CLI ships ``phlo secrets encrypt``."""
    import click

    current = click.get_current_context(silent=True)
    if current is None:
        return False
    root = current.find_root()
    group = getattr(root.command, "get_command", None)
    secrets = group(root, "secrets") if group else None
    return bool(secrets is not None and "encrypt" in getattr(secrets, "commands", {}))


def _check_ports(ctx: AdvisorContext) -> AdvisorCheck:
    check_id = "network.published_on_all_interfaces"
    if not ctx.services:
        return not_applicable(check_id, "No generated Compose file; run `phlo services init`.")
    if not ctx.exposed_ports:
        return ok(check_id, "Host ports are published on loopback only.")
    names = ", ".join(sorted(ctx.exposed_ports))
    return finding(
        check_id,
        AdvisorState.WARN,
        f"Host ports are published on all network interfaces for: {names}.",
        "Regenerate without `--publish-all-interfaces` (`phlo services init --force`) "
        "to bind loopback only.",
        details={"services": {k: list(v) for k, v in sorted(ctx.exposed_ports.items())}},
    )


def _target_port(port: Any) -> int | None:
    """Return the container port of a Compose port entry, or None if unreadable."""
    if isinstance(port, Mapping):
        target = port.get("target")
    else:
        target = str(port).rsplit(":", 1)[-1].split("/", 1)[0]
    try:
        return int(str(target))
    except ValueError:
        return None


def _sign_in_ports(name: str) -> frozenset[int]:
    """Container ports a service declares for the sign-in gateway (``sign_in``)."""
    from phlo.plugins.discovery.services import ServiceDiscovery

    definition = ServiceDiscovery().get_service(name)
    return frozenset(definition.sign_in) if definition is not None else frozenset()


def _check_sign_in(ctx: AdvisorContext) -> AdvisorCheck:
    """Report web UIs and APIs published to the host without the sign-in gateway.

    A service names the ports that serve people under ``sign_in``. The gateway
    takes those ports over when it is part of the stack, so a ``sign_in`` port
    still published by its own service is reachable without signing in.
    """
    check_id = "auth.web_ui_without_sign_in"
    declared: list[str] = []
    unprotected: list[str] = []
    for name, service in sorted((ctx.compose.get("services") or {}).items()):
        sign_in = _sign_in_ports(str(name))
        if not sign_in:
            continue
        declared.append(str(name))
        published = {_target_port(port) for port in (service or {}).get("ports") or []}
        if published & sign_in:
            unprotected.append(str(name))
    if not declared:
        return not_applicable(check_id, "No web UI or API service is part of this stack.")
    if not unprotected:
        return ok(
            check_id,
            "Every web UI and API is published through the sign-in gateway: "
            + ", ".join(declared)
            + ".",
        )
    return finding(
        check_id,
        ctx.severity_for_gap(),
        "Web UIs and APIs are reachable without sign-in: " + ", ".join(unprotected) + ".",
        "Add the sign-in gateway: `phlo services add oauth2-proxy`, then set "
        "OAUTH2_PROXY_OIDC_ISSUER_URL and OAUTH2_PROXY_CLIENT_ID in phlo.yaml env: "
        f"(see {_SECURE_THE_STACK}).",
        details={"services": unprotected},
    )


def _authorization_settings(ctx: AdvisorContext) -> tuple[str, str]:
    service = ((ctx.project.get("services") or {}).get("phlo-api") or {}).get("authorization")
    api = (ctx.project.get("api") or {}).get("authorization")
    configured = service if isinstance(service, dict) else api if isinstance(api, dict) else {}
    mode = str(ctx.env.get("PHLO_AUTHORIZATION_MODE") or configured.get("mode") or "").strip()
    backend = str(ctx.env.get("PHLO_AUTHORIZATION_BACKEND") or configured.get("backend") or "")
    return mode.lower(), backend.strip()


def _check_authorization(ctx: AdvisorContext) -> AdvisorCheck:
    check_id = "auth.http_authorization_optional"
    if "phlo-api" not in ctx.services:
        return not_applicable(check_id, "phlo-api is not part of this stack.")
    mode, backend = _authorization_settings(ctx)
    if mode == "required" and backend:
        return ok(check_id, f"HTTP authorization is required (backend: {backend}).")
    problems = []
    if mode != "required":
        problems.append("authorization mode is optional")
    if not backend:
        problems.append("no authorization backend is configured")
    return finding(
        check_id,
        ctx.severity_for_gap(),
        "phlo-api HTTP authorization is not enforced: " + " and ".join(problems) + ".",
        "Set in phlo.yaml: `api: {authorization: {backend: default, mode: required}}`.",
    )


def _secrets_file_has_values(path: Path) -> bool:
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return False
    return any(line.strip() and not line.lstrip().startswith("#") and "=" in line for line in lines)


def _check_plaintext_secrets(ctx: AdvisorContext) -> AdvisorCheck:
    check_id = "secrets.plaintext_at_rest"
    try:
        form = secrets_form(ctx.phlo_dir)
    except ProjectSecretsError as exc:
        return finding(check_id, AdvisorState.WARN, str(exc))
    if form == "encrypted":
        return ok(check_id, "Secrets are stored encrypted (.phlo/secrets.sops.env).")
    if form == "provider":
        return ok(check_id, "Secrets are held by the secret manager phlo.yaml names.")
    if not _secrets_file_has_values(ctx.secrets_path):
        return not_applicable(check_id, "No secrets file with values was found.")
    relative = ctx.secrets_path.relative_to(ctx.project_root)
    fix = "Encrypt them with `phlo secrets encrypt`." if _secrets_encrypt_available() else None
    return finding(
        check_id,
        ctx.severity_for_gap(),
        f"Secrets are stored as plaintext in {relative} (see secrets.file_permissions for its mode).",
        fix,
    )


def _check_secrets_permissions(ctx: AdvisorContext) -> AdvisorCheck:
    check_id = "secrets.file_permissions"
    try:
        mode = stat.S_IMODE(ctx.secrets_path.stat().st_mode)
    except OSError:
        return not_applicable(check_id, "No secrets file was found.")
    relative = ctx.secrets_path.relative_to(ctx.project_root)
    if mode & 0o077 == 0:
        return ok(check_id, f"{relative} is readable by its owner only.")
    return finding(
        check_id,
        AdvisorState.WARN,
        f"{relative} has mode {mode:04o}; other users can read it.",
        f"Run `chmod 600 {relative}`.",
        details={"mode": f"{mode:04o}"},
    )


def _check_regulated(ctx: AdvisorContext) -> AdvisorCheck:
    check_id = "mode.regulated_off"
    if ctx.regulated:
        return ok(check_id, "Regulated mode is on.")
    return finding(
        check_id,
        AdvisorState.INFO,
        "Regulated mode is off; audit sealing, signatures and surface gating are not enforced.",
        "Set `regulated: true` in phlo.yaml (or PHLO_REGULATED=true).",
    )


def _check_backup_remote(ctx: AdvisorContext) -> AdvisorCheck:
    check_id = "backup.remote_hardening"
    remote = (ctx.project.get("backup") or {}).get("remote")
    if not isinstance(remote, Mapping):
        return finding(
            check_id,
            AdvisorState.INFO,
            "Backups stay on this host in .phlo/backups; no encrypted or immutable "
            "off-host copy is configured.",
            "Add a `backup.remote` block (endpoint, bucket, encryption, object_lock) to "
            "phlo.yaml; `phlo backup create` then uploads each set.",
        )
    protections = [
        label
        for key, label in (("encryption", "server-side encryption"), ("object_lock", "object lock"))
        if remote.get(key)
    ]
    if not protections:
        return finding(
            check_id,
            AdvisorState.INFO,
            "Backups upload to backup.remote without server-side encryption or object lock.",
            "Add `encryption: sse-s3` and `object_lock: {mode: governance, days: 30}` under "
            "backup.remote.",
        )
    return ok(check_id, f"Backups upload to backup.remote with {' and '.join(protections)}.")


def _check_retention(ctx: AdvisorContext) -> AdvisorCheck:
    from phlo.retention.static import retention_declared

    check_id = "data.retention"
    if retention_declared(ctx.project_root, ctx.project):
        return ok(check_id, "Data retention is configured for at least one table.")
    return finding(
        check_id,
        AdvisorState.INFO,
        "No data retention is configured; every table keeps all of its rows and history "
        "indefinitely.",
        "Add `retention={'column': 'event_ts', 'keep': '400d'}` to an ingestion decorator, "
        "or a `retention:` block (table: {column, keep}) to phlo.yaml; `phlo retention run "
        "--dry-run` previews it.",
    )


def _check_access_policies(ctx: AdvisorContext) -> AdvisorCheck:
    from phlo.application.access_policies import check_access_policies
    from phlo.security.access_policy import CAPABILITY, KEY, unlisted_query_readers

    check_id = "data.access_policies"
    try:
        configured = check_access_policies(ctx.project)
    except ValueError as exc:
        return finding(
            check_id,
            AdvisorState.WARN,
            f"The data access policies in phlo.yaml cannot be enforced: {exc}",
            f"Fix the {KEY} key in phlo.yaml, then run phlo services init.",
        )
    if configured is None:
        return finding(
            check_id,
            AdvisorState.INFO,
            "No column masks or row filters configured: every user reads every column and "
            "row of every table, including personal data.",
            f"Add {KEY} (per table: users, column_masks, row_filter) to phlo.yaml with a "
            f"query engine that declares the {CAPABILITY} capability, then run "
            "phlo services init.",
        )
    unlisted = unlisted_query_readers(ctx.project, configured)
    if unlisted:
        return finding(
            check_id,
            AdvisorState.WARN,
            f"Query users with read access that no allow-list names read every unrestricted "
            f"table, while other users are limited to allow-listed tables: "
            f"{', '.join(unlisted)}. Removing a user's last allow-list entry leaves them "
            "like this.",
            f"To hold a user at no access, keep an entry for them with `tables: []` in {KEY}; "
            "to grant them tables, list them. Then run phlo services init.",
        )
    return ok(
        check_id,
        "Column masks or row filters are configured and an installed engine enforces them.",
    )


def _check_dev_sign_in(ctx: AdvisorContext) -> AdvisorCheck:
    check_id = "auth.local_dev_sign_in"
    authentication = ctx.project.get("authentication") or {}
    static = authentication.get("static") or {}
    api_env = (((ctx.project.get("services") or {}).get("phlo-api") or {}).get("environment")) or {}
    flagged = str(api_env.get("PHLO_AUTH_DEV_MODE", ctx.env.get("PHLO_AUTH_DEV_MODE", "")))
    active = (
        authentication.get("provider") == "static" and static.get("dev_mode") is True
    ) or flagged.lower() in {"1", "true", "yes", "on"}
    if not active:
        return ok(check_id, "The local Observatory development sign-in is not active.")
    if (ctx.project_root / RECORD).exists():
        return ok(check_id, "phlo share signs people in by their names in a private network.")
    severity = ctx.severity_for_gap()
    return finding(
        check_id,
        severity,
        "The local Observatory development sign-in is active: anyone who can reach the "
        "UI and API ports is signed in as an administrator.",
        "Replace the `authentication:` block in phlo.yaml with a real provider, drop "
        "PHLO_AUTH_DEV_MODE wherever you set it, then run "
        f"`phlo services init --force` (see {_SECURE_THE_STACK}).",
    )


def _check_default_passwords(ctx: AdvisorContext) -> AdvisorCheck:
    check_id = "secrets.bundled_default_passwords"
    in_use = sorted(
        name for name, value in BUNDLED_DEFAULT_PASSWORDS.items() if ctx.env.get(name) == value
    )
    if not in_use:
        return ok(check_id, "No bundled default password is in use.")
    return finding(
        check_id,
        AdvisorState.WARN,
        "Bundled default passwords are in use: " + ", ".join(in_use) + ".",
        "Set new values in .phlo/secrets/.env; an existing database or bucket keeps "
        "its old password until it is changed there too.",
        details={"variables": in_use},
    )


def _check_regulated_blocked_services(ctx: AdvisorContext) -> AdvisorCheck:
    from phlo.config.project import runs_without_containers
    from phlo.security.gating import HOW_TO_GO_ON, validate_service_selection
    from phlo.security.validation import WITHOUT_CONTAINERS

    check_id = "mode.services_unsupported_in_regulated"
    if runs_without_containers(ctx.project_root):
        if ctx.regulated:
            return finding(
                check_id,
                AdvisorState.WARN,
                "Regulated mode is on, and it cannot work in a project without containers.",
                WITHOUT_CONTAINERS + ".",
            )
        return not_applicable(check_id, "Regulated mode needs a stack that runs in containers.")
    refused = validate_service_selection(
        ctx.services,
        containers=ctx.compose.get("services") or {},
        surfaces=ctx.project.get("surfaces"),
    ).refused
    if not refused:
        return ok(check_id, "No service in this stack is refused in regulated mode.")
    names = ", ".join(refused)
    details = {"services": list(refused), "reasons": refused}
    if ctx.regulated:
        return finding(
            check_id,
            AdvisorState.WARN,
            f"Regulated mode is on and refuses these services: {names}.",
            HOW_TO_GO_ON,
            details=details,
        )
    return finding(
        check_id,
        AdvisorState.INFO,
        f"Regulated mode would refuse these services: {names}.",
        HOW_TO_GO_ON,
        details=details,
    )


def _check_internal_tls(ctx: AdvisorContext) -> AdvisorCheck:
    from phlo.cli.infrastructure.tls_certs import EXPIRY_WARNING_DAYS, certificate_expiries
    from phlo.config.tls import project_tls_enabled, tls_enabled

    check_id = "tls.internal"
    if not (project_tls_enabled(ctx.project) or tls_enabled(ctx.env)):
        return finding(
            check_id,
            ctx.severity_for_gap(),
            "Traffic between the stack's services is not encrypted (internal TLS is off).",
            "Run `phlo services init --tls` (records `tls: {enabled: true}` in phlo.yaml).",
        )
    expiries = certificate_expiries(ctx.phlo_dir / "certs")
    if not expiries:
        return finding(
            check_id,
            AdvisorState.WARN,
            "Internal TLS is on but no certificates were found in .phlo/certs.",
            "Run `phlo services init --tls --force` to generate them.",
        )
    soon = sorted(
        (e for e in expiries if e.days_left < EXPIRY_WARNING_DAYS), key=lambda e: e.days_left
    )
    if soon:
        listed = ", ".join(
            f"{e.name} ({'expired' if e.days_left < 0 else f'{e.days_left} days left'})"
            for e in soon
        )
        return finding(
            check_id,
            AdvisorState.WARN,
            f"TLS certificates expire within {EXPIRY_WARNING_DAYS} days: {listed}.",
            "Run `phlo services init --tls --force` to reissue the leaf certificates "
            "(the CA is kept; delete .phlo/certs/ca.* first to replace an expiring CA).",
            details={"expiring": {e.name: e.days_left for e in soon}},
        )
    nearest = min(expiries, key=lambda e: e.days_left)
    return ok(
        check_id,
        f"Internal TLS is on; the nearest certificate expiry is {nearest.name} "
        f"in {nearest.days_left} days.",
    )


CORE_CHECKS: tuple[Callable[[AdvisorContext], AdvisorCheck], ...] = (
    _check_ports,
    _check_sign_in,
    _check_authorization,
    _check_plaintext_secrets,
    _check_secrets_permissions,
    _check_regulated,
    _check_dev_sign_in,
    _check_default_passwords,
    _check_regulated_blocked_services,
    _check_internal_tls,
    _check_backup_remote,
    _check_retention,
    _check_access_policies,
)


def _provider_checks(ctx: AdvisorContext) -> list[AdvisorCheck]:
    from phlo.application.discovery import discover_capabilities, only_looking
    from phlo.capabilities.registry import get_capability_registry

    results: list[AdvisorCheck] = []

    def warn(problem: str) -> None:
        results.append(
            finding(
                "advisor.project_part",
                AdvisorState.INFO,
                f"A part of the project does not load: {problem}",
                source="advisor",
            )
        )

    try:
        with only_looking(warn):
            discover_capabilities()
        specs = get_capability_registry().list("security_advisor")
    except Exception as exc:
        return [
            finding(
                "advisor.provider_discovery",
                AdvisorState.INFO,
                f"Provider checks could not be loaded: {exc}",
                source="advisor",
            )
        ]
    for spec in sorted(specs, key=lambda item: item.name):
        try:
            results.extend(spec.provider.advise(ctx))
        except Exception as exc:
            results.append(
                finding(
                    f"advisor.provider.{spec.name}",
                    AdvisorState.INFO,
                    f"The {spec.name} checks could not run: {exc}",
                    source=spec.name,
                )
            )
    return results


def run_advisor(project_root: Path | None = None) -> list[AdvisorCheck]:
    """Run core and provider checks; never raises for a single failing check."""
    ctx = build_context(project_root)
    results: list[AdvisorCheck] = []
    for check in CORE_CHECKS:
        try:
            results.append(check(ctx))
        except Exception as exc:
            results.append(
                finding(
                    f"advisor.{getattr(check, '__name__', 'check').removeprefix('_check_')}",
                    AdvisorState.INFO,
                    f"Check could not run: {exc}",
                    source="advisor",
                )
            )
    results.extend(_provider_checks(ctx))
    return results


def summarize(results: Sequence[AdvisorCheck]) -> dict[str, int]:
    """Count results per state."""
    return {state.value: sum(1 for r in results if r.state == state) for state in AdvisorState}


def print_report(results: Sequence[AdvisorCheck]) -> None:
    """Print each check with its state, and the fix that turns it on."""
    marks = {
        AdvisorState.OK: "✓",
        AdvisorState.INFO: "·",
        AdvisorState.WARN: "!",
    }
    show.heading("Security", "this only looks: nothing is blocked or changed")
    show.line()
    for r in results:
        if r.state not in marks:
            continue
        show.line(r.message, symbol=marks[r.state], aside=r.id)
        if r.fix:
            show.line(f"    Fix: {r.fix}")
    counts = summarize(results)
    show.line()
    aside = f"{counts['ok']} on, {counts['info']} to know, {counts['not_applicable']} left out"
    if counts["warn"]:
        show.attention(
            show.count(counts["warn"], "warning"),
            note=aside,
            next=[("phlo doctor --security --strict", "fail on a warning, for CI")],
        )
    else:
        show.done("No warnings", note=aside)


def render_json(results: Sequence[AdvisorCheck]) -> str:
    """Render the shared JSON envelope; warnings carry one line per warn result."""
    from phlo.cli.output import json_envelope

    return json_envelope(
        data={"summary": summarize(results), "checks": [r.to_payload() for r in results]},
        warnings=[f"{r.id}: {r.message}" for r in results if r.state == AdvisorState.WARN],
    )


def has_warnings(results: Sequence[AdvisorCheck]) -> bool:
    """Return whether any result is a warning."""
    return any(r.state == AdvisorState.WARN for r in results)
