"""``phlo services boot``: the services start with the machine."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from phlo.cli.commands.services.boot import boot_group
from phlo.config.project import clear_config_cache
from phlo.hostjobs import boot

pytestmark = pytest.mark.usefixtures("installed_once")


@pytest.fixture
def crontab(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    table = {"text": "0 1 * * * something else\n"}

    def run(command: list[str], **options) -> subprocess.CompletedProcess[str]:
        if command[-1] == "-":
            table["text"] = options["input"]
        return subprocess.CompletedProcess(command, 0, table["text"], "")

    for name in ("install", "remove", "installed"):
        original = getattr(boot, name)
        monkeypatch.setattr(
            boot,
            name,
            lambda *args, _original=original, **options: _original(
                *args, run=run, windows=False, **options
            ),
        )
    return table


def _project(root: Path, monkeypatch: pytest.MonkeyPatch, backend: str) -> None:
    (root / "phlo.yaml").write_text(
        "name: shop\nservices: {enabled: [observatory]}\n"
        f"infrastructure:\n  container_backend: {backend}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(root)
    clear_config_cache()


def _run(name: str) -> dict:
    result = CliRunner().invoke(boot_group, [name, "--json"])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)["data"]


def test_the_host_starts_the_services_and_stops_doing_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, crontab: dict[str, str]
) -> None:
    _project(tmp_path, monkeypatch, "none")
    helper = boot.install(tmp_path, boot.HELPER).entry

    assert _run("status")["enabled"] is False
    assert _run("enable")["enabled"] is True
    line = _run("status")["entry"]
    assert line.startswith("@reboot cd ") and "-m phlo services start" in line
    assert boot.installed(tmp_path, boot.HELPER).entry == helper  # each command keeps its own line
    assert _run("disable")["removed"] is True
    assert crontab["text"].splitlines() == ["0 1 * * * something else", helper]


def test_a_project_without_services_is_told_to_add_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, crontab: dict[str, str]
) -> None:
    _project(tmp_path, monkeypatch, "none")
    (tmp_path / "phlo.yaml").write_text(
        "name: shop\ninfrastructure: {container_backend: none}\n", encoding="utf-8"
    )
    clear_config_cache()

    result = CliRunner().invoke(boot_group, ["enable"])

    assert result.exit_code != 0
    assert "phlo services add observatory" in result.output
    assert crontab["text"] == "0 1 * * * something else\n"


def test_containers_start_again_without_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, crontab: dict[str, str]
) -> None:
    _project(tmp_path, monkeypatch, "docker")

    assert _run("enable")["by"] == "containers"
    assert crontab["text"] == "0 1 * * * something else\n"


def test_windows_starts_them_at_sign_in(tmp_path: Path) -> None:
    args = boot.schtasks_args(tmp_path, boot.SERVICES)

    assert args[-2:] == ["/SC", "ONLOGON"] and "services start" in args[args.index("/TR") + 1]
