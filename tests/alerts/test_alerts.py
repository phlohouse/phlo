"""Opt-in alerting from the one ``alerts:`` key in phlo.yaml."""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest
from click.testing import CliRunner

import phlo.alerts.core as alerts
import phlo.alerts.outbox as outbox
from phlo.alerts import AlertDeliveryError, AlertEvent, AlertsConfigError
from phlo.capabilities import AlertDestinationSpec, AlertSourceSpec
from phlo.capabilities.registry import clear_capabilities, register_capability
from phlo.capabilities.specs import AssetSpec
from phlo.config.project import ProjectConfigError, clear_config_cache, load_project_model
from phlo.failed_rows import rows_text

if TYPE_CHECKING:
    from phlo.capabilities.alerts import AlertKind


class Recorder:
    """A destination that claims URLs with one scheme and records deliveries."""

    def __init__(self, scheme: str, score: int = 10, fail: bool = False) -> None:
        self.scheme = scheme
        self.score = score
        self.fail = fail
        self.sent: list[tuple[str, AlertEvent]] = []

    def match(self, url: str) -> int:
        return self.score if url.startswith(f"{self.scheme}://") else 0

    def check(self, url: str) -> None:
        if url.endswith("/bad"):
            raise ValueError("malformed")

    def send(self, url: str, event: AlertEvent) -> None:
        if self.fail:
            raise AlertDeliveryError("HTTP 500")
        self.sent.append((url, event))


@pytest.fixture(autouse=True)
def registry():
    clear_capabilities("alert_destination")
    clear_capabilities("alert_source")
    clear_config_cache()
    yield
    clear_capabilities("alert_destination")
    clear_capabilities("alert_source")
    clear_config_cache()


def _project(tmp_path: Path, alerts_block: str) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "phlo.yaml").write_text(f"name: demo\n{alerts_block}\n", encoding="utf-8")
    return tmp_path


def _destination(name: str, provider: Recorder) -> Recorder:
    register_capability("alert_destination", AlertDestinationSpec(name=name, provider=provider))
    return provider


def _event(kind: AlertKind = "run_failed") -> AlertEvent:
    return AlertEvent(kind=kind, key=f"{kind}:1", title="t", message="m")


def test_alerting_is_off_without_the_key(tmp_path: Path) -> None:
    root = _project(tmp_path, "")
    assert not alerts.alerts_enabled(root)
    assert alerts.notify([_event()], root) == 0


def test_shorthand_list_and_mapping_forms(tmp_path: Path) -> None:
    one = load_project_model(_project(tmp_path / "a", "alerts: hook://x")).alerts
    assert one is not None and one.to == ["hook://x"] and "service_unhealthy" in one.events
    many = load_project_model(_project(tmp_path / "b", "alerts: [hook://x, hook://y]")).alerts
    assert many is not None and many.to == ["hook://x", "hook://y"]
    mapped = load_project_model(
        _project(tmp_path / "c", "alerts:\n  to: hook://x\n  events: [backup_failed]")
    ).alerts
    assert mapped is not None and mapped.events == ["backup_failed"]


@pytest.mark.parametrize(
    "block", ["alerts:\n  to: []", "alerts:\n  to: hook://x\n  events: [lunch]", "alerts: {}"]
)
def test_malformed_setting_is_refused_at_load(tmp_path: Path, block: str) -> None:
    (tmp_path / "x").mkdir()
    with pytest.raises(ProjectConfigError):
        load_project_model(_project(tmp_path / "x", block))


def test_most_specific_destination_wins(tmp_path: Path) -> None:
    generic = _destination("generic", Recorder("hook", score=1))
    specific = _destination("specific", Recorder("hook", score=10))
    root = _project(tmp_path, "alerts: hook://x")
    assert alerts.notify([_event()], root) == 1
    assert len(specific.sent) == 1 and not generic.sent
    url, event = specific.sent[0]
    assert url == "hook://x" and event.project == "demo"


def test_secret_reference_is_expanded_from_environment(tmp_path: Path, monkeypatch) -> None:
    recorder = _destination("hook", Recorder("hook"))
    monkeypatch.setenv("ALERTS_URL", "hook://secret-host/path")
    alerts.notify([_event()], _project(tmp_path, "alerts: ${ALERTS_URL}"))
    assert recorder.sent[0][0] == "hook://secret-host/path"


def test_secret_reference_is_read_from_project_secrets(tmp_path: Path, monkeypatch) -> None:
    from phlo.config.project_secrets import update_project_secrets

    recorder = _destination("hook", Recorder("hook"))
    monkeypatch.delenv("ALERTS_URL", raising=False)
    root = _project(tmp_path, "alerts: ${ALERTS_URL}")
    (root / ".phlo").mkdir()
    update_project_secrets(root / ".phlo", {"ALERTS_URL": "hook://from-secrets"})
    alerts.notify([_event()], root)
    assert recorder.sent[0][0] == "hook://from-secrets"


def test_missing_secret_fails_closed(tmp_path: Path, monkeypatch) -> None:
    _destination("hook", Recorder("hook"))
    monkeypatch.delenv("NOPE", raising=False)
    with pytest.raises(AlertsConfigError, match="NOPE is not set"):
        alerts.notify([_event()], _project(tmp_path, "alerts: ${NOPE}"))


def test_unrecognised_or_malformed_url_fails_closed(tmp_path: Path) -> None:
    _destination("hook", Recorder("hook"))
    with pytest.raises(AlertsConfigError, match="no installed alert destination"):
        alerts.resolve_destinations(_project(tmp_path / "a", "alerts: ftp://user:pw@host"))
    with pytest.raises(AlertsConfigError, match="malformed") as raised:
        alerts.resolve_destinations(_project(tmp_path / "b", "alerts: hook://host/bad"))
    # The URL, which may carry a credential, is never echoed beyond scheme and host.
    assert "/bad" not in str(raised.value)


def test_tied_destinations_are_ambiguous(tmp_path: Path) -> None:
    _destination("one", Recorder("hook"))
    _destination("two", Recorder("hook"))
    with pytest.raises(AlertsConfigError, match="both claim"):
        alerts.resolve_destinations(_project(tmp_path, "alerts: hook://x"))


def test_on_filters_events_but_recovery_follows_its_kind(tmp_path: Path) -> None:
    recorder = _destination("hook", Recorder("hook"))
    root = _project(tmp_path, "alerts:\n  to: hook://x\n  events: [service_unhealthy]")
    sent = alerts.notify(
        [_event("run_failed"), _event("service_unhealthy"), _event("service_recovered")], root
    )
    assert sent == 2
    assert [event.kind for _, event in recorder.sent] == ["service_unhealthy", "service_recovered"]


def test_failed_destination_does_not_block_others_and_is_raised(tmp_path: Path) -> None:
    good = _destination("good", Recorder("good"))
    _destination("bad", Recorder("bad", fail=True))
    root = _project(tmp_path, "alerts: [bad://x, good://y]")
    with pytest.raises(AlertDeliveryError, match="bad://x: HTTP 500"):
        alerts.notify([_event()], root)
    assert len(good.sent) == 1


def test_an_alert_waits_only_for_the_destination_that_did_not_take_it(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(outbox, "_FIRST_WAIT", timedelta(0))
    good, bad = (
        _destination("good", Recorder("good")),
        _destination("bad", Recorder("bad", fail=True)),
    )
    root = _project(tmp_path, "alerts: [bad://x, good://y]")
    event = replace(_event(), details={"rows": 3})
    assert outbox.deliver([event], root) == ["bad://x: HTTP 500"]
    assert outbox.deliver_waiting(root) == 0
    bad.fail = False
    assert outbox.deliver_waiting(root) == 0, "after two misses it waits longer"
    (kept,) = (root / outbox.WAITING).glob("*.json")
    kept.write_text(kept.read_text().replace('"due": "2', '"due": "1'))
    assert outbox.deliver_waiting(root) == 1
    assert outbox.deliver_waiting(root) == 0
    assert len(good.sent) == 1
    assert bad.sent == [("bad://x", replace(event, project="demo"))]


def test_an_alert_waits_for_a_secret_that_is_missing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(outbox, "_FIRST_WAIT", timedelta(0))
    hook = _destination("hook", Recorder("hook"))
    root = _project(tmp_path, "alerts: ${HOOK_URL}")
    (problem,) = outbox.deliver([_event()], root)
    assert "HOOK_URL is not set" in problem
    monkeypatch.setenv("HOOK_URL", "hook://there")
    assert outbox.deliver_waiting(root) == 1
    assert [url for url, _ in hook.sent] == ["hook://there"]


def test_an_address_that_is_no_url_does_not_keep_alerts_from_the_others(tmp_path: Path) -> None:
    class Parsing(Recorder):
        def match(self, url: str) -> int:
            urlsplit(url)
            return super().match(url)

    good = _destination("good", Parsing("good"))
    root = _project(tmp_path, 'alerts: ["http://[bad", "good://y"]')
    (problem,) = outbox.deliver([_event()], root)
    assert "alerts.to[1]: this is not a valid URL" in problem
    assert len(good.sent) == 1


def test_an_alert_is_given_up_after_days_and_dropped_when_nobody_wants_it(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(outbox, "_FIRST_WAIT", timedelta(0))
    monkeypatch.setattr(outbox, "_GIVE_UP_AFTER", timedelta(0))
    _destination("bad", Recorder("bad", fail=True))
    root = _project(tmp_path, "alerts: bad://x")
    outbox.deliver([_event()], root)
    outbox.deliver_waiting(root)
    assert not list((root / outbox.WAITING).glob("*.json"))

    outbox.deliver([_event()], root)
    _project(tmp_path, "")
    clear_config_cache()
    outbox.deliver_waiting(root)
    assert not list((root / outbox.WAITING).glob("*.json"))


def test_passwords_in_an_error_stay_in_the_project(tmp_path: Path) -> None:
    hook = _destination("hook", Recorder("hook"))
    root = _project(tmp_path, "alerts: hook://x")
    leak = "password=hunter2 at postgres://me:s3cret@db/x"
    outbox.deliver([replace(_event(), message=leak, details={"error": [leak]})], root)
    sent = str(hook.sent[0][1].as_payload())
    assert "hunter2" not in sent and "s3cret" not in sent and "postgres://db/x" in sent


def test_approvals_alert_once_per_waiting_candidate(tmp_path: Path, monkeypatch) -> None:
    import phlo.wap_approval as wap_approval

    waiting = [
        {
            "run_id": "wap1",
            "candidate": "abc",
            "dagster_run_id": "r1",
            "staging_ref": "wap/1",
            "target_ref": "main",
            "required_by": ["orders"],
        }
    ]
    monkeypatch.setattr(wap_approval, "pending_approvals", lambda root: waiting)
    events, state = alerts.approval_events(tmp_path, {})
    assert [event.kind for event in events] == ["approval_waiting"]
    assert "phlo wap approve wap1" in events[0].message
    again, _ = alerts.approval_events(tmp_path, state)
    assert again == []


def test_sources_are_collected_and_a_failing_source_keeps_its_state(tmp_path: Path) -> None:
    class Flaky:
        def collect(self, state):
            raise RuntimeError("down")

    class Counter:
        def collect(self, state):
            count = int(state.get("n", 0)) + 1
            return [_event("service_unhealthy")], {"n": count}

    register_capability("alert_source", AlertSourceSpec(name="flaky", provider=Flaky()))
    register_capability("alert_source", AlertSourceSpec(name="counter", provider=Counter()))
    _destination("hook", Recorder("hook"))
    root = _project(tmp_path, "alerts:\n  to: hook://x\n  events: [service_unhealthy]")
    events, state = alerts.collect_source_events({"source:flaky": {"kept": True}}, root)
    assert [event.kind for event in events] == ["service_unhealthy"]
    assert state == {"source:flaky": {"kept": True}, "source:counter": {"n": 1}}


@pytest.mark.parametrize("error_type", ["backup", "os"])
def test_failed_backup_sends_an_alert(tmp_path: Path, monkeypatch, error_type: str) -> None:
    from phlo.backup import engine
    from phlo.cli.commands.backup import backup_group

    recorder = _destination("hook", Recorder("hook"))
    _project(tmp_path, "alerts: hook://x")
    monkeypatch.chdir(tmp_path)

    def boom(*args, **kwargs):
        if error_type == "os":
            raise OSError(28, "disk full")
        raise engine.BackupError("disk full")

    monkeypatch.setattr(engine, "create_backup", boom)
    result = CliRunner().invoke(backup_group, ["create"])
    assert result.exit_code == 1 and not isinstance(result.exception, OSError)
    assert "disk full" in result.output
    [(_, event)] = recorder.sent
    assert event.kind == "backup_failed" and "disk full" in event.message


def test_failed_scheduled_backup_sends_an_alert(tmp_path: Path, monkeypatch) -> None:
    from phlo.backup import schedule
    from phlo.cli.commands.backup import backup_group

    recorder = _destination("hook", Recorder("hook"))
    _project(tmp_path, "alerts: hook://x")
    monkeypatch.chdir(tmp_path)

    def boom(*args, **kwargs):
        raise RuntimeError("upload refused")

    monkeypatch.setattr(schedule, "run_job", boom)
    result = CliRunner().invoke(backup_group, ["run"])
    assert result.exit_code == 1
    [(_, event)] = recorder.sent
    assert event.kind == "backup_failed" and "upload refused" in event.message


def test_backup_alert_delivery_problem_does_not_hide_the_backup_error(
    tmp_path: Path, monkeypatch
) -> None:
    from phlo.backup import engine
    from phlo.cli.commands.backup import backup_group

    _destination("hook", Recorder("hook", fail=True))
    _project(tmp_path, "alerts: hook://x")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        engine,
        "create_backup",
        lambda *a, **k: (_ for _ in ()).throw(engine.BackupError("disk full")),
    )
    result = CliRunner().invoke(backup_group, ["create"])
    assert result.exit_code != 0
    assert "disk full" in result.stderr
    assert "could not send the backup alert" in result.stderr


def test_redact_keeps_only_scheme_and_host() -> None:
    assert alerts.redact("https://hooks.slack.com/services/T/B/secret") == "https://hooks.slack.com"
    assert alerts.redact("smtp://u:pw@mail.example.com:587?to=a") == "smtp://mail.example.com:587"
    assert alerts.redact("https://u:pw@example.com:notaport/x") == "https://example.com"


def test_a_key_that_stands_where_others_have_a_host_is_not_shown(tmp_path: Path) -> None:
    class Pager(Recorder):
        def label(self, url: str) -> str:
            return "pager://..."

    _destination("pager", Pager("pager"))
    (target,) = alerts.resolve_destinations(_project(tmp_path, "alerts: pager://R0UT1NG"))
    assert target.label == "pager://..."
    clear_config_cache()
    with pytest.raises(AlertsConfigError) as raised:
        alerts.resolve_destinations(_project(tmp_path, "alerts: pagr://R0UT1NG"))
    assert "R0UT1NG" not in str(raised.value)


def test_notify_can_target_one_destination_by_name(tmp_path: Path) -> None:
    hook = _destination("hook", Recorder("hook"))
    other = _destination("other", Recorder("other"))
    root = _project(tmp_path, "alerts: [hook://a, other://b]")

    assert alerts.notify([_event("test")], root, destination="other") == 1
    assert hook.sent == [] and len(other.sent) == 1
    with pytest.raises(AlertsConfigError, match="no destination named 'slack'"):
        alerts.notify([_event("test")], root, destination="slack")


def test_opt_in_service_joins_only_when_its_key_is_set() -> None:
    from phlo.plugins.discovery._service_definition import ServiceDefinition
    from phlo.plugins.discovery.service_manifest import ServiceManifestResolver

    base = ServiceDefinition(name="postgres", description="db")
    proxy = ServiceDefinition(name="alerts-docker", description="proxy", enabled_by="alerts")

    def names(config):
        return {
            service.name
            for service in ServiceManifestResolver.expand_dependencies(
                [base], available_services=[base, proxy], project_config=config
            )
        }

    assert names({"alerts": "hook://x"}) == {"postgres", "alerts-docker"}
    assert names({}) == {"postgres"}
    assert names(None) == {"postgres"}


def test_project_code_services_join_the_alerts_proxy_network(tmp_path: Path) -> None:
    import yaml

    from phlo.plugins.compose.generator import ComposeGenerator
    from phlo.plugins.discovery._service_definition import ServiceDefinition
    from phlo.plugins.discovery.services import ServiceDiscovery

    root = Path(__file__).resolve().parents[2]
    proxy = ServiceDefinition.from_yaml(
        root / "packages/phlo-alerting/src/phlo_alerting/alerts-docker.yaml"
    )
    code = ServiceDefinition.from_yaml(
        root / "packages/phlo-dagster/src/phlo_dagster/dagster-code.yaml"
    )
    db = ServiceDefinition(name="postgres", description="db", image="postgres")
    rendered = yaml.safe_load(
        ComposeGenerator(ServiceDiscovery()).generate_compose([db, code, proxy], tmp_path)
    )
    services = rendered["services"]
    assert services["alerts-docker"]["networks"] == ["alerts-docker"]
    assert {"default", "dagster-code", "alerts-docker"} <= set(services["dagster-code"]["networks"])
    assert "networks" not in services["postgres"]
    assert rendered["networks"]["alerts-docker"] == {"internal": True}


def test_late_files_alert_once_until_a_new_one_arrives(tmp_path: Path) -> None:
    named = {"phlo/relation": "raw.orders", "table_name": "orders", "source_name": "inbox/orders"}
    register_capability("asset", AssetSpec("dlt_orders", "files", None, metadata=named))
    from phlo.operations.csv_table import CsvTable, contract_path, contract_text

    spec = CsvTable.model_validate(
        {
            "table": "orders",
            "folder": "inbox/orders",
            "columns": [{"name": "id", "from": "id", "type": "integer"}],
            "expect_within_hours": 24,
        }
    )
    contract = tmp_path / contract_path("orders")
    contract.parent.mkdir(parents=True)
    contract.write_text(contract_text(spec))
    file = tmp_path / "inbox/orders/one.csv"
    file.parent.mkdir(parents=True)
    file.write_text("id\n1\n")
    assert alerts.late_file_events(tmp_path, {})[0] == []

    two_days_ago = file.stat().st_mtime - 2 * 86400
    os.utime(file, (two_days_ago, two_days_ago))
    [event], state = alerts.late_file_events(tmp_path, {})
    assert (event.kind, event.subject) == ("check_failed", "dlt_orders")
    assert alerts.late_file_events(tmp_path, state)[0] == []

    # Nobody waits for the files of a table that someone turned off, whatever its schema is.
    off = tmp_path / "descriptions/raw.orders.yml"
    off.parent.mkdir()
    off.write_text("table: raw.orders\nturned_off: true\n")
    assert alerts.late_file_events(tmp_path, {})[0] == []
    off.unlink()

    # A table that cannot be read does not forget what was said about it.
    text = contract.read_text()
    contract.write_text("columns: 5\n")
    events, state = alerts.late_file_events(tmp_path, state)
    assert events == []
    contract.write_text(text)
    assert alerts.late_file_events(tmp_path, state)[0] == []

    os.utime(file, (two_days_ago - 60, two_days_ago - 60))
    assert len(alerts.late_file_events(tmp_path, state)[0]) == 1


def test_a_test_reaches_an_address_the_project_does_not_hold(tmp_path: Path) -> None:
    hook = _destination("hook", Recorder("hook"))
    _destination("down", Recorder("down", fail=True))
    root = _project(tmp_path, "")
    assert alerts.send_test("hook://secret@there/x", root).destination_name == "hook"
    assert [event.kind for _, event in hook.sent] == ["test"]
    with pytest.raises(AlertDeliveryError):
        alerts.send_test("down://x", root)
    with pytest.raises(AlertsConfigError):
        alerts.send_test("other://x", root)


def test_rows_that_failed_a_check_stay_in_the_project(tmp_path: Path) -> None:
    recorder = _destination("slack", Recorder("chat"))
    message = "no_refunds failed (test returned 1 row(s))"
    event = replace(
        _event(), message=message + rows_text("no_refunds", [{"email": "ada@example.com"}])
    )

    alerts.notify([event], _project(tmp_path, "alerts: chat://team"))

    assert [sent.message for _, sent in recorder.sent] == [message]
