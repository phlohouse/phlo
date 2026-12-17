"""A phlo error raised inside a command is shown as its message, not a traceback."""

from __future__ import annotations

import pytest

from phlo.cli import main as cli_main
from phlo.exceptions import PhloConfigError


def test_a_phlo_error_is_shown_without_a_traceback(monkeypatch, capsys):
    def refuse():
        raise PhloConfigError(
            message="WAP materialization requires a catalog with refs",
            suggestions=["Set wap.enabled: false in phlo.yaml"],
        )

    monkeypatch.setattr(cli_main, "cli", refuse)

    with pytest.raises(SystemExit) as exited:
        cli_main.main()

    assert exited.value.code == 1
    err = capsys.readouterr().err
    assert err.startswith("Error: PhloConfigError")
    assert "Set wap.enabled: false" in err
    assert "Traceback" not in err
