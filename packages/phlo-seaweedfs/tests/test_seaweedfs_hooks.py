"""Tests for the hook that makes SeaweedFS clear uploads nobody finished."""

from __future__ import annotations

import runpy
import sys
from typing import Any

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from phlo_seaweedfs import hooks
from phlo_seaweedfs.settings import SeaweedfsSettings


class _Bucket:
    """The two lifecycle calls of an S3 client, over an in-memory configuration."""

    def __init__(self, rules: list[dict[str, Any]] | None = None, error: str | None = None) -> None:
        self.rules = rules
        self.error = error
        self.writes = 0

    def get_bucket_lifecycle_configuration(self, Bucket: str) -> dict[str, Any]:
        code = self.error or (None if self.rules else "NoSuchLifecycleConfiguration")
        if code:
            raise ClientError({"Error": {"Code": code}}, "GetBucketLifecycleConfiguration")
        return {"Rules": self.rules}

    def put_bucket_lifecycle_configuration(
        self, Bucket: str, LifecycleConfiguration: dict[str, Any]
    ) -> None:
        assert Bucket == "lake"
        self.writes += 1
        self.rules = LifecycleConfiguration["Rules"]


def _aborts(rule_id: str, **rule: Any) -> dict[str, Any]:
    return {
        "ID": rule_id,
        "Status": "Enabled",
        "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 7},
        **rule,
    }


def test_a_new_bucket_gets_the_rule_once() -> None:
    bucket = _Bucket()
    assert hooks.expire_uploads(bucket) is True
    assert hooks.expire_uploads(bucket) is False
    assert bucket.writes == 1
    (rule,) = bucket.rules or []
    assert rule["AbortIncompleteMultipartUpload"] == {"DaysAfterInitiation": 1}


def test_the_projects_own_rules_are_kept() -> None:
    own = {"ID": "logs", "Status": "Enabled", "Expiration": {"Days": 30}}
    bucket = _Bucket([own])
    assert hooks.expire_uploads(bucket) is True
    assert [rule["ID"] for rule in bucket.rules or []] == ["logs", hooks.RULE_ID]
    assert (bucket.rules or [])[0] == own


@pytest.mark.parametrize(
    ("rule", "covers"),
    [
        (_aborts("own"), True),
        (_aborts("own", Filter={"Prefix": ""}), True),
        (_aborts("own", Filter={"Prefix": "tmp/"}), False),
        (_aborts("own", Prefix="tmp/"), False),
        (_aborts("own", Status="Disabled"), False),
    ],
)
def test_a_project_rule_for_the_whole_bucket_is_enough(rule: dict[str, Any], covers: bool) -> None:
    bucket = _Bucket([rule])
    assert hooks.expire_uploads(bucket) is not covers


def test_a_refused_request_is_an_error_not_an_empty_configuration() -> None:
    bucket = _Bucket(error="AccessDenied")
    with pytest.raises(ClientError):
        hooks.expire_uploads(bucket)
    assert bucket.writes == 0


def test_main_waits_for_a_gateway_that_is_still_starting(monkeypatch) -> None:
    monkeypatch.setattr(hooks, "RETRY_SECONDS", 0)
    bucket = _Bucket()
    attempts = iter([EndpointConnectionError(endpoint_url="http://x"), bucket])

    def factory() -> Any:
        found = next(attempts)
        if isinstance(found, Exception):
            raise found
        return found

    assert hooks.main(["expire-uploads"], client_factory=factory) == 0
    assert bucket.writes == 1


def test_main_reports_a_rule_it_could_not_set(capsys) -> None:
    result = hooks.main(
        ["expire-uploads"],
        client_factory=lambda: _Bucket(error="AccessDenied"),
        timeout_seconds=0,
    )
    assert result == 1
    assert "will not be cleaned up" in capsys.readouterr().err


def test_main_refuses_another_command(capsys) -> None:
    assert hooks.main(["other"]) == 2
    assert "usage" in capsys.readouterr().err


def test_the_client_signs_for_the_projects_gateway(monkeypatch) -> None:
    settings = SeaweedfsSettings(seaweedfs_secret_key="generated")
    monkeypatch.setattr("phlo_seaweedfs.settings.get_settings", lambda: settings)
    monkeypatch.setattr(hooks, "get_settings", lambda: settings)
    assert hooks._client().meta.endpoint_url == f"http://{settings.seaweedfs_endpoint()}"


def test_the_module_runs_as_the_manifests_hook_command(monkeypatch, capsys) -> None:
    """``python -m phlo_seaweedfs.hooks`` hands its arguments to ``main``."""
    monkeypatch.delitem(sys.modules, "phlo_seaweedfs.hooks")
    monkeypatch.setattr(sys, "argv", ["hooks", "other"])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_module("phlo_seaweedfs.hooks", run_name="__main__")
    assert stopped.value.code == 2
    assert "usage" in capsys.readouterr().err
