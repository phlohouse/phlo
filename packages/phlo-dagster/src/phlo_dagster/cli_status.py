"""Status command for Dagster assets and services.

This module implements the `phlo status` CLI command, providing visibility
into Dagster asset materialization status, freshness, and service health.
It queries the Dagster GraphQL API to retrieve real-time state information.

Features:
    - Asset status: last run (success, failure, cancelled or running), when
      it last wrote, and freshness, from Dagster's record of every run;
      assets Dagster gives no answer for report unknown
    - Service health: Dagster, plus Trino, MinIO and Nessie when the
      project's stack runs them
    - Filtering: By asset group, stale status
    - Output formats: Rich tables or JSON for scripting
    - Color-coded indicators for quick assessment
    - Freshness by each asset's own ``freshness_hours``, else its ``cron``

GraphQL Queries:
    The command queries Dagster's GraphQL API for:
    - Asset definitions and their metadata
    - Materialization history
    - Service health endpoints

Example:
    CLI usage::

        phlo status                    # All assets and services
        phlo status --assets           # Assets only
        phlo status --services         # Services only
        phlo status --group ingestion  # Filter by group
        phlo status --stale            # Only stale assets
        phlo status --json             # JSON output

"""

import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import click
import requests as http_requests
import yaml
from phlo.cli.contract import PhloCommand
from phlo.cli.output import json_envelope
from phlo.config.env import load_project_env, resolve_project_root
from phlo.config.tls import http_scheme, verify_arg
from phlo.descriptions import described
from phlo.infrastructure.sign_in import gateway_auth_headers
from phlo.logging import get_logger
from phlo.orchestrators.asset_schedules import freshness
from phlo.yaml_reader import load_yaml
from requests import exceptions as requests_exceptions
from rich.console import Console
from rich.table import Table

from phlo_dagster.asset_keys import CRON_METADATA, FRESHNESS_METADATA
from phlo_dagster.settings import get_settings

console = Console()
logger = get_logger(__name__)

DEFAULT_SERVICE_PORTS = {
    "dagster": 3000,
    "trino": 8080,
    "minio": 9000,
    "nessie": 19120,
}


def _project_env() -> dict[str, str]:
    """Load project-level Phlo env files for CLI commands run on the host."""
    return load_project_env()


def _project_port(env: dict[str, str], key: str, default: int) -> int:
    """Resolve a project port override, falling back to the service default."""
    value = env.get(key)
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        logger.warning("dagster_status_invalid_port_override", key=key, value=value)
        return default


def _dagster_graphql_url() -> str:
    """Resolve the Dagster GraphQL URL using project env overrides."""
    env = _project_env()
    settings = get_settings()
    dagster_host = env.get("DAGSTER_WEBSERVER_HOST", "localhost")
    dagster_port = _project_port(
        env,
        "DAGSTER_WEBSERVER_PORT",
        _project_port(env, "DAGSTER_PORT", settings.dagster_port),
    )
    return f"http://{dagster_host}:{dagster_port}/graphql"


def _service_health_urls() -> dict[str, str]:
    """Resolve service health URLs using project env overrides."""
    env = _project_env()
    trino_port = _project_port(env, "TRINO_PORT", DEFAULT_SERVICE_PORTS["trino"])
    minio_port = _project_port(env, "MINIO_API_PORT", DEFAULT_SERVICE_PORTS["minio"])
    nessie_port = _project_port(env, "NESSIE_PORT", DEFAULT_SERVICE_PORTS["nessie"])
    # The host ports serve HTTPS once the project turns on internal TLS.
    scheme = http_scheme(env)
    return {
        "trino": f"{scheme}://localhost:{trino_port}/v1/info",
        "minio": f"{scheme}://localhost:{minio_port}/minio/health/ready",
        "nessie": f"{scheme}://localhost:{nessie_port}/api/v1/config",
    }


@click.command(cls=PhloCommand)
@click.option(
    "--assets",
    is_flag=True,
    default=False,
    help="Show assets only",
)
@click.option(
    "--services",
    is_flag=True,
    default=False,
    help="Show services only",
)
@click.option(
    "--group",
    help="Filter by asset group",
)
@click.option(
    "--stale",
    is_flag=True,
    default=False,
    help="Show only assets that failed, never ran or are past their freshness_hours or cron",
)
@click.option(
    "--json",
    "output_json",
    is_flag=True,
    default=False,
    help="JSON output for scripting",
)
def status(
    assets: bool,
    services: bool,
    group: str | None,
    stale: bool,
    output_json: bool,
) -> None:
    """Show the state of assets and services.

    Shows asset materialization status and freshness and service health
    (Dagster, Trino, MinIO, Nessie). Options narrow the view to
    assets or services, filter by group or staleness, and emit JSON for
    scripting; query failures are logged as warnings.
    """
    if not output_json:
        console.print("\n[bold blue]📊 Status Report[/bold blue]\n")

    start_time = time.time()

    # Show both by default if neither is specified
    show_assets = assets or (not assets and not services)
    show_services = services or (not assets and not services)
    logger.info(
        "dagster_status_command_started",
        show_assets=show_assets,
        show_services=show_services,
        group=group,
        stale_only=stale,
        output_json=output_json,
    )

    result = {}
    errors: list[str] = []

    if show_assets:
        try:
            asset_status = _get_asset_status(group=group, stale=stale)
        except click.ClickException as exc:
            errors.append(exc.format_message())
            asset_status = []
        result["assets"] = asset_status
        logger.info(
            "dagster_status_assets_collected",
            asset_count=len(asset_status),
            group=group,
            stale_only=stale,
        )
        if not output_json and not errors:
            _display_asset_status(asset_status)

    if show_services:
        service_status = _get_service_status()
        result["services"] = service_status
        logger.info(
            "dagster_status_services_collected",
            service_count=len(service_status),
        )
        if not output_json:
            _display_service_status(service_status)

    elapsed = time.time() - start_time

    if output_json:
        result["timestamp"] = datetime.now(UTC).isoformat()
        result["elapsed_seconds"] = round(elapsed, 2)
        click.echo(
            json_envelope(
                data=_jsonable(result),
                errors=errors,
                status="partial" if errors and show_services else "error" if errors else "success",
                reason_code="status_incomplete" if errors else "status_collected",
                next_steps=[
                    {
                        "command": "phlo services status --json",
                        "when": "asset status is unavailable",
                    }
                ]
                if errors
                else [],
            )
        )
    else:
        console.print(f"[dim]Query time: {elapsed:.2f}s[/dim]\n")
    if errors:
        if not output_json:
            for error in errors:
                click.echo(f"Error: {error}", err=True)
        raise click.exceptions.Exit(1)
    logger.info(
        "dagster_status_command_finished",
        elapsed_seconds=round(elapsed, 3),
        show_assets=show_assets,
        show_services=show_services,
    )


def _get_asset_status(
    group: str | None = None,
    stale: bool = False,
) -> list[dict[str, Any]]:
    """
    Query the Dagster GraphQL API for asset status dicts with name,
    last_run, status, and freshness.
    """
    assets: list[dict[str, Any]] = []
    logger.debug(
        "dagster_status_asset_query_started",
        group=group,
        stale_only=stale,
    )

    try:
        dagster_url = _dagster_graphql_url()

        # Query asset materializations
        query = """
        {
            assetsOrError {
                __typename
                ... on AssetConnection {
                    nodes {
                        key {
                            path
                        }
                        definition {
                            groupName
                            description
                            metadataEntries {
                                label
                                ... on JsonMetadataEntry { jsonString }
                                ... on TextMetadataEntry { text }
                            }
                        }
                    }
                }
            }
        }
        """

        try:
            response = http_requests.post(
                dagster_url,
                json={"query": query},
                headers=gateway_auth_headers(dagster_url),
                timeout=5,
            )
            response.raise_for_status()
            result = response.json()

            connection = (
                (result.get("data") or {}).get("assetsOrError")
                if isinstance(result, dict)
                else None
            )
            if (
                not isinstance(connection, dict)
                or result.get("errors")
                or connection.get("__typename") not in (None, "AssetConnection")
            ):
                raise click.ClickException("Dagster did not return an asset status result.")
            if result and "data" in result:
                nodes = [
                    asset
                    for asset in result["data"].get("assetsOrError", {}).get("nodes", [])
                    if isinstance(asset, dict)
                ]
                latest = _latest_runs(
                    dagster_url,
                    [(asset.get("key") or {}).get("path") or [] for asset in nodes],
                )
                for asset in nodes:
                    asset_key = asset.get("key") or {}
                    asset_definition = asset.get("definition") or {}
                    asset_path = asset_key.get("path", [])
                    asset_name = "/".join(asset_path) if asset_path else "unknown"
                    asset_group = asset_definition.get("groupName", "")

                    if group and asset_group != group:
                        continue

                    evidence = latest.get(asset_name, AssetRunEvidence(available=False))
                    if evidence.available:
                        last_run = evidence.last_run
                        limit = LoadLimit.of(asset_definition, asset_name)
                        is_stale: bool | None = _check_if_stale(last_run, limit)
                        status_value = (
                            last_run.get("status", "unknown") if last_run else "never_run"
                        )
                        freshness = _get_freshness_indicator(last_run, limit)
                    else:
                        # Dagster could not say: report unknown, never a
                        # made-up never_run/stale state.
                        last_run = None
                        is_stale = None
                        status_value = "unknown"
                        freshness = "unknown"

                    if stale and is_stale is not True:
                        continue

                    status_info = {
                        "name": asset_name,
                        "group": asset_group,
                        "last_run": last_run,
                        "status": status_value,
                        "freshness": freshness,
                        "is_stale": is_stale,
                        "evidence_available": evidence.available,
                    }
                    assets.append(status_info)
        except requests_exceptions.RequestException as exc:
            # An unavailable query must not masquerade as an empty asset list.
            logger.warning(
                "dagster_status_asset_query_failed",
                group=group,
                stale_only=stale,
                error=str(exc),
            )
            raise click.ClickException("Could not query Dagster asset status.") from exc
        except click.ClickException:
            raise
        except Exception as exc:
            logger.warning(
                "dagster_status_asset_query_failed",
                group=group,
                stale_only=stale,
                exc_info=True,
            )

            raise click.ClickException("Could not read Dagster asset status.") from exc

    except click.ClickException:
        raise
    except Exception as exc:
        logger.info(
            "dagster_status_asset_query_client_unavailable",
            group=group,
            stale_only=stale,
            exc_info=True,
        )

        raise click.ClickException("Dagster asset status is unavailable.") from exc

    return assets


@dataclass(frozen=True, slots=True)
class AssetRunEvidence:
    """Per-asset run evidence behind the status report.

    ``available`` is False when Dagster gave no answer for the asset. Such an
    asset displays as unknown and never inherits ``never_run``/``stale`` from
    a default or an empty snapshot. When ``available`` is True, ``last_run`` is
    the asset's last run, or None when it has never run (a real ``never_run``).
    """

    available: bool
    last_run: dict[str, Any] | None = None


_LATEST_RUNS_QUERY = """
query PhloStatusLatestRuns($keys: [AssetKeyInput!]!) {
    assetsLatestInfo(assetKeys: $keys) {
        assetKey { path }
        inProgressRunIds
        latestMaterialization { runId timestamp }
        latestRun { id status startTime endTime }
    }
}
"""

# Dagster run statuses that ended without the asset being written.
_UNSUCCESSFUL_RUN_STATUSES = {"FAILURE": "failure", "CANCELED": "cancelled"}


def _latest_runs(dagster_url: str, paths: list[list[str]]) -> dict[str, AssetRunEvidence]:
    """Ask Dagster for each asset's latest run and materialization.

    Dagster records every run, whichever way it was started (``phlo
    materialize``, a schedule, a sensor or the UI), so it is the evidence
    behind the status report. An asset Dagster gives no answer for, or a
    query that fails, leaves the asset unknown.
    """
    keys = [{"path": path} for path in paths if path]
    if not keys:
        return {}
    try:
        response = http_requests.post(
            dagster_url,
            json={"query": _LATEST_RUNS_QUERY, "variables": {"keys": keys}},
            headers=gateway_auth_headers(dagster_url),
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests_exceptions.RequestException, ValueError) as exc:
        logger.warning("dagster_status_latest_runs_failed", error=str(exc))
        return {}
    infos = (
        (payload.get("data") or {}).get("assetsLatestInfo") if isinstance(payload, dict) else None
    )
    if not isinstance(infos, list):
        errors = payload.get("errors") if isinstance(payload, dict) else None
        logger.warning("dagster_status_latest_runs_unanswered", errors=errors)
        return {}
    evidence: dict[str, AssetRunEvidence] = {}
    for info in infos:
        if not isinstance(info, dict):
            continue
        path = (info.get("assetKey") or {}).get("path") or []
        if path:
            evidence["/".join(path)] = AssetRunEvidence(available=True, last_run=_last_run(info))
    return evidence


def _last_run(info: dict[str, Any]) -> dict[str, Any] | None:
    """The asset's last run as the report shows it, or None if it never ran."""
    materialization = info.get("latestMaterialization") or {}
    run = info.get("latestRun") or {}
    materialized_at = _from_epoch(materialization.get("timestamp"), milliseconds=True)
    if info.get("inProgressRunIds"):
        return {
            "status": "running",
            "run_id": info["inProgressRunIds"][0],
            "timestamp": _from_epoch(run.get("startTime")) if run else None,
            # Freshness still reflects the last write while a new run is under way.
            "written_at": materialized_at,
        }
    unsuccessful = _UNSUCCESSFUL_RUN_STATUSES.get(str(run.get("status") or ""))
    if unsuccessful and run.get("id") != materialization.get("runId"):
        return {
            "status": unsuccessful,
            "run_id": run.get("id"),
            "timestamp": _from_epoch(run.get("endTime") or run.get("startTime")),
            "written_at": materialized_at,
        }
    if materialization:
        return {
            "status": "success",
            "run_id": materialization.get("runId"),
            "timestamp": materialized_at,
        }
    return None


def _from_epoch(value: Any, *, milliseconds: bool = False) -> datetime | None:
    """A Dagster timestamp (seconds, or milliseconds as a string) as a UTC datetime."""
    try:
        number = float(value)
        return datetime.fromtimestamp(number / 1000 if milliseconds else number, tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


@dataclass(frozen=True, slots=True)
class LoadLimit:
    """By when an asset should load, as its definition in Dagster says."""

    hours: tuple[int, int] | None = None
    cron: str | None = None
    turned_off: bool = False

    @classmethod
    def of(cls, definition: dict[str, Any], name: str) -> "LoadLimit":
        """Read it from ``descriptions/``, else the metadata the adapter gave the definition."""
        found = {
            entry.get("label"): entry.get("jsonString") or entry.get("text")
            for entry in definition.get("metadataEntries") or []
            if isinstance(entry, dict)
        }
        said = described(resolve_project_root(), found.get("phlo/relation"), name)
        if said is not None and said.turned_off:
            return cls(turned_off=True)
        hours = found.get(FRESHNESS_METADATA)
        warn, fail = json.loads(hours) if hours else (0, 0)
        if said is not None and said.freshness_hours is not None:
            warn = fail = said.freshness_hours
        return cls(hours=(warn, fail) if fail else None, cron=found.get(CRON_METADATA))


def _check_if_stale(last_run: dict[str, Any] | None, limit: LoadLimit) -> bool:
    """Whether the asset needs a look: it failed, never loaded, or is past its own limit."""
    return _get_freshness_indicator(last_run, limit) not in {
        "fresh",
        "warning",
        "no_limit",
        "turned_off",
    }


def _written_at(last_run: dict[str, Any]) -> datetime | None:
    """When the asset was last written: a run that wrote nothing keeps the earlier write."""
    if "written_at" in last_run:
        return last_run["written_at"]
    return last_run.get("timestamp")


def _get_freshness_indicator(last_run: dict[str, Any] | None, limit: LoadLimit) -> str:
    """``fresh``, ``warning``, ``stale`` or ``no_limit``, or why there is nothing to judge."""
    if limit.turned_off:
        return "turned_off"
    if not last_run:
        return "never_run"

    if last_run.get("status") == "failure":
        return "failed"

    last_run_time = _written_at(last_run)
    if not last_run_time:
        return "never_run" if "written_at" in last_run else "unknown"

    return freshness(limit.hours, limit.cron, last_run_time, datetime.now(UTC))


_HEALTH_CHECKED_SERVICES = {"trino": "Trino", "minio": "MinIO", "nessie": "Nessie"}


def _stack_services() -> set[str] | None:
    """Return the services the project's generated stack runs, or None if unknown.

    A stack without Trino, MinIO or Nessie (for example ``phlo init --stack
    ducklake``) must not report them as down.
    """
    compose_file = resolve_project_root() / ".phlo" / "docker-compose.yml"
    try:
        document = load_yaml(compose_file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(document, dict) or not isinstance(document.get("services"), dict):
        return None
    return set(document["services"])


def _get_service_status() -> dict[str, dict[str, Any]]:
    """Get the health of Dagster and of each health-checked service in the stack."""
    services: dict[str, dict[str, Any]] = {}
    health_urls = _service_health_urls()
    services["dagster"] = _check_dagster_health(_dagster_graphql_url())
    stack = _stack_services()
    for key, name in _HEALTH_CHECKED_SERVICES.items():
        if stack is None or key in stack:
            services[key] = _check_service_health(health_urls[key], name=name)
    logger.info("dagster_status_service_checks_completed", service_count=len(services))

    return services


def _check_dagster_health(url: str) -> dict[str, Any]:
    """Check Dagster health via GraphQL."""
    try:
        start = time.time()
        response = http_requests.post(
            url, json={"query": "{ version }"}, headers=gateway_auth_headers(url), timeout=5
        )
        latency = (time.time() - start) * 1000
        try:
            body = response.json()
        except ValueError:
            body = None
        is_healthy = response.status_code == 200 and isinstance(body, dict) and "data" in body
        if not is_healthy:
            logger.warning(
                "dagster_status_service_health_unhealthy",
                service_name="Dagster",
                status_code=response.status_code,
                latency_ms=round(latency, 1),
            )
        return {
            "name": "Dagster",
            "status": "healthy" if is_healthy else "unhealthy",
            "latency_ms": round(latency, 1),
            "status_code": response.status_code,
        }
    except requests_exceptions.Timeout:
        logger.warning(
            "dagster_status_service_health_timeout",
            service_name="Dagster",
            timeout_seconds=2,
        )
        return {
            "name": "Dagster",
            "status": "timeout",
            "latency_ms": 2000,
            "error": "Request timeout",
        }
    except requests_exceptions.ConnectionError:
        logger.warning(
            "dagster_status_service_health_connection_error",
            service_name="Dagster",
        )
        return {
            "name": "Dagster",
            "status": "down",
            "latency_ms": None,
            "error": "Connection refused",
        }
    except requests_exceptions.RequestException as exc:
        logger.warning(
            "dagster_status_service_health_failed",
            service_name="Dagster",
            error=str(exc),
        )
        return {
            "name": "Dagster",
            "status": "error",
            "latency_ms": None,
            "error": str(exc),
        }


def _check_service_health(
    url: str,
    name: str,
) -> dict[str, Any]:
    """Check if a service is healthy."""
    try:
        start = time.time()
        response = http_requests.get(url, timeout=2, verify=verify_arg(_project_env()))
        latency = (time.time() - start) * 1000  # Convert to ms

        is_healthy = 200 <= response.status_code < 300
        health_status = "healthy" if is_healthy else "unhealthy"
        if not is_healthy:
            logger.warning(
                "dagster_status_service_health_unhealthy",
                service_name=name,
                status_code=response.status_code,
                latency_ms=round(latency, 1),
            )

        return {
            "name": name,
            "status": health_status,
            "latency_ms": round(latency, 1),
            "status_code": response.status_code,
        }
    except requests_exceptions.Timeout:
        logger.warning(
            "dagster_status_service_health_timeout",
            service_name=name,
            timeout_seconds=2,
        )
        return {
            "name": name,
            "status": "timeout",
            "latency_ms": 2000,
            "error": "Request timeout",
        }
    except requests_exceptions.ConnectionError:
        logger.warning(
            "dagster_status_service_health_connection_error",
            service_name=name,
        )
        return {
            "name": name,
            "status": "down",
            "latency_ms": None,
            "error": "Connection refused",
        }
    except Exception as e:
        logger.error(
            "dagster_status_service_health_failed",
            service_name=name,
            error=str(e),
            exc_info=True,
        )
        return {
            "name": name,
            "status": "error",
            "latency_ms": None,
            "error": str(e),
        }


def _jsonable(value):
    """Return a JSON-safe copy of a status payload (datetimes become ISO strings)."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


_STATUS_CELLS = {
    "success": "[green]✓ success[/green]",
    "failure": "[red]✗ failed[/red]",
    "running": "[cyan]… running[/cyan]",
    "cancelled": "[yellow]■ cancelled[/yellow]",
    "never_run": "[dim]never run[/dim]",
}
_FRESHNESS_CELLS = {
    "fresh": "[green]Fresh[/green]",
    "warning": "[yellow]Getting old[/yellow]",
    "no_limit": "[dim]—[/dim]",
    "turned_off": "[dim]Turned off[/dim]",
    "stale": "[red]Stale[/red]",
    "failed": "[red]Failed[/red]",
    "unknown": "[dim]— unknown[/dim]",
}


def _display_asset_status(assets: list[dict[str, Any]]) -> None:
    """Display asset status table."""
    if not assets:
        console.print("[yellow]No assets found[/yellow]")
        return

    table = Table(title="Asset Status", show_header=True, header_style="bold blue")

    table.add_column("Asset Name", style="cyan")
    table.add_column("Group", style="magenta")
    table.add_column("Status", style="white")
    table.add_column("Last Run", style="green")
    table.add_column("Freshness", style="yellow")

    for asset in sorted(assets, key=lambda a: a["name"]):
        status_str = _STATUS_CELLS.get(asset["status"], "[yellow]⚠ unknown[/yellow]")
        freshness = asset["freshness"]
        # Dagster gave no answer: never present unknown as never-run.
        freshness_str = _FRESHNESS_CELLS.get(freshness, "[dim]Never run[/dim]")

        # Last run time
        last_run = asset.get("last_run")
        if freshness == "unknown":
            last_run_str = "[dim]—[/dim]"
        elif last_run and last_run.get("timestamp"):
            ts = last_run["timestamp"]
            age = datetime.now(UTC) - ts
            if age < timedelta(hours=1):
                last_run_str = f"{int(age.total_seconds() / 60)}m ago"
            elif age < timedelta(days=1):
                last_run_str = f"{int(age.total_seconds() / 3600)}h ago"
            else:
                last_run_str = f"{int(age.days)}d ago"
        else:
            last_run_str = "[dim]Never[/dim]"

        table.add_row(
            asset["name"],
            asset.get("group", "-"),
            status_str,
            last_run_str,
            freshness_str,
        )

    console.print(table)


def _display_service_status(services: dict[str, dict[str, Any]]) -> None:
    """Display service health table."""
    table = Table(
        title="Service Health",
        show_header=True,
        header_style="bold blue",
    )

    table.add_column("Service", style="cyan")
    table.add_column("Status", style="white")
    table.add_column("Latency", style="yellow")

    for service_key in sorted(services.keys()):
        service = services[service_key]
        svc_status = service.get("status", "unknown")

        # Status color
        if svc_status == "healthy":
            status_str = "[green]✓ Healthy[/green]"
        elif svc_status == "down":
            status_str = "[red]✗ Down[/red]"
        elif svc_status == "timeout":
            status_str = "[yellow]⚠ Timeout[/yellow]"
        elif svc_status == "unhealthy":
            status_str = "[red]✗ Unhealthy[/red]"
        else:
            status_str = "[yellow]⚠ Error[/yellow]"

        # Latency
        latency = service.get("latency_ms")
        latency_str = f"{latency:.0f}ms" if latency else "[dim]—[/dim]"

        table.add_row(
            service["name"],
            status_str,
            latency_str,
        )

    console.print(table)
