"""Nessie resources for branch management.

This module provides low-level and high-level Nessie REST clients for branch
operations. Includes retry logic, hash management, branch creation/deletion,
and merge operations.

Example:
    >>> from phlo_nessie.resource import NessieResource, BranchManagerResource
    >>> nessie = NessieResource()
    >>> branches = nessie.list_branches()
    >>> manager = BranchManagerResource(nessie)
    >>> manager.cleanup_branch("feature/old")

Classes:
    NessieResource: Low-level Nessie REST client with retry logic.
    BranchManagerResource: High-level convenience wrapper for branch operations.

    Dagster resources for Nessie branch management; re-exported through the phlo_nessie package.
    Builds on phlo.logging and phlo_nessie.settings.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import requests
from requests.exceptions import ConnectionError as RequestsConnectionError

from phlo.capabilities.interfaces import IndependentReviewRequired
from phlo.logging import get_logger
from phlo.plugins.observatory_settings import get_operational_settings
from phlo.wap_identity import canonical_endpoint
from phlo_nessie.settings import get_settings

logger = get_logger(__name__)

_MAX_RETRIES = 3
_BACKOFF_SCHEDULE = [0.5, 1.0]


@dataclass
class BranchInfo:
    """Branch metadata returned by Nessie."""

    name: str
    hash: str | None
    created_at: datetime | None


class NessieResource:
    """Lightweight Nessie REST client.

    Provides low-level Nessie API operations with automatic retry logic
    for transient failures. Supports branch management operations including
    list, create, delete, and merge.

    Example:
        >>> nessie = NessieResource()
        >>> branches = nessie.list_branches()
        >>> nessie.create_branch("feature/new", from_ref="main")

    Uses exponential backoff retry on connection errors and 5xx responses.
    """

    def __init__(self, base_url: str | None = None):
        """Initialize a Nessie client.

        Falls back to configured settings when base_url is omitted.

        Example:
            >>> nessie = NessieResource()  # Uses default settings
            >>> nessie = NessieResource("http://custom:19120")  # Explicit URL

        """
        if base_url:
            self.base_url = base_url.rstrip("/")
        else:
            settings = get_settings()
            self.base_url = (
                f"{settings.nessie_scheme()}://{settings.nessie_host}:{settings.nessie_port}"
            )
        logger.debug(
            "nessie_resource_initialized",
            base_url=self.base_url,
            explicit_base_url=base_url is not None,
        )

    def wap_backend_identity(self) -> dict[str, str]:
        """Expose the catalog route for WAP binding, without credentials."""
        return {"endpoint": canonical_endpoint(self.base_url)}

    def wap_writer_identity(self, endpoint: str, resolve: Callable[[str], Any]) -> dict[str, Any]:
        """Bind the process writers that must route to this same Nessie."""
        identity: dict[str, Any] = {}
        store = resolve("table_store")
        if store is not None:
            declare = getattr(store.provider, "wap_backend_identity", None)
            if not callable(declare):
                raise ValueError("WAP Nessie cannot prove this table store's backend routing")
            config = declare()
            if canonical_endpoint(str(config["uri"])) != f"{endpoint}/iceberg/main":
                raise ValueError("WAP Iceberg writer and catalog have different backend endpoints")
            identity["table_store"] = {
                key: config[key]
                for key in ("type", "warehouse", "s3.region", "gcs.project-id")
                if key in config
            }
            for key in ("s3.endpoint", "gcs.service.host"):
                if key in config:
                    identity["table_store"][key] = canonical_endpoint(str(config[key]))
        engine = resolve("query_engine")
        if engine is not None:
            route = getattr(engine.provider, "wap_catalog_route", None)
            declare = getattr(engine.provider, "wap_backend_identity", None)
            if not callable(route) or not callable(declare):
                raise ValueError("WAP Nessie cannot prove this query engine's backend routing")
            if canonical_endpoint(route("nessie")) != f"{endpoint}/api/v2":
                raise ValueError("WAP query engine and catalog have different backend endpoints")
            identity["query_engine"] = declare()
        return identity

    def _url(self, path: str) -> str:
        """Build a fully qualified Nessie API URL."""
        return f"{self.base_url}{path}"

    @staticmethod
    def _status_code(response: requests.Response) -> int:
        """Return an HTTP status code, rejecting an incomplete response."""
        if response.status_code is None:
            raise RuntimeError("Nessie response did not include an HTTP status code")
        return response.status_code

    def _request(
        self,
        method: str,
        url: str,
        *,
        retry: bool = True,
        **kwargs: object,
    ) -> requests.Response:
        """Execute an HTTP request with retry logic.

        Retries up to ``_MAX_RETRIES`` times on connection errors and 5xx
        responses, using exponential backoff defined by ``_BACKOFF_SCHEDULE``;
        kwargs are forwarded to :func:`requests.request`. Raises
        requests.exceptions.ConnectionError after all retries are exhausted
        and RequestException on non-retryable failures.
        """
        request_fn = getattr(requests, method.lower())
        last_exc: Exception | None = None
        attempts = _MAX_RETRIES if retry else 1
        kwargs.setdefault("verify", get_settings().nessie_verify())
        for attempt in range(1, attempts + 1):
            try:
                response = request_fn(url, **kwargs)
                if response.status_code >= 500 and attempt < attempts:
                    logger.warning(
                        "nessie_resource_request_retry",
                        method=method,
                        url=url,
                        status_code=response.status_code,
                        attempt=attempt,
                    )
                    time.sleep(_BACKOFF_SCHEDULE[attempt - 1])
                    continue
                return response
            except RequestsConnectionError as exc:
                last_exc = exc
                if attempt < attempts:
                    logger.warning(
                        "nessie_resource_request_connection_retry",
                        method=method,
                        url=url,
                        attempt=attempt,
                        error=str(exc),
                    )
                    time.sleep(_BACKOFF_SCHEDULE[attempt - 1])
                    continue
                raise
        if last_exc is None:
            raise RuntimeError("Nessie request retries exhausted without an exception")
        raise last_exc

    def list_branches(self) -> list[BranchInfo]:
        """List all branch references from Nessie.

        Fetches branch metadata including name, hash, and creation timestamp;
        returns parsed :class:`BranchInfo` per branch reference and propagates
        HTTP or parsing errors.

        Example:
            >>> nessie = NessieResource()
            >>> branches = nessie.list_branches()
            >>> for branch in branches:
            ...     print(f"{branch.name}: {branch.hash[:8]}")

        """
        logger.info(
            "nessie_resource_list_branches_requested",
            base_url=self.base_url,
        )
        try:
            response = self._request("GET", self._url("/api/v1/trees"), timeout=10)
            response.raise_for_status()
            payload = response.json() or {}
        except Exception:
            logger.error(
                "nessie_resource_list_branches_failed",
                base_url=self.base_url,
                exc_info=True,
            )
            raise
        branches: list[BranchInfo] = []
        for ref in payload.get("references", []):
            if ref.get("type") != "BRANCH":
                continue
            created_at = None
            metadata = ref.get("metadata") or {}
            if isinstance(metadata, dict):
                created_raw = metadata.get("createdAt") or metadata.get("created_at")
                if isinstance(created_raw, str):
                    try:
                        created_at = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
                    except ValueError:
                        logger.warning(
                            "nessie_resource_branch_created_at_parse_failed",
                            branch_name=ref.get("name", ""),
                            created_at_raw=created_raw,
                        )
                        created_at = None
            branches.append(
                BranchInfo(name=ref.get("name", ""), hash=ref.get("hash"), created_at=created_at)
            )
        logger.info(
            "nessie_resource_list_branches_succeeded",
            base_url=self.base_url,
            branch_count=len(branches),
        )
        return branches

    def get_branch_hash(self, name: str) -> str | None:
        """Fetch the current hash for a branch, or None when it is missing.

        Example:
            >>> nessie = NessieResource()
            >>> hash = nessie.get_branch_hash("main")
            'abc123def456...'

        """
        logger.debug(
            "nessie_resource_get_branch_hash_requested",
            branch_name=name,
            base_url=self.base_url,
        )
        response = self._request("GET", self._url(f"/api/v1/trees/tree/{name}"), timeout=10)
        status_code = self._status_code(response)
        if status_code >= 400:
            logger.info(
                "nessie_resource_get_branch_hash_missing",
                branch_name=name,
                status_code=status_code,
            )
            return None
        data = response.json() or {}
        branch_hash = data.get("hash")
        logger.debug(
            "nessie_resource_get_branch_hash_succeeded",
            branch_name=name,
            hash_found=branch_hash is not None,
        )
        return branch_hash

    def delete_branch(self, name: str, *, expected_hash: str | None = None) -> bool:
        """Delete a branch by name.

        Example:
            >>> nessie = NessieResource()
            >>> deleted = nessie.delete_branch("feature/old")
            True

        """
        logger.info(
            "nessie_resource_delete_branch_requested",
            branch_name=name,
        )
        branch_hash = expected_hash if expected_hash is not None else self.get_branch_hash(name)
        if not branch_hash:
            logger.info(
                "nessie_resource_delete_branch_missing_hash",
                branch_name=name,
            )
            return False
        # Nessie mutations are conditional on the branch hash read moments
        # ago: if the branch moved in between, Nessie rejects the delete with
        # a conflict instead of discarding commits we never saw.
        response = self._request(
            "DELETE",
            self._url(f"/api/v1/trees/branch/{name}"),
            params={"expectedHash": branch_hash},
            timeout=10,
        )
        status_code = self._status_code(response)
        deleted = status_code < 300
        logger.info(
            "nessie_resource_delete_branch_completed",
            branch_name=name,
            status_code=status_code,
            deleted=deleted,
        )
        return deleted

    def create_branch(self, name: str, from_ref: str = "main") -> str | None:
        """Create a new branch from an existing reference.

        Example:
            >>> nessie = NessieResource()
            >>> new_hash = nessie.create_branch("feature/new", from_ref="main")
            'abc123def456...'

        """
        logger.info(
            "nessie_resource_create_branch_requested",
            branch_name=name,
            from_ref=from_ref,
        )
        source_hash = self.get_branch_hash(from_ref)
        if not source_hash:
            logger.warning(
                "nessie_resource_create_branch_source_missing",
                branch_name=name,
                from_ref=from_ref,
            )
            return None
        response = self._request(
            "POST",
            self._url("/api/v1/trees/tree"),
            json={"name": name, "type": "BRANCH", "hash": source_hash},
            timeout=10,
        )
        status_code = self._status_code(response)
        if status_code >= 400:
            logger.warning(
                "nessie_resource_create_branch_failed",
                branch_name=name,
                from_ref=from_ref,
                status_code=status_code,
                body=response.text[:200],
            )
            return None
        new_hash = (response.json() or {}).get("hash")
        logger.info(
            "nessie_resource_create_branch_succeeded",
            branch_name=name,
            from_ref=from_ref,
            hash=new_hash,
        )
        return new_hash

    def merge_branch(
        self,
        source: str,
        target: str = "main",
        *,
        message: str | None = None,
        expected_target_hash: str | None = None,
        expected_source_hash: str | None = None,
    ) -> bool:
        """Merge source branch into target branch.

        Example:
            >>> nessie = NessieResource()
            >>> merged = nessie.merge_branch("feature/new", target="main")
            True

        """
        governance = get_operational_settings()
        if governance.require_merge_reason and target == "main" and not (message or "").strip():
            raise PermissionError("A non-blank message explaining the merge into main is required.")
        if governance.second_gold_reviewer:
            raise IndependentReviewRequired(
                "Independent review is required. This catalog merge cannot prove non-gold "
                "classification or consume human review evidence; use a governed review workflow."
            )
        logger.info(
            "nessie_resource_merge_branch_requested",
            source=source,
            target=target,
        )
        source_hash = expected_source_hash or self.get_branch_hash(source)
        if expected_target_hash is not None:
            if not source_hash or expected_source_hash is None:
                return False
            return self._publish_fast_forward(source, target, source_hash, expected_target_hash)
        target_hash = self.get_branch_hash(target)
        if not source_hash or not target_hash:
            logger.warning(
                "nessie_resource_merge_branch_hash_missing",
                source=source,
                target=target,
                source_hash_found=source_hash is not None,
                target_hash_found=target_hash is not None,
            )
            return False
        response = self._request(
            "POST",
            self._url(f"/api/v2/trees/{target}@{target_hash}/history/merge"),
            json={
                "fromRefName": source,
                "fromHash": source_hash,
                "message": message if message is not None else f"Merge {source} into {target}",
            },
            timeout=30,
        )
        status_code = self._status_code(response)
        if status_code == 404:
            # Nessie cannot merge against its no-ancestor sentinel. A conditional
            # fast-forward is safe only while the target still denotes that empty
            # state; it must never overwrite another publisher's first commit.
            config_response = self._request("GET", self._url("/api/v2/config"), timeout=10)
            if self._status_code(config_response) == 200:
                config = config_response.json()
                empty_hash = config.get("noAncestorHash") if isinstance(config, dict) else None
                if isinstance(empty_hash, str) and empty_hash and target_hash == empty_hash:
                    response = self._request(
                        "PUT",
                        self._url(f"/api/v1/trees/branch/{target}"),
                        params={"expectedHash": target_hash},
                        json={"type": "BRANCH", "name": source, "hash": source_hash},
                        timeout=30,
                    )
                    status_code = self._status_code(response)
        merged = status_code < 300
        logger.info(
            "nessie_resource_merge_branch_completed",
            source=source,
            target=target,
            status_code=status_code,
            body=response.text[:200] if status_code >= 400 else None,
            merged=merged,
        )
        return merged

    def _publish_fast_forward(
        self, source: str, target: str, source_hash: str, target_hash: str
    ) -> bool:
        """Publish an immutable descendant with strict reference-pointer CAS.

        Nessie merge's expected hash permits conflict-free rebasing, so WAP
        must use assignment instead. Prove ancestry using pinned history,
        including parent links for the no-ancestor sentinel; missing or
        truncated history is not proof.
        """
        current_source = self.get_branch_hash(source)
        if not current_source or not self._has_ancestor(source, current_source, source_hash):
            return False
        if not self._has_ancestor(source, source_hash, target_hash):
            return False
        response = self._request(
            "PUT",
            self._url(f"/api/v1/trees/branch/{target}"),
            params={"expectedHash": target_hash},
            json={"type": "BRANCH", "name": source, "hash": source_hash},
            timeout=30,
            retry=False,
        )
        # A transport/5xx outcome may have committed. Never retry publication
        # or turn that uncertainty into a definitive rejection and expiry.
        if self._status_code(response) >= 500:
            response.raise_for_status()
        return self._status_code(response) < 300

    def _has_ancestor(self, source: str, tip: str, ancestor: str) -> bool:
        """Prove first-parent ancestry from immutable hashes, not mutable HEAD."""
        token = None
        seen_tokens: set[str] = set()
        while tip != ancestor:
            response = self._request(
                "GET",
                self._url(f"/api/v2/trees/{source}@{tip}/history"),
                params={"max-records": 100, **({"page-token": token} if token else {})},
                timeout=30,
            )
            if self._status_code(response) != 200:
                return False
            history = response.json()
            entries = history.get("logEntries", [])
            if any(
                entry.get("commitMeta", {}).get("hash") == ancestor
                or entry.get("parentCommitHash") == ancestor
                for entry in entries
            ):
                return True
            if not history.get("hasMore"):
                return False
            token = history.get("token")
            if not token or token in seen_tokens:
                return False
            seen_tokens.add(token)
        return True

    def _paged(self, path: str, key: str, params: dict[str, object]) -> Any:
        """Yield every item of a paged Nessie v2 listing, raising on any gap."""
        token: str | None = None
        seen_tokens: set[str] = set()
        while True:
            response = self._request(
                "GET",
                self._url(path),
                params={**params, "max-records": 250, **({"page-token": token} if token else {})},
                timeout=30,
            )
            response.raise_for_status()
            page = response.json() or {}
            yield from page.get(key, [])
            if not page.get("hasMore"):
                return
            token = page.get("token")
            if not token or token in seen_tokens:
                raise RuntimeError(f"Nessie listing {path} did not return a usable page token")
            seen_tokens.add(token)

    def live_metadata_locations(self, *, table_location: str, since: datetime) -> list[str]:
        """Return the table metadata files any branch or tag can still read.

        For every reference this keeps the state at its head, each state a
        commit set at or after ``since``, and the state in force at ``since``
        (the first commit older than it). Anything only older commits point at
        is history past the window. Raises on any incomplete listing, so a
        caller never deletes from a partial answer.
        """
        prefix = _location_key(table_location).rstrip("/") + "/"
        cutoff = since if since.tzinfo else since.replace(tzinfo=UTC)
        live: set[str] = set()

        def keep(content: Any) -> None:
            location = content.get("metadataLocation") if isinstance(content, dict) else None
            if isinstance(location, str) and _location_key(location).startswith(prefix):
                live.add(location)

        references = list(self._paged("/api/v2/trees", "references", {}))
        for reference in references:
            name, head = reference.get("name"), reference.get("hash")
            if not name or not head:
                raise RuntimeError(f"Nessie reference without a name or hash: {reference!r}")
            pinned = f"/api/v2/trees/{quote(str(name), safe='')}@{head}"
            boundary: str | None = None
            for entry in self._paged(f"{pinned}/history", "logEntries", {"fetch": "ALL"}):
                meta = entry.get("commitMeta") or {}
                committed = _parse_time(meta.get("commitTime"))
                if committed is None:
                    raise RuntimeError(f"Nessie commit {meta.get('hash')!r} has no commit time")
                if committed < cutoff:
                    boundary = meta.get("hash")
                    break
                for operation in entry.get("operations") or []:
                    if operation.get("type") == "PUT":
                        keep(operation.get("content"))
            # The window starts in the middle of the state the boundary commit
            # left, and the head is live however old it is, so both are read
            # whole. With no boundary every commit was inside the window.
            states = {head} if boundary is None else {head, boundary}
            for commit in states:
                ref_at = f"/api/v2/trees/{quote(str(name), safe='')}@{commit}/entries"
                for item in self._paged(ref_at, "entries", {"content": "true"}):
                    keep(item.get("content"))
        logger.info(
            "nessie_live_metadata_listed",
            table_location=table_location,
            reference_count=len(references),
            live_metadata_count=len(live),
        )
        return sorted(live)


def _location_key(location: str) -> str:
    """Compare storage paths without their scheme (s3, s3a and s3n name one object)."""
    return location.split("://", 1)[-1]


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


class BranchManagerResource:
    """Convenience wrapper for cleaning up Nessie branches.

    Provides high-level operations for managing pipeline branches,
    filtering out system branches like 'main' and 'dev'.

    Example:
        >>> manager = BranchManagerResource()
        >>> old_branches = manager.get_all_pipeline_branches()
        >>> for branch in old_branches:
        ...     manager.cleanup_branch(branch.name)

    """

    def __init__(self, nessie: NessieResource | None = None):
        """Initialize a branch manager.

        Creates a default :class:`NessieResource` when none is supplied.

        Example:
            >>> manager = BranchManagerResource()  # Uses default NessieResource
            >>> custom = BranchManagerResource(NessieResource("http://custom:19120"))

        """
        self._nessie = nessie or NessieResource()

    def get_all_pipeline_branches(self) -> list[BranchInfo]:
        """Return non-system branches used for pipelines.

        Excludes 'main' and 'dev', which are considered system branches.

        Example:
            >>> manager = BranchManagerResource()
            >>> pipeline_branches = manager.get_all_pipeline_branches()
            >>> print([b.name for b in pipeline_branches])
            ['feature/analytics', 'feature/ml-pipeline']

        """
        branches = self._nessie.list_branches()
        pipeline_branches = [branch for branch in branches if branch.name not in {"main", "dev"}]
        logger.info(
            "nessie_branch_manager_pipeline_branches_resolved",
            total_branch_count=len(branches),
            pipeline_branch_count=len(pipeline_branches),
        )
        return pipeline_branches

    def cleanup_branch(self, name: str) -> bool:
        """Delete a pipeline branch.

        Example:
            >>> manager = BranchManagerResource()
            >>> cleaned = manager.cleanup_branch("feature/old-experiment")
            True

        """
        logger.info(
            "nessie_branch_manager_cleanup_requested",
            branch_name=name,
        )
        cleaned = self._nessie.delete_branch(name)
        logger.info(
            "nessie_branch_manager_cleanup_completed",
            branch_name=name,
            cleaned=cleaned,
        )
        return cleaned
