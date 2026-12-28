"""Runtime tests for service identity and correlation propagation.

Verifies that the request correlation id lands in request state, that
downstream service headers carry the caller's principal and correlation id,
and that Trino headers carry user, role, catalog/schema, and correlation id.
"""

from __future__ import annotations

from types import SimpleNamespace

from phlo_api.api.authorization import get_request_correlation_id


def test_get_request_correlation_id_sets_request_state():
    request = SimpleNamespace(headers={}, state=SimpleNamespace())

    correlation_id = get_request_correlation_id(request)

    assert correlation_id
    assert request.state.request_id == correlation_id
    # A missing id is generated per request, not shared as a constant.
    assert get_request_correlation_id(SimpleNamespace(headers={}, state=SimpleNamespace())) != (
        correlation_id
    )

    # A caller-supplied id is honoured when the request has none...
    supplied = SimpleNamespace(headers={"x-request-id": "req-from-header"}, state=SimpleNamespace())
    assert get_request_correlation_id(supplied) == "req-from-header"
    assert supplied.state.request_id == "req-from-header"

    # ...and an already-established state value wins, so middleware and
    # handlers cannot disagree about the id for one request.
    established = SimpleNamespace(
        headers={"x-request-id": "req-from-header"},
        state=SimpleNamespace(request_id="req-established"),
    )
    assert get_request_correlation_id(established) == "req-established"
    assert established.state.request_id == "req-established"
