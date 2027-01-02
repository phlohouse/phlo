"""Production readiness preflight command.

``phlo services preflight`` evaluates the v1 production trust and readiness
contract (ADR 0047) against the generated project and selected services. It is
read-only apart from an explicitly requested ``--output`` report path, which is
written atomically at mode ``0600``. A failed or unavailable required check
exits non-zero and never contacts a container backend.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace

import click
import httpx
import yaml
from pydantic import TypeAdapter

from phlo.cli import show
from phlo.cli.commands.services.common import load_compose_service_names
from phlo.cli.commands.services.utils import ensure_phlo_dir
from phlo.cli.contract import PhloCommand
from phlo.cli.infrastructure.command import run_command
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.cli.infrastructure.secure_files import write_sensitive_file
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import json_envelope, missing_compose_file_error, user_error
from phlo.config.env import load_project_env
from phlo.config.layout import ACCESS, OLD_ACCESS, access_files_to_move
from phlo.config.process import get_process_settings
from phlo.config.project import (
    get_default_environment,
    get_enabled_disabled_service_names,
    get_environment_targets,
    load_project_model,
    runs_without_containers,
)
from phlo.config.project_file import settings_or_empty
from phlo.config.project_secrets import project_env_layers
from phlo.hostjobs import steps
from phlo.infrastructure.sign_in import (
    LOCAL_SIGN_IN_SERVICES,
    NO_AUTH_AUTHENTICATION,
    is_local_sign_in,
    local_access_token,
    local_subject,
    project_env_values,
    sign_in_details,
)
from phlo.logging import get_logger
from phlo.plugins.compose.secret_env import with_secret_env
from phlo.rbac.config import RBACConfigLoader
from phlo.rbac.models import RolesConfig
from phlo.security.gating import HOW_TO_GO_ON, validate_service_selection
from phlo.security.mode import PHLO_REGULATED_ENV
from phlo.security.production_preflight import (
    ProductionReadinessState,
    run_production_readiness,
)
from phlo.yaml_reader import load_yaml

logger = get_logger(__name__)

_FALSE_STATES = frozenset({ProductionReadinessState.FAILED, ProductionReadinessState.UNAVAILABLE})


def _resolve_environment(phlo_dir: Path, production: bool) -> str:
    """Resolve the environment label: explicit flag wins, else project env files, else dev."""
    if production:
        return "production"
    values: dict[str, str] = {}
    for _, layer in project_env_layers(phlo_dir):
        values.update(layer)
    value = values.get("PHLO_ENVIRONMENT", "dev").strip().lower()
    return value or "dev"


_MARKERS = {
    ProductionReadinessState.PASSED: "ok",
    ProductionReadinessState.NOT_ENABLED: "off",
    ProductionReadinessState.NOT_APPLICABLE: "n/a",
}


def _render_report(report) -> None:
    """Render a concise human table for the readiness report."""
    show.heading("Production readiness", "passed" if report.passed else "failed")
    show.facts(
        {
            "Environment": report.environment,
            "Stage": report.stage.replace("_", " "),
            "Services": ", ".join(report.services) or "none",
        }
    )
    show.line()
    symbols = {"ok": "✓", "off": "·", "n/a": "·"}
    for check in report.checks:
        marker = _MARKERS.get(check.state, check.state.value)
        said = check.message.removeprefix("WARNING:").strip()
        symbol = "!" if check.message.startswith("WARNING:") else symbols.get(marker, "✗")
        show.line(
            f"{check.id.value}: {said}",
            symbol=symbol,
            aside="" if symbol in "✓!" else marker,
        )
    if any(check.state is ProductionReadinessState.NOT_ENABLED for check in report.checks):
        show.note(
            "\nChecks marked off are hardening this project has not turned on; "
            "each is checked once it is on."
        )


def discover_readiness_capabilities() -> None:
    """Load provider plugins so backend and authorization adapters are visible.

    Authentication providers are left out: the report checks the sign-in
    configuration itself, and the OIDC provider would fetch keys on load.
    """
    from phlo.application.discovery import discover_capabilities

    discover_capabilities(authentication=False)


@click.command("preflight", cls=PhloCommand)
@click.option(
    "--production",
    is_flag=True,
    help="Evaluate the production readiness posture (defaults from project env files).",
)
@click.option("--json", "as_json", is_flag=True, help="Emit the stable JSON report.")
@click.option(
    "--live",
    is_flag=True,
    help=(
        "Also observe the running deployment: the identity provider's keys and the "
        "managed grants on each backend, for the hardening the project turned on."
    ),
)
@click.option(
    "--observatory-dev",
    is_flag=True,
    help="Check the local Observatory identity, policy and environment contract.",
)
@click.option(
    "--output",
    "output_path",
    type=click.Path(path_type=Path, dir_okay=False),
    help="Persist the JSON report atomically at mode 0600.",
)
def preflight_cmd(
    production: bool,
    as_json: bool,
    output_path: Path | None,
    observatory_dev: bool,
    live: bool,
) -> None:
    """Evaluate production readiness for the generated stack.

    Only hardening the project turned on (sign-in, TLS, signed audit, an RBAC
    policy, separate workload identities) is checked; the rest is reported as
    off. Anything that is on and broken fails.

    Examples:
        phlo services preflight --production
        phlo services preflight --production --live
        phlo services preflight --production --json
        phlo services preflight --production --json --output .phlo/preflight.json
    """
    phlo_dir = ensure_phlo_dir()
    project_root = Path.cwd()
    project_name = get_project_name()
    compose_file = phlo_dir / "docker-compose.yml"
    environment = _resolve_environment(phlo_dir, production)
    if observatory_dev:
        _observatory_dev_preflight(phlo_dir, production, as_json, output_path)
        return
    service_names = load_compose_service_names(compose_file) if compose_file.exists() else []

    logger.info(
        "services_preflight_requested",
        project_name=project_name,
        environment=environment,
        service_count=len(service_names),
    )

    plan = SimpleNamespace(
        phlo_dir=phlo_dir,
        compose_file=compose_file,
        service_names=service_names,
    )
    discover_readiness_capabilities()
    report = run_production_readiness(
        plan=plan,
        project_root=project_root,
        environment=environment,
        live=live,
    )

    if output_path is not None:
        write_sensitive_file(output_path, report.to_json())
        if not as_json:
            show.detail(f"Wrote: {output_path}")

    if as_json:
        failed_ids = [check.id.value for check in report.checks if check.state in _FALSE_STATES]
        show.raw(
            json_envelope(
                data=json.loads(report.to_json()),
                status="success" if report.passed else "error",
                reason_code=None if report.passed else "production_readiness_failed",
                errors=[f"Readiness check failed: {check}" for check in failed_ids],
            )
        )
        if not report.passed:
            raise click.exceptions.Exit(1)
    else:
        _render_report(report)

    if not report.passed:
        failed_ids = [check.id.value for check in report.checks if check.state in _FALSE_STATES]
        suffix = f" (report written to {output_path})" if output_path is not None else ""
        raise click.ClickException(
            "production readiness failed; checks: " + ", ".join(failed_ids) + suffix
        )


def _is_regulated(root: Path) -> bool:
    """Whether the stack runs in regulated mode: its environment decides before phlo.yaml."""
    said = load_project_env(root).get(PHLO_REGULATED_ENV, "").strip()
    if said:
        return TypeAdapter(bool).validate_python(said)
    return load_project_model(root).regulated is True


def _regulated_mode_refuses_local_sign_in(project: dict, compose_file: Path) -> str | None:
    """Why the built-in way in does not do for regulated mode, or None when accepted.

    The operator accepts the local sign-in like every other service that regulated mode
    refuses. Without any sign-in there is nothing to accept: the API refuses that itself.
    """
    if not is_local_sign_in(project):
        return "Regulated mode needs sign-in. Set up your organisation's sign-in service."
    selection = validate_service_selection(
        LOCAL_SIGN_IN_SERVICES,
        containers=_rendered_services(compose_file),
        surfaces=project.get("surfaces"),
    )
    if not selection.refused:
        return None
    return f"Regulated mode refuses {selection.describe_refused()}. {HOW_TO_GO_ON}"


def _observatory_dev_preflight(
    phlo_dir: Path, production: bool, as_json: bool, output: Path | None
) -> None:
    """Report setup failures separately, without claiming live dependency readiness."""
    compose_file = phlo_dir / "docker-compose.yml"
    if not compose_file.exists():
        raise missing_compose_file_error(".phlo/docker-compose.yml")
    checks = []
    values = {}
    for _, layer in project_env_layers(phlo_dir):
        values.update(layer)
    values.update(os.environ)
    environment = values.get("PHLO_ENVIRONMENT", "development").lower()
    project = _project_document(phlo_dir.parent)
    refused = (
        _regulated_mode_refuses_local_sign_in(project, compose_file)
        if _is_regulated(phlo_dir.parent)
        else None
    )
    checks.append(
        {
            "reason_code": "development_only",
            "passed": not production
            and refused is None
            and environment in {"dev", "development", "local", "test"},
            "message": refused or "Use only a development deployment.",
        }
    )
    compose = {"services": _rendered_services(compose_file)}
    published_by = ("gateway",) if "gateway" in compose["services"] else ("phlo-api", "observatory")
    ports = [
        port for name in published_by for port in compose["services"].get(name, {}).get("ports", [])
    ]
    checks.append(
        {
            "reason_code": "ports_published",
            "passed": bool(ports),
            "message": (
                "Publish the development UI/API ports"
                + (
                    " (warning: beyond loopback, so anyone on the network is signed in "
                    "as the dev user)."
                    if any(
                        not (isinstance(port, str) and port.startswith(("127.0.0.1:", "[::1]:")))
                        for port in ports
                    )
                    else " (loopback only)."
                )
            ),
        }
    )
    checks.append(
        {
            "reason_code": "provider_missing",
            "passed": (is_local_sign_in(project) and _uses_local_sign_in_gateway(compose))
            or project.get("authentication") == NO_AUTH_AUTHENTICATION,
            "message": "Set up the local Observatory with phlo services init --observatory-dev "
            "(add --auth for sign-in).",
        }
    )
    loader = RBACConfigLoader(phlo_dir.parent)
    for name, load in (("roles", loader.load_roles), ("policies", loader.load_policies)):
        try:
            loaded = load()
            valid = bool(loaded.roles) if isinstance(loaded, RolesConfig) else bool(loaded.policies)
        except (OSError, ValueError):
            valid = False
        checks.append(
            {
                "reason_code": f"authorization_{name}_missing",
                "passed": valid,
                "message": f"Provide valid access/{name}.yaml.",
            }
        )
    try:
        get_environment_targets(phlo_dir.parent)
        configured = True
    except (OSError, ValueError, TypeError):
        configured = False
    checks.append(
        {
            "reason_code": "environment_mapping_missing",
            "passed": configured,
            "message": "Configure deployed environments and default_environment in phlo.yaml.",
        }
    )
    passed = all(check["passed"] for check in checks)
    report = {
        "passed": passed,
        "profile": "observatory-dev",
        "checks": checks,
        "live_dependencies_verified": False,
    }
    if output:
        write_sensitive_file(output, json.dumps(report))
    if show.current() is not None:
        # A start says only what stops it.
        if not passed:
            raise user_error(
                "The project is not set up to start Observatory",
                details=[str(check["message"]) for check in checks if not check["passed"]],
                run="phlo services init",
            )
        return
    if as_json:
        show.raw(json.dumps(report))
    else:
        for check in checks:
            show.line(
                f"{check['reason_code']}: {check['message']}",
                symbol="✓" if check["passed"] else "✗",
            )
        show.note("\nThis looks at the setup only, and not at whether the services answer.")
    if not passed:
        raise click.exceptions.Exit(1)


# Schedules, sensors and queued Observatory runs need the daemon; the catalog
# service is only started where the project renders one (a local DuckLake
# stack keeps its catalogue in a file).
ONBOARDING_SERVICES = ("observatory", "dagster", "dagster-daemon", "nessie")


def _onboarding_services() -> tuple[str, ...]:
    """Onboarding targets that the generated Compose actually contains.

    Naming services makes Compose start only them and what they depend on, so
    every rendered service without a Compose profile is named too: a plain
    start brings those up, and one that no onboarding target depends on (a BI
    tool, say) would otherwise never start once the Observatory is enabled.
    """
    compose_file = Path.cwd() / ".phlo" / "docker-compose.yml"
    if not compose_file.exists():
        return ONBOARDING_SERVICES
    rendered = _rendered_services(compose_file)
    return tuple(
        dict.fromkeys(
            (
                *(name for name in ONBOARDING_SERVICES if name in rendered),
                *(
                    name
                    for name, config in rendered.items()
                    if isinstance(config, dict) and not config.get("profiles")
                ),
            )
        )
    )


def _rendered_services(compose_file: Path) -> dict:
    """The generated Compose services by name (empty when the file is unreadable)."""
    try:
        document = load_yaml(compose_file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    services = document.get("services") if isinstance(document, dict) else None
    return services if isinstance(services, dict) else {}


def _opt_in_services() -> tuple[str, ...]:
    """Rendered services that phlo.yaml switched on with an ``enabled_by`` key.

    They depend on nothing the onboarding targets start, so they are named
    here; ``phlo services init`` renders them only when the key is set.
    """
    from phlo.plugins.discovery.services import ServiceDiscovery

    compose_file = Path.cwd() / ".phlo" / "docker-compose.yml"
    if not compose_file.exists():
        return ()
    rendered = set(load_compose_service_names(compose_file))
    return tuple(
        sorted(
            name
            for name, service in ServiceDiscovery().discover().items()
            if service.enabled_by is not None and name in rendered
        )
    )


def _inline_services(project: dict) -> tuple[str, ...]:
    """Rendered services the project declares inline in phlo.yaml.

    The user added them to run with the stack (an S3 emulator its
    ``object_store`` points at, say), and nothing the onboarding targets
    start depends on them, so they are named here.
    """
    from phlo.cli.commands.services.utils import inline_service_definitions

    compose_file = Path.cwd() / ".phlo" / "docker-compose.yml"
    if not compose_file.exists():
        return ()
    rendered = set(load_compose_service_names(compose_file))
    return tuple(
        sorted(
            service.name
            for service in inline_service_definitions(project)
            if service.name in rendered
        )
    )


def _runs_regulated(project: dict) -> bool:
    """Whether this is a regulated stack with the local sign-in.

    Raises when regulated mode refuses that sign-in and the operator did not accept it.
    """
    if not (is_local_sign_in(project) and _is_regulated(Path.cwd())):
        return False
    refused = _regulated_mode_refuses_local_sign_in(
        project, Path.cwd() / ".phlo" / "docker-compose.yml"
    )
    if refused:
        raise user_error(refused)
    return True


def prepare_observatory_start(
    *,
    project: dict,
    opt_in: bool,
    native: bool,
    profile: tuple[str, ...],
    service: tuple[str, ...],
    detach: bool,
    backend_name: str | None,
) -> tuple[tuple[str, ...], tuple[str, str, str] | None]:
    """Activate the saved explicit local profile, never infer identity from missing auth."""
    authentication = project.get("authentication") or {}
    _enabled, disabled = get_enabled_disabled_service_names(project)
    configured_observatory = (
        project.get("services", {}).get("observatory", {}).get("enabled") is True
        and not disabled & {"phlo-api", "observatory"}
        and not (native or profile or service)
    )
    if configured_observatory:
        service = tuple(
            dict.fromkeys(
                (
                    *_onboarding_services(),
                    *_opt_in_services(),
                    *_inline_services(project),
                    *(LOCAL_SIGN_IN_SERVICES if is_local_sign_in(project) else ()),
                    *project.get("services", {}).get("enabled", []),
                )
            )
        )
    persisted = (
        is_local_sign_in(project)
        or (
            authentication.get("provider") == "static"
            and (authentication.get("static") or {}).get("dev_mode") is True
            # A --no-auth stack outside development is reached through its
            # own ingress, not the loopback onboarding.
            and _resolve_environment(Path.cwd() / ".phlo", False)
            in {"dev", "development", "local", "test"}
        )
    ) and configured_observatory
    if persisted and not opt_in and _runs_regulated(project):
        # Its pages are behind an ingress, and not on the loopback ports of the onboarding.
        return service, None
    if not (opt_in or persisted):
        if (
            authentication.get("provider")
            and configured_observatory
            and get_process_settings().phlo_authz_token
            and _resolve_environment(Path.cwd() / ".phlo", False) != "production"
        ):
            return service, (get_default_environment(), *_loopback_observatory_urls(backend_name))
        return service, None
    if native or profile or (service and not configured_observatory) or not detach:
        raise click.UsageError(
            "Local Observatory onboarding uses detached containers; omit --native, --profile, --service and --no-detach."
        )
    return service or _onboarding_services(), prepare_observatory_development(backend_name)


def prepare_observatory_development(backend_name: str | None) -> tuple[str, str, str]:
    """Reuse init only for a fresh stack, then validate the effective port bindings."""
    from phlo.cli.commands.services.init import init_cmd

    root = Path.cwd()
    phlo_dir = root / ".phlo"
    if not (phlo_dir / "docker-compose.yml").exists():
        click.get_current_context().invoke(init_cmd, observatory_dev=True, no_dev=True)
    _observatory_dev_preflight(phlo_dir, False, False, None)
    targets = get_environment_targets(root)
    if len(targets) != 1:
        raise click.ClickException(
            "Local onboarding requires one actual local target. Review phlo.yaml environments; use ordinary services start for a configured multi-environment deployment."
        )
    env, target = next(iter(targets.items()))
    if target.compose_project != get_project_name():
        raise click.ClickException(
            "The local target compose_project must match this generated project. Review phlo.yaml rather than starting another environment."
        )
    return env, *_loopback_observatory_urls(backend_name)


def _loopback_observatory_urls(backend_name: str | None) -> tuple[str, str]:
    """Resolve merged port bindings without forwarding credentials to arbitrary endpoints."""
    phlo_dir = Path.cwd() / ".phlo"
    command = compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name=get_project_name(),
        backend_name=backend_name,
        profiles=("*",),
    )
    result = run_command([*command, "config", "--format", "json"], check=False)
    if result.returncode:
        raise click.ClickException(
            "Cannot resolve generated Compose configuration. Run services preflight and review overrides."
        )
    services = json.loads(result.stdout)["services"]
    urls, exposed = published_observatory_urls(services)
    if exposed:
        # Publishing beyond loopback is the user's choice (--publish-all-interfaces).
        message = (
            f"{' and '.join(exposed)} published beyond loopback: anyone who can reach this "
            "host on the network is signed in as the local dev user."
        )
        logger.warning("observatory_dev_exposed_beyond_loopback", services=exposed)
        show.warning(f"{message}")
    (phlo_dir / "observatory-ready.json").unlink(missing_ok=True)
    return urls[0], urls[1]


def published_observatory_urls(services: dict) -> tuple[list[str], list[str]]:
    """The loopback URLs of phlo-api and the Observatory in a rendered Compose file.

    Also returns the services published beyond loopback. Raises when a port
    is not published exactly once, so no URL is ever guessed.
    """
    urls: list[str] = []
    exposed: list[str] = []
    for service, port in (("phlo-api", 4000), ("observatory", 3000)):
        url, loopback = _ingress_url(services, service, port) or published_service_url(
            services, service, port
        )
        urls.append(url)
        if not loopback:
            exposed.append(service)
    return urls, exposed


def _ingress_url(services: dict, service: str, port: int) -> tuple[str, bool] | None:
    """The same for a port that only the project's ingress serves (``ports.proxy_only``)."""
    if _published_bindings(services, service, port):
        return None
    from phlo.connect.context import ConnectContext
    from phlo.connect.ingress import only_address, published_ingress
    from phlo.plugins.discovery.services import ServiceDiscovery

    known = ServiceDiscovery().discover()
    context = ConnectContext(project_root=Path.cwd(), services=services)
    address = only_address(context, known, service, port)
    ingress = published_ingress(context, known)
    return (address, ingress.loopback_only) if address and ingress else None


class _ThisComputer(httpx.HTTPTransport):
    """Connects to this computer, whatever the name in the address is.

    The ingress answers by name, and not every system finds names that end in
    ``.localhost``. The request may carry a token, so it goes nowhere else either.
    """

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Send it to the same port of this computer, with the name in its Host header."""
        if request.url.host not in {"127.0.0.1", "::1"}:
            request.url = request.url.copy_with(host="127.0.0.1")
        return super().handle_request(request)


def published_service_url(services: dict, service: str, port: int) -> tuple[str, bool]:
    """The URL this machine reaches ``service``'s ``port`` on, and whether it is loopback only.

    Through the sign-in gateway when the stack has one. Raises when the port
    is not published exactly once.
    """
    bindings = _published_bindings(services, service, port)
    if not bindings:
        raise click.ClickException(
            "Local UI/API ports must be published. Review Compose override layers."
        )
    selected = [binding for binding in bindings if str(binding.get("target")) == str(port)]
    if "gateway" in services:
        selected = bindings
    if len(selected) != 1 or not str(selected[0].get("published", "")).isdigit():
        raise click.ClickException("Local UI/API ports must have one explicit published port.")
    host_ip = selected[0].get("host_ip")
    host = "[::1]" if host_ip == "::1" else "127.0.0.1"
    return f"http://{host}:{selected[0]['published']}", host_ip in {"127.0.0.1", "::1"}


def _project_document(project_root: Path) -> dict:
    return settings_or_empty(project_root)


def _uses_local_sign_in_gateway(compose: dict) -> bool:
    services = compose.get("services") or {}
    return all(name in services for name in LOCAL_SIGN_IN_SERVICES)


def _published_bindings(services: dict, service: str, port: int) -> list[dict]:
    """Return the host bindings a browser uses for ``service``'s ``port``.

    With the sign-in gateway in the stack it publishes the port instead of
    the service: on the host port of its entrypoint for that service.
    """
    gateway = services.get("gateway")
    if gateway is None:
        return list(services.get(service, {}).get("ports", []))
    prefix = f"--entrypoints.{service}-{port}.address=:"
    listening = [
        str(item)[len(prefix) :]
        for item in gateway.get("command") or []
        if str(item).startswith(prefix)
    ]
    return [
        binding
        for binding in gateway.get("ports", [])
        if listening and str(binding.get("target")) == listening[0]
    ]


def report_observatory_start(
    phlo_dir: Path,
    urls: tuple[str, str, str] | None,
    backend_name: str | None,
    started_observatory: bool,
) -> None:
    """Never confuse successful container startup with authenticated usability."""
    if urls:
        wait_observatory_development(phlo_dir, *urls, backend_name=backend_name)
    elif started_observatory:
        write_sensitive_file(
            phlo_dir / "observatory-ready.json",
            json.dumps(
                {
                    "schema_version": 1,
                    "state": "verification_required",
                    "observed_at": datetime.now(UTC).isoformat(),
                    "browser_login_verified": False,
                }
            ),
        )
        show.fact(
            "Not checked",
            "whether people can sign in to Observatory: do so at your own address, and look at "
            "/api/v1/readiness\n"
            "with PHLO_AUTHZ_TOKEN set, the next start checks it by itself",
        )


# `exec` starts a fresh process with the image's environment. In dev mode the
# API's entrypoint puts the mounted phlo sources on PYTHONPATH before it starts
# the server, so read that path from the server process (PID 1) and run the
# check against the same code; outside dev mode PID 1 has no such path.
_API_PROCESS_PATH = (
    'p="$(tr "\\000" "\\n" </proc/1/environ 2>/dev/null | sed -n "s/^PYTHONPATH=//p")"; '
    '[ -n "$p" ] && export PYTHONPATH="$p"; exec "$@"'
)


def _with_api_process_path(command: list[str]) -> list[str]:
    """Run ``command`` in the API container with the server process's PYTHONPATH."""
    return ["sh", "-c", _API_PROCESS_PATH, "sh", *command]


#: Timeout of one readiness request when no deadline bounds it, in seconds.
_ATTEMPT_TIMEOUT = 10.0
#: Shortest timeout a readiness request gets as the deadline nears, in seconds.
_LAST_REQUEST_TIMEOUT = 1.0


def _time_left(deadline: float | None) -> float:
    """The timeout of the next readiness request: the time left before ``deadline``."""
    if deadline is None:
        return _ATTEMPT_TIMEOUT
    return max(_LAST_REQUEST_TIMEOUT, deadline - monotonic())


def wait_observatory_development(
    phlo_dir: Path,
    env: str,
    api_url: str,
    ui_url: str,
    *,
    backend_name: str | None = None,
    timeout: float = 180,
) -> None:
    """Publish a usable URL only after authenticated mandatory capability checks."""
    command = compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name=get_project_name(),
        backend_name=backend_name,
        profiles=("*",),
    )
    result = run_command(
        [
            *command,
            "exec",
            "-T",
            "phlo-api",
            *_with_api_process_path(
                with_secret_env(["python", "-m", "phlo.metadata_schema", "--check", "--json"])
            ),
        ],
        check=False,
    )
    try:
        state = json.loads(result.stdout).get("state")
    except (ValueError, TypeError, AttributeError):
        state = None
    if state is None:
        # The check itself did not run: say why instead of claiming a migration.
        detail = (getattr(result, "stderr", "") or getattr(result, "stdout", "") or "").strip()
        raise user_error(
            "Could not check the metadata database schema from the phlo-api container"
            + (f": {detail.splitlines()[-1]}" if detail else "."),
            run="phlo services logs phlo-api",
            reason_code="schema_check_failed",
        )
    # Additive steps ("pending") are applied by each store when it first
    # connects; only a step that needs writers stopped blocks the stack.
    if not (result.returncode in (0, 1) and state in {"current", "pending"}):
        raise user_error(
            "The metadata database schema needs a migration with writers stopped for this "
            "release. No migration was applied.",
            details=["`phlo migrate database apply` backs up and stops writers first."],
            run="phlo migrate database status",
            reason_code="schema_migration_required",
        )
    wait_for_dashboard(phlo_dir, env, api_url, ui_url, timeout=timeout)


def wait_for_dashboard(
    phlo_dir: Path, env: str, api_url: str, ui_url: str, *, timeout: float = 180
) -> None:
    """Publish the Observatory's URL once its dashboard loads for the configured identity."""
    deadline = monotonic() + timeout
    steps.step("First page")
    authentication = load_project_model(phlo_dir.parent).authentication
    auth_config = authentication.model_dump() if authentication else {}
    development = (
        auth_config.get("provider") == "static"
        and (auth_config.get("static") or {}).get("dev_mode") is True
    )
    local = is_local_sign_in(_project_document(phlo_dir.parent))
    env_values = project_env_values(phlo_dir.parent)
    token = get_process_settings().phlo_authz_token
    headers = (
        {"Authorization": f"Bearer {token.get_secret_value()}"}
        if not development and not local and token
        else {}
    )
    method = "development" if development else "local-sign-in" if local else "bearer"
    with httpx.Client(
        timeout=_ATTEMPT_TIMEOUT, trust_env=False, headers=headers, transport=_ThisComputer()
    ) as client:
        while monotonic() < deadline:
            try:
                if local:
                    # Sign in afresh each attempt: the identity provider may
                    # still be starting, and a token expires.
                    client.headers["Authorization"] = f"Bearer {local_access_token(env_values)}"
                checks = _observe_local_dashboard(
                    client,
                    env,
                    api_url,
                    ui_url,
                    development=development,
                    subject=local_subject() if local else None,
                    deadline=deadline,
                )
                if checks is not None:
                    report = {
                        "schema_version": 1,
                        "state": "ready",
                        "observed_at": datetime.now(UTC).isoformat(),
                        "verification_method": method,
                        "browser_login_verified": False,
                        "env": env,
                        "url": f"{ui_url}/?env={env}",
                        "capabilities": checks,
                    }
                    write_sensitive_file(phlo_dir / "observatory-ready.json", json.dumps(report))
                    break
            except click.ClickException as exc:
                if not access_files_to_move(phlo_dir.parent):
                    raise
                raise user_error(
                    f"Who may do what is still in {OLD_ACCESS}/, and phlo now reads it from "
                    f"{ACCESS}/, so it lets nobody in.",
                    details=["`phlo services upgrade` shows a plan that moves it, to apply."],
                    run="phlo services upgrade --output upgrade-plan.json",
                    reason_code="access_files_not_moved",
                ) from exc
            except (httpx.HTTPError, ValueError, KeyError, TypeError, RuntimeError):
                pass
            sleep(2)
        else:
            raise user_error(
                "Observatory is not ready. Services and data have been preserved.",
                details=[
                    "Check the target mapping and /api/v1/readiness, and `phlo services logs`.",
                    "A metadata schema step that needs writers stopped is applied by "
                    "`phlo migrate database apply`; startup never applies one.",
                ],
                run="phlo services preflight --observatory-dev",
                reason_code="observatory_not_ready",
            )
    _say_ready(phlo_dir, ui_url, report["url"], env_values, local=local, development=development)


def _say_ready(
    phlo_dir: Path,
    ui_url: str,
    url: str,
    env_values: dict[str, str],
    *,
    local: bool,
    development: bool,
) -> None:
    """Where the Observatory is, and who can open it."""
    # The address with its environment, which only matters where there are several.
    several = len(_project_document(phlo_dir.parent).get("environments") or {}) > 1
    show.fact("Open", url if several else ui_url, first=True)
    if local:
        details = sign_in_details(env_values)
        show.fact("Sign in", f"as {details['email']}")
        show.then("phlo secrets get PHLO_SIGN_IN_PASSWORD", "see the password")
    elif development:
        where = "this machine only" if _only_here(phlo_dir) else "anyone who can reach it"
        show.fact("Access", f"{where}, no sign-in")
    if runs_without_containers(phlo_dir.parent):
        show.then("phlo share on", "let other people in")
    else:
        show.then("phlo authz --help", "let other people in")
    if _has_generated_preview(phlo_dir):
        show.detail(
            "The Query page and notebook SQL cells read through the read-only "
            "trino-preview service."
        )


def _only_here(phlo_dir: Path) -> bool:
    """Whether only this machine can open the web app. As a process it listens nowhere else."""
    if runs_without_containers(phlo_dir.parent):
        return True
    from phlo.connect.context import load_context
    from phlo.connect.web_pages import web_addresses
    from phlo.plugins.discovery.services import ServiceDiscovery

    page = web_addresses(load_context(phlo_dir.parent), ServiceDiscovery().discover()).get(
        "observatory"
    )
    return page is None or not page.open_to_others


def _has_generated_preview(phlo_dir: Path) -> bool:
    """Return whether the generated stack includes the read-only preview Trino."""
    try:
        document = load_yaml((phlo_dir / "docker-compose.yml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return False
    services = document.get("services") if isinstance(document, dict) else None
    return isinstance(services, dict) and "trino-preview" in services


def _observe_local_dashboard(
    client: httpx.Client,
    env: str,
    api_url: str,
    ui_url: str,
    *,
    development: bool,
    subject: str | None = None,
    deadline: float | None = None,
) -> dict | None:
    """Read the real auth, discovery, dependency and overview contracts independently.

    A slow answer is still an answer: in a lakehouse with a few hundred assets
    the Observatory home page can take longer than a fixed request timeout to
    render, and every attempt would then time out. So each request may use the
    time left before ``deadline``, and none runs past it.
    """
    responses = [
        client.get(f"{api_url}{path}", params=params, timeout=_time_left(deadline))
        for path, params in (
            ("/api/v1/me", {}),
            ("/api/v1/environments", {}),
            ("/api/v1/readiness", {"env": env}),
            ("/api/v1/overview", {"env": env}),
        )
    ]
    if any(response.status_code in {401, 403} for response in responses):
        raise click.ClickException(
            "Local authentication or authorization failed. Review the configured identity and environment-scoped policy; no fallback identity is used."
        )
    if any(response.status_code != 200 for response in responses):
        return None
    me, discovery, readiness, overview = (response.json() for response in responses)
    if (
        not me.get("subject")
        or (development and me["subject"] != "dev_user")
        or (subject is not None and me["subject"] != subject)
        or discovery.get("default_environment") != env
    ):
        raise click.ClickException(
            "The API identity or configured default differs from this local project. Review PHLO_API_URL and project configuration."
        )
    capabilities = readiness.get("capabilities", {})
    if (
        not all(
            capabilities.get(name)
            and all(check.get("state") == "ready" for check in capabilities[name])
            for name in ("orchestration", "problems")
        )
        or readiness.get("env") != env
        or overview.get("env") != env
    ):
        return None
    page = client.get(
        f"{ui_url}/", params={"env": env, "range": "24h"}, timeout=_time_left(deadline)
    )
    if (
        page.status_code != 200
        or "text/html" not in page.headers.get("content-type", "")
        # Any page title of the dashboard: the image can be another version than
        # this CLI, and versions name their first page differently.
        or " · phlo</title>" not in page.text
    ):
        return None
    return capabilities
