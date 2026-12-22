"""Errors a retry cannot fix are told apart from transient ones."""

from types import SimpleNamespace

import pytest

from phlo.exceptions import (
    DLTPipelineError,
    NonRetryableError,
    PhloValidationError,
    RetryableError,
    non_retryable_cause,
    retry_refusal,
    temporary_cause,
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
        FileNotFoundError("data/missing.csv"),
        PermissionError("data/locked.csv"),
    ],
)
def test_deterministic_errors_are_not_retried_even_when_wrapped(error):
    assert non_retryable_cause(error) is error
    assert non_retryable_cause(_wrapped(error)) is error
    assert retry_refusal(error) == "the same input fails the same way on every attempt"


class OperationalError(Exception):
    """Named like a DB-API driver's connection error."""


class _ClientError(Exception):
    """Like botocore's ClientError: the parsed response is a dict."""

    def __init__(self, status: int):
        super().__init__(f"S3 said {status}")
        self.response = {"ResponseMetadata": {"HTTPStatusCode": status}}


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("worker process crashed"),
        Exception("something unknown"),
        MemoryError(),
    ],
)
def test_unknown_errors_are_not_retried(error):
    """Only recognised temporary failures are retried; an unknown error fails at once."""
    assert non_retryable_cause(error) is error
    assert non_retryable_cause(_wrapped(error)) is not None
    assert "RetryableError" in retry_refusal(error)


@pytest.mark.parametrize(
    "error",
    [
        ConnectionError("reset"),
        TimeoutError("read timed out"),
        _HttpError(503),
        _HttpError(429),
        RetryableError("source is warming up"),
        OperationalError("server closed the connection unexpectedly"),
        _ClientError(503),
    ],
)
def test_transient_errors_stay_retryable(error):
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


def test_a_client_error_with_a_4xx_status_is_not_retried():
    error = _ClientError(403)
    assert non_retryable_cause(error) is error


def test_retryable_error_can_mark_an_unknown_error_temporary():
    try:
        try:
            raise RuntimeError("upstream job not finished")
        except RuntimeError as unknown:
            raise RetryableError("try again shortly") from unknown
    except RetryableError as error:
        assert non_retryable_cause(error) is None


def test_a_commit_that_lost_the_race_is_worth_another_try():
    """Two partitions of one table can finish at the same moment."""
    exceptions = pytest.importorskip("pyiceberg.exceptions")
    error = exceptions.CommitFailedException("branch was updated by another commit")

    assert non_retryable_cause(error) is None
    assert non_retryable_cause(_wrapped(error)) is None
    assert temporary_cause(_wrapped(error)) is error
