"""Tests for the settings a project gives phlo-transform."""

from pathlib import Path

import pytest
from phlo.exceptions import PhloCapabilitySetupError

from phlo_transform.settings import get_settings


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PHLO_TRANSFORM_JOBS", "many"),
        ("PHLO_TRANSFORM_JOBS", "0"),
        ("PHLO_TRANSFORM_ASSET_KEY", "whole"),
        ("PHLO_TRANSFORM_TIMEOUT_SECONDS", "0"),
    ],
)
def test_a_wrong_setting_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """Any other error would only drop the project's models from its assets."""
    monkeypatch.setenv(name, value)
    with pytest.raises(PhloCapabilitySetupError, match=f"{name}: .* '{value}'") as caught:
        get_settings(tmp_path)
    assert caught.value.required


def test_an_asset_key_is_read_in_any_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHLO_TRANSFORM_ASSET_KEY", " Logical ")
    assert get_settings(tmp_path).asset_key == "logical"
