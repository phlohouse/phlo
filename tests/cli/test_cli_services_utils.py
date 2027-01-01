"""Tests for service command utility helpers.

Covers lifecycle event emission with request correlation preserved,
post-start hooks skipped when a "requires" dependency cannot be
imported, native-process state cleaned up once its PID is gone, and
compose regeneration writing docker-compose.yml plus .env/.env.local.
"""

from __future__ import annotations

import os
from pathlib import Path
from subprocess import CompletedProcess

import click
import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.commands.services import utils as service_utils
from phlo.hooks.events import ServiceLifecycleEvent
from phlo.plugins.discovery import ServiceDefinition, ServiceDiscovery
from tests.support import FakeDiscovery, RecordingBus, _service


def test_api_authoring_directories_are_private_and_preserve_existing_permissions(
    tmp_path: Path,
) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    existing = tmp_path / "domains/uploads"
    existing.mkdir(parents=True, mode=0o750)
    service_utils.prepare_api_runtime_directories(phlo_dir, ["phlo-api"])
    for relative in (".phlo/uploads", "contracts/uploads"):
        path = tmp_path / relative
        assert path.is_dir()
        if os.name == "posix":
            assert path.stat().st_mode & 0o777 == 0o700
    # The orchestrator reads these, and may run as someone else.
    for relative in ("inbox", "domains"):
        path = tmp_path / relative
        assert path.is_dir()
        if os.name == "posix":
            assert path.stat().st_mode & 0o777 == 0o755
    if os.name == "posix":
        assert existing.stat().st_mode & 0o777 == 0o750
    assert not (tmp_path / "domains/unrelated").exists()


def test_api_authoring_directories_reject_symlinked_definition_mounts(tmp_path: Path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    outside = tmp_path / "unrelated-definitions"
    outside.mkdir()
    (tmp_path / "domains").symlink_to(outside, target_is_directory=True)
    with pytest.raises(click.ClickException, match="must not follow a symlink"):
        service_utils.prepare_api_runtime_directories(phlo_dir, ["phlo-api"])
    assert not (outside / "uploads").exists()


@pytest.mark.parametrize(
    ("config", "enabled", "disabled"),
    [
        (
            {"services": {"enabled": [" postgres ", "minio"], "disabled": ["trino"]}},
            {"postgres", "minio"},
            {"trino"},
        ),
        (
            {"services": {"postgres": {"enabled": True}, "minio": {"enabled": False}}},
            {"postgres"},
            {"minio"},
        ),
        # Disabling wins, as it does when the stack is regenerated.
        ({"services": {"enabled": ["trino"], "trino": {"enabled": False}}}, set(), {"trino"}),
        ({"services": {"disabled": ["trino"], "trino": {"enabled": True}}}, set(), {"trino"}),
        (
            {
                "services": {
                    "enabled": ["  ", 12, None, " trino "],
                    "disabled": [False, " ", " minio "],
                }
            },
            {"trino"},
            {"minio"},
        ),
        (
            {"services": {" ": {"enabled": True}, " postgres ": {"enabled": True}}},
            {"postgres"},
            set(),
        ),
        # infrastructure.services counts without a services key, and only for "enabled".
        ({"infrastructure": {"services": {"trino": {"enabled": True}}}}, {"trino"}, set()),
        ({"infrastructure": {"services": {"trino": {"enabled": False}}}}, set(), {"trino"}),
        (
            {
                "services": {"trino": {"enabled": True}, "nessie": {"enabled": True}},
                "infrastructure": {
                    "services": {"trino": {"enabled": False}, "nessie": {"port": 1}}
                },
            },
            {"nessie"},
            {"trino"},
        ),
        ({"services": {}, "infrastructure": {"services": {"trino": "on"}}}, set(), set()),
        ({"services": {}, "infrastructure": {"services": ["trino"]}}, set(), set()),
        ({"services": {}, "infrastructure": ["trino"]}, set(), set()),
        ({"services": ["postgres"]}, set(), set()),
        ({"services": {"enabled": "postgres", "disabled": None}}, set(), set()),
        (None, set(), set()),
    ],
)
def test_enabled_disabled_service_names(
    config: dict | None, enabled: set[str], disabled: set[str]
) -> None:
    assert service_utils.get_enabled_disabled_service_names(config) == (enabled, disabled)


def test_emit_service_lifecycle_events_preserves_request_correlation(
    monkeypatch,
    tmp_path: Path,
) -> None:
    bus = RecordingBus()
    monkeypatch.setattr("phlo.hooks.emitters.get_hook_bus", lambda: bus)
    monkeypatch.setattr(
        service_utils, "_resolve_container_name", lambda name, project: f"{project}-{name}"
    )

    service_utils._emit_service_lifecycle_events(
        "pre_start",
        ["postgres", "minio"],
        project_name="demo",
        project_root=tmp_path,
        request_id="req-123",
        metadata={"native": False},
    )

    lifecycle_events = [event for event in bus.events if isinstance(event, ServiceLifecycleEvent)]
    assert len(lifecycle_events) == 2
    assert {event.service_name for event in lifecycle_events} == {"postgres", "minio"}
    assert {event.correlation.request_id for event in lifecycle_events} == {"req-123"}
    assert all(event.phase == "pre_start" for event in lifecycle_events)


def test_expand_service_dependencies_includes_inline_definitions() -> None:
    postgres = _service("postgres")
    inline = ServiceDefinition.from_inline(
        "authentik",
        {"type": "inline", "image": "nginx:alpine", "depends_on": ["postgres"]},
    )
    discovery = FakeDiscovery({postgres.name: postgres})

    expanded = service_utils.expand_service_dependencies(
        discovery,
        [inline],
        additional_services=[inline],
    )

    assert [service.name for service in expanded] == ["postgres", "authentik"]


def test_run_service_hooks_skips_missing_dependency(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = ServiceDefinition(
        name="dagster",
        description="Dagster",
        category="orchestration",
        hooks={
            "post_start": [
                {
                    "command": ["python", "-m", "phlo_dbt.hooks", "compile"],
                    "requires": "missing.module",
                    "timeout_seconds": "12",
                }
            ]
        },
    )

    class ServiceFakeDiscovery(FakeDiscovery):
        def get_service(self, name: str):
            return service if name == "dagster" else None

    calls: list[list[str]] = []

    monkeypatch.setattr("phlo.plugins.discovery.services.ServiceDiscovery", ServiceFakeDiscovery)
    monkeypatch.setattr("importlib.util.find_spec", lambda _name: None)
    monkeypatch.setattr(
        service_utils,
        "run_command",
        lambda cmd, **_kwargs: calls.append(list(cmd)) or CompletedProcess(cmd, 0, "", ""),
    )

    service_utils._run_service_hooks("post_start", ["dagster"], "demo", tmp_path)

    assert calls == []


def test_run_service_hooks_passes_the_declared_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A hook's environment reaches its command, on top of the caller's environment."""
    service = ServiceDefinition(
        name="superset",
        description="Superset",
        category="bi",
        hooks={
            "post_start": [
                {
                    "command": ["python", "-m", "phlo_superset.hooks", "add-database"],
                    "environment": {"SUPERSET_DATABASE_URI": "trino://superset@trino:8080/x"},
                }
            ]
        },
    )

    class ServiceFakeDiscovery(FakeDiscovery):
        def get_service(self, name: str):
            return service if name == "superset" else None

    envs: list = []
    monkeypatch.setenv("PHLO_HOOK_CALLER", "kept")
    monkeypatch.setattr("phlo.plugins.discovery.services.ServiceDiscovery", ServiceFakeDiscovery)
    monkeypatch.setattr(
        service_utils,
        "run_command",
        lambda cmd, env=None, **_kwargs: envs.append(env) or CompletedProcess(cmd, 0, "", ""),
    )

    service_utils._run_service_hooks("post_start", ["superset"], "demo", tmp_path)

    [env] = envs
    assert env["SUPERSET_DATABASE_URI"] == "trino://superset@trino:8080/x"
    assert env["PHLO_HOOK_CALLER"] == "kept"


def test_stop_native_processes_clears_exited_entries(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    project_root = tmp_path
    service_utils._save_native_state(project_root, {"dagster": {"pid": 1234}})

    signals: list[tuple[int, int]] = []

    def _fake_kill(pid: int, sig: int) -> None:
        signals.append((pid, sig))
        if sig == 0:
            raise ProcessLookupError

    def _fake_killpg(pid: int, sig: int) -> None:
        signals.append((pid, sig))
        if sig == 0:
            raise ProcessLookupError

    monkeypatch.setattr(service_utils.os, "killpg", _fake_killpg)
    monkeypatch.setattr(service_utils.os, "kill", _fake_kill)

    service_utils._stop_native_processes(project_root)

    assert signals[0][0] == 1234
    assert not service_utils.native_state_path(project_root).exists()


def test_regenerate_compose_writes_compose_and_env_files(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    service = _service("postgres", default=True)

    class DiscoveryFake(FakeDiscovery):
        def __init__(self) -> None:
            super().__init__({service.name: service}, default_names=(service.name,))

    class ComposeGeneratorFake:
        def __init__(self, discovery, host_identity=None) -> None:
            self.discovery = discovery

        def generate_compose(
            self,
            services_to_install,
            _phlo_dir,
            user_overrides=None,
            env_values=None,
            proxy_only=False,
            container_limits=None,
        ) -> str:
            assert [service.name for service in services_to_install] == ["postgres"]
            assert proxy_only is False
            assert user_overrides == {}
            assert env_values is not None
            assert container_limits is not None and container_limits.log_rotation
            return "services:\n  postgres: {}\n"

        def generate_env(self, services_to_install, env_overrides=None) -> str:
            assert [service.name for service in services_to_install] == ["postgres"]
            assert env_overrides == {}
            return "POSTGRES_PORT=5432\n"

        def generate_env_local(
            self, services_to_install, env_overrides=None, existing_values=None
        ) -> str:
            assert [service.name for service in services_to_install] == ["postgres"]
            assert existing_values == {}
            return "POSTGRES_PASSWORD=secret\n"

        def copy_service_files(self, services_to_install, _phlo_dir) -> list[str]:
            assert [service.name for service in services_to_install] == ["postgres"]
            return ["postgres/service.yaml"]

    monkeypatch.setattr(
        "phlo.cli.infrastructure.selection.select_services_to_install",
        lambda **_kwargs: [service],
    )
    monkeypatch.setattr(
        service_utils, "expand_service_dependencies", lambda _discovery, services, **_: services
    )
    monkeypatch.setattr("phlo.plugins.compose.generator.ComposeGenerator", ComposeGeneratorFake)

    service_utils._regenerate_compose(DiscoveryFake(), {}, phlo_dir)

    assert (phlo_dir / "docker-compose.yml").read_text() == "services:\n  postgres: {}\n"
    assert (phlo_dir / ".env").read_text() == "POSTGRES_PORT=5432\n"
    assert (phlo_dir / ".env.local").read_text() == "POSTGRES_PASSWORD=secret\n"
    assert (phlo_dir / ".env.local").stat().st_mode & 0o7777 == 0o600


def test_regenerate_compose_replaces_permissive_env_local_at_0600(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    env_local = phlo_dir / ".env.local"
    env_local.write_text("POSTGRES_PASSWORD=old-secret\n")
    env_local.chmod(0o644)
    service = _service("postgres", default=True)

    class DiscoveryFake(FakeDiscovery):
        def __init__(self) -> None:
            super().__init__({service.name: service}, default_names=(service.name,))

    class ComposeGeneratorFake:
        def __init__(self, discovery, host_identity=None) -> None:
            self.discovery = discovery

        def generate_compose(self, services_to_install, _phlo_dir, **kwargs) -> str:
            return "services:\n  postgres: {}\n"

        def generate_env(self, services_to_install, **kwargs) -> str:
            return "POSTGRES_PORT=5432\n"

        def generate_env_local(self, services_to_install, **kwargs) -> str:
            return "POSTGRES_PASSWORD=new-secret\n"

        def copy_service_files(self, services_to_install, _phlo_dir) -> list[str]:
            return []

    monkeypatch.setattr(
        "phlo.cli.infrastructure.selection.select_services_to_install",
        lambda **_kwargs: [service],
    )
    monkeypatch.setattr(
        service_utils, "expand_service_dependencies", lambda _discovery, services, **_: services
    )
    monkeypatch.setattr("phlo.plugins.compose.generator.ComposeGenerator", ComposeGeneratorFake)

    service_utils._regenerate_compose(DiscoveryFake(), {}, phlo_dir)

    assert env_local.read_text() == "POSTGRES_PASSWORD=new-secret\n"
    assert env_local.stat().st_mode & 0o7777 == 0o600


def test_stale_generated_build_inputs_reports_only_drifted_copies(tmp_path: Path) -> None:
    """A committed .phlo copy that differs from the installed template is named."""
    templates = tmp_path / "templates"
    (templates / "provisioning").mkdir(parents=True)
    (templates / "Dockerfile").write_text("FROM python:3.12-slim\n")
    (templates / "provisioning" / "datasources.yml").write_text("apiVersion: 1\n")
    phlo_dir = tmp_path / ".phlo"
    (phlo_dir / "dagster").mkdir(parents=True)
    (phlo_dir / "dagster" / "Dockerfile").write_text(
        "FROM python:3.12-slim\nRUN apt-get install bash=5.2.37-2+b9\n"
    )
    (phlo_dir / "grafana" / "provisioning").mkdir(parents=True)
    (phlo_dir / "grafana" / "provisioning" / "datasources.yml").write_text("apiVersion: 1\n")
    service = ServiceDefinition(
        name="dagster",
        description="dagster service",
        category="orchestration",
        files=[
            {"source": "Dockerfile", "dest": "dagster/Dockerfile"},
            {"source": "provisioning", "dest": "grafana/provisioning"},
        ],
        source_path=templates,
    )
    discovery = FakeDiscovery({"dagster": service})

    assert service_utils.stale_generated_build_inputs(discovery, phlo_dir, ["dagster"]) == [
        "dagster/Dockerfile"
    ]

    (phlo_dir / "grafana/provisioning/datasources.yml").write_text("apiVersion: 2\n")
    # The project file the override names.
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\nRUN true\n")
    assert service_utils.stale_generated_build_inputs(
        discovery,
        phlo_dir,
        ["dagster"],
        user_overrides={
            "dagster": {
                "files": {"dagster/Dockerfile": {"source": "Dockerfile", "mode": "replace"}}
            }
        },
    ) == ["grafana/provisioning/datasources.yml"]
    (phlo_dir / "grafana/provisioning/datasources.yml").write_text("apiVersion: 1\n")

    (phlo_dir / "dagster" / "Dockerfile").write_text("FROM python:3.12-slim\n")
    assert service_utils.stale_generated_build_inputs(discovery, phlo_dir, ["dagster"]) == []
    # A service without a template source, or without a generated copy, is not drift.
    assert (
        service_utils.stale_generated_build_inputs(
            FakeDiscovery({"plain": _service("plain")}), phlo_dir, ["plain", "missing"]
        )
        == []
    )


def test_regenerate_compose_keeps_the_projects_inline_services(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """phlo connect, services add and backup regenerate the stack; a container the
    project defines in phlo.yaml must survive that, as it does services init."""
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    service = _service("postgres", default=True)
    config = {"services": {"emulator": {"type": "inline", "image": "example/emulator:1"}}}
    generated: list[list[str]] = []

    class DiscoveryFake(FakeDiscovery):
        def __init__(self) -> None:
            super().__init__({service.name: service}, default_names=(service.name,))

    class ComposeGeneratorFake:
        def __init__(self, discovery, host_identity=None) -> None:
            self.discovery = discovery

        def generate_compose(self, services_to_install, _phlo_dir, **kwargs) -> str:
            generated.append([item.name for item in services_to_install])
            return "services: {}\n"

        def generate_env(self, services_to_install, **kwargs) -> str:
            return ""

        def generate_env_local(self, services_to_install, **kwargs) -> str:
            return ""

        def copy_service_files(self, services_to_install, _phlo_dir) -> list[str]:
            return []

    monkeypatch.setattr(
        "phlo.cli.infrastructure.selection.select_services_to_install",
        lambda **_kwargs: [service],
    )
    expanded_with: list[list[str]] = []

    def expand(_discovery, services, *, additional_services=None, **_):
        expanded_with.append([item.name for item in additional_services or []])
        return services

    monkeypatch.setattr(service_utils, "expand_service_dependencies", expand)
    monkeypatch.setattr("phlo.plugins.compose.generator.ComposeGenerator", ComposeGeneratorFake)

    service_utils._regenerate_compose(DiscoveryFake(), config, phlo_dir)

    assert generated == [["postgres", "emulator"]]
    assert expanded_with == [["emulator"]]


def test_stale_generated_build_inputs_compares_with_the_templates_tls_selects(
    tmp_path: Path,
) -> None:
    """With TLS on, the TLS variant `services init` wrote is current, not drift."""
    templates = tmp_path / "templates"
    (templates / "tls").mkdir(parents=True)
    (templates / "config.properties").write_text("http-server.http.enabled=true\n")
    (templates / "tls" / "config.properties").write_text("http-server.https.enabled=true\n")
    phlo_dir = tmp_path / ".phlo"
    (phlo_dir / "trino").mkdir(parents=True)
    (phlo_dir / "trino" / "config.properties").write_text("http-server.https.enabled=true\n")
    service = ServiceDefinition(
        name="trino",
        description="trino service",
        category="query",
        files=[{"source": "config.properties", "dest": "trino/config.properties"}],
        tls={"files": [{"source": "tls/config.properties", "dest": "trino/config.properties"}]},
        source_path=templates,
    )
    discovery = FakeDiscovery({"trino": service})
    tls_on = {"tls": {"enabled": True}}

    assert (
        service_utils.stale_generated_build_inputs(
            discovery, phlo_dir, ["trino"], project_config=tls_on
        )
        == []
    )
    # Without TLS the plain template is the current one, so the copy is drift.
    assert service_utils.stale_generated_build_inputs(discovery, phlo_dir, ["trino"]) == [
        "trino/config.properties"
    ]


def test_every_grant_of_the_local_admin_has_a_name_of_its_own() -> None:
    """Grants are told apart by name, so two with one name are taken for the same."""
    policies = service_utils.dev_platform_read_policies()
    names = [policy["policy_id"] for policy in policies]
    assert len(names) == len(set(names))
    granted = {(policy["action"], policy["resource"]["type"]) for policy in policies}
    # Without these, nobody on a plain lakehouse can give a role or save the settings.
    assert {("admin.manage", kind) for kind in ("admin", "member", "service_account")} <= granted


@pytest.mark.parametrize(
    "switched_off",
    [
        {"emulator": {"type": "inline", "image": "example/emulator:1", "enabled": False}},
        {"emulator": {"type": "inline", "image": "example/emulator:1"}, "disabled": ["emulator"]},
    ],
)
def test_an_inline_service_that_is_switched_off_leaves_the_stack(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, switched_off
) -> None:
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    services = {
        **switched_off,
        "reader": {"type": "inline", "image": "example/reader:1", "depends_on": ["emulator"]},
        "mailbox": {"type": "inline", "image": "example/mailbox:1"},
    }
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump({"name": "lake", "services": services}))

    result = CliRunner().invoke(init_cmd, ["--no-dev"])
    assert result.exit_code == 0, result.output
    compose = tmp_path / ".phlo" / "docker-compose.yml"
    rendered = yaml.safe_load(compose.read_text())["services"]
    assert "mailbox" in rendered
    assert not {"emulator", "reader"} & rendered.keys()

    # `phlo services add` and the others make the stack again in another way.
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    service_utils._regenerate_compose(ServiceDiscovery(), config, tmp_path / ".phlo")
    again = yaml.safe_load(compose.read_text())["services"]
    assert "mailbox" in again
    assert not {"emulator", "reader"} & again.keys()
