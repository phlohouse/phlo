"""CLI execs into the Dagster services run as the host user, not root (#1542)."""

from __future__ import annotations

import pytest

from phlo.cli.infrastructure.compose import host_identity_exec_args


@pytest.fixture
def linux_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.project_container_host_identity",
        lambda **_kwargs: (1000, 1001),
    )


@pytest.mark.parametrize("service", ["dagster", "dagster-daemon", "dagster-code"])
def test_dagster_services_exec_as_the_host_user(linux_host: None, service: str) -> None:
    assert host_identity_exec_args(service) == [
        "--user",
        "1000:1001",
        "-e",
        "HOME=/var/lib/phlo-runtime",
    ]


def test_other_services_keep_their_own_user(linux_host: None) -> None:
    assert host_identity_exec_args("trino") == []


def test_off_linux_nothing_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.project_container_host_identity",
        lambda **_kwargs: None,
    )
    assert host_identity_exec_args("dagster") == []


def test_dbt_compile_hook_execs_as_the_host_user(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo_dbt import hooks

    monkeypatch.setattr(hooks.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.container_host_identity", lambda _name: (1000, 1000)
    )
    command = hooks._orchestrator_exec("demo-dagster-1", "dbt compile")
    assert command[command.index("--user") + 1] == "1000:1000"
    assert "HOME=/var/lib/phlo-runtime" in command
    assert "demo-dagster-1" in command


def test_missing_bind_mount_directories_are_created_before_compose(tmp_path) -> None:
    import yaml

    from phlo.cli.commands.services.start import _create_bind_mount_sources

    phlo_dir = tmp_path / "project" / ".phlo"
    phlo_dir.mkdir(parents=True)
    (phlo_dir / "docker-compose.yml").write_text(
        yaml.safe_dump(
            {
                "services": {
                    "nessie": {"volumes": ["./nessie:/deployments/phlo-authz:ro"]},
                    "other": {
                        "volumes": [
                            "named-volume:/data",
                            {"type": "bind", "source": "./bound", "target": "/b"},
                            "../../outside:/x",
                            "${HOST_DIR}:/y",
                        ]
                    },
                }
            }
        )
    )

    _create_bind_mount_sources(phlo_dir)

    assert (phlo_dir / "nessie").is_dir()
    assert (phlo_dir / "bound").is_dir()
    assert not (tmp_path / "outside").exists()
    assert not (phlo_dir / "named-volume").exists()
