"""Credentials reach service processes from files, not container configuration."""

import os
import re
import subprocess
from pathlib import Path
from typing import cast

import pytest
import yaml
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from phlo.config.project_secrets import ProjectSecretsError, render_runtime_secrets
from phlo.plugins.compose import secret_env
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.compose.secret_env import (
    PROJECT_SECRETS_PATH,
    SECRET_ENV_PATH,
    apply_secret_env,
    declares_secret_env,
    with_secret_env,
)
from phlo.plugins.discovery import ServiceDefinition, ServiceDiscovery

ROOT = Path(__file__).resolve().parents[2]

# Nothing may keep a credential in its container configuration.
_ENVIRONMENT_EXCEPTIONS: set[tuple[str, str]] = set()
# Names that look secret but hold a path, a flag or a public identifier.
_NOT_SECRET = re.compile(
    r"_FILE$|_FILES$|_FILE_PATH$|_ISSUER$|_KEY_ID$|PASS_ACCESS_TOKEN$|SKIP_JWT_BEARER_TOKENS$|_ENABLED$"
)
_SECRET_NAME = re.compile(r"PASSWORD|SECRET|TOKEN|CREDENTIAL|_PWD$|PRIVATE_KEY")


@pytest.fixture(autouse=True)
def _isolate_discovery_environment(monkeypatch):
    # Discovering the bundled Spark provider sets this process-wide variable.
    monkeypatch.setenv("SPARK_LOCAL_IP", os.environ.get("SPARK_LOCAL_IP", "127.0.0.1"))


def _run_loader(script: str, tmp_path: Path, project: str | None, service: str | None):
    """Run a loader script against temporary files instead of /run/secrets."""
    project_file, service_file = tmp_path / "project.env", tmp_path / "service.env"
    if project is not None:
        project_file.write_text(project)
    if service is not None:
        service_file.write_text(service)
    script = script.replace(PROJECT_SECRETS_PATH, str(project_file)).replace(
        SECRET_ENV_PATH, str(service_file)
    )
    return subprocess.run(
        ["/bin/sh", "-c", script, "phlo-secret-env", "env"],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin"},
    )


def _environment(output: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in output.split("\n") if "=" in line)


def test_loader_exports_values_verbatim_and_lets_the_service_file_win(tmp_path) -> None:
    result = _run_loader(
        secret_env._LOADER_SCRIPT,
        tmp_path,
        project=(
            "# comment\nexport QUOTED='a b'\nDOUBLE=\"x\"\nSHARED=project\n"
            "nessie.catalog.secrets.key.secret=project\n"
        ),
        service="RAW=$HOME`id`;'\"=x\nSHARED=service\nnessie.catalog.secrets.key.secret=s3c\n",
    )
    assert result.returncode == 0, result.stderr
    environment = _environment(result.stdout)
    assert environment["QUOTED"] == "a b"
    assert environment["DOUBLE"] == "x"
    assert environment["RAW"] == "$HOME`id`;'\"=x"
    assert environment["SHARED"] == "service"
    # Property-style names cannot be exported by a shell; they go through env,
    # and the service file still wins.
    assert environment["nessie.catalog.secrets.key.secret"] == "s3c"


@settings(
    # Each example overwrites both files; no filesystem state carries into the next one.
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    value=st.text(st.characters(exclude_categories=("Cs",), exclude_characters="\x00\n\r")),
    name=st.sampled_from(["API_TOKEN", "nessie.catalog.secrets.key.secret"]),
)
@example(value="$(touch injected)`touch injected`;'\"=$HOME # literal", name="API_TOKEN")
@example(value="", name="API_TOKEN")
def test_generated_secret_file_delivers_literal_values(tmp_path, value: str, name: str) -> None:
    marker = tmp_path / "injected"
    value = value.replace("touch injected", f"touch {marker}")
    config = {"entrypoint": ["env"], "environment": {name: value, "PLAIN": "keep"}}
    _, definition = apply_secret_env("svc", {"variables": {name: "default-must-not-win"}}, config)
    # Compose turns $$ into $ before starting the wrapper. Run that actual
    # generated wrapper rather than a separately assembled loader.
    script = config["entrypoint"][2].replace("$$", "$")
    result = _run_loader(
        script,
        tmp_path,
        project=f"{name}=project-must-not-win\nPROJECT_ONLY=available\n",
        service=definition["content"],
    )
    assert result.returncode == 0, result.stderr
    environment = _environment(result.stdout)
    assert environment[name] == value
    assert environment["PROJECT_ONLY"] == "available"
    assert config["environment"] == {"PLAIN": "keep"}
    assert result.stderr == ""
    assert not marker.exists()


_ONE_LINE = st.text(st.characters(exclude_categories=("Cs",), exclude_characters="\x00\n\r"))


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    values=st.dictionaries(
        st.from_regex(r"PHLO_T_[A-Z0-9_]{1,12}|phlo\.t\.[a-z]{1,8}", fullmatch=True),
        _ONE_LINE,
        max_size=4,
    )
)
@example(values={"PHLO_T_A": "'quoted'", "PHLO_T_B": '"', "PHLO_T_C": "a\\$b # c="})
def test_project_secrets_reach_a_service_unchanged(tmp_path, values: dict[str, str]) -> None:
    result = _run_loader(
        secret_env._EXEC_SCRIPT,
        tmp_path,
        project=render_runtime_secrets(values),
        service=None,
    )

    assert result.returncode == 0, result.stderr
    environment = _environment(result.stdout)
    assert {name: environment.get(name) for name in values} == values


@pytest.mark.parametrize("separator", ["\n", "\r"])
def test_a_secret_of_two_lines_is_refused_without_showing_it(separator: str) -> None:
    # Written as it is, the second line would set another variable in the service.
    value = f"first-canary{separator}PHLO_T_INJECTED=second-canary"

    with pytest.raises(ProjectSecretsError) as error:
        render_runtime_secrets({"PHLO_T_A": value})

    assert "PHLO_T_A" in str(error.value)
    assert "canary" not in str(error.value)


def test_project_file_never_overrides_the_container_environment(tmp_path) -> None:
    """Like a Compose env_file: neither file replaces a value the container
    already sets, such as its port or an override layer's setting."""
    project_file, service_file = tmp_path / "project.env", tmp_path / "service.env"
    project_file.write_text("POSTGRES_PORT=0\nPOSTGRES_PASSWORD=p\nTOKEN=project\na.b=project\n")
    service_file.write_text("TOKEN=service\na.b=service\n")
    script = secret_env._LOADER_SCRIPT.replace(PROJECT_SECRETS_PATH, str(project_file)).replace(
        SECRET_ENV_PATH, str(service_file)
    )
    result = subprocess.run(
        ["/bin/sh", "-c", script, "phlo-secret-env", "env"],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin", "POSTGRES_PORT": "5432", "TOKEN": "container"},
    )
    assert result.returncode == 0, result.stderr
    environment = _environment(result.stdout)
    assert environment["POSTGRES_PORT"] == "5432"
    assert environment["POSTGRES_PASSWORD"] == "p"
    # An override layer's value (here the container's own TOKEN) wins.
    assert environment["TOKEN"] == "container"
    # Property-style names follow the same file precedence.
    assert environment["a.b"] == "service"
    assert "phlo_set" not in environment and "phlo_dotted" not in environment


def test_entrypoint_loader_fails_closed_without_its_file(tmp_path) -> None:
    result = _run_loader(secret_env._LOADER_SCRIPT, tmp_path, project=None, service=None)
    assert result.returncode == 1
    assert "cannot read" in result.stderr


def test_exec_loader_runs_commands_in_services_without_a_file(tmp_path) -> None:
    result = _run_loader(secret_env._EXEC_SCRIPT, tmp_path, project=None, service=None)
    assert result.returncode == 0, result.stderr
    wrapped = with_secret_env(["dbt", "run"])
    assert wrapped[:2] == ["/bin/sh", "-c"] and wrapped[-2:] == ["dbt", "run"]


def test_apply_secret_env_wraps_the_entrypoint_and_mounts_an_owned_file() -> None:
    config = {
        "entrypoint": ["/entrypoint.sh"],
        "command": "serve --port 1",
        "user": "1000:1001",
        "environment": {"PLAIN": "1", "API_TOKEN": "from-override"},
    }
    name, definition = apply_secret_env(
        "svc",
        {"user": "7:7", "variables": {"API_TOKEN": "${API_TOKEN:?x}", "DB_URL": "pg://u:${P}@db"}},
        config,
    )

    assert name == "svc-secret-env"
    assert config["entrypoint"][:2] == ["/bin/sh", "-c"]
    assert config["entrypoint"][3:] == ["phlo-secret-env", "/entrypoint.sh"]
    # Compose interpolates the entrypoint, so the script's own `$` is escaped.
    assert "$$" in config["entrypoint"][2]
    assert config["command"] == ["serve", "--port", "1"]
    # A value set elsewhere in the config still wins, but moves into the file.
    assert config["environment"] == {"PLAIN": "1"}
    assert definition["content"] == "API_TOKEN=from-override\nDB_URL=pg://u:${P}@db\n"
    # Compose creates the file as the service's user, so that user owns it.
    assert config["configs"] == [
        {"source": name, "target": SECRET_ENV_PATH, "uid": "1000", "gid": "1001", "mode": 0o400}
    ]
    assert declares_secret_env(config)


def test_entrypoint_hands_its_file_to_the_runtime_user_it_drops_to(tmp_path) -> None:
    """Dagster starts as root and drops to the host user, and the CLI execs in as
    that user, so the entrypoint gives the file to that user."""
    service_file = tmp_path / "service.env"
    service_file.write_text("A=1\n")
    # Stand-ins for a root container: `id -u` reports root and `chown` records
    # its arguments, so the hand-off runs whoever runs the test.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "chown.calls"
    for name, body in (("id", "echo 0"), ("chown", f'echo "$@" >> {calls}')):
        (bin_dir / name).write_text(f"#!/bin/sh\n{body}\n")
        (bin_dir / name).chmod(0o755)
    script = secret_env._LOADER_SCRIPT.replace(SECRET_ENV_PATH, str(service_file))

    def run(**env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["/bin/sh", "-c", script, "x", "env"],
            capture_output=True,
            text=True,
            check=False,
            env={"PATH": f"{bin_dir}:/usr/bin:/bin", **env},
        )

    result = run(PHLO_RUNTIME_UID="4321", PHLO_RUNTIME_GID="99")
    assert result.returncode == 0, result.stderr
    assert calls.read_text().split() == ["4321:99", str(service_file)]
    assert _environment(result.stdout)["A"] == "1"

    # Without a runtime user nothing changes hands.
    calls.unlink()
    assert run().returncode == 0
    assert not calls.exists()

    # A failed hand-off stops the service rather than leaving the file unreadable.
    (bin_dir / "chown").write_text("#!/bin/sh\nexit 1\n")
    failed = run(PHLO_RUNTIME_UID="4321")
    assert failed.returncode == 1
    assert "cannot hand" in failed.stderr


def test_module_entry_point_runs_a_command_through_the_exec_loader(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(os, "execv", lambda path, argv: calls.append((path, argv)))
    secret_env.main(["python", "-c", "pass"])
    assert calls == [("/bin/sh", with_secret_env(["python", "-c", "pass"]))]
    with pytest.raises(SystemExit):
        secret_env.main([])


@pytest.mark.parametrize(
    ("declaration", "config", "message"),
    [
        ({"variables": {"A": "1"}}, {}, "explicit compose.entrypoint"),
        ({"variables": {}}, {"entrypoint": ["x"]}, "non-empty mapping"),
        ({"variables": {"A": "1\n2"}}, {"entrypoint": ["x"]}, "one-line string"),
        ({"variables": {"A B": "1"}}, {"entrypoint": ["x"]}, "one-line string"),
        ({"user": "app", "variables": {"A": "1"}}, {"entrypoint": ["x"]}, "numeric uid"),
    ],
)
def test_apply_secret_env_rejects_unusable_declarations(declaration, config, message) -> None:
    with pytest.raises(ValueError, match=message):
        apply_secret_env("svc", declaration, config)


class _Discovery:
    def resolve_dependencies(self, services):
        return services


def _dev_service(**kwargs) -> ServiceDefinition:
    return ServiceDefinition(
        name="dagster",
        description="dagster",
        category="orchestration",
        default=True,
        phlo_dev=True,
        **kwargs,
    )


def test_phlo_dev_services_get_project_secrets_from_the_cli_environment(tmp_path) -> None:
    (tmp_path / ".gitignore").write_text("# Phlo shared layout v1\n")
    service = _dev_service(
        compose={"entrypoint": ["/entrypoint.sh"]},
        secret_env={"variables": {"POSTGRES_PASSWORD": "${POSTGRES_PASSWORD:?x}"}},
    )
    generator = ComposeGenerator(cast(ServiceDiscovery, _Discovery()))
    rendered = yaml.safe_load(generator.generate_compose([service], tmp_path))

    dagster = rendered["services"]["dagster"]
    assert dagster["env_file"] == ["overrides/.env"]
    assert {
        "source": "phlo-project-secrets",
        "target": PROJECT_SECRETS_PATH,
        "uid": "0",
        "gid": "0",
        "mode": 0o400,
    } in dagster["secrets"]
    # No plaintext file on disk: the CLI exports the (decrypted) secrets.
    assert rendered["secrets"]["phlo-project-secrets"] == {"environment": "PHLO_PROJECT_SECRETS"}
    assert "POSTGRES_PASSWORD" not in dagster.get("environment", {})


def test_phlo_dev_services_must_declare_secret_env(tmp_path) -> None:
    generator = ComposeGenerator(cast(ServiceDiscovery, _Discovery()))
    with pytest.raises(ValueError, match="must declare secret_env"):
        generator.generate_compose([_dev_service(compose={})], tmp_path)


def test_services_cannot_redefine_a_shared_secret(tmp_path) -> None:
    services = [
        ServiceDefinition(
            name=name,
            description=name,
            category="core",
            default=True,
            compose={},
            secrets={"shared": {"environment": variable}},
        )
        for name, variable in (("a", "ONE"), ("b", "TWO"))
    ]
    generator = ComposeGenerator(cast(ServiceDiscovery, _Discovery()))
    with pytest.raises(ValueError, match="conflicting secret definition: shared"):
        generator.generate_compose(services, tmp_path)


def _secret_variables(definitions) -> set[str]:
    return {
        name
        for definition in definitions
        for name, config in definition.env_vars.items()
        if config.get("secret")
    }


@pytest.mark.parametrize("profile", ["development", "production"])
def test_no_bundled_service_puts_credentials_in_its_environment(tmp_path, profile) -> None:
    discovery = ServiceDiscovery()
    definitions = list(discovery.discover().values())
    secret_names = _secret_variables(definitions)
    reference = re.compile(r"\$\{(" + "|".join(sorted(secret_names)) + r")[:}?-]")
    # Switch on every conditional block so optional credentials are checked too.
    triggers = {
        str(trigger): "enabled"
        for definition in definitions
        for trigger in [
            *(definition.compose.get("conditional_environment") or {}),
            *(definition.secret_env.get("conditional_variables") or {}),
        ]
    }
    rendered = yaml.safe_load(
        ComposeGenerator(discovery).generate_compose(
            definitions, tmp_path, deployment_profile=profile, env_values=triggers
        )
    )

    leaks = []
    for service_name, service in rendered["services"].items():
        for name, value in (service.get("environment") or {}).items():
            if (service_name, name) in _ENVIRONMENT_EXCEPTIONS:
                continue
            secret_named = _SECRET_NAME.search(name) and not _NOT_SECRET.search(name)
            if secret_named or reference.search(str(value)):
                leaks.append(f"{service_name}: {name}")
    assert not leaks, leaks


def test_wrapped_services_do_not_read_credentials_from_the_environment_later(
    tmp_path,
) -> None:
    # Healthchecks and `docker exec` see only the container configuration, so
    # they must not expect a secret_env variable in their environment.
    discovery = ServiceDiscovery()
    definitions = list(discovery.discover().values())
    rendered = yaml.safe_load(ComposeGenerator(discovery).generate_compose(definitions, tmp_path))

    problems = []
    for definition in definitions:
        if not definition.secret_env:
            continue
        healthcheck = str(rendered["services"][definition.name].get("healthcheck", ""))
        conditional = definition.secret_env.get("conditional_variables") or {}
        names = [
            *definition.secret_env.get("variables", {}),
            *(name for entries in conditional.values() for name in entries),
        ]
        for name in names:
            if re.search(rf"\$\$\{{?{re.escape(name)}\b", healthcheck):
                problems.append(f"{definition.name}: healthcheck reads {name}")
    assert not problems, problems


def test_services_with_files_recreate_when_credentials_change(tmp_path, monkeypatch) -> None:
    from phlo.infrastructure.container_backend import _export_secrets_revision

    discovery = ServiceDiscovery()
    rendered = yaml.safe_load(
        ComposeGenerator(discovery).generate_compose([discovery.get_service("postgres")], tmp_path)
    )
    label = rendered["services"]["postgres"]["labels"]["phlo.secrets-revision"]
    assert label == "${PHLO_SECRETS_REVISION:-}"

    # setenv first so monkeypatch restores the variable afterwards.
    monkeypatch.setenv("PHLO_SECRETS_REVISION", "")
    secrets = tmp_path / "secrets.env"
    secrets.write_text("POSTGRES_PASSWORD=one\n")
    _export_secrets_revision([secrets])
    first = os.environ["PHLO_SECRETS_REVISION"]
    secrets.write_text("POSTGRES_PASSWORD=two\n")
    _export_secrets_revision([secrets])
    second = os.environ["PHLO_SECRETS_REVISION"]
    assert first != second
    assert "one" not in first and "two" not in second
