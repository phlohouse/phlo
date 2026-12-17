"""Shared initialization keeps portable configuration separate from host settings."""

import subprocess

import pytest
import yaml

from phlo.plugins.compose.artifacts import (
    HOST_IDENTITY_LABEL,
    merge_host_overrides,
    render_shared_gitignore,
    repair_host_overrides,
    write_compose_layers,
)

# What the generator puts on a service whose service.yaml declares host_identity.
RUNS_AS_HOST = {HOST_IDENTITY_LABEL: "/opt/dagster"}


@pytest.mark.parametrize("service", ["dagster", "dagster-code", "dagster-daemon"])
def test_host_generation_preserves_shared_compose_on_second_checkout(tmp_path, service):
    state = tmp_path / ".phlo"
    state.mkdir()
    (state / ".gitignore").write_text(render_shared_gitignore([]))
    first = {
        "services": {
            service: {
                "labels": RUNS_AS_HOST,
                "environment": {
                    "TEAM": "yes",
                    "PHLO_RUNTIME_UID": "1000",
                    "PHLO_RUNTIME_GID": "1000",
                },
            }
        }
    }
    write_compose_layers(state, yaml.safe_dump(first))
    shared = state / "docker-compose.yml"
    original = shared.read_bytes()
    second = {
        "services": {
            service: {
                "labels": RUNS_AS_HOST,
                "environment": {
                    "TEAM": "yes",
                    "PHLO_RUNTIME_UID": "2000",
                    "PHLO_RUNTIME_GID": "2000",
                },
            }
        }
    }
    assert write_compose_layers(state, yaml.safe_dump(second), preserve_shared=True) is False
    assert shared.read_bytes() == original
    assert yaml.safe_load(shared.read_text())["services"][service]["environment"] == {"TEAM": "yes"}
    assert yaml.safe_load((state / "overrides/compose.host.yaml").read_text())["services"][service][
        "environment"
    ] == {
        "PHLO_RUNTIME_UID": "2000",
        "PHLO_RUNTIME_GID": "2000",
    }


def test_a_kept_shared_compose_that_phlo_yaml_changes_is_reported(tmp_path):
    state = tmp_path / ".phlo"
    state.mkdir()
    (state / ".gitignore").write_text(render_shared_gitignore([]))
    write_compose_layers(state, yaml.safe_dump({"services": {"trino": {"environment": {}}}}))
    shared = state / "docker-compose.yml"
    original = shared.read_bytes()

    changed = {"services": {"trino": {"environment": {"PHLO_QUERY_AUTH": "true"}}}}
    kept_stale = write_compose_layers(state, yaml.safe_dump(changed), preserve_shared=True)

    assert kept_stale is True
    assert shared.read_bytes() == original
    assert write_compose_layers(state, yaml.safe_dump(changed)) is False
    assert "PHLO_QUERY_AUTH" in shared.read_text()


def test_portable_base_excludes_dev_paths(tmp_path):
    state = tmp_path / ".phlo"
    state.mkdir()
    (state / ".gitignore").write_text(render_shared_gitignore([]))
    portable = {"services": {"demo": {"image": "example:1", "build": {"context": "."}}}}
    local = {
        "services": {
            "demo": {
                "build": {"context": "."},
                "volumes": ["../../local-source:/opt/phlo-dev:rw"],
                "environment": {"PHLO_DEV_MODE": "true"},
            }
        }
    }
    write_compose_layers(state, yaml.safe_dump(local), portable_rendered=yaml.safe_dump(portable))
    assert yaml.safe_load((state / "docker-compose.yml").read_text()) == portable
    host = yaml.safe_load((state / "overrides/compose.host.yaml").read_text())["services"]["demo"]
    assert host["image"] == ""
    assert host["volumes"] == ["../../local-source:/opt/phlo-dev:rw"]


def test_regenerating_ignore_rules_retains_custom_artifacts(tmp_path):
    state = tmp_path / ".phlo"
    state.mkdir()
    original = render_shared_gitignore(["custom/config.yaml"])
    regenerated = render_shared_gitignore(["dagster/Dockerfile"], original)
    (state / ".gitignore").write_text(regenerated)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for path in [".phlo/custom/config.yaml", ".phlo/dagster/Dockerfile"]:
        assert subprocess.run(["git", "check-ignore", "-q", path], cwd=tmp_path).returncode == 1
    for path in [".phlo/secrets/.env", ".phlo/custom/private.env", ".phlo/overrides/compose.yaml"]:
        assert subprocess.run(["git", "check-ignore", "-q", path], cwd=tmp_path).returncode == 0


def test_merging_host_overrides_adds_new_services_and_keeps_existing_values():
    current = {"services": {"dagster": {"environment": {"PHLO_RUNTIME_UID": "1000", "X": "mine"}}}}
    generated = {
        "services": {
            "dagster": {"environment": {"PHLO_RUNTIME_UID": "2000", "HOME": "/opt/dagster"}},
            "dagster-code": {"environment": {"PHLO_RUNTIME_UID": "2000"}},
        }
    }
    assert merge_host_overrides(current, generated) == {
        "services": {
            "dagster": {
                "environment": {"PHLO_RUNTIME_UID": "1000", "X": "mine", "HOME": "/opt/dagster"}
            },
            "dagster-code": {"environment": {"PHLO_RUNTIME_UID": "2000"}},
        }
    }


def test_start_repair_gives_a_new_dagster_service_the_host_user(tmp_path):
    # Host overrides written by a release that had no dagster-code service.
    state = tmp_path / ".phlo"
    (state / "overrides").mkdir(parents=True)
    (state / "docker-compose.yml").write_text(
        yaml.safe_dump(
            {
                "services": {
                    "dagster": {"image": "d", "labels": RUNS_AS_HOST},
                    "dagster-code": {
                        "image": "d",
                        "environment": ["TEAM=yes"],
                        "labels": RUNS_AS_HOST,
                    },
                    "trino": {"image": "t"},
                }
            }
        )
    )
    host = state / "overrides/compose.host.yaml"
    host.write_text(
        yaml.safe_dump(
            {
                "services": {
                    "dagster": {
                        "environment": {
                            "HOME": "/opt/dagster",
                            "PHLO_RUNTIME_UID": "1000",
                            "PHLO_RUNTIME_GID": "1000",
                        }
                    },
                    "phlo-api": {"user": "1000:1000"},
                }
            }
        )
    )
    assert repair_host_overrides(state, (1000, 1001)) == ["dagster-code"]
    services = yaml.safe_load(host.read_text())["services"]
    assert services["dagster-code"] == {
        "environment": {
            "HOME": "/opt/dagster",
            "PHLO_RUNTIME_UID": "1000",
            "PHLO_RUNTIME_GID": "1001",
        }
    }
    assert services["phlo-api"] == {"user": "1000:1000"}
    assert "trino" not in services
    # Nothing left to add; off Linux (no host identity) it never touches the file.
    before = host.read_bytes()
    assert repair_host_overrides(state, (1000, 1001)) == []
    (state / "overrides/compose.host.yaml").write_text("services: {}\n")
    assert repair_host_overrides(state, None) == []
    host.write_bytes(before)
    assert host.read_bytes() == before


def test_start_repair_leaves_projects_without_host_overrides_alone(tmp_path):
    state = tmp_path / ".phlo"
    state.mkdir()
    (state / "docker-compose.yml").write_text(
        yaml.safe_dump({"services": {"dagster": {"labels": RUNS_AS_HOST}}})
    )
    assert repair_host_overrides(state, (1000, 1000)) == []
    assert not (state / "overrides/compose.host.yaml").exists()


def test_start_repair_adds_a_missing_group_next_to_an_existing_user(tmp_path):
    state = tmp_path / ".phlo"
    (state / "overrides").mkdir(parents=True)
    (state / "docker-compose.yml").write_text(
        yaml.safe_dump({"services": {"dagster": {"labels": RUNS_AS_HOST}}})
    )
    host = state / "overrides/compose.host.yaml"
    host.write_text(
        yaml.safe_dump(
            {"services": {"dagster": {"environment": {"HOME": "/h", "PHLO_RUNTIME_UID": "7"}}}}
        )
    )
    assert repair_host_overrides(state, (1000, 1001)) == ["dagster"]
    assert yaml.safe_load(host.read_text())["services"]["dagster"]["environment"] == {
        "HOME": "/h",
        "PHLO_RUNTIME_UID": "7",
        "PHLO_RUNTIME_GID": "1001",
    }


_SPLIT_IN_A_FRESH_PROCESS = """
import json, sys
from phlo.plugins.compose.artifacts import split_host_compose
compose = {"services": {"dagster-code": {"labels": {"phlo.host-identity-home": "/opt/dagster"}, "environment": {
    "HOME": "/opt/dagster", "PHLO_RUNTIME_UID": "1001", "PHLO_RUNTIME_GID": "1001",
    "PHLO_DEV_MODE": "false", "OTHER": "x"}}}}
_, host = split_host_compose(compose)
sys.stdout.write(json.dumps(host))
"""


def test_host_overrides_keep_one_order_across_processes() -> None:
    """An upgrade plans and applies in separate processes; the file must not reorder."""
    import os
    import sys

    outputs = {
        subprocess.run(
            [sys.executable, "-c", _SPLIT_IN_A_FRESH_PROCESS],
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONHASHSEED": str(seed)},
        ).stdout
        for seed in range(8)
    }

    assert len(outputs) == 1
