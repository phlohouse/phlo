"""A provider file missing from the installed package stops generation (#1537)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo.plugins.compose.service_files import prepare_service_files
from phlo.plugins.discovery import ServiceDefinition

if TYPE_CHECKING:
    from pathlib import Path


def test_a_missing_provider_file_is_an_error_not_a_skip(tmp_path: Path) -> None:
    source = tmp_path / "package"
    source.mkdir()
    (source / "present.conf").write_text("ok\n")
    service = ServiceDefinition(
        name="svc",
        description="test",
        image="ghcr.io/example/svc:1",
        files=[
            {"source": "present.conf", "dest": "svc/present.conf"},
            {"source": "tls/config.properties", "dest": "svc/config.properties"},
        ],
        source_path=source,
    )
    output = tmp_path / "project/.phlo"
    output.mkdir(parents=True)

    with pytest.raises(ValueError, match=r"svc: the installed package is missing tls/config"):
        prepare_service_files([service], output)
