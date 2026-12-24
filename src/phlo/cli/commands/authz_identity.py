"""Role setup through the authenticated, signed admin API, never direct storage writes."""

from __future__ import annotations

import hashlib
import ipaddress
import json
from collections.abc import Generator
from contextlib import contextmanager, suppress
from typing import Any
from urllib.parse import quote, urlsplit
from uuid import uuid4

import click
import httpx

from phlo.cli.output import confirm_action, prompt_value


@click.group("identity")
@click.option(
    "--api-url",
    help="Trusted deployment API URL, not a data environment (required).",
)
@click.option("--token", envvar="PHLO_AUTHZ_TOKEN", hidden=True)
@click.pass_context
def identity_group(ctx: click.Context, api_url: str | None, token: str | None) -> None:
    """Inspect roles and assign members using an existing administrator session.

    Supply its access token via PHLO_AUTHZ_TOKEN. First administrators must use
    the deployment's existing authorized bootstrap, not this command.
    """
    # Checked when a subcommand connects, so `identity <command> --help` works
    # without an API URL or token.
    ctx.obj = {"api_url": api_url, "token": token}


def _connection(ctx: click.Context) -> tuple[str, str]:
    api_url, token = ctx.obj["api_url"], ctx.obj["token"]
    if not api_url:
        raise click.UsageError("Missing option '--api-url'.", ctx=ctx.parent)
    url = urlsplit(api_url)
    loopback = url.hostname == "localhost"
    with suppress(ValueError):
        loopback = loopback or ipaddress.ip_address(url.hostname or "").is_loopback
    if (
        not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
        or (url.scheme != "https" and not (url.scheme == "http" and loopback))
    ):
        raise click.UsageError(
            "Use HTTPS, or HTTP on loopback, without credentials/query/fragment."
        )
    if not token:
        raise click.ClickException(
            "Set PHLO_AUTHZ_TOKEN to an existing authenticated access token."
        )
    return api_url.rstrip("/") + "/", token


@contextmanager
def _client(ctx: click.Context) -> Generator[httpx.Client, None, None]:
    api_url, token = _connection(ctx)
    with httpx.Client(
        base_url=api_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
        follow_redirects=False,
    ) as client:
        yield client


_STATUS_HINTS = {
    401: "Sign in again with this deployment's supported provider.",
    403: "This needs an admin, and with `api.second_factor` a recent second sign-in factor too.",
    409: "Record or approval changed. Inspect members before starting a new operation.",
    422: "Check supported roles and request values.",
    503: "Identity storage or policy backend is unavailable. Restore it before retrying.",
}


def _request(client: httpx.Client, method: str, path: str, **kwargs: Any) -> Any:
    try:
        response = client.request(method, path, **kwargs)
    except httpx.RequestError as exc:
        raise _unavailable() from exc
    # Read the status rather than catch raise_for_status(): a test client may
    # be built on another httpx distribution with its own exception classes.
    if response.status_code >= 400:
        raise click.ClickException(
            f"API returned {response.status_code}. "
            + _STATUS_HINTS.get(response.status_code, "Check the deployment API and audit logs.")
        )
    try:
        return response.json()
    except ValueError as exc:
        raise _unavailable() from exc


def _unavailable() -> click.ClickException:
    return click.ClickException(
        "API response unavailable. Inspect current state; retry uncertain writes only with "
        "the same operation ID, expected version and exact payload."
    )


@identity_group.command("roles")
@click.pass_context
def roles(ctx: click.Context) -> None:
    """List supported assignments and candidate policy rules, not guaranteed grants."""
    with _client(ctx) as client:
        click.echo(json.dumps(_request(client, "GET", "api/v1/admin/roles"), indent=2))


@identity_group.command("members")
@click.pass_context
def members(ctx: click.Context) -> None:
    """List installation-wide managed assignments and current versions."""
    with _client(ctx) as client:
        click.echo(json.dumps(_request(client, "GET", "api/v1/admin/members"), indent=2))


@identity_group.command("permissions")
@click.argument("action")
@click.argument("resource_type")
@click.argument("resource_id")
@click.option(
    "--environment", default=None, help="Decision context, never authentication selection."
)
@click.pass_context
def permissions(
    ctx: click.Context, action: str, resource_type: str, resource_id: str, environment: str | None
) -> None:
    """Evaluate your session for a resource identity with no resource attributes.

    Operations still enforce their own full resource context and workflow checks.
    """
    params = {"action": action, "resource_type": resource_type, "resource_id": resource_id}
    if environment is not None:
        params["environment"] = environment
    with _client(ctx) as client:
        click.echo(
            json.dumps(_request(client, "GET", "api/v1/admin/permissions", params=params), indent=2)
        )


@identity_group.command("assign")
@click.argument("subject")
@click.option(
    "--role", "role_names", multiple=True, help="Complete replacement set; repeat for each role."
)
@click.option("--expected-version", type=click.IntRange(min=0), default=None)
@click.option("--justification", default=None)
@click.option(
    "--operation-id", default=None, help="Reuse only for an exact retry of this operation."
)
@click.option("--yes", is_flag=True, help="Confirm the displayed complete role replacement.")
@click.pass_context
def assign(
    ctx: click.Context,
    subject: str,
    role_names: tuple[str, ...],
    expected_version: int | None,
    justification: str | None,
    operation_id: str | None,
    yes: bool,
) -> None:
    """Review and sign a member's complete role set, preserving identity metadata.

    Omit --role for an interactive prompt defaulting to all existing roles.
    New subjects are user identities; invitation/service-account setup stays in Members.
    """
    with _client(ctx) as client:
        catalog = _request(client, "GET", "api/v1/admin/roles")
        supported = {item["name"] for item in catalog["items"] if item["assignable"]}
        current = next(
            (
                item
                for item in _request(client, "GET", "api/v1/admin/members")["items"]
                if item["subject"] == subject
            ),
            None,
        )
        if not role_names:
            if yes:
                raise click.UsageError("--yes requires an explicit complete --role set.")
            click.echo("Supported roles: " + ", ".join(sorted(supported)))
            role_names = tuple(
                prompt_value(
                    "Complete role set (comma separated)",
                    how="--role",
                    action=f"assign roles to {subject}",
                    default=",".join(current["roles"]) if current else "viewer",
                ).split(",")
            )
        selected = sorted({role.strip() for role in role_names})
        if not selected or set(selected) - supported:
            raise click.UsageError("Choose only supported role names from the catalog.")
        version = (
            expected_version
            if expected_version is not None
            else current["version"]
            if current
            else 0
        )
        values = {
            "roles": selected,
            "active": current["active"] if current else True,
            "email": current["email"] if current else None,
            "principal_type": current["principal_type"] if current else "user",
        }
        operation_id = operation_id or str(uuid4())
        click.echo(
            json.dumps(
                {
                    "subject": subject,
                    "scope": "installation",
                    "expected_version": version,
                    "previous_roles": current["roles"] if current else [],
                    "replacement": values,
                    "operation_id": operation_id,
                },
                indent=2,
            )
        )
        confirm_action("Sign and apply this complete assignment?", yes=yes, abort=True)
        if not justification:
            if yes:
                raise click.UsageError("--yes requires --justification.")
            justification = prompt_value(
                "Justification", how="--justification", action=f"assign roles to {subject}"
            )
        if not justification.strip():
            raise click.UsageError("A non-empty justification is required.")
        digest = hashlib.sha256(
            json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        signature = _request(
            client,
            "POST",
            "api/v1/signatures",
            json={
                "action": "admin.member.roles.change",
                "target_type": "member",
                "target_id": subject,
                "target_version": f"{version}:{digest}",
                "meaning": "approved",
                "justification": justification,
            },
            headers={"Idempotency-Key": f"signature:{operation_id}"},
        )
        result = _request(
            client,
            "PATCH",
            f"api/v1/admin/members/{quote(subject, safe='')}/roles",
            json={**values, "expected_version": version, "signature_id": signature["signature_id"]},
            headers={"Idempotency-Key": operation_id},
        )
        click.echo(json.dumps(result, indent=2))
