"""Tests for phlo status command.

Tests the status CLI command for asset and service health monitoring.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest
from click.testing import CliRunner
from phlo.config.env import use_project_root

from phlo_dagster import cli_status as status_module
from phlo_dagster.cli_status import (
    LoadLimit,
    _check_if_stale,
    _check_service_health,
    _get_asset_status,
    _get_freshness_indicator,
    status,
)


@pytest.fixture(autouse=True)
def available_status_endpoint(monkeypatch):
    """Exercise output against a deterministic empty inventory, without live services."""

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {
                "data": {
                    "assetsOrError": {"__typename": "AssetConnection", "nodes": []},
                    "version": "test",
                }
            }

    monkeypatch.setattr(status_module.http_requests, "post", lambda *a, **kw: Response())


DAILY = LoadLimit(hours=(26, 48))


def _loaded(status: str = "success", **ago) -> dict:
    return {"status": status, "timestamp": datetime.now(UTC) - timedelta(**ago)}


class TestFreshnessIndicator:
    """An asset is judged by its own limit, not by one number for all."""

    @pytest.mark.parametrize(
        ("last_run", "expected"),
        [
            (_loaded(hours=25), "fresh"),
            (_loaded(hours=30), "warning"),
            (_loaded(hours=49), "stale"),
            (_loaded("failure", hours=1), "failed"),
            (None, "never_run"),
            ({"status": "success"}, "unknown"),
        ],
    )
    def test_by_its_freshness_hours(self, last_run, expected):
        assert _get_freshness_indicator(last_run, DAILY) == expected
        assert _check_if_stale(last_run, DAILY) is (expected not in {"fresh", "warning"})

    def test_by_its_cron(self):
        """An hourly asset is stale long before a yearly one."""
        last_run = _loaded(hours=5)
        assert _get_freshness_indicator(last_run, LoadLimit(cron="0 * * * *")) == "stale"
        soon = datetime.now(UTC) + timedelta(days=30)
        yearly = LoadLimit(cron=f"0 0 1 {soon.month} *")
        assert _get_freshness_indicator(last_run, yearly) == "fresh"

    def test_without_a_limit_no_age_is_stale(self):
        last_run = _loaded(days=400)
        assert _get_freshness_indicator(last_run, LoadLimit()) == "no_limit"
        assert not _check_if_stale(last_run, LoadLimit())
        assert _check_if_stale(_loaded("failure", hours=1), LoadLimit())
        assert _check_if_stale(None, LoadLimit())

    def test_the_limit_is_what_the_adapter_wrote_on_the_definition(self):
        """Dagster gives back, as text, what the asset's definition says."""
        from phlo.capabilities.specs import AssetSpec, RunSpec

        from phlo_dagster.adapter import _definition_metadata

        spec = AssetSpec(
            key="orders",
            group="sales",
            description="",
            run=RunSpec(fn=lambda _context: iter(()), freshness_hours=(26, 48), cron="0 6 * * *"),
        )
        entries = [
            {
                "label": label,
                **(
                    {"jsonString": json.dumps(value.data)}
                    if hasattr(value, "data")
                    else {"text": value.text}
                ),
            }
            for label, value in _definition_metadata(spec).items()
            if label.startswith("phlo/")
        ]
        assert LoadLimit.of({"metadataEntries": entries}, "orders") == LoadLimit(
            (26, 48), "0 6 * * *"
        )
        assert LoadLimit.of({}, "orders") == LoadLimit()

    def test_a_limit_in_the_projects_files_is_newer_than_the_definition(self, tmp_path):
        folder = tmp_path / "descriptions"
        folder.mkdir()
        (folder / "orders.yml").write_text("table: raw.orders\nfreshness_hours: 6\n")
        entries = [
            {"label": "phlo/relation", "text": "raw.orders"},
            {"label": "phlo/freshness_hours", "jsonString": "[26, 48]"},
        ]
        with use_project_root(tmp_path):
            assert LoadLimit.of({"metadataEntries": entries}, "dlt_orders").hours == (6, 6)
            (folder / "orders.yml").write_text("table: raw.orders\nturned_off: true\n")
            off = LoadLimit.of({"metadataEntries": entries}, "dlt_orders")
        assert _get_freshness_indicator(_loaded("failure", days=9), off) == "turned_off"
        assert not _check_if_stale(None, off)


class TestServiceHealth:
    """Tests for service health checks."""

    def test_service_health_with_mock(self):
        """Test service health checks work (with or without requests)."""
        # This will test the actual code path
        result = _check_service_health("http://localhost:9999/test", "TestService")

        # Should handle the connection error gracefully
        assert "name" in result
        assert "status" in result
        assert result["name"] == "TestService"

    def test_service_health_handles_invalid_url(self):
        """Test that invalid URLs are handled gracefully."""
        result = _check_service_health("not-a-valid-url", "TestService")

        assert result["status"] in ["down", "error", "timeout"]
        assert result["name"] == "TestService"

    def test_all_service_statuses_valid(self):
        """Test that service health returns valid status values."""
        result = _check_service_health("http://localhost:9999/test", "TestService")

        valid_statuses = {"healthy", "down", "timeout", "error", "unhealthy"}
        assert result["status"] in valid_statuses

    def test_service_status_uses_project_port_overrides(self, monkeypatch: pytest.MonkeyPatch):
        """Service health checks should honor project .phlo env port overrides."""
        checked_urls: dict[str, str] = {}

        monkeypatch.setattr(
            status_module,
            "_project_env",
            lambda: {
                "TRINO_PORT": "18080",
                "MINIO_API_PORT": "19000",
                "NESSIE_PORT": "29120",
            },
        )
        monkeypatch.setattr(
            status_module,
            "_dagster_graphql_url",
            lambda: "http://localhost:3300/graphql",
        )
        monkeypatch.setattr(
            status_module,
            "_check_dagster_health",
            lambda url: {"name": "Dagster", "status": "healthy", "url": url},
        )

        def fake_check(url: str, name: str) -> dict[str, str]:
            checked_urls[name.lower()] = url
            return {"name": name, "status": "healthy"}

        monkeypatch.setattr(status_module, "_check_service_health", fake_check)
        monkeypatch.setattr(status_module, "_stack_services", lambda: None)

        services = status_module._get_service_status()

        assert services["dagster"]["url"] == "http://localhost:3300/graphql"
        assert checked_urls == {
            "trino": "http://localhost:18080/v1/info",
            "minio": "http://localhost:19000/minio/health/ready",
            "nessie": "http://localhost:29120/api/v1/config",
        }

    def test_service_health_uses_https_and_the_stack_ca_when_tls_is_on(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """With internal TLS the host ports answer HTTPS with the stack's certificate."""
        monkeypatch.setattr(
            status_module,
            "_project_env",
            lambda: {"PHLO_TLS_ENABLED": "true", "PHLO_TLS_CA_FILE": "/stack/ca.crt"},
        )
        seen: list[tuple[str, object]] = []

        def fake_get(url: str, *, timeout: float, verify: object):
            seen.append((url, verify))
            return type("Response", (), {"status_code": 200})()

        monkeypatch.setattr(status_module.http_requests, "get", fake_get)

        urls = status_module._service_health_urls()
        results = [_check_service_health(url, name) for name, url in urls.items()]

        assert {result["status"] for result in results} == {"healthy"}
        assert seen == [(url, "/stack/ca.crt") for url in urls.values()]
        assert all(url.startswith("https://localhost:") for url in urls.values())

    def test_service_status_skips_services_the_stack_does_not_run(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ):
        """A DuckLake stack has no Trino, MinIO or Nessie, so none is reported down."""
        (tmp_path / ".phlo").mkdir()
        (tmp_path / ".phlo" / "docker-compose.yml").write_text(
            "services:\n  postgres: {}\n  dagster: {}\n  phlo-api: {}\n", encoding="utf-8"
        )
        monkeypatch.setattr(status_module, "resolve_project_root", lambda: tmp_path)
        monkeypatch.setattr(status_module, "_project_env", dict)
        monkeypatch.setattr(
            status_module, "_dagster_graphql_url", lambda: "http://localhost:3000/graphql"
        )
        monkeypatch.setattr(
            status_module,
            "_check_dagster_health",
            lambda url: {"name": "Dagster", "status": "healthy"},
        )
        checked: list[str] = []
        monkeypatch.setattr(
            status_module,
            "_check_service_health",
            lambda url, name: checked.append(name) or {"name": name, "status": "healthy"},
        )

        services = status_module._get_service_status()

        assert set(services) == {"dagster"}
        assert checked == []

    def test_dagster_graphql_url_falls_back_on_invalid_port(self, monkeypatch: pytest.MonkeyPatch):
        """Invalid Dagster port overrides should not produce malformed URLs."""
        monkeypatch.setattr(
            status_module,
            "_project_env",
            lambda: {"DAGSTER_WEBSERVER_PORT": "auto"},
        )
        monkeypatch.setattr(
            status_module, "get_settings", lambda: type("S", (), {"dagster_port": 3000})()
        )

        assert status_module._dagster_graphql_url() == "http://localhost:3000/graphql"

    def test_dagster_health_handles_request_exceptions(self, monkeypatch: pytest.MonkeyPatch):
        """Dagster health should return a structured error for non-connection request errors."""

        def raise_invalid_url(*_args, **_kwargs):
            raise status_module.requests_exceptions.InvalidURL("bad url")

        monkeypatch.setattr(status_module.http_requests, "post", raise_invalid_url)

        result = status_module._check_dagster_health("not-a-url")

        assert result["name"] == "Dagster"
        assert result["status"] == "error"
        assert "bad url" in result["error"]


class TestStatusCLI:
    """Tests for the status CLI command."""

    def test_status_shows_all_by_default(self):
        """Test that status shows both assets and services by default."""
        runner = CliRunner()
        result = runner.invoke(status, [])

        assert result.exit_code == 0
        # With no Dagster running, assets section shows "No assets found"
        # and services section shows service health table
        assert "Service  Status" in result.output

    def test_status_assets_only(self):
        """Test filtering to assets only."""
        runner = CliRunner()
        result = runner.invoke(status, ["--assets"])

        assert result.exit_code == 0
        assert "Service  Status" not in result.output

    def test_status_services_only(self):
        """Test filtering to services only."""
        runner = CliRunner()
        result = runner.invoke(status, ["--services"])

        assert result.exit_code == 0
        assert "Service  Status" in result.output

    def test_status_json_output(self):
        """JSON output must parse and carry the required top-level keys."""
        runner = CliRunner()
        result = runner.invoke(status, ["--json"])

        assert result.exit_code == 0
        data = json.loads(result.stdout)["data"]
        assert "timestamp" in data
        assert "elapsed_seconds" in data

    def test_status_json_assets_only(self):
        """Assets-only JSON must omit services and expose assets."""
        runner = CliRunner()
        result = runner.invoke(status, ["--assets", "--json"])

        assert result.exit_code == 0
        data = json.loads(result.stdout)["data"]
        assert "assets" in data
        assert "services" not in data


class TestStatusOutput:
    """Tests for status output formatting."""

    def test_asset_status_reports_query_failure_when_disconnected(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """A disconnected query must not be reported as an empty asset inventory."""

        def disconnected(*_args, **_kwargs):
            raise status_module.requests_exceptions.ConnectionError("Dagster is disconnected")

        monkeypatch.setattr(status_module.http_requests, "post", disconnected)
        runner = CliRunner()
        result = runner.invoke(status, ["--assets"])

        assert result.exit_code == 1
        assert "Could not query Dagster" in result.output
        assert "No assets found" not in result.output

    def test_service_status_table_formatting(self):
        """Test that service status table is formatted correctly."""
        runner = CliRunner()
        result = runner.invoke(status, ["--services"])

        assert result.exit_code == 0
        assert "Service" in result.output
        assert "Status" in result.output
        assert "Answered in" in result.output

    def test_status_includes_timestamp_in_json(self):
        """JSON output timestamp must be ISO-8601 parseable."""
        runner = CliRunner()
        result = runner.invoke(status, ["--json"])

        assert result.exit_code == 0
        data = json.loads(result.stdout)["data"]
        datetime.fromisoformat(data["timestamp"])


class TestStatusEdgeCases:
    """Tests for edge cases in status command."""

    def test_asset_status_handles_null_dagster_definition(self, monkeypatch: pytest.MonkeyPatch):
        """Dagster may return asset nodes with null definition during startup."""

        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "data": {
                        "assetsOrError": {
                            "nodes": [
                                {
                                    "key": {"path": ["dlt_events"]},
                                    "definition": None,
                                }
                            ]
                        }
                    }
                }

        monkeypatch.setattr(status_module, "_dagster_graphql_url", lambda: "http://dagster")
        monkeypatch.setattr(
            status_module.http_requests,
            "post",
            lambda *_args, **_kwargs: FakeResponse(),
        )
        monkeypatch.setattr(
            status_module,
            "_latest_runs",
            lambda _url, _paths: {
                "dlt_events": status_module.AssetRunEvidence(available=True, last_run=None)
            },
        )

        assets = _get_asset_status()

        assert assets[0]["name"] == "dlt_events"
        assert assets[0]["group"] == ""
        assert assets[0]["status"] == "never_run"
        assert assets[0]["evidence_available"] is True

    def test_latest_runs_come_from_dagster(self, monkeypatch: pytest.MonkeyPatch):
        """Each asset's last run, failure and in-progress run are read from Dagster."""
        sent: list[dict] = []

        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "data": {
                        "assetsLatestInfo": [
                            {
                                "assetKey": {"path": ["ok"]},
                                "inProgressRunIds": [],
                                "latestMaterialization": {
                                    "runId": "r1",
                                    "timestamp": "1765400000000",
                                },
                                "latestRun": {
                                    "id": "r1",
                                    "status": "SUCCESS",
                                    "endTime": 1765400001.0,
                                },
                            },
                            {
                                "assetKey": {"path": ["broken"]},
                                "inProgressRunIds": [],
                                "latestMaterialization": {
                                    "runId": "r0",
                                    "timestamp": "1765300000000",
                                },
                                "latestRun": {
                                    "id": "r2",
                                    "status": "FAILURE",
                                    "endTime": 1765400002.0,
                                },
                            },
                            {
                                "assetKey": {"path": ["busy"]},
                                "inProgressRunIds": ["r3"],
                                "latestMaterialization": None,
                                "latestRun": {
                                    "id": "r3",
                                    "status": "STARTED",
                                    "startTime": 1765400003.0,
                                },
                            },
                            {
                                "assetKey": {"path": ["new"]},
                                "inProgressRunIds": [],
                                "latestMaterialization": None,
                                "latestRun": None,
                            },
                        ]
                    }
                }

        def post(_url, json, **_kwargs):
            sent.append(json)
            return FakeResponse()

        monkeypatch.setattr(status_module.http_requests, "post", post)

        latest = status_module._latest_runs(
            "http://dagster", [["ok"], ["broken"], ["busy"], ["new"]]
        )

        assert sent[0]["variables"] == {
            "keys": [{"path": ["ok"]}, {"path": ["broken"]}, {"path": ["busy"]}, {"path": ["new"]}]
        }
        assert latest["ok"].last_run["status"] == "success"
        assert latest["ok"].last_run["run_id"] == "r1"
        assert latest["ok"].last_run["timestamp"] == datetime.fromtimestamp(1765400000, tz=UTC)
        assert latest["broken"].last_run["status"] == "failure"
        assert latest["broken"].last_run["run_id"] == "r2"
        assert status_module._get_freshness_indicator(latest["broken"].last_run, DAILY) == "failed"
        assert latest["busy"].last_run["status"] == "running"
        assert status_module._get_freshness_indicator(latest["busy"].last_run, DAILY) == "never_run"
        assert latest["new"].available is True
        assert latest["new"].last_run is None

    def test_cancelled_run_keeps_the_earlier_write(self):
        """A cancelled run shows as cancelled while freshness follows the last write."""
        recent = datetime.now(UTC).timestamp() - 60
        last_run = status_module._last_run(
            {
                "inProgressRunIds": [],
                "latestMaterialization": {"runId": "r0", "timestamp": str(int(recent * 1000))},
                "latestRun": {"id": "r1", "status": "CANCELED", "endTime": recent + 30},
            }
        )

        assert last_run is not None
        assert last_run["status"] == "cancelled"
        assert status_module._get_freshness_indicator(last_run, DAILY) == "fresh"

    def test_unanswered_latest_runs_leave_assets_unknown(self, monkeypatch: pytest.MonkeyPatch):
        """A failed latest-run query reports no evidence instead of never_run."""

        def post(*_args, **_kwargs):
            raise status_module.requests_exceptions.ConnectionError("down")

        monkeypatch.setattr(status_module.http_requests, "post", post)

        assert status_module._latest_runs("http://dagster", [["dlt_events"]]) == {}

    @pytest.mark.parametrize("body", [["not", "an", "object"], "text", None])
    def test_a_body_that_is_not_an_object_leaves_assets_unknown(
        self, monkeypatch: pytest.MonkeyPatch, body
    ):
        """Any JSON body other than an object reports no evidence."""

        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return body

        monkeypatch.setattr(status_module.http_requests, "post", lambda *_a, **_k: FakeResponse())

        assert status_module._latest_runs("http://dagster", [["dlt_events"]]) == {}

    @pytest.mark.parametrize("value", ["1e300", "nan", "inf", 10**20])
    def test_an_impossible_timestamp_reads_as_none(self, value):
        """A timestamp outside the datetime range reads as missing, not as an error."""
        assert status_module._from_epoch(value) is None
        assert status_module._from_epoch(value, milliseconds=True) is None

    def test_unwired_assets_are_excluded_from_stale_filter(self, monkeypatch: pytest.MonkeyPatch):
        """Unknown evidence never satisfies the --stale filter."""

        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "data": {
                        "assetsOrError": {
                            "nodes": [
                                {"key": {"path": ["dlt_events"]}, "definition": {"groupName": ""}}
                            ]
                        }
                    }
                }

        monkeypatch.setattr(status_module, "_dagster_graphql_url", lambda: "http://dagster")
        monkeypatch.setattr(
            status_module.http_requests,
            "post",
            lambda *_args, **_kwargs: FakeResponse(),
        )

        assets = _get_asset_status(stale=True)

        assert assets == []

    def test_unwired_asset_json_states_are_unknown(self, monkeypatch: pytest.MonkeyPatch):
        """JSON rows for unwired assets carry unknown status/freshness."""

        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "data": {
                        "assetsOrError": {
                            "nodes": [
                                {"key": {"path": ["dlt_events"]}, "definition": {"groupName": ""}}
                            ]
                        }
                    }
                }

        monkeypatch.setattr(status_module, "_dagster_graphql_url", lambda: "http://dagster")
        monkeypatch.setattr(
            status_module.http_requests,
            "post",
            lambda *_args, **_kwargs: FakeResponse(),
        )

        assets = _get_asset_status()

        assert assets[0]["status"] == "unknown"
        assert assets[0]["freshness"] == "unknown"
        assert assets[0]["is_stale"] is None
        assert assets[0]["evidence_available"] is False

    def test_status_with_all_flags(self):
        """Test status with all filtering flags combined."""
        runner = CliRunner()
        result = runner.invoke(
            status,
            ["--assets", "--services", "--group", "nightscout", "--stale", "--json"],
        )

        assert result.exit_code == 0
        data = json.loads(result.stdout)["data"]
        assert "assets" in data
        assert "services" in data


def test_status_filters_by_group_and_staleness(monkeypatch) -> None:
    """Group and stale filters must exclude assets, not merely not crash.

    The default fixture serves an empty inventory, so a populated response is
    required: otherwise an ignored filter and a working filter look identical.
    """
    from datetime import datetime, timedelta

    from phlo_dagster.cli_status import AssetRunEvidence

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {
                "data": {
                    "assetsOrError": {
                        "__typename": "AssetConnection",
                        "nodes": [
                            {
                                "key": {"path": ["raw_orders"]},
                                "definition": {
                                    "groupName": "nightscout",
                                    "description": "",
                                    "metadataEntries": [
                                        {
                                            "label": "phlo/freshness_hours",
                                            "jsonString": "[26, 36]",
                                        }
                                    ],
                                },
                            },
                            {
                                "key": {"path": ["gold_sales"]},
                                "definition": {"groupName": "finance", "description": ""},
                            },
                        ],
                    },
                    "version": "test",
                }
            }

    now = datetime.now(UTC)
    stale = AssetRunEvidence(
        available=True,
        last_run={"status": "success", "timestamp": now - timedelta(hours=48)},
    )
    fresh = AssetRunEvidence(
        available=True,
        last_run={"status": "success", "timestamp": now - timedelta(hours=1)},
    )
    monkeypatch.setattr(status_module.http_requests, "post", lambda *a, **kw: Response())
    monkeypatch.setattr(
        status_module,
        "_latest_runs",
        lambda _url, paths: {
            "/".join(path): stale if path == ["raw_orders"] else fresh for path in paths
        },
    )
    runner = CliRunner()

    def names(*args: str) -> list[str]:
        result = runner.invoke(status, ["--assets", "--json", *args])
        assert result.exit_code == 0, result.output
        return [asset["name"] for asset in json.loads(result.stdout)["data"]["assets"]]

    assert names("--group", "nightscout") == ["raw_orders"]
    assert names("--group", "finance") == ["gold_sales"]
    assert names("--group", "unknown") == []
    assert names("--stale") == ["raw_orders"]
    assert names("--group", "nightscout", "--stale") == ["raw_orders"]
    assert names("--group", "finance", "--stale") == []

    payload = json.loads(runner.invoke(status, ["--assets", "--json"]).stdout)
    timestamps = [asset["last_run"]["timestamp"] for asset in payload["data"]["assets"]]
    assert all(isinstance(value, str) for value in timestamps)
    assert stale.last_run is not None
    assert stale.last_run["timestamp"].isoformat() in timestamps

    # The human-readable path still formats the same datetime.
    rendered = runner.invoke(status, ["--assets", "--group", "nightscout"])
    assert rendered.exit_code == 0, rendered.output
    assert "raw_orders" in rendered.output
