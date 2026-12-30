"""Registry of governance backend compilers.

Owns the backend-name to compiler-class mapping.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.rbac.compilers import (
    MinioCompiler,
    NessieCompiler,
    PostgresCompiler,
    TrinoCompiler,
)

if TYPE_CHECKING:
    from phlo.capabilities.interfaces import GovernanceBackend
    from phlo.rbac.compiler import GovernanceCompiler

COMPILER_REGISTRY: dict[str, type[GovernanceCompiler]] = {
    "trino": TrinoCompiler,
    "postgres": PostgresCompiler,
    "minio": MinioCompiler,
    "nessie": NessieCompiler,
}


def get_compiler(
    backend_name: str,
    backend: GovernanceBackend | None = None,
) -> GovernanceCompiler | None:
    """Return a compiler instance for backend_name, or None when unregistered."""
    compiler_class = COMPILER_REGISTRY.get(backend_name)
    if compiler_class is None:
        return None
    return compiler_class(backend=backend)
