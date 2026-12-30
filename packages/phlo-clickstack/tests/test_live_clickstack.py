"""Live test: ClickStack from a fresh lakehouse, as its own service.

Adds ClickStack to a new project the way a user would and starts only it.
The collector must accept telemetry from the first start, the UI must
answer, and the database must refuse the image's published accounts while
the project's generated reader can query what was sent.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest
import requests
from phlo_testing.live import LiveProject, live_project, wait_until

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project("clickstack") as project:
        project.add("clickstack")
        project.start("clickstack")
        yield project


def _query(project: LiveProject, sql: str, auth: tuple[str, str] | None) -> requests.Response:
    return requests.post(
        project.url("clickstack", container_port=8123), data=sql.encode(), auth=auth, timeout=10
    )


def _send_log(project: LiveProject, body: str, key: str | None) -> requests.Response:
    record = {
        "timeUnixNano": str(time.time_ns()),
        "body": {"stringValue": body},
        "severityText": "INFO",
    }
    resource = {"attributes": [{"key": "service.name", "value": {"stringValue": "live-test"}}]}
    payload = {"resourceLogs": [{"resource": resource, "scopeLogs": [{"logRecords": [record]}]}]}
    return requests.post(
        project.url("clickstack", "/v1/logs", container_port=4318),
        json=payload,
        headers={"authorization": key} if key else {},
        timeout=10,
    )


def test_the_ui_answers(project: LiveProject) -> None:
    assert requests.get(project.url("clickstack", container_port=8080), timeout=10).ok


def test_the_collector_takes_telemetry_from_the_first_start(project: LiveProject) -> None:
    key = project.secret("CLICKSTACK_INGESTION_API_KEY")
    wait_until(
        lambda: _send_log(project, "hello from the live test", key).status_code == 200,
        describe="the collector to accept a log",
    )

    def stored() -> bool:
        sql = "select count() from default.otel_logs where ServiceName = 'live-test'"
        return int(project.phlo("clickstack", "query", sql).stdout.strip() or 0) >= 1

    wait_until(stored, describe="the log to be stored")


def test_published_accounts_are_refused_and_the_generated_reader_works(
    project: LiveProject,
) -> None:
    for published in (("api", "api"), ("worker", "worker"), None):
        assert _query(project, "select 1", published).status_code in (401, 403, 516)

    reader = ("phlo_reader", project.secret("CLICKSTACK_QUERY_PASSWORD"))
    assert _query(project, "select 1", reader).text.strip() == "1"
    refused = _query(project, "create table default.nope (x Int8) engine = Memory", reader)
    assert refused.status_code != 200 and "readonly" in refused.text.lower()


def test_rotating_the_reader_password_takes_effect(project: LiveProject) -> None:
    old = project.secret("CLICKSTACK_QUERY_PASSWORD")
    project.phlo("secrets", "rotate", "CLICKSTACK_QUERY_PASSWORD", "--yes", timeout=600)
    new = project.secret("CLICKSTACK_QUERY_PASSWORD")
    assert new != old

    def reads() -> bool:
        return _query(project, "select 1", ("phlo_reader", new)).text.strip() == "1"

    wait_until(reads, describe="ClickStack to accept the rotated password")
    assert _query(project, "select 1", ("phlo_reader", old)).status_code != 200
