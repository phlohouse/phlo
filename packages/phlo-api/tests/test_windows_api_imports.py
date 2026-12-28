"""Smoke-test API imports on the native Windows portability runner."""

from importlib import import_module


def test_main_and_branch_router_import_without_posix_lock_module():
    for module in (
        "phlo_api.api.operation_controls",
        "phlo_api.api.v1_branch_workflows",
        "phlo_api.main",
    ):
        import_module(module)
