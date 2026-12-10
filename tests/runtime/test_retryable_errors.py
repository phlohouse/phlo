"""Errors a retry cannot fix are told apart from transient ones."""

from types import SimpleNamespace

import pytest

from phlo.exceptions import (
    DLTPipelineError,
    NonRetryableError,
    PhloValidationError,
    non_retryable_cause,
)


class _StepFailed(Exception):
    """Like dlt's PipelineStepFailed: the step error sits on ``exception``."""

    def __init__(self, exception: Exception):
        super().__init__("Pipeline execution failed at stage extract")
        self.exception = exception


class _HttpError(OSError):
    """Like requests.HTTPError: an OSError carrying the response."""

    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.response = SimpleNamespace(status_code=status)


def _wrapped(error: Exception) -> Exception:
    try:
        try:
            raise _StepFailed(error)
        except _StepFailed as step:
            raise DLTPipelineError("dlt failed", cause=step) from step
    except DLTPipelineError as outer:
        return outer


@pytest.mark.parametrize(
    "error",
    [
        ValueError("row 3: amount is not a number"),
        KeyError("amount"),
        PhloValidationError("2 rows failed the contract"),
        NonRetryableError("export is empty"),
        NonRetryableError("wraps a timeout"),
        _HttpError(404),
    ],
)
def test_deterministic_errors_are_not_retried_even_when_wrapped(error):
    assert non_retryable_cause(error) is error
    assert non_retryable_cause(_wrapped(error)) is error


@pytest.mark.parametrize(
    "error",
    [
        ConnectionError("reset"),
        TimeoutError("read timed out"),
        _HttpError(503),
        _HttpError(429),
        RuntimeError("something unknown"),
    ],
)
def test_transient_and_unknown_errors_stay_retryable(error):
    assert non_retryable_cause(error) is None
    assert non_retryable_cause(_wrapped(error)) is None


def test_a_transient_cause_keeps_a_wrapping_value_error_retryable():
    try:
        try:
            raise ConnectionError("reset")
        except ConnectionError as transient:
            raise ValueError("could not parse the response") from transient
    except ValueError as error:
        assert non_retryable_cause(error) is None


def test_non_retryable_error_wins_over_a_transient_cause():
    error = NonRetryableError("give up")
    error.__cause__ = TimeoutError("slow")
    assert non_retryable_cause(error) is error
