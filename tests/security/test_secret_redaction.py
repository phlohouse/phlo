"""Credential redaction preserves useful diagnostics without retaining values."""

from __future__ import annotations

import copy
import json
from urllib.parse import quote, urlencode

from hypothesis import given
from hypothesis import strategies as st

from phlo.config.secret_references import SecretReferenceError, expand_references, redact
from phlo.exceptions import redact_sensitive_text
from phlo.run_evidence.redaction import canonical_json, safe_error_summary

_SECRETS = st.text(alphabet="abcXYZ019+/=&?#%:@_-", min_size=12, max_size=50)
_SENSITIVE_KEYS = st.sampled_from(
    ["password", "PASSWORD", "client_secret", "Api_Key", "access_token", "private_key"]
)


@given(secret=_SECRETS, key=_SENSITIVE_KEYS, depth=st.integers(min_value=0, max_value=12))
def test_evidence_redacts_credentials_and_rows_at_any_depth(secret, key, depth) -> None:
    payload = {key: secret, "rows": [{"email": secret}], "count": 17, "table": "sales.orders"}
    expected = {key: "<redacted>", "rows": "<redacted>", "count": 17, "table": "sales.orders"}
    for level in range(depth):
        payload = {"details": [level, (payload,)]}
        expected = {"details": [level, [expected]]}
    original = copy.deepcopy(payload)

    serialized = canonical_json(payload)

    assert json.loads(serialized) == expected
    assert payload == original
    assert secret not in serialized


@given(
    secret=_SECRETS,
    key=st.sampled_from(["token", "client_secret", "api_key", "X-Amz-Signature", "sig"]),
)
def test_url_redaction_removes_userinfo_and_query_credentials(secret, key) -> None:
    url = f"https://alice:{quote(secret, safe='')}@example.test:8443/report?" + urlencode(
        [(key, secret), ("page", "2"), (key, secret)]
    )

    assert redact_sensitive_text(url) == (
        f"https://example.test:8443/report?{key}=REDACTED&page=2&{key}=REDACTED"
    )
    assert redact(url) == "https://example.test:8443"


@given(secret=st.text(min_size=1), exception_type=st.sampled_from([ValueError, RuntimeError]))
def test_error_summaries_never_retain_exception_messages(secret, exception_type) -> None:
    summary = safe_error_summary(exception_type(secret))
    prefix, marker, fingerprint = summary.split(":")

    assert prefix == exception_type.__name__
    assert marker == "fingerprint"
    assert len(fingerprint) == 16
    assert all(character in "0123456789abcdef" for character in fingerprint)
    assert safe_error_summary(exception_type(secret)) == summary


@given(secret=st.text(), missing=st.sampled_from(["API_TOKEN", "DATABASE_PASSWORD"]))
def test_missing_references_name_every_missing_secret_without_exposing_resolved_values(
    secret, missing
) -> None:
    import pytest

    payload = {"url": ["prefix-${FOUND}", f"${{{missing}}}", "${Z_MISSING}", f"${{{missing}}}"]}
    original = copy.deepcopy(payload)
    with pytest.raises(SecretReferenceError) as error:
        expand_references(payload, {"FOUND": secret}.get)

    assert error.value.missing == (missing, "Z_MISSING")
    assert str(error.value) == f"{missing}, Z_MISSING is not set"
    assert payload == original
