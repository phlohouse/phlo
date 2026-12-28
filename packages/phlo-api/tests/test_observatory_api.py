"""Tests for the Observatory provider-neutral API contract.

Covers payload serialization shape (no provider URLs leak), scoped run-report
identity and idempotency on operational routes, read-model caching, service
and docker status resolution, capability inventory gating, bounded log tails,
and the saved-query, branch, and WAP-report contracts.
"""

from __future__ import annotations

import json
import subprocess
from itertools import islice
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from phlo.capabilities import ResourceRef
from phlo.capabilities.authentication import ServiceTokenAuthenticationProvider
from phlo.capabilities.authorization import DefaultAuthorizationPolicyBackend
from phlo.run_evidence import PipelineRun, RunEvent, RunStage, SQLiteRunEvidenceStore
from security_test_support import _regulated_api_boundary as _regulated_api_boundary
from security_test_support import authenticated_client as authenticated_client

from phlo_api.main import app
from phlo_api.observatory_api import observatory, observatory_services
from phlo_api.observatory_api.observatory import _safe_metadata
from phlo_api.observatory_api.observatory_models import (
    ObservatoryExternalLink,
    ObservatoryHealth,
    ObservatoryService,
)
from phlo_api.observatory_api.observatory_services import fallback_services as _fallback_services
from phlo_api.observatory_api.observatory_services import (
    load_docker_service_statuses as _load_docker_service_statuses,
)
from phlo_api.observatory_api.service_payloads import DockerInspectContainer, DockerPayloadError
from phlo_api.security_manifest import RUN_REPORT_RESOURCE_ID_ATTRIBUTE

# Lowercase concatenations catch camelCase spellings that `.lower()` would
# otherwise merge past the snake_case names (e.g. "dagsterGraphqlUrl").
_PROVIDER_URL_SETTING_NAMES = (
    "dagster_url",
    "trino_url",
    "nessie_url",
    "dagstergraphqlurl",
    "dagster_graphql_url",
    "trinourl",
    "nessieurl",
)


@pytest.mark.parametrize("prefix", ["/api/v1"])
def test_authenticated_run_report_isolated_by_attempt_and_path_identity(
    monkeypatch, tmp_path, regulated_api_boundary, prefix
) -> None:
    database = tmp_path / "run-evidence.sqlite"
    store = SQLiteRunEvidenceStore(database)
    store.append_pipeline_run(PipelineRun(project_id="project", run_id="run", attempt=2))
    for attempt in (1, 2):
        store.append_stage(
            RunStage(
                project_id="project",
                run_id="run",
                stage_id=f"stage-{attempt}",
                stage_type="ingest",
                attempt=attempt,
            )
        )
        store.append_event(
            RunEvent(
                project_id="project",
                run_id="run",
                event_id=f"event-{attempt}",
                event_type="run.terminal",
                producer="test",
                payload={"status": "success"},
                attempt=attempt,
            )
        )
    monkeypatch.setenv("PHLO_RUN_EVIDENCE_SQLITE_PATH", str(database))

    response = authenticated_client("viewer").get(
        f"{prefix}/projects/project/runs/run/attempts/1/report"
    )

    assert response.status_code == 200
    assert response.json()["attempt"] == 1
    assert [stage["stage_id"] for stage in response.json()["stages"]] == ["stage-1"]

    assert (
        TestClient(app).get(f"{prefix}/projects/project/runs/run/attempts/1/report").status_code
        == 401
    )
    for path in (
        f"{prefix}/projects/other/runs/run/attempts/1/report",
        f"{prefix}/projects/project/runs/other/attempts/1/report",
        f"{prefix}/projects/project/runs/run/attempts/3/report",
    ):
        assert authenticated_client("viewer").get(path).status_code == 404

    class _DenyBackend:
        def explain_decision(self, *_args, **_kwargs):  # noqa: ANN002, ANN003
            from phlo.capabilities.interfaces import AuthorizationDecision

            return AuthorizationDecision(
                allowed=False,
                reason_code="default_deny",
                policy_id=None,
                explanation="denied by test",
            )

    monkeypatch.setattr(
        "phlo_api.security_manifest.get_authorization_backend", lambda: _DenyBackend()
    )
    assert (
        authenticated_client("viewer")
        .get(f"{prefix}/projects/project/runs/run/attempts/1/report")
        .status_code
        == 403
    )


@pytest.mark.parametrize("prefix", ["/api/v1"])
def test_scoped_service_token_cannot_read_another_run_report(
    monkeypatch, tmp_path, regulated_api_boundary, prefix
) -> None:
    database = tmp_path / "run-evidence.sqlite"
    store = SQLiteRunEvidenceStore(database)
    for run_id in ("allowed", "other"):
        store.append_pipeline_run(PipelineRun(project_id="project", run_id=run_id, attempt=1))
        store.append_event(
            RunEvent(
                project_id="project",
                run_id=run_id,
                event_id=f"{run_id}-event",
                event_type="run.terminal",
                producer="dagster",
                payload={"status": "success"},
                attempt=1,
                resource_ref=ResourceRef(
                    resource_type="run",
                    resource_id=run_id,
                    tenant="project",
                    attributes={"attempt": "1"},
                ),
            )
        )
    monkeypatch.setenv("PHLO_RUN_EVIDENCE_SQLITE_PATH", str(database))
    allowed_resource_id = "project_id=project|run_id=allowed|attempt=1"
    provider = ServiceTokenAuthenticationProvider(
        {
            "dagster-report-token": {
                "subject": "dagster:report-reader",
                "attributes": {RUN_REPORT_RESOURCE_ID_ATTRIBUTE: allowed_resource_id},
            }
        }
    )
    backend = DefaultAuthorizationPolicyBackend(
        policies=[
            {
                "policy_id": "service-report-read",
                "effect": "allow",
                "principal": {"attributes": {RUN_REPORT_RESOURCE_ID_ATTRIBUTE: "*"}},
                "action": "run.read",
                "resource": {"type": "run", "id_pattern": "*"},
            }
        ]
    )
    monkeypatch.setattr("phlo_api.api.authentication.get_authentication_provider", lambda: provider)
    monkeypatch.setattr("phlo_api.security_manifest.get_authorization_backend", lambda: backend)

    client = TestClient(app)
    allowed = client.get(
        f"{prefix}/projects/project/runs/allowed/attempts/1/report",
        headers={"Authorization": "Bearer dagster-report-token"},
    )
    denied = client.get(
        f"{prefix}/projects/project/runs/other/attempts/1/report",
        headers={"Authorization": "Bearer dagster-report-token"},
    )

    assert allowed.status_code == 200
    assert allowed.json()["run_id"] == "allowed"
    assert allowed.json()["lifecycle"]["events"][0]["resource_identity"] == {
        "project_id": "project",
        "resource_type": "run",
        "resource_id": "allowed",
        "tenant": "project",
        "attributes": {"attempt": "1"},
    }
    assert denied.status_code == 403
    assert denied.json() == (
        {"error": {"code": "forbidden", "message": "run_report_scope_mismatch"}}
        if prefix == "/api/v1"
        else {"error": "forbidden", "reason": "run_report_scope_mismatch"}
    )


def _assert_no_provider_url_settings(payload: object) -> None:
    serialized = json.dumps(payload).lower()
    for setting_name in _PROVIDER_URL_SETTING_NAMES:
        assert setting_name not in serialized


def test_safe_metadata_removes_private_looking_values() -> None:
    metadata = _safe_metadata(
        {
            "location": "http://internal",
            "harmless_name": "postgres://user:pass@host/db",
            "nested": {
                "safe": "ok",
                "callback": "https://internal.example/callback",
                "details": ["visible", "token=secret", {"safe_nested": True, "uri": "http://gone"}],
            },
            "items": [
                {"label": "kept", "location": "http://internal"},
                "safe-item",
                "Bearer secret-token",
            ],
            "safe_name": "orders",
            "safe_count": 3,
            "safe_enabled": True,
        }
    )

    assert "location" not in metadata
    assert "harmless_name" not in metadata
    assert metadata["nested"] == {"safe": "ok", "details": ["visible", {"safe_nested": True}]}
    assert metadata["items"] == [{"label": "kept"}, "safe-item"]
    assert metadata["safe_name"] == "orders"
    assert metadata["safe_count"] == 3
    assert metadata["safe_enabled"] is True


def test_observatory_service_serializes_provider_neutral_shape() -> None:
    service = ObservatoryService(
        id="phlo-api",
        name="phlo-api",
        kind="api",
        status="running",
        health=ObservatoryHealth(state="ok", message="healthy"),
        depends_on=["postgres"],
        impacts=["observatory"],
        links=[ObservatoryExternalLink(label="Open", url="http://localhost:4000")],
    )

    payload = service.model_dump()

    assert payload == {
        "id": "phlo-api",
        "name": "phlo-api",
        "kind": "api",
        "status": "running",
        "health": {"state": "ok", "message": "healthy"},
        "definition_state": "available",
        "runtime_state": "unknown",
        "in_stack": False,
        "disabled": False,
        "profile": None,
        "backend": "unknown",
        "depends_on": ["postgres"],
        "impacts": ["observatory"],
        "links": [{"label": "Open", "url": "http://localhost:4000", "kind": "external"}],
        "metadata": {},
    }
    _assert_no_provider_url_settings(payload)


def test_observatory_fallback_services_are_deterministic_and_provider_neutral() -> None:
    payload = [service.model_dump() for service in _fallback_services()]

    assert [service["id"] for service in payload] == ["phlo-api", "observatory"]
    assert payload[1]["depends_on"] == ["phlo-api"]
    _assert_no_provider_url_settings(payload)


def test_observatory_docker_statuses_match_services_without_provider_imports(monkeypatch) -> None:
    def fake_run(*args, **kwargs):
        assert args[0][1:] == [
            "ps",
            "-a",
            "--filter",
            "label=com.docker.compose.project=phlo",
            "--format",
            "{{json .}}",
        ]
        assert args[0][0].endswith("docker")
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout="\n".join(
                [
                    json.dumps(
                        {
                            "Names": "phlo-trino-1",
                            "State": "running",
                            "Status": "Up 3 minutes (healthy)",
                            "Labels": "com.docker.compose.project=phlo,com.docker.compose.service=trino",
                        }
                    ),
                    json.dumps(
                        {
                            "Names": "old-trino-1",
                            "State": "exited",
                            "Status": "Exited (0) yesterday",
                            "Labels": "com.docker.compose.project=old,com.docker.compose.service=trino",
                        }
                    ),
                    json.dumps(
                        {
                            "Names": "phlo-dagster-1",
                            "State": "created",
                            "Status": "Created",
                            "Labels": "com.docker.compose.project=phlo,com.docker.compose.service=dagster",
                        }
                    ),
                ]
            ),
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    # The CLI path is under test, so it must not depend on a docker binary on this host.
    monkeypatch.setattr(observatory_services, "docker_context_socket", lambda: None)
    monkeypatch.setattr(observatory_services, "docker_cli_path", lambda: "/usr/bin/docker")
    monkeypatch.setenv("PHLO_COMPOSE_PROJECT", "phlo")

    statuses = _load_docker_service_statuses({"trino", "dagster"})

    assert statuses["trino"][0] == "running"
    assert statuses["trino"][1].state == "ok"
    assert statuses["dagster"][0] == "starting"
    _assert_no_provider_url_settings(
        {
            service: {"status": status, "health": health.model_dump()}
            for service, (status, health) in statuses.items()
        }
    )


def test_observatory_docker_statuses_fall_back_to_socket_and_scope_project(
    monkeypatch, tmp_path
) -> None:
    def fake_run(*args, **kwargs):
        raise OSError("docker cli missing")

    payload = [
        {
            "Id": "abc123",
            "Names": ["/phlo-postgres-1"],
            "State": "running",
            "Status": "Up 3 minutes (healthy)",
            "Labels": {
                "com.docker.compose.project": "phlo",
                "com.docker.compose.service": "postgres",
            },
        },
        {
            "Id": "def456",
            "Names": ["/other-postgres-1"],
            "State": "exited",
            "Status": "Exited (1) 2 minutes ago",
            "Labels": {
                "com.docker.compose.project": "other",
                "com.docker.compose.service": "postgres",
            },
        },
        {
            # Same service name, different compose project: it must not be
            # reported for this project even though it is the healthiest
            # container in the list.
            "Id": "ghi789",
            "Names": ["/other-trino-1"],
            "State": "running",
            "Status": "Up 5 minutes (healthy)",
            "Labels": {
                "com.docker.compose.project": "other",
                "com.docker.compose.service": "trino",
            },
        },
    ]

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(
        "phlo_api.observatory_api.observatory_services.DOCKER_SOCKET",
        str(tmp_path / "docker.sock"),
    )
    monkeypatch.setattr(
        "phlo_api.observatory_api.observatory_services.Path.exists", lambda self: True
    )
    monkeypatch.setattr(
        "phlo_api.observatory_api.observatory_services.docker_socket_json",
        lambda path, socket_path=str(tmp_path / "docker.sock"): payload,
    )
    monkeypatch.setenv("PHLO_COMPOSE_PROJECT", "phlo")

    statuses = _load_docker_service_statuses({"postgres", "trino"})

    assert set(statuses) == {"postgres"}
    assert statuses["postgres"][0] == "running"
    assert statuses["postgres"][1].state == "ok"


def test_observatory_docker_statuses_warn_on_recent_container_kill(monkeypatch) -> None:
    containers = [
        {
            "ID": "trino123",
            "Names": "phlo-trino-1",
            "State": "running",
            "Status": "Up 10 seconds (healthy)",
            "Labels": "com.docker.compose.project=phlo,com.docker.compose.service=trino",
        }
    ]

    monkeypatch.setenv("PHLO_COMPOSE_PROJECT", "phlo")
    monkeypatch.setattr(
        "phlo_api.observatory_api.observatory_services.docker_inspect_containers",
        lambda ids: dict.fromkeys(
            ids,
            DockerInspectContainer.model_validate(
                {
                    "RestartCount": 3,
                    "State": {
                        "ExitCode": 0,
                        "OOMKilled": False,
                        "StartedAt": "2026-07-04T08:50:43Z",
                        "FinishedAt": "2026-07-04T08:50:42Z",
                        "Health": {
                            "Status": "healthy",
                            "Log": [{"ExitCode": 137}],
                        },
                    },
                }
            ),
        ),
    )

    statuses = _load_docker_service_statuses({"trino"}, containers)

    assert statuses["trino"][0] == "running"
    assert statuses["trino"][1].state == "warning"
    assert "recent container kill" in (statuses["trino"][1].message or "")


@pytest.mark.parametrize(
    "payload", ['{"State": 4}', '{"State": "running", "Labels": {"x": 2}}', "not json"]
)
def test_docker_ps_rejects_malformed_evidence(payload: str) -> None:
    with pytest.raises(DockerPayloadError):
        observatory_services.parse_docker_ps_output(payload)


def test_docker_ps_keeps_label_values_that_hold_commas() -> None:
    # Trino's image is labelled vendor=Red Hat, Inc. and the CLI does not escape it.
    payload = json.dumps(
        {
            "State": "running",
            "Labels": "vendor=Red Hat, Inc.,com.docker.compose.project=phlo,"
            "com.docker.compose.service=trino",
        }
    )
    [container] = observatory_services.parse_docker_ps_output(payload)
    assert container.labels == {
        "vendor": "Red Hat, Inc.",
        "com.docker.compose.project": "phlo",
        "com.docker.compose.service": "trino",
    }


def test_docker_ps_rejects_labels_that_start_without_a_key() -> None:
    with pytest.raises(DockerPayloadError):
        observatory_services.parse_docker_ps_output(json.dumps({"Labels": "no-key"}))


def test_docker_inspect_rejects_malformed_evidence(monkeypatch) -> None:
    monkeypatch.setattr(observatory_services, "docker_cli_path", lambda: "docker")
    monkeypatch.setattr(observatory_services, "docker_context_socket", lambda: None)
    monkeypatch.setattr(
        observatory_services.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0, stdout='[{"State": {"ExitCode": "bad"}}]'
        ),
    )
    with pytest.raises(DockerPayloadError):
        observatory_services.docker_inspect_containers(["container"])


def test_containers_are_inspected_with_one_start_of_docker(monkeypatch) -> None:
    started = []

    def run(command, **kwargs):
        started.append(command)
        # What Docker prints and ends with when one of them is gone.
        return SimpleNamespace(
            returncode=1,
            stdout=json.dumps(
                [{"Id": "aaa111", "RestartCount": 2, "State": {}}, {"Id": "ccc333", "State": {}}]
            ),
        )

    monkeypatch.setattr(observatory_services, "docker_cli_path", lambda: "docker")
    monkeypatch.setattr(observatory_services, "docker_context_socket", lambda: None)
    monkeypatch.setattr(observatory_services.subprocess, "run", run)

    found = observatory_services.docker_inspect_containers(["aaa", "bbb", "ccc", "aaa"])

    assert started == [["docker", "inspect", "--type", "container", "aaa", "bbb", "ccc"]]
    assert {name: item.restart_count for name, item in found.items()} == {"aaa": 2, "ccc": None}


def test_docker_is_asked_without_starting_its_program(monkeypatch, tmp_path) -> None:
    """Each start of the program takes tens of milliseconds, and every page asks."""
    engine = tmp_path / "docker.sock"
    engine.touch()
    asked = []

    def answer(path, socket_path):
        asked.append(socket_path)
        return []

    def never(*args, **kwargs):
        raise AssertionError(f"started {args}")

    monkeypatch.setenv("DOCKER_HOST", f"unix://{engine}")
    monkeypatch.setattr(observatory_services, "docker_cli_path", lambda: "docker")
    monkeypatch.setattr(observatory_services, "docker_socket_json", answer)
    monkeypatch.setattr(observatory_services.subprocess, "run", never)

    assert observatory_services.load_docker_containers("shop") == []
    assert set(asked) == {str(engine)}


def test_the_docker_context_is_asked_for_again_when_it_changes(monkeypatch, tmp_path) -> None:
    first, second = tmp_path / "first.sock", tmp_path / "second.sock"
    first.touch()
    second.touch()
    answers = [(1, ""), (0, f"unix://{first}\n"), (0, f"unix://{second}\n")]
    asked = []

    def run(command, **kwargs):
        asked.append(command)
        code, text = answers[len(asked) - 1]
        return SimpleNamespace(returncode=code, stdout=text)

    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path))
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.setattr(observatory_services, "docker_cli_path", lambda: "docker")
    monkeypatch.setattr(observatory_services.subprocess, "run", run)

    # A failure isn't kept; an answer is.
    assert observatory_services.docker_context_socket() is None
    assert observatory_services.docker_context_socket() == str(first)
    assert observatory_services.docker_context_socket() == str(first)
    assert len(asked) == 2

    # What `docker context update` writes.
    meta = tmp_path / "contexts" / "meta" / "abc" / "meta.json"
    meta.parent.mkdir(parents=True)
    meta.write_text("{}")
    assert observatory_services.docker_context_socket() == str(second)


def test_the_engine_is_asked_about_each_container_over_one_connection(monkeypatch) -> None:
    opened = []
    replies = {
        "/containers/here/json": (200, json.dumps({"RestartCount": 3, "State": {}})),
        "/containers/gone/json": (404, "{}"),
        "/containers/broken/json": (500, "{}"),
    }

    class Connection:
        def __init__(self, socket_path):
            opened.append(socket_path)

        def request(self, method, path):
            self.path = path

        def getresponse(self):
            status, body = replies[self.path]
            return SimpleNamespace(status=status, read=lambda: body.encode())

        def close(self):
            pass

    monkeypatch.setattr(observatory_services, "UnixSocketHTTPConnection", Connection)

    found = observatory_services.docker_socket_inspect("engine", ["here", "gone"])
    assert found is not None
    assert {name: item.restart_count for name, item in found.items()} == {"here": 3}
    assert opened == ["engine"]
    # The caller then asks the program.
    assert observatory_services.docker_socket_inspect("engine", ["here", "broken"]) is None


def test_only_containers_that_nothing_else_lists_are_inspected_for_the_rest(monkeypatch) -> None:
    inspected = []

    def look(ids):
        inspected.extend(ids)
        return {}

    monkeypatch.setenv("PHLO_COMPOSE_PROJECT", "shop")
    monkeypatch.setattr(observatory_services, "docker_inspect_containers", look)
    containers = [
        {
            "ID": name,
            "Names": f"shop-{name}-1",
            "State": "running",
            "Labels": f"com.docker.compose.project=shop,com.docker.compose.service={name}",
        }
        for name in ("known", "extra")
    ]
    services = observatory_services.runtime_services_from_containers(containers, {"known"})
    assert [service.id for service in services] == ["extra"]
    assert inspected == ["extra"]


def test_service_registry_rejects_malformed_entry(monkeypatch) -> None:
    from phlo.plugins.registry_models import RegistryPayloadError

    monkeypatch.setattr(
        observatory_services,
        "get_registry_data",
        lambda: {"plugins": {"broken": {"type": "service", "package": 4}}},
    )
    with pytest.raises(RegistryPayloadError):
        observatory_services.load_services(Path.cwd(), containers=[])


def test_observatory_load_services_includes_runtime_containers_missing_from_discovery(
    monkeypatch,
) -> None:
    containers = [
        {
            "ID": "abc123",
            "Names": "phlo-postgres-1",
            "State": "running",
            "Status": "Up 3 minutes (healthy)",
            "Labels": ("com.docker.compose.project=phlo,com.docker.compose.service=postgres"),
        }
    ]

    monkeypatch.setenv("PHLO_COMPOSE_PROJECT", "phlo")

    services = observatory_services.load_services(Path.cwd(), containers=containers)

    postgres = next(service for service in services if service.id == "postgres")
    assert postgres.in_stack is True
    assert postgres.backend == "docker"
    assert postgres.status == "running"


def test_observatory_load_services_marks_registry_service_runtime_container_in_stack(
    monkeypatch,
    tmp_path: Path,
) -> None:
    containers = [
        {
            "ID": "abc123",
            "Names": "phlo-postgres-1",
            "State": "running",
            "Status": "Up 3 minutes (healthy)",
            "Labels": ("com.docker.compose.project=phlo,com.docker.compose.service=postgres"),
        }
    ]

    monkeypatch.setenv("PHLO_COMPOSE_PROJECT", "phlo")
    monkeypatch.setattr(
        observatory_services, "load_docker_containers", lambda _project=None: containers
    )
    monkeypatch.setattr(
        observatory_services, "load_project_docker_containers", lambda project_root: containers
    )
    monkeypatch.setattr(
        observatory_services,
        "get_registry_data",
        lambda: {
            "plugins": {
                "postgres": {
                    "type": "service",
                    "package": "phlo-postgres",
                    "version": "0.1.0",
                    "description": "PostgreSQL database",
                    "tags": ["core", "database"],
                }
            }
        },
    )

    services = observatory_services.load_services(tmp_path, containers=containers)

    postgres = next(service for service in services if service.id == "postgres")
    assert postgres.in_stack is True
    assert postgres.backend == "docker"
    assert postgres.status == "running"
    assert postgres.definition_state == "configured"


def test_observatory_service_registry_metadata_matches_helper_services(monkeypatch) -> None:
    monkeypatch.setattr(
        observatory_services,
        "get_registry_data",
        lambda: {
            "plugins": {
                "openmetadata": {
                    "type": "hooks",
                    "package": "phlo-openmetadata",
                    "version": "0.1.0",
                    "description": "OpenMetadata integration",
                    "verified": True,
                    "tags": ["metadata"],
                }
            }
        },
    )
    monkeypatch.setattr(observatory_services, "_package_installed", lambda package: False)

    entries = observatory_services._registry_package_entries()
    metadata = observatory_services._registry_metadata("openmetadata-mysql", entries)

    assert metadata["registry_name"] == "openmetadata"
    assert metadata["package"] == "phlo-openmetadata"
    assert metadata["installable"] is True


def test_observatory_docker_statuses_ignore_containers_without_project_scope(monkeypatch) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout=json.dumps(
                {
                    "Names": "pokehunt-postgres",
                    "State": "running",
                    "Status": "Up 3 minutes (healthy)",
                }
            ),
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.delenv("PHLO_COMPOSE_PROJECT", raising=False)
    monkeypatch.delenv("COMPOSE_PROJECT_NAME", raising=False)

    assert _load_docker_service_statuses({"postgres"}) == {}


def test_project_log_tail_reads_only_bounded_suffix_of_100_mib_history(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log_dir = tmp_path / ".phlo" / "logs"
    log_dir.mkdir(parents=True)
    log_path = log_dir / "history.log"
    historical_chunk = b'{"message":"historical"}\n' * 2048
    with log_path.open("wb") as handle:
        while handle.tell() < 100 * 1024 * 1024:
            handle.write(historical_chunk)
        for index in range(100):
            handle.write(
                (
                    json.dumps(
                        {
                            "timestamp": f"2026-05-17T10:00:{index:02d}Z",
                            "message": f"tail-{index}",
                        }
                    )
                    + "\n"
                ).encode()
            )

    original_open = Path.open
    bytes_read = 0

    class CountingReader:
        def __init__(self, handle) -> None:
            self._handle = handle

        def __enter__(self):
            self._handle.__enter__()
            return self

        def __exit__(self, *args) -> None:
            self._handle.__exit__(*args)

        def read(self, *args, **kwargs):
            nonlocal bytes_read
            data = self._handle.read(*args, **kwargs)
            bytes_read += len(data)
            return data

        def __getattr__(self, name):
            return getattr(self._handle, name)

    def counting_open(path: Path, *args, **kwargs):
        handle = original_open(path, *args, **kwargs)
        return CountingReader(handle) if path == log_path and args[0] == "rb" else handle

    monkeypatch.setattr(Path, "open", counting_open)

    events = list(islice(observatory._project_log_events(tmp_path), 100))

    assert [event.message for event in events] == [f"tail-{index}" for index in range(99, -1, -1)]
    assert bytes_read <= observatory.LOG_TAIL_CHUNK_BYTES


def test_project_log_tail_merges_newest_events_and_preserves_small_file_ids(tmp_path: Path) -> None:
    log_dir = tmp_path / ".phlo" / "logs"
    log_dir.mkdir(parents=True)
    (log_dir / "a.log").write_text(
        "\n".join(
            json.dumps({"timestamp": timestamp, "message": message})
            for timestamp, message in (
                ("2026-05-17T10:00:00Z", "a-old"),
                ("2026-05-17T10:03:00Z", "a-new"),
            )
        )
        + "\n"
    )
    (log_dir / "b.log").write_text(
        "\n".join(
            json.dumps({"timestamp": timestamp, "message": message})
            for timestamp, message in (
                ("2026-05-17T10:01:00Z", "b-old"),
                ("2026-05-17T10:02:00Z", "b-new"),
            )
        )
        + "\n"
    )

    events = list(observatory._project_log_events(tmp_path))

    assert [event.message for event in events] == ["a-new", "b-new", "b-old", "a-old"]
    assert [event.id for event in events] == [
        "phlo:a.log:2",
        "phlo:b.log:2",
        "phlo:b.log:1",
        "phlo:a.log:1",
    ]


def test_project_log_tail_keeps_small_malformed_lines(tmp_path: Path) -> None:
    log_dir = tmp_path / ".phlo" / "logs"
    log_dir.mkdir(parents=True)
    (log_dir / "malformed.log").write_text("not-json\n42\n\n")

    events = list(observatory._project_log_events(tmp_path))

    assert [(event.message, event.level, event.id) for event in events] == [
        ("not-json", "info", "phlo:malformed.log:1")
    ]


def test_project_log_tail_marks_oversized_malformed_line(tmp_path: Path) -> None:
    log_dir = tmp_path / ".phlo" / "logs"
    log_dir.mkdir(parents=True)
    log_path = log_dir / "oversized.log"
    log_path.write_bytes(
        b"before\n" + b"x" * (observatory.MAX_LOG_EVENT_BYTES + 1) + b"\n" + b"after\n"
    )

    events = list(observatory._project_log_events(tmp_path))

    assert [event.message for event in events if event.message != "before"][-1].endswith(
        observatory.TRUNCATED_LOG_EVENT_MARKER
    )
    assert "before" in [event.message for event in events]
    assert "after" in [event.message for event in events]
    oversized_event = next(
        event for event in events if event.message.endswith(observatory.TRUNCATED_LOG_EVENT_MARKER)
    )
    assert (
        len(oversized_event.message)
        <= len(observatory.TRUNCATED_LOG_EVENT_MARKER) + observatory.MAX_LOG_EVENT_BYTES
    )
