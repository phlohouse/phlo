"""Security contracts for bundled manifests and their generated Compose stack."""

import ast
import re
from functools import cache
from pathlib import Path

import pytest
import yaml

from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.discovery import ServiceDefinition, ServiceDiscovery

ROOT = Path(__file__).resolve().parents[2]


@cache
def manifests() -> tuple[tuple[Path, dict], ...]:
    found: list[tuple[Path, dict]] = []
    for path in (ROOT / "packages").glob("*/src/*/*.yaml"):
        document = yaml.safe_load(path.read_text())
        if isinstance(document, dict) and "name" in document and "compose" in document:
            found.append((path, document))
    return tuple(found)


def test_bundled_manifests_have_no_known_secret_fallbacks() -> None:
    # Empty optional auth values and references to another required secret are
    # not known credentials. Check nested expressions too, without logging values.
    expression = re.compile(r"\$\{([A-Z0-9_]+):-([^}]*)")
    failures = []
    for path, document in manifests():
        for variable, fallback in expression.findall(path.read_text()):
            if (
                re.search(r"PASSWORD|SECRET|TOKEN|CREDENTIAL", variable)
                and fallback
                # Another variable, or a role value bound from the provider's
                # required secret (see phlo.plugins.discovery.service_roles).
                and not fallback.startswith(("${", "{{"))
            ):
                failures.append(f"{path.relative_to(ROOT)}: {variable}")
        for name, config in document.get("env_vars", {}).items():
            if config.get("secret") and config.get("default"):
                failures.append(f"{path.relative_to(ROOT)}: declared {name}")
    assert not failures, failures


_SECRET_NAME = re.compile(r"PASSWORD|SECRET|TOKEN|CREDENTIAL", re.IGNORECASE)
# OpenMetadata's own server seeds an `admin`/`admin` login that phlo does not
# rotate yet; the client default mirrors it until that preview service is
# hardened.
_KNOWN_UPSTREAM_DEFAULTS = {"openmetadata_password", "OPENMETADATA_PASSWORD"}


def _literal_default(node: ast.expr | None) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Call):
        for keyword in node.keywords:
            if keyword.arg == "default":
                return _literal_default(keyword.value)
    return ""


def _python_secret_fallbacks(path: Path) -> list[str]:
    """Return secret-named settings fields or environment-variable reads with literal defaults."""
    found = []
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        name, default = "", ""
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            name, default = node.target.id, _literal_default(node.value)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"get", "getenv"}
            and len(node.args) == 2
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
            and node.args[0].value.isupper()
        ):
            name, default = node.args[0].value, _literal_default(node.args[1])
        if default and _SECRET_NAME.search(name) and name not in _KNOWN_UPSTREAM_DEFAULTS:
            found.append(f"{path.relative_to(ROOT)}:{node.lineno}: {name}")
    return found


def test_python_settings_have_no_known_secret_fallbacks() -> None:
    # A literal credential default lets a missing generated secret pass
    # silently with a value everyone who reads this repository knows.
    sources = [*ROOT.glob("src/phlo/**/*.py"), *ROOT.glob("packages/*/src/**/*.py")]
    failures = [
        failure
        for path in sources
        if "/tests/" not in path.as_posix()
        for failure in _python_secret_fallbacks(path)
    ]
    assert not failures, failures


def test_socket_and_root_exceptions_are_bounded_by_runtime_waivers() -> None:
    register = yaml.safe_load((ROOT / "security/container-waivers.yml").read_text())
    waivers = {item["service"]: item for item in register["runtime_waivers"]}
    used = set()
    for path, document in manifests():
        compose = document.get("compose", {})
        socket = any("/var/run/docker.sock" in mount for mount in compose.get("volumes", []))
        root = str(compose.get("user", "")).split(":")[0] == "0"
        if not socket and (not root or compose.get("restart") == "no"):
            continue
        name = document["name"]
        assert name in waivers, path
        waiver = waivers[name]
        used.add(name)
        assert waiver["image"] == document["image"]
        assert waiver["rationale"] and waiver["compensating_control"]
        if socket:
            assert name in {"alerts-docker", "alloy-docker", "prometheus-docker", "traefik-docker"}
            assert not compose.get("ports")
            assert compose["read_only"] and compose["cap_drop"] == ["ALL"]
            assert all(document["networks"][n]["internal"] for n in compose["networks"])
    assert used == set(waivers)


def test_socket_proxies_list_only_the_containers_of_their_own_project() -> None:
    checked = set()
    for path, document in manifests():
        configs = [
            path.parent / file["source"]
            for file in document.get("files") or []
            if file["source"] == "docker-proxy.cfg"
        ]
        for config in configs:
            assert "com.docker.compose.project%%3D${COMPOSE_PROJECT_NAME}" in config.read_text()
            assert document["compose"]["environment"]["COMPOSE_PROJECT_NAME"]
            checked.add(document["name"])
    assert checked == {"alloy-docker", "prometheus-docker", "traefik-docker"}


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, "/var/run/docker.sock"),
        ({"DOCKER_SOCKET_PATH": "/run/user/1001/docker.sock"}, "/run/user/1001/docker.sock"),
    ],
)
def test_socket_proxies_read_the_configured_host_socket(env: dict[str, str], expected: str) -> None:
    # Rootless Docker serves its socket under $XDG_RUNTIME_DIR, not /var/run.
    placeholder = re.compile(r"\$\{([A-Z0-9_]+):-([^}]*)\}")
    proxies = {}
    for _, document in manifests():
        for mount in document.get("compose", {}).get("volumes", []):
            if not isinstance(mount, str):
                continue
            resolved = placeholder.sub(lambda m: env.get(m.group(1), m.group(2)), mount)
            source, _, target = resolved.partition(":")
            if target.startswith("/var/run/docker.sock"):
                proxies[document["name"]] = source
    assert proxies == {
        "alerts-docker": expected,
        "alloy-docker": expected,
        "prometheus-docker": expected,
        "traefik-docker": expected,
    }


@pytest.mark.parametrize(
    "service_dev,production,expected",
    [(False, False, "false"), (True, False, "true"), (False, True, "false")],
)
def test_hasura_console_requires_explicit_service_development(
    tmp_path, service_dev, production, expected
):
    service = ServiceDefinition.from_yaml(
        ROOT / "packages/phlo-hasura/src/phlo_hasura/service.yaml"
    )
    rendered = yaml.safe_load(
        ComposeGenerator(ServiceDiscovery()).generate_compose(
            [service],
            tmp_path,
            service_dev_mode=service_dev,
            deployment_profile="production" if production else "development",
        )
    )
    environment = rendered["services"]["hasura"]["environment"]
    assert environment["HASURA_GRAPHQL_ENABLE_CONSOLE"] == expected
    assert environment["HASURA_GRAPHQL_DEV_MODE"] == expected


def test_generated_proxy_networks_and_one_shot_dependencies(tmp_path):
    discovery = ServiceDiscovery()
    # Use the public rendering contract with the bundled authored definitions.
    definitions = list(discovery.discover().values())
    rendered = yaml.safe_load(ComposeGenerator(discovery).generate_compose(definitions, tmp_path))
    for client in ("alloy", "traefik"):
        proxy = f"{client}-docker"
        assert rendered["networks"][proxy] == {"internal": True}
        assert proxy in rendered["services"][client]["depends_on"]
        assert rendered["services"][proxy]["networks"] == [proxy]
        assert rendered["services"][proxy]["profiles"] == rendered["services"][client]["profiles"]
    for service, setup in (
        ("loki", "loki-setup"),
        ("prometheus", "prometheus-setup"),
        ("polaris", "polaris-bootstrap"),
    ):
        assert (
            rendered["services"][service]["depends_on"][setup]["condition"]
            == "service_completed_successfully"
        )


def test_plugins_register_without_generated_secrets(monkeypatch) -> None:
    # Discovery runs outside initialised projects (CLI help, doctor, tests):
    # a provider that reads a credential while registering would drop every
    # capability it offers instead of failing at first use.
    from importlib.metadata import entry_points

    from phlo.config.secrets import MissingSecretError

    for name in ("POSTGRES_PASSWORD", "MINIO_ROOT_PASSWORD", "RUSTFS_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY", raising=False)
    failures = []
    for entry in entry_points():
        if not entry.group.startswith("phlo.plugins"):
            continue
        try:
            loaded = entry.load()
            plugin = loaded() if isinstance(loaded, type) else loaded
        except Exception:
            continue
        for attribute in dir(plugin):
            method = getattr(plugin, attribute, None)
            if not attribute.startswith("get_") or not callable(method):
                continue
            try:
                method()
            except MissingSecretError as error:
                failures.append(f"{entry.group}:{entry.name}.{attribute} needs {error.name}")
            except Exception:
                continue
    assert not failures, failures
