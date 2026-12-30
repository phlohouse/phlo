"""``phlo alerts on`` and ``off`` change everything they say, or nothing."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import click
import pytest
from click.testing import CliRunner
from phlo.alerts import AlertDeliveryError, inbox
from phlo.capabilities.registry import clear_capabilities
from phlo.config.project import clear_config_cache
from phlo.config.project_secrets import read_project_secrets, update_project_secrets
from phlo.yaml_reader import load_yaml

import phlo_alerting.cli_switch as switch

if TYPE_CHECKING:
    from pathlib import Path

URL = "https://hooks.example.org/secret-part"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("# mine\nname: demo\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    clear_config_cache()
    yield tmp_path
    clear_config_cache()


@pytest.fixture
def applied(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    seen: list[object] = []

    def apply(root: Path, config: dict, *, setting: str, restart: bool) -> list[str]:
        assert setting == "alerts"
        seen.append(config.get("alerts"))
        return ["dagster"] if restart else []

    monkeypatch.setattr(switch, "apply_setting", apply)
    return seen


def _state(root: Path) -> tuple[str, str | None]:
    return (root / "phlo.yaml").read_text(), read_project_secrets(root / ".phlo").get("ALERTS_URL")


def _on(monkeypatch: pytest.MonkeyPatch, error: Exception | None = None):
    def send(url: str, root: Path):
        if error:
            raise error
        return switch_target(url)

    monkeypatch.setattr(switch, "send_test", send)
    return CliRunner().invoke(switch.alerts_on, ["--stdin"], input=f"{URL}\n")


def switch_target(url: str):
    from phlo.alerts import ResolvedDestination

    return ResolvedDestination(url=url, destination_name="webhook", destination=None)


def test_on_keeps_the_address_with_the_secrets_and_off_forgets_it(root, applied, monkeypatch):
    before = _state(root)
    result = _on(monkeypatch)
    assert result.exit_code == 0, result.output
    assert "secret-part" not in result.output
    text, secret = _state(root)
    assert secret == URL
    assert "# mine" in text and load_yaml(text)["alerts"] == "${ALERTS_URL}"
    assert applied == ["${ALERTS_URL}"]

    assert CliRunner().invoke(switch.alerts_off, []).exit_code == 0
    assert _state(root)[1] is None
    assert load_yaml(_state(root)[0]) == load_yaml(before[0])
    assert applied[-1] is None


def test_a_test_that_does_not_arrive_changes_nothing(root, applied, monkeypatch):
    before = _state(root)
    result = _on(monkeypatch, AlertDeliveryError("HTTP 404"))
    assert result.exit_code != 0
    assert "nothing changed" in result.output
    assert (_state(root), applied) == (before, [])


def test_services_that_do_not_start_put_everything_back(root, applied, monkeypatch):
    before = _state(root)

    def apply(root, config, *, setting, restart):
        applied.append(config.get("alerts"))
        if config.get("alerts"):
            raise click.ClickException("dagster did not become healthy")
        return []

    monkeypatch.setattr(switch, "apply_setting", apply)
    result = _on(monkeypatch)
    assert result.exit_code != 0
    assert _state(root) == before
    assert applied == ["${ALERTS_URL}", None]


def test_an_address_written_by_hand_stays(root, applied, monkeypatch):
    file = root / "phlo.yaml"
    file.write_text("name: demo\nalerts: https://example.org/mine\n")
    clear_config_cache()
    assert _on(monkeypatch).exit_code != 0
    assert "example.org/mine" in file.read_text()
    assert applied == []


@pytest.mark.parametrize("edited_while", ["before", "applying"])
def test_an_edit_in_the_meantime_stays_and_the_address_is_as_it_was(
    root, applied, monkeypatch, edited_while
):
    edit = "# mine\nname: edited\n"
    if edited_while == "before":
        read = switch.read_project_files

        def read_then_edited(project):
            files = read(project)
            (root / "phlo.yaml").write_text(edit)
            return files

        monkeypatch.setattr(switch, "read_project_files", read_then_edited)
    else:

        def apply(project, config, *, setting, restart):
            (root / "phlo.yaml").write_text(edit)
            raise click.ClickException("dagster did not become healthy")

        monkeypatch.setattr(switch, "apply_setting", apply)
    result = _on(monkeypatch)
    assert result.exit_code == 1
    assert "was edited in the meantime" in result.output
    assert _state(root) == (edit, None)


def test_no_address_changes_nothing(root, applied, monkeypatch):
    before = _state(root)
    monkeypatch.setattr(switch, "send_test", lambda *_: pytest.fail("sent a test to nowhere"))
    result = CliRunner().invoke(switch.alerts_on, ["--stdin"], input="\n")
    assert result.exit_code == 1
    assert "there is no address, so nothing changed" in result.output
    assert (_state(root), applied) == (before, [])


def _run(command: click.Command, *options: str) -> dict:
    result = CliRunner().invoke(command, [*options, "--json"])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)["data"]


def test_observatory_needs_no_address_and_no_restart(root, applied, monkeypatch):
    before = _state(root)
    clear_capabilities("alert_destination")
    try:
        said = _run(switch.alerts_on, "--observatory")
    finally:
        clear_capabilities("alert_destination")
    assert (said["label"], said["restarted"]) == ("Observatory", [])
    assert load_yaml(_state(root)[0])["alerts"] == "observatory"
    assert _state(root)[1] is None
    # The test is the first thing that it shows.
    assert [event.kind for event in inbox.kept(root)] == ["test"]
    assert _run(switch.alerts_on, "--observatory")["restarted"] == []
    assert applied == ["observatory"]

    assert _run(switch.alerts_off)["restarted"] == []
    assert load_yaml(_state(root)[0]) == load_yaml(before[0])


def test_observatory_and_an_address_come_and_go_on_their_own(root, applied, monkeypatch):
    assert _on(monkeypatch).exit_code == 0
    assert _run(switch.alerts_on, "--observatory")["restarted"] == []
    assert applied[-1] == ["${ALERTS_URL}", "observatory"]
    assert _state(root)[1] == URL
    # Another address takes the place of the first one.
    assert _on(monkeypatch).exit_code == 0
    assert applied[-1] == ["${ALERTS_URL}", "observatory"]

    assert _run(switch.alerts_off, "--address")["restarted"] == ["dagster"]
    assert (applied[-1], _state(root)[1]) == ("observatory", None)
    assert _on(monkeypatch).exit_code == 0
    assert _run(switch.alerts_off, "--observatory")["restarted"] == []
    assert (applied[-1], _state(root)[1]) == ("${ALERTS_URL}", URL)


def test_an_address_that_is_not_in_use_restarts_nothing(root, applied, monkeypatch):
    update_project_secrets(root / ".phlo", {"ALERTS_URL": URL})
    (root / "phlo.yaml").write_text("name: demo\nalerts: observatory\n", encoding="utf-8")
    clear_config_cache()
    assert _run(switch.alerts_off, "--observatory")["restarted"] == []
    assert _state(root)[1] == URL


def test_off_also_takes_out_what_someone_wrote_by_hand(root, applied, monkeypatch):
    update_project_secrets(root / ".phlo", {"ALERTS_URL": URL})
    (root / "phlo.yaml").write_text(
        "name: demo\nalerts: {to: ['${ALERTS_URL}', 'https://b.example'], events: [run_failed]}\n",
        encoding="utf-8",
    )
    clear_config_cache()
    assert _run(switch.alerts_off)["restarted"] == ["dagster"]
    assert (applied[-1], _state(root)[1]) == (None, None)
