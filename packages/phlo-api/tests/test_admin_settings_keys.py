"""Everything that Observatory's Settings page saves must be a setting the API takes."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from phlo.plugins.observatory_settings import OperationalSettings, parse_operational_settings
from pydantic import ValidationError

_PAGE = (
    Path(__file__).parents[2] / "phlo-observatory/src/phlo_observatory/src/lib/data/api/settings.ts"
)


def test_the_api_knows_every_setting_the_page_saves() -> None:
    """The page sends all of them each time, so one unknown name stops every save."""
    sent = set(re.findall(r"`\$\{prefix\}([a-z_.]+)`", _PAGE.read_text(encoding="utf-8")))
    known = {field.alias for field in OperationalSettings.model_fields.values()}
    assert sent, "no settings found in the page's source"
    assert sent == known


def test_a_name_nobody_knows_is_refused() -> None:
    with pytest.raises(ValidationError):
        parse_operational_settings({"observatory.settings.features.nothing": True})
