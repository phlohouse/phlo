"""Tests for phlo-api authentication helpers and service definition.

Covers provider resolution precedence: a provider registered via phlo.yaml
capabilities wins unless an env-configured provider is set, conflicting
registrations are rejected, and the declared authentication method must
match the provider. Also asserts contract properties of the packaged API
service (forward-auth middleware, no docker socket mount, portable build
context, no unauthenticated Traefik route).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
import yaml
from packaging.requirements import Requirement
from phlo.capabilities import AuthenticationProviderSpec, clear_all_capabilities
from phlo.capabilities.registry import register_capability
from phlo.infrastructure.config import clear_config_cache
from starlette.requests import Request

from phlo_api.api.authentication import (
    create_request_context,
    get_authentication_provider,
    get_request_principal,
)


def teardown_function() -> None:
    clear_all_capabilities()
    clear_config_cache()


def _write_phlo_config(tmp_path: Path, content: str) -> None:
    (tmp_path / "phlo.yaml").write_text(content)


def _load_packaged_definition(name: str) -> dict[str, Any]:
    definition_path = files("phlo_api") / name
    with definition_path.open() as f:
        return yaml.safe_load(f)


def _container_variables(definition: dict[str, Any]) -> dict[str, Any]:
    """Variables the container process receives: its environment plus secret_env."""
    return {
        **definition["compose"]["environment"],
        **definition.get("secret_env", {}).get("variables", {}),
    }


class _DummyAuthenticationProvider:
    pass


def test_get_authentication_provider_uses_phlo_yaml(monkeypatch, tmp_path: Path) -> None:
    provider = _DummyAuthenticationProvider()
    register_capability(
        "authentication_provider", AuthenticationProviderSpec(name="proxy", provider=provider)
    )

    _write_phlo_config(
        tmp_path,
        """
authentication:
  provider: proxy
""".lstrip(),
    )
    monkeypatch.delenv("PHLO_AUTHENTICATION_PROVIDER", raising=False)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    clear_config_cache()

    assert get_authentication_provider() is provider


def test_conflicting_env_authentication_provider_is_rejected(monkeypatch, tmp_path: Path) -> None:
    proxy_provider = _DummyAuthenticationProvider()
    static_provider = _DummyAuthenticationProvider()
    register_capability(
        "authentication_provider", AuthenticationProviderSpec(name="proxy", provider=proxy_provider)
    )
    register_capability(
        "authentication_provider",
        AuthenticationProviderSpec(name="static", provider=static_provider),
    )

    _write_phlo_config(
        tmp_path,
        """
authentication:
  provider: proxy
""".lstrip(),
    )
    monkeypatch.setenv("PHLO_AUTHENTICATION_PROVIDER", "static")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    clear_config_cache()

    with pytest.raises(RuntimeError, match="Conflicting authentication settings"):
        get_authentication_provider()


def test_empty_env_authentication_provider_falls_back_to_phlo_yaml(
    monkeypatch, tmp_path: Path
) -> None:
    provider = _DummyAuthenticationProvider()
    register_capability(
        "authentication_provider", AuthenticationProviderSpec(name="proxy", provider=provider)
    )

    _write_phlo_config(
        tmp_path,
        """
authentication:
  provider: proxy
""".lstrip(),
    )
    monkeypatch.setenv("PHLO_AUTHENTICATION_PROVIDER", "")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    clear_config_cache()

    assert get_authentication_provider() is provider


def test_the_provider_in_phlo_yaml_and_the_environment_must_match(monkeypatch) -> None:
    from phlo_api.api.authentication import get_authentication_provider

    monkeypatch.setenv("PHLO_AUTHENTICATION_PROVIDER", "jwt")
    monkeypatch.setattr(
        "phlo.config.project.get_authentication_provider_config", lambda _root: "proxy"
    )

    with pytest.raises(RuntimeError, match="Conflicting authentication settings"):
        get_authentication_provider()


def test_phlo_api_route_takes_sign_in_from_the_stack() -> None:
    """The API's ingress route names no sign-in middleware of its own.

    Sign-in is the project's choice: the generator attaches the sign-in
    service's middlewares to every ingress route of a stack that has it.
    """
    labels = _load_packaged_definition("service.yaml")["compose"]["labels"]

    assert labels["traefik.enable"] == "true"
    assert labels["traefik.http.routers.phlo-api.rule"] == (
        "Host(`${PHLO_API_HOST:-api.${TRAEFIK_DOMAIN:-phlo.localhost}}`) && !PathPrefix(`/oauth2/`)"
    )
    assert not [key for key in labels if "middlewares" in key]


def test_oauth2_proxy_access_token_is_forwarded_as_bearer_without_trusting_identity_headers(
    monkeypatch,
) -> None:
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/me",
            "query_string": b"",
            "headers": [
                (b"x-auth-request-access-token", b"signed-token"),
                (b"x-forwarded-user", b"attacker"),
                (b"x-forwarded-groups", b"admin"),
            ],
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 1234),
            "scheme": "http",
        }
    )

    context = create_request_context(request)

    assert context.headers["authorization"] == "Bearer signed-token"

    forged = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/me",
            "query_string": b"",
            "headers": [
                (b"x-forwarded-user", b"attacker"),
                (b"x-forwarded-groups", b"admin"),
            ],
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 1234),
            "scheme": "http",
        }
    )
    monkeypatch.setattr(
        "phlo_api.api.authentication.get_authentication_provider",
        lambda: type("Provider", (), {"current_principal": lambda self, _context: None})(),
    )

    assert get_request_principal(forged) is None


def test_direct_bearer_authorization_takes_precedence_over_forwarded_token() -> None:
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/me",
            "query_string": b"",
            "headers": [
                (b"authorization", b"Bearer direct-token"),
                (b"x-auth-request-access-token", b"proxy-token"),
            ],
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 1234),
            "scheme": "http",
        }
    )

    assert create_request_context(request).headers["authorization"] == "Bearer direct-token"


def test_oidc_jwks_outage_returns_service_unavailable(monkeypatch) -> None:
    from fastapi import HTTPException
    from phlo.security.oidc_identity import OIDCVerificationUnavailable

    class UnavailableProvider:
        def current_principal(self, _context):
            raise OIDCVerificationUnavailable

    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/me",
            "query_string": b"",
            "headers": [],
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 1234),
            "scheme": "http",
        }
    )
    monkeypatch.setenv("PHLO_IDENTITY_AUTHORITY_ENABLED", "0")
    monkeypatch.setattr(
        "phlo_api.api.authentication.get_authentication_provider", lambda: UnavailableProvider()
    )

    with pytest.raises(HTTPException) as error:
        get_request_principal(request)

    assert error.value.status_code == 503


def test_phlo_api_takes_its_observability_reader_from_the_stack() -> None:
    """The API names no telemetry backend: the one in the stack hands it a reader."""
    service_defn = _load_packaged_definition("service.yaml")

    assert {"telemetry", "observability"} <= set(service_defn["client_of"])
    assert not any(name.startswith("CLICKSTACK_") for name in _container_variables(service_defn))
    # A natively run API has no stack to take settings from, so it reads its own.
    dev_env = service_defn["dev"]["environment"]
    assert dev_env["CLICKSTACK_QUERY_URL"] == "${CLICKSTACK_QUERY_URL:-}"


def test_phlo_api_service_passes_v1_operator_gates_without_enabling_them() -> None:
    service_defn = _load_packaged_definition("service.yaml")
    operator_settings = (
        "PHLO_V1_PREVIEW_SERVER_LIMITS_CONFIGURED",
        "PHLO_V1_PREVIEW_TRINO_PASSWORD_PROD",
        "PHLO_V1_PREVIEW_TRINO_PASSWORD_STAGING",
        "PHLO_V1_PREVIEW_CATALOGS",
        "PHLO_V1_QUERY_SINGLE_REPLICA",
        "PHLO_V1_ACTIONS_SINGLE_REPLICA",
        "PHLO_V1_ACTIONS_SINGLE_PROCESS",
        "PHLO_V1_ACTIONS_REF_TAG_CONTRACT",
        "PHLO_V1_BRANCH_CHECK_JOBS",
    )

    for environment in (
        _container_variables(service_defn),
        service_defn["dev"]["environment"],
    ):
        for setting in operator_settings:
            assert environment[setting] == f"${{{setting}:-}}"

    assert service_defn["compose"]["environment"]["TRINO_URL"] == "${TRINO_URL:-http://trino:8080}"
    assert service_defn["env_vars"]["PHLO_V1_PREVIEW_TRINO_PASSWORD_PROD"]["secret"] is True
    assert service_defn["env_vars"]["PHLO_V1_PREVIEW_TRINO_PASSWORD_STAGING"]["secret"] is True
    assert service_defn["env_vars"]["PHLO_V1_BRANCH_CHECK_JOBS"]["default"] == ""


def test_phlo_api_passes_oidc_settings_to_compose_and_dev_process() -> None:
    service_defn = _load_packaged_definition("service.yaml")
    # Empty, so that phlo.yaml decides whatever nobody sets here.
    oidc_settings = (
        "PHLO_AUTHENTICATION_PROVIDER",
        "PHLO_AUTH_JWT_SECRET",
        "PHLO_AUTH_JWT_ISSUER",
        "PHLO_AUTH_JWT_AUDIENCE",
        "PHLO_AUTH_JWT_JWKS_URL",
        "PHLO_AUTH_JWT_GROUPS_CLAIM",
        "PHLO_AUTH_JWT_CA_FILE",
        "PHLO_AUTH_JWT_LEEWAY",
        "PHLO_AUTH_JWT_JWKS_CACHE_TTL_SECONDS",
        "PHLO_AUTH_JWT_REFRESH_MIN_INTERVAL_SECONDS",
    )

    for environment in (
        _container_variables(service_defn),
        service_defn["dev"]["environment"],
    ):
        for setting in oidc_settings:
            assert environment[setting] == f"${{{setting}:-}}", setting


def test_phlo_api_service_does_not_mount_docker_socket_by_default() -> None:
    service_defn = _load_packaged_definition("service.yaml")
    compose_config = service_defn["compose"]

    mounts = [*compose_config.get("volumes", []), *compose_config.get("devices", [])]
    assert not any("/var/run/docker.sock" in str(mount) for mount in mounts)


def test_phlo_api_service_persists_operation_audit_beside_idempotency_state() -> None:
    volumes = _load_packaged_definition("service.yaml")["compose"]["volumes"]

    assert "../:/app:ro" in volumes
    assert "../.phlo/state:/app/.phlo/state" in volumes
    assert "../.phlo/audit:/app/.phlo/audit" in volumes


def test_phlo_api_service_build_context_is_package_portable() -> None:
    service_defn = _load_packaged_definition("service.yaml")

    build_args = service_defn["build"]["args"]
    assert service_defn["build"]["context"] == "."
    assert service_defn["build"]["dockerfile"] == "phlo-api/Dockerfile"
    assert build_args["PHLO_VERSION"] == "${PHLO_VERSION:-}"
    assert build_args["PHLO_API_VERSION"] == "${PHLO_API_VERSION:-}"
    assert build_args["PHLO_WHEELHOUSE"] == "${PHLO_WHEELHOUSE:-}"

    assert service_defn["env_vars"]["PHLO_VERSION"]["package"] == "phlo"
    assert service_defn["env_vars"]["PHLO_API_VERSION"]["package"] == "phlo-api"


def test_phlo_api_installs_the_durable_settings_store_provider() -> None:
    pyproject = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    dependencies = tomllib.loads(pyproject)["project"]["dependencies"]
    requirements = [Requirement(dependency) for dependency in dependencies]

    assert any(req.name == "phlo-postgres" and req.marker is None for req in requirements)


@pytest.mark.parametrize("extras", ["", "dlt"])
def test_phlo_api_entrypoint_stages_read_only_dev_sources_before_installing(
    tmp_path: Path,
    extras: str,
) -> None:
    workspace = tmp_path / "workspace"
    api_source = workspace / "packages" / "phlo-api"
    postgres_source = workspace / "packages" / "phlo-postgres"
    (api_source / "src" / "phlo_api").mkdir(parents=True)
    (postgres_source / "src" / "phlo_postgres").mkdir(parents=True)
    (workspace / "src" / "phlo").mkdir(parents=True)
    for name, text in (
        ("pyproject.toml", "[project]\nname = 'phlo'\n"),
        ("README.md", ""),
        ("LICENSE", ""),
    ):
        (workspace / name).write_text(text)
    (api_source / "pyproject.toml").write_text(
        "[project]\nname = 'phlo-api'\n[project.optional-dependencies]\ndlt = ['phlo-dlt>=0.19']\n"
    )
    (api_source / "src" / "phlo_api" / "__init__.py").write_text("# local API source\n")
    # The entrypoint reads the extras' packages with the workspace's own script.
    shutil.copy(
        Path(__file__).resolve().parents[1] / "src" / "phlo_api" / "dev_workspace.py",
        api_source / "src" / "phlo_api" / "dev_workspace.py",
    )
    (postgres_source / "pyproject.toml").write_text("[project]\nname = 'phlo-postgres'\n")
    (postgres_source / "src" / "phlo_postgres" / "__init__.py").write_text(
        "# local provider source\n"
    )
    for name in ("phlo-dlt", "phlo-lineage"):
        package = workspace / "packages" / name
        package.mkdir()
        (package / "pyproject.toml").write_text(f"[project]\nname = '{name}'\n")
    for path in workspace.rglob("*"):
        path.chmod(0o555 if path.is_dir() else 0o444)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    install_log = tmp_path / "install-paths"
    invocations = tmp_path / "invocations"
    invocations.touch()
    fake_uv = bin_dir / "uv"
    fake_uv.write_text(
        "#!/bin/sh\n"
        '[ -d "$UV_CACHE_DIR" ] && [ -w "$UV_CACHE_DIR" ] || exit 4\n'
        "[ \"$1 $2 $3\" = 'pip install --target' ] || exit 2\n"
        '[ -d "$4" ] && [ -w "$4" ] || exit 2\n'
        '[ "$4" != "$PHLO_DEV_ROOT/site-packages" ] || exit 3\n'
        "[ \"$5\" = '--reinstall' ] || exit 2\n"
        # Every workspace package goes into one resolution, as `-e <path>` pairs.
        # The whole workspace is not there, so phlo's uv sources must not be read.
        "[ \"$6\" = '--no-sources' ] || exit 2\n"
        "shift 6\n"
        'while [ "$#" -gt 0 ]; do\n'
        "  [ \"$1\" = '-e' ] || exit 2\n"
        '  printf \'%s\\n\' "$2" >> "$INSTALL_LOG"\n'
        '  [ "$2" != "$PHLO_DEV_ROOT/packages/phlo-api" ] || exit 3\n'
        '  [ "$2" != "$PHLO_DEV_ROOT/packages/phlo-postgres" ] || exit 3\n'
        "  shift 2\n"
        "done\n"
        '[ "$(wc -l < "$INVOCATIONS")" -eq 0 ] || exit 5\n'
        'echo run >> "$INVOCATIONS"\n'
    )
    fake_uv.chmod(0o755)
    entrypoint = Path(__file__).resolve().parents[1] / "src" / "phlo_api" / "entrypoint.sh"

    result = subprocess.run(
        ["sh", str(entrypoint), "true"],
        env={
            **os.environ,
            "PHLO_DEV_MODE": "true",
            "PHLO_DEV_ROOT": str(workspace),
            "PHLO_API_EXTRAS": extras,
            "UV_CACHE_DIR": str(tmp_path / "uv-cache"),
            "TMPDIR": str(tmp_path),
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "INSTALL_LOG": str(install_log),
            "INVOCATIONS": str(invocations),
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    install_paths = install_log.read_text().splitlines()
    # With phlo itself, for dependencies that the image's own phlo did not have.
    expected = {"phlo", "phlo-api", "phlo-postgres"} | ({"phlo-dlt"} if extras else set())
    assert {Path(path).name for path in install_paths} == expected
    assert all(Path(path).is_dir() for path in install_paths)
    assert all(workspace not in Path(path).parents for path in install_paths)
    assert all(Path(path).stat().st_mode & 0o200 for path in install_paths)


def test_phlo_api_passes_postgres_settings_to_durable_storage() -> None:
    service = _load_packaged_definition("service.yaml")
    compose_env = _container_variables(service)
    dev_env = service["dev"]["environment"]

    assert compose_env["POSTGRES_HOST"] == "postgres"
    assert compose_env["POSTGRES_PORT"] == "5432"
    assert dev_env["POSTGRES_HOST"] == "127.0.0.1"
    assert dev_env["POSTGRES_PORT"] == "${POSTGRES_PORT:-10000}"
    for environment in (compose_env, dev_env):
        assert environment["POSTGRES_USER"] == "${POSTGRES_USER:-phlo}"
        assert environment["POSTGRES_PASSWORD"] == (
            "${POSTGRES_PASSWORD:?Run phlo services init to generate POSTGRES_PASSWORD}"
        )
        assert environment["POSTGRES_DB"] == "${POSTGRES_DB:-phlo}"
