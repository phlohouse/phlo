"""Commands on this computer find phlo-catalog at the port that the project publishes."""

from __future__ import annotations

import pytest

from phlo_catalog_plugin.cli import _client_from_options


@pytest.mark.parametrize(("port", "url"), [("", "8085"), ("9099", "9099")])
def test_without_a_url_the_published_port_is_used(
    monkeypatch: pytest.MonkeyPatch, port: str, url: str
) -> None:
    monkeypatch.setenv("PHLO_CATALOG_URL", "")
    monkeypatch.setenv("PHLO_CATALOG_PORT", port)

    assert _client_from_options(None, None).base_url == f"http://localhost:{url}"
