"""Policy sync controller.

This module provides the control-plane component for synchronizing canonical
RBAC policies to backend-native enforcement.
"""

from __future__ import annotations

from pathlib import Path

from phlo.logging import get_logger
from phlo.rbac.compiler import CompilerContext, GovernanceCompiler
from phlo.rbac.config import RBACConfigLoader
from phlo.rbac.models import (
    CanonicalRBAC,
    SyncPlan,
    SyncResult,
    VerifyResult,
)
from phlo.rbac.registry import COMPILER_REGISTRY, get_compiler
from phlo.yaml_reader import load_yaml

logger = get_logger(__name__)


def _services_of(root: Path) -> set[str] | None:
    """The services in the project's stack, or None while that is not known."""
    from phlo.config.project import runs_without_containers

    compose = root / ".phlo" / "docker-compose.yml"
    if compose.is_file():
        return set(load_yaml(compose.read_text("utf-8")).get("services") or {})
    return set() if runs_without_containers(root) else None


class SyncController:
    """Controller for synchronizing canonical RBAC to backend-native enforcement."""

    def __init__(
        self,
        loader: RBACConfigLoader | None = None,
        compilers: dict[str, GovernanceCompiler] | None = None,
    ):
        """Initialize the sync controller.

        ``loader`` defaults to a loader with the default config path;
        ``compilers`` maps backend names to prebuilt compiler instances.
        """
        self._loader = loader or RBACConfigLoader()
        self._compilers = compilers or {}

    def load_rbac(self) -> CanonicalRBAC:
        """Load the canonical RBAC model."""
        return self._loader.load()

    def validate(self) -> tuple[bool, list[str]]:
        """Return (is_valid, error_messages) from the config loader."""
        return self._loader.validate()

    def plan(
        self,
        backends: list[str] | None = None,
    ) -> dict[str, SyncPlan]:
        """Compile sync plans for ``backends`` (default: those
        of the project). A backend that cannot be planned gets a plan with ``errors``."""
        rbac = self.load_rbac()
        plans: dict[str, SyncPlan] = {}

        target_backends = backends or self._present()

        for backend_name in target_backends:
            compiler = self._get_or_create_compiler(backend_name)
            context = CompilerContext(backend_name=backend_name)

            try:
                refused = compiler.takes_no_rules()
                if refused:
                    plans[backend_name] = SyncPlan(
                        version_hash=rbac.version_hash or "",
                        backend=backend_name,
                        changes=(),
                        errors=(refused,) if backends else (),
                        notes=() if backends else (refused,),
                    )
                    continue
                plan = compiler.plan(rbac, context)
                plans[backend_name] = plan
                logger.info(
                    "sync_plan_created",
                    backend=backend_name,
                    changes=len(plan.changes),
                )
            except Exception as e:
                logger.error(
                    "sync_plan_failed",
                    backend=backend_name,
                    error=str(e),
                )
                plans[backend_name] = SyncPlan(
                    version_hash=rbac.version_hash or "",
                    backend=backend_name,
                    changes=(),
                    errors=(str(e),),
                )

        return plans

    def sync(
        self,
        backends: list[str] | None = None,
        dry_run: bool = False,
    ) -> dict[str, SyncResult]:
        """Plan and apply RBAC changes on ``backends`` (default: those
        of the project). With ``dry_run`` the plan is computed but nothing is
        applied. Compiler failures are logged and reported as failed results
        rather than raised."""
        rbac = self.load_rbac()
        results: dict[str, SyncResult] = {}

        target_backends = backends or self._present()

        for backend_name in target_backends:
            compiler = self._get_or_create_compiler(backend_name)
            context = CompilerContext(backend_name=backend_name)

            try:
                refused = compiler.takes_no_rules()
                if refused:
                    results[backend_name] = SyncResult(
                        success=not backends,
                        backend=backend_name,
                        version_hash=rbac.version_hash or "",
                        applied_count=0,
                        failed_count=0,
                        errors=(refused,) if backends else (),
                        notes=() if backends else (refused,),
                    )
                    continue
                plan = compiler.plan(rbac, context)

                if dry_run:
                    results[backend_name] = SyncResult(
                        success=True,
                        backend=backend_name,
                        version_hash=plan.version_hash,
                        applied_count=0,
                        failed_count=0,
                        errors=(),
                        notes=plan.notes,
                    )
                    continue

                applied, errors = compiler.apply(plan, context)

                results[backend_name] = SyncResult(
                    success=len(errors) == 0,
                    backend=backend_name,
                    version_hash=plan.version_hash,
                    applied_count=len(applied),
                    failed_count=len(errors),
                    errors=tuple(errors),
                    notes=(*plan.notes, *(compiler.left_to_do() if plan.changes else ())),
                )

                logger.info(
                    "sync_completed",
                    backend=backend_name,
                    success=results[backend_name].success,
                    applied=results[backend_name].applied_count,
                    failed=results[backend_name].failed_count,
                )

            except Exception as e:
                logger.error(
                    "sync_failed",
                    backend=backend_name,
                    error=str(e),
                )
                results[backend_name] = SyncResult(
                    success=False,
                    backend=backend_name,
                    version_hash=rbac.version_hash or "",
                    applied_count=0,
                    failed_count=1,
                    errors=(str(e),),
                )

        return results

    def verify(
        self,
        backends: list[str] | None = None,
    ) -> dict[str, VerifyResult]:
        """Compare backend state with the desired RBAC model on ``backends``
        (default: those of the project); a backend whose
        verification raises is recorded as a failed (out-of-sync) result, so an
        unverifiable backend can never read as converged."""
        rbac = self.load_rbac()
        results: dict[str, VerifyResult] = {}

        target_backends = backends or self._present()

        for backend_name in target_backends:
            compiler = self._get_or_create_compiler(backend_name)
            context = CompilerContext(backend_name=backend_name)

            try:
                refused = compiler.takes_no_rules()
                if refused:
                    results[backend_name] = VerifyResult(
                        backend=backend_name,
                        in_sync=not backends,
                        error=refused if backends else None,
                        notes=() if backends else (refused,),
                    )
                    continue
                result = compiler.verify(rbac, context)
                results[backend_name] = result

                logger.info(
                    "verify_completed",
                    backend=backend_name,
                    in_sync=result.in_sync,
                    missing=len(result.missing),
                    extra=len(result.extra),
                )

            except Exception as e:
                logger.error(
                    "verify_failed",
                    backend=backend_name,
                    error=str(e),
                )
                results[backend_name] = VerifyResult(
                    backend=backend_name,
                    in_sync=False,
                    error=str(e),
                )

        return results

    def _present(self) -> list[str]:
        """The services of this project that can keep rules of their own.

        An installed package is not enough: the project may not run its service.
        """
        from phlo.capabilities.registry import get_capability_registry

        registered = {spec.name for spec in get_capability_registry().list("governance_backend")}
        running = _services_of(Path.cwd())
        if running is not None:
            registered &= running
        return [name for name in COMPILER_REGISTRY if name in registered or name in self._compilers]

    def _get_or_create_compiler(
        self,
        backend_name: str,
    ) -> GovernanceCompiler:
        """Get or create a compiler for the specified backend.

        Looks up a registered governance backend from the capability registry
        and wires it to the compiler for actual enforcement.
        """
        if backend_name in self._compilers:
            return self._compilers[backend_name]

        from phlo.capabilities.registry import get_capability_registry

        registry = get_capability_registry()
        registered_backends = registry.list("governance_backend")

        backend_instance = None
        for spec in registered_backends:
            if spec.name == backend_name:
                backend_instance = spec.provider
                break

        compiler = get_compiler(backend_name, backend=backend_instance)
        if compiler is None:
            available = ", ".join(self.list_available_backends())
            raise ValueError(f"Unknown backend {backend_name!r}. Available: {available}")
        self._compilers[backend_name] = compiler
        return compiler

    def list_available_backends(self) -> list[str]:
        """List available backend names."""
        return list(COMPILER_REGISTRY.keys())
