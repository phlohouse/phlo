"""Non-GET route inventory for phlo-api.

Every mounted non-GET route must be explicitly classified: either it carries
a scope/authorization guard in its dispatch path, or it is allow-listed as
public. Adding a mutation route without a guard fails the inventory so the
classification stays a conscious, reviewer-visible decision (issue #981).
"""

from __future__ import annotations

import contextlib
import importlib
import inspect
import re

import pytest
from fastapi import APIRouter, FastAPI

from phlo_api.main import app
from phlo_api.route_table import app_routes, flat_routes

_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# (method, path) -> required scope (or guard) enforced in the handler's
# dispatch path. ``require_scope`` and the ``check_*`` helpers in
# ``phlo_api.api.authorization`` both count as explicit guards.
_GUARDED_NON_GET_ROUTES: dict[tuple[str, str], str] = {
    # /api/v1 aliases of the deprecated families run the same handler guard.
    ("POST", "/api/v1/authoring/project/lint"): "project:write",
    ("POST", "/api/v1/continuity/plan"): "lakehouse:read",
    ("POST", "/api/v1/continuity/apply"): "lakehouse:operate",
    ("POST", "/api/v1/actions/{name}/look"): "v1_manifest",
    ("POST", "/api/v1/action-requests"): "v1_manifest",
    ("POST", "/api/v1/action-requests/{request_id}/decide"): "v1_manifest",
    ("POST", "/api/v1/action-requests/{request_id}/undo"): "v1_manifest",
    ("PUT", "/api/v1/agents/levels"): "v1_manifest",
    ("POST", "/api/v1/problems"): "v1_manifest",
    ("POST", "/api/v1/problems/{problem_id}/take"): "v1_manifest",
    ("POST", "/api/v1/problems/{problem_id}/let-go"): "v1_manifest",
    ("PUT", "/api/v1/problems/{problem_id}/watching"): "v1_manifest",
    ("POST", "/api/v1/problems/{problem_id}/notes"): "v1_manifest",
    ("POST", "/api/v1/problems/{problem_id}/finding"): "v1_manifest",
    ("DELETE", "/api/v1/problems/{problem_id}/notes/{note_id}"): "v1_manifest",
    ("POST", "/api/v1/problems/{problem_id}/check"): "v1_manifest",
    ("POST", "/api/v1/problems/{problem_id}/pause"): "v1_manifest",
    ("POST", "/api/v1/problems/{problem_id}/start"): "v1_manifest",
    ("POST", "/api/v1/problems/{problem_id}/solve"): "v1_manifest",
    ("POST", "/api/v1/problems/{problem_id}/reopen"): "v1_manifest",
    ("POST", "/api/v1/problems/{problem_id}/issue"): "v1_manifest",
    ("POST", "/api/v1/issues"): "v1_manifest",
    ("POST", "/api/v1/branches/{branch_name}/merge-decisions"): "v1_manifest",
    ("PATCH", "/api/v1/catalog/assets/{asset_id}"): "v1_manifest",
    ("POST", "/api/v1/catalog/{subpath:path}"): "v1_manifest",
    ("PATCH", "/api/v1/catalog/{subpath:path}"): "v1_manifest",
    ("DELETE", "/api/v1/catalog/{subpath:path}"): "v1_manifest",
    ("POST", "/api/v1/authoring/pipelines"): "v1_manifest",
    ("POST", "/api/v1/authoring/pipelines/validate"): "v1_manifest",
    ("POST", "/api/v1/authoring/schemas/validate"): "v1_manifest",
    ("POST", "/api/v1/data-products"): "v1_manifest",
    ("PUT", "/api/v1/data-products/{product_id}"): "v1_manifest",
    ("POST", "/api/v1/data-products/{product_id}/archive"): "v1_manifest",
    ("POST", "/api/v1/data-products/{product_id}/reclaim"): "v1_manifest",
    ("POST", "/api/v1/data-products/{product_id}/publish"): "v1_manifest",
    ("POST", "/api/v1/data-products/{product_id}/restore"): "v1_manifest",
    ("POST", "/api/v1/me/role"): "v1_manifest",
    ("POST", "/api/v1/metric-models"): "v1_manifest",
    ("PUT", "/api/v1/metric-models/{model_id}"): "v1_manifest",
    ("POST", "/api/v1/metric-models/{model_id}/archive"): "v1_manifest",
    ("POST", "/api/v1/metric-models/{model_id}/reclaim"): "v1_manifest",
    ("POST", "/api/v1/metric-models/{model_id}/restore"): "v1_manifest",
    ("POST", "/api/v1/metric-models/{model_id}/preview-sql"): "v1_manifest",
    ("POST", "/api/v1/workbooks/look"): "v1_manifest",
    ("POST", "/api/v1/workbooks/{name}"): "v1_manifest",
    ("PUT", "/api/v1/workbooks/{name}"): "v1_manifest",
    ("DELETE", "/api/v1/workbooks/{name}"): "v1_manifest",
    ("POST", "/api/v1/workbooks/{name}/files"): "v1_manifest",
    ("POST", "/api/v1/workbooks/{name}/files/{filename}/set-aside"): "v1_manifest",
    ("POST", "/api/v1/workbooks/{name}/leave-out"): "v1_manifest",
    ("POST", "/api/v1/workbooks/{name}/load"): "v1_manifest",
    ("PUT", "/api/v1/reports/{name}"): "v1_manifest",
    ("DELETE", "/api/v1/reports/{name}"): "v1_manifest",
    ("POST", "/api/v1/reports/starter"): "v1_manifest",
    ("POST", "/api/v1/reports/preview"): "v1_manifest",
    ("POST", "/api/v1/reports/{name}/build"): "v1_manifest",
    ("PUT", "/api/v1/notebooks/content"): "v1_manifest",
    ("DELETE", "/api/v1/notebooks/content"): "v1_manifest",
    ("POST", "/api/v1/notebooks/move"): "v1_manifest",
    ("PUT", "/api/v1/notebooks/schedule"): "v1_manifest",
    ("POST", "/api/v1/notebooks/runs"): "v1_manifest",
    ("POST", "/api/v1/notebooks/git/commit"): "v1_manifest",
    ("POST", "/api/v1/notebooks/kernels"): "v1_manifest",
    ("POST", "/api/v1/notebooks/kernels/{kernel_id}/runs"): "v1_manifest",
    ("POST", "/api/v1/notebooks/kernels/{kernel_id}/complete"): "v1_manifest",
    ("POST", "/api/v1/notebooks/kernels/{kernel_id}/interrupt"): "v1_manifest",
    ("POST", "/api/v1/notebooks/kernels/{kernel_id}/restart"): "v1_manifest",
    ("DELETE", "/api/v1/notebooks/kernels/{kernel_id}"): "v1_manifest",
    ("PUT", "/api/v1/notifications/read-state"): "v1_manifest",
    ("POST", "/api/v1/changes"): "v1_manifest",
    ("POST", "/api/v1/changes/new-model"): "v1_manifest",
    ("PUT", "/api/v1/changes/{change_id}"): "v1_manifest",
    ("POST", "/api/v1/changes/{change_id}/leave-out"): "v1_manifest",
    ("POST", "/api/v1/changes/{change_id}/left-out/{model:path}"): "v1_manifest",
    ("DELETE", "/api/v1/changes/{change_id}/left-out/{model:path}"): "v1_manifest",
    ("POST", "/api/v1/changes/{change_id}/ask"): "v1_manifest",
    ("POST", "/api/v1/changes/{change_id}/review"): "v1_manifest",
    ("POST", "/api/v1/changes/{change_id}/comments"): "v1_manifest",
    ("POST", "/api/v1/changes/{change_id}/throw-away"): "v1_manifest",
    ("POST", "/api/v1/changes/{change_id}/try"): "v1_manifest",
    ("POST", "/api/v1/changes/{change_id}/live"): "v1_manifest",
    ("POST", "/api/v1/changes/{change_id}/undo"): "v1_manifest",
    ("DELETE", "/api/v1/changes/{change_id}/tries/{name}"): "v1_manifest",
    ("POST", "/api/v1/uploads/csv"): "v1_manifest",
    ("POST", "/api/v1/uploads/csv/{upload_id}/archive"): "v1_manifest",
    ("POST", "/api/v1/uploads/csv/{upload_id}/reclaim"): "v1_manifest",
    ("PUT", "/api/v1/uploads/csv/{upload_id}/columns"): "v1_manifest",
    ("DELETE", "/api/v1/file-tables/{table}"): "v1_manifest",
    ("POST", "/api/v1/file-tables"): "v1_manifest",
    ("POST", "/api/v1/host-helper"): "v1_manifest",
    ("POST", "/api/v1/host-jobs"): "v1_manifest",
    ("POST", "/api/v1/host-jobs/{job_id}/stop"): "v1_manifest",
    ("DELETE", "/api/v1/host-terminals/{terminal_id}"): "v1_manifest",
    ("POST", "/api/v1/host-terminals"): "v1_manifest",
    ("POST", "/api/v1/host-terminals/{terminal_id}/input"): "v1_manifest",
    ("POST", "/api/v1/file-tables/{table}/files"): "v1_manifest",
    ("POST", "/api/v1/file-tables/{table}/load"): "v1_manifest",
    ("POST", "/api/v1/file-tables/{table}/practice"): "v1_manifest",
    ("POST", "/api/v1/file-tables/{table}/set-aside"): "v1_manifest",
    ("POST", "/api/v1/uploads/samples/orders"): "v1_manifest",
    ("PUT", "/api/v1/file-tables/{table}/checks"): "v1_manifest",
    ("PUT", "/api/v1/file-tables/{table}/schedule"): "v1_manifest",
    ("PUT", "/api/v1/file-tables/{table}/expectation"): "v1_manifest",
    ("POST", "/api/v1/uploads/csv/{upload_id}/destination"): "v1_manifest",
    ("POST", "/api/v1/uploads/csv/{upload_id}/candidate/plan"): "v1_manifest",
    ("POST", "/api/v1/uploads/csv/{upload_id}/candidate/load"): "v1_manifest",
    ("POST", "/api/v1/uploads/csv/{upload_id}/candidate/reconcile"): "v1_manifest",
    ("POST", "/api/v1/assets/{asset_id:path}/run"): "v1_manifest",
    ("POST", "/api/v1/assets/{asset_id:path}/backfill"): "v1_manifest",
    ("POST", "/api/v1/assets/{asset_id:path}/row-count"): "v1_manifest",
    ("POST", "/api/v1/assets/{asset_id:path}/audits"): "v1_manifest",
    ("POST", "/api/v1/assets/{asset_id:path}/audits/{proposal_id}/test"): "v1_manifest",
    ("POST", "/api/v1/assets/{asset_id:path}/audits/{proposal_id}/save"): "v1_manifest",
    ("POST", "/api/v1/tables/{table_name}/rollback"): "v1_manifest",
    ("POST", "/api/v1/dropped-tables/restore"): "v1_manifest",
    ("POST", "/api/v1/table-lists"): "v1_manifest",
    ("PUT", "/api/v1/table-lists/{list_id}"): "v1_manifest",
    ("DELETE", "/api/v1/table-lists/{list_id}"): "v1_manifest",
    ("POST", "/api/v1/jobs/{job_id}/description"): "v1_manifest",
    ("POST", "/api/v1/jobs/{job_id}/launch"): "v1_manifest",
    ("POST", "/api/v1/schedules/{schedule_id}/{action}"): "v1_manifest",
    ("POST", "/api/v1/runs/{run_id}/cancel"): "v1_manifest",
    ("POST", "/api/v1/run-activity/reasons/{reason_id}/retry"): "v1_manifest",
    ("POST", "/api/v1/run-activity/backfills/{backfill_id}/cancel"): "v1_manifest",
    ("POST", "/api/v1/runs/{run_id}/retry"): "v1_manifest",
    ("POST", "/api/v1/queries"): "v1_manifest",
    ("POST", "/api/v1/queries/explain"): "v1_manifest",
    ("POST", "/api/v1/queries/rows"): "v1_manifest",
    ("POST", "/api/v1/assistant/asks"): "v1_manifest",
    ("DELETE", "/api/v1/assistant/asks/{ask_id}"): "v1_manifest",
    ("DELETE", "/api/v1/assistant/chats/{chat_id}"): "v1_manifest",
    ("POST", "/api/v1/assistant/asks/{ask_id}/settle"): "v1_manifest",
    ("POST", "/api/v1/assistant/asks/{ask_id}/offers/{number}/do"): "v1_manifest",
    ("POST", "/api/v1/assistant/asks/{ask_id}/offers/{number}/dismiss"): "v1_manifest",
    ("POST", "/api/v1/assistant/test"): "v1_manifest",
    ("POST", "/api/v1/descriptions"): "v1_manifest",
    ("POST", "/api/v1/turned-off"): "v1_manifest",
    ("POST", "/api/v1/home/graphs"): "v1_manifest",
    ("POST", "/api/v1/home/graphs/try"): "v1_manifest",
    ("POST", "/api/v1/semantic/compile"): "v1_manifest",
    ("POST", "/api/v1/semantic/descriptions"): "v1_manifest",
    ("POST", "/api/v1/semantic/metrics"): "v1_manifest",
    ("POST", "/api/v1/semantic/query"): "v1_manifest",
    ("POST", "/api/v1/queries/{query_id}/cancel"): "v1_manifest",
    ("POST", "/api/v1/queries/saved"): "v1_manifest",
    ("PUT", "/api/v1/queries/saved/{query_id}"): "v1_manifest",
    ("DELETE", "/api/v1/queries/saved/{query_id}"): "v1_manifest",
    ("PUT", "/api/v1/admin/settings"): "v1_manifest",
    ("POST", "/api/v1/admin/packages/{package_name}/install-plan"): "v1_manifest",
    ("POST", "/api/v1/admin/packages/{package_name}/install"): "v1_manifest",
    ("POST", "/api/v1/admin/access"): "v1_manifest",
    ("POST", "/api/v1/admin/personal-data/looks"): "v1_manifest",
    ("POST", "/api/v1/admin/service-accounts"): "v1_manifest",
    ("DELETE", "/api/v1/admin/service-accounts/{subject}"): "v1_manifest",
    ("POST", "/api/v1/signatures"): "v1_manifest",
    ("POST", "/api/v1/branches/{branch_name}/checks"): "v1_manifest",
    ("POST", "/api/v1/branches/{branch_name}/trial-merge"): "v1_manifest",
    ("POST", "/api/v1/branches/{branch_name}/merge"): "v1_manifest",
    ("POST", "/api/v1/wap/runs/{logical_run_id}/approval"): "v1_manifest",
    ("POST", "/api/v1/branches"): "v1_manifest",
    ("DELETE", "/api/v1/branches/{branch_name}"): "v1_manifest",
    ("POST", "/api/v1/branches/{branch_name}/rebase"): "v1_manifest",
    ("POST", "/api/v1/staging/promotions/candidate/checks"): "v1_manifest",
    ("POST", "/api/v1/staging/resync"): "v1_manifest",
    ("POST", "/api/v1/staging/promotions"): "v1_manifest",
    ("POST", "/api/v1/trino/query-completed"): "v1_manifest",
    (
        "POST",
        "/api/v1/assets/{asset_id:path}/audits/{proposal_id}/pull-request",
    ): "v1_manifest",
}

# Non-GET routes intentionally reachable without a scope guard: read-only
# queries expressed as POST so the request can carry a body. None remain since
# the /api/observatory query routes were removed in 0.20.0.
_PUBLIC_NON_GET_ROUTES: frozenset[tuple[str, str]] = frozenset()


def _mutation_routes(routes: list) -> set[tuple[str, str]]:
    inventory: set[tuple[str, str]] = set()
    for entry in flat_routes(routes):
        for method in entry.methods - _READ_METHODS:
            inventory.add((method, entry.path))
    return inventory


def _unclassified_mutation_routes(routes: list) -> list[tuple[str, str]]:
    declared = set(_GUARDED_NON_GET_ROUTES) | set(_PUBLIC_NON_GET_ROUTES)
    return sorted(_mutation_routes(routes) - declared)


def test_route_inventory_flags_new_unguarded_mutation_route() -> None:
    """A mounted mutation route absent from both lists is reported."""
    probe = FastAPI()
    probe_router = APIRouter()

    @probe_router.post("/api/probe/mutate")
    def _probe_mutation() -> dict[str, bool]:
        return {"ok": True}

    probe.include_router(probe_router)

    assert _unclassified_mutation_routes(list(probe.routes)) == [("POST", "/api/probe/mutate")]


_GUARD_CALL = re.compile(r"\b(require_scope|check_[a-z_]+)\s*\(")


def _endpoint_dispatch_source(path: str, method: str) -> str:
    """Handler source plus one level of phlo_api callees (delegated guards)."""
    for entry in app_routes(app):
        if entry.path == path and method in entry.methods:
            endpoint = entry.endpoint
            break
    else:
        raise AssertionError(f"{method} {path} is not mounted")

    source = inspect.getsource(endpoint)
    module_globals = getattr(endpoint, "__globals__", {})
    called = set(re.findall(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s*\(", source))
    candidates: list[object] = [
        module_globals.get(name) for name in called if name in module_globals
    ]
    # Handlers that defer their guard to a callee may import it inside the
    # function body rather than at module level.
    for module_name, names in re.findall(r"from\s+([\w.]+)\s+import\s+\(?\n?\s*([\w\s,]+)", source):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        candidates.extend(
            getattr(module, name.strip(), None) for name in names.split(",") if name.strip()
        )
    parts = [source]
    for candidate in candidates:
        if inspect.isfunction(candidate):
            with contextlib.suppress(OSError, TypeError):
                parts.append(inspect.getsource(candidate))
    return "\n".join(parts)


@pytest.mark.parametrize(
    ("method", "path", "guard"),
    [(method, path, guard) for (method, path), guard in sorted(_GUARDED_NON_GET_ROUTES.items())],
)
def test_guarded_route_handlers_contain_a_guard(method: str, path: str, guard: str) -> None:
    """Every declared guarded route really calls a guard in its dispatch path."""
    if guard == "v1_manifest":
        from phlo_api.security_manifest import HTTP_ROUTE_KEY_MANIFEST

        spec = HTTP_ROUTE_KEY_MANIFEST.get((method, path))
        assert spec is not None, f"{method} {path} is missing from the security manifest"
        assert spec.public is False, f"{method} {path} is classified public but declared guarded"
        assert spec.action and spec.resource_type
        return
    source = _endpoint_dispatch_source(path, method)
    if guard.startswith("check_"):
        assert f"{guard}(" in source or f"{guard} (" in source, (
            f"{method} {path} is declared guarded by {guard} but the call is "
            "absent from the handler's dispatch path"
        )
    else:
        assert _GUARD_CALL.search(source), (
            f"{method} {path} is declared guarded but no require_scope()/check_* "
            "call exists in the handler's dispatch path"
        )


def test_route_inventory_declarations_match_mounted_routes() -> None:
    """The guarded and public lists stay in sync with the real route table."""
    actual = _mutation_routes(list(app.routes))
    declared = set(_GUARDED_NON_GET_ROUTES) | set(_PUBLIC_NON_GET_ROUTES)
    assert declared == actual, (
        f"route inventory drift: stale={sorted(declared - actual)!r} "
        f"new={sorted(actual - declared)!r}"
    )
    overlap = set(_GUARDED_NON_GET_ROUTES) & set(_PUBLIC_NON_GET_ROUTES)
    assert not overlap, f"routes classified as both guarded and public: {overlap!r}"
