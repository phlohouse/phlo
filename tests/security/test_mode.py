"""Production authorization and regulated-mode precedence contracts."""

from __future__ import annotations

import pytest

from phlo.security import mode as security_mode
from phlo.security.mode import is_regulated, requires_http_authorization


@pytest.mark.parametrize(
    ("canonical", "configured", "file_value", "expected"),
    [
        (" true ", False, False, True),
        ("1", None, None, True),
        ("yes", None, None, True),
        ("on", False, False, True),
        (" OFF ", True, True, False),
        ("0", None, True, False),
        ("no", None, True, False),
        ("false", True, True, False),
        (None, True, False, True),
        (None, False, True, False),
        ("invalid", None, True, True),
        ("invalid", False, True, False),
        (None, None, True, True),
        (None, None, False, False),
        (None, None, None, False),
    ],
)
def test_is_regulated_precedence(
    monkeypatch: pytest.MonkeyPatch,
    canonical: str | None,
    configured: bool | None,
    file_value: bool | None,
    expected: bool,
) -> None:
    if canonical is None:
        monkeypatch.delenv("PHLO_REGULATED", raising=False)
    else:
        monkeypatch.setenv("PHLO_REGULATED", canonical)
    monkeypatch.setattr("phlo.config.project.get_regulated_config", lambda: file_value)

    assert is_regulated(configured) is expected


@pytest.mark.parametrize("value", ["true", "false"])
def test_removed_regulated_mode_env_fails_closed(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.delenv("PHLO_REGULATED", raising=False)
    monkeypatch.setenv("PHLO_REGULATED_MODE", value)
    monkeypatch.setattr("phlo.config.project.get_regulated_config", lambda: None)

    with pytest.raises(RuntimeError, match="PHLO_REGULATED_MODE was removed in 0.19.0"):
        is_regulated()
    with pytest.raises(RuntimeError, match="set PHLO_REGULATED instead"):
        requires_http_authorization()
    assert is_regulated(False) is False
    monkeypatch.setenv("PHLO_REGULATED", "true")
    assert is_regulated() is True


@pytest.mark.parametrize(
    ("environment", "regulated", "expected"),
    [
        ("prod", False, True),
        (" production ", False, True),
        ("STAGING", False, True),
        ("regulated", False, True),
        ("dev", False, False),
        ("development", False, False),
        ("test", False, False),
        ("", False, False),
        (None, False, False),
        ("dev", True, True),
    ],
)
def test_http_authorization_environment(
    monkeypatch: pytest.MonkeyPatch, environment: str | None, regulated: bool, expected: bool
) -> None:
    if environment is None:
        monkeypatch.delenv("PHLO_ENVIRONMENT", raising=False)
    else:
        monkeypatch.setenv("PHLO_ENVIRONMENT", environment)
    monkeypatch.setenv("PHLO_REGULATED", str(regulated).lower())

    assert requires_http_authorization() is expected


class _RecordingLogger:
    def __init__(self) -> None:
        self.records: list[tuple[str, dict]] = []

    def warning(self, event: str, **fields) -> None:
        self.records.append((event, fields))


@pytest.fixture
def opt_out_log(monkeypatch: pytest.MonkeyPatch) -> _RecordingLogger:
    recorder = _RecordingLogger()
    monkeypatch.setattr(security_mode, "logger", recorder)
    monkeypatch.setattr(security_mode, "_OPT_OUT_WARNED", False)
    monkeypatch.setenv("PHLO_REGULATED", "false")
    return recorder


@pytest.mark.parametrize("environment", ["prod", "production", "staging", "regulated"])
def test_unset_authorization_mode_still_requires_authorization(
    monkeypatch: pytest.MonkeyPatch, opt_out_log: _RecordingLogger, environment: str
) -> None:
    monkeypatch.setenv("PHLO_ENVIRONMENT", environment)
    monkeypatch.delenv("PHLO_AUTHORIZATION_MODE", raising=False)
    monkeypatch.setattr("phlo.config.project.get_api_authorization_config", lambda *a: None)

    assert requires_http_authorization() is True
    assert opt_out_log.records == []


@pytest.mark.parametrize("environment", ["prod", "production", "staging", "regulated"])
def test_explicit_optional_mode_is_honoured_in_production_with_one_warning(
    monkeypatch: pytest.MonkeyPatch, opt_out_log: _RecordingLogger, environment: str
) -> None:
    monkeypatch.setenv("PHLO_ENVIRONMENT", environment)
    monkeypatch.setenv("PHLO_AUTHORIZATION_MODE", " Optional ")

    assert requires_http_authorization() is False
    assert requires_http_authorization() is False
    assert [event for event, _ in opt_out_log.records] == ["production_authorization_opted_out"]


def test_explicit_optional_in_phlo_yaml_is_honoured(
    monkeypatch: pytest.MonkeyPatch, opt_out_log: _RecordingLogger
) -> None:
    from types import SimpleNamespace

    monkeypatch.setenv("PHLO_ENVIRONMENT", "production")
    monkeypatch.delenv("PHLO_AUTHORIZATION_MODE", raising=False)
    monkeypatch.setattr(
        "phlo.config.project.get_api_authorization_config",
        lambda *a: SimpleNamespace(mode="optional"),
    )

    assert requires_http_authorization() is False
    assert len(opt_out_log.records) == 1


def test_explicit_required_mode_keeps_production_enforced(
    monkeypatch: pytest.MonkeyPatch, opt_out_log: _RecordingLogger
) -> None:
    monkeypatch.setenv("PHLO_ENVIRONMENT", "production")
    monkeypatch.setenv("PHLO_AUTHORIZATION_MODE", "required")

    assert requires_http_authorization() is True
    assert opt_out_log.records == []


def test_regulated_mode_unset_authorization_still_requires_it(
    monkeypatch: pytest.MonkeyPatch, opt_out_log: _RecordingLogger
) -> None:
    monkeypatch.setenv("PHLO_ENVIRONMENT", "production")
    monkeypatch.setenv("PHLO_REGULATED", "true")
    monkeypatch.delenv("PHLO_AUTHORIZATION_MODE", raising=False)
    monkeypatch.setattr("phlo.config.project.get_api_authorization_config", lambda *a: None)

    assert requires_http_authorization() is True
    assert opt_out_log.records == []


def test_regulated_mode_honours_explicit_optional_with_a_warning(
    monkeypatch: pytest.MonkeyPatch, opt_out_log: _RecordingLogger
) -> None:
    monkeypatch.setenv("PHLO_ENVIRONMENT", "production")
    monkeypatch.setenv("PHLO_REGULATED", "true")
    monkeypatch.setenv("PHLO_AUTHORIZATION_MODE", "optional")

    assert requires_http_authorization() is False
    assert [event for event, _ in opt_out_log.records] == ["regulated_authorization_opted_out"]


@pytest.mark.parametrize(
    ("environment", "regulated", "logged"),
    [
        (" Production ", "false", "production"),
        (" Production ", "true", "production"),
        (None, "true", ""),
    ],
)
def test_opt_out_warning_names_the_environment(
    monkeypatch: pytest.MonkeyPatch,
    opt_out_log: _RecordingLogger,
    environment: str | None,
    regulated: str,
    logged: str,
) -> None:
    if environment is None:
        monkeypatch.delenv("PHLO_ENVIRONMENT", raising=False)
    else:
        monkeypatch.setenv("PHLO_ENVIRONMENT", environment)
    monkeypatch.setenv("PHLO_REGULATED", regulated)
    monkeypatch.setenv("PHLO_AUTHORIZATION_MODE", "optional")

    assert requires_http_authorization() is False
    assert [fields["environment"] for _, fields in opt_out_log.records] == [logged]
