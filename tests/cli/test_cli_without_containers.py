"""What commands say in a project that has no containers."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo.cli.main import _no_settings_store
from phlo.cli.output import (
    refuse_without_containers,
    service_failed_error,
    service_unavailable_error,
)

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def puddle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "phlo.yaml").write_text("name: shop\ninfrastructure: {container_backend: none}\n")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_advice_is_never_to_start_a_service_that_is_not_there(puddle: Path) -> None:
    said = [
        service_unavailable_error("Nessie").message,
        service_failed_error("could not list branches", "Nessie").message,
        _no_settings_store(),
    ]
    with pytest.raises(Exception, match="needs Trino") as refused:
        refuse_without_containers("Trino")

    for text in [*said, str(refused.value)]:
        assert "runs without containers" in text
        assert "phlo migrate stack lake --check" in text
        assert "phlo services start" not in text


def test_with_containers_the_advice_stays(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    monkeypatch.chdir(tmp_path)

    refuse_without_containers("Trino")
    assert "phlo services start" in service_unavailable_error("Nessie").message
    assert "phlo services status" in service_failed_error("could not list", "Nessie").message
    assert "phlo services start" in _no_settings_store()
