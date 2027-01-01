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
from collections.abc import Callable, Collection, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import islice
from typing import Any
from urllib.parse import quote

import requests
from phlo.capabilities.interfaces import (
    CommitMetadata,
    DroppedTable,
    IndependentReviewRequired,
    StaleTableRevision,
    TableNameTaken,
    TableVersion,
)
from phlo.logging import get_logger
from phlo.plugins.observatory_settings import get_operational_settings
from phlo.wap_identity import canonical_endpoint
from requests.exceptions import ConnectionError as RequestsConnectionError

from phlo_nessie.settings import get_settings, ref_segment
from phlo_nessie.table_branches import NessieBranches

logger = get_logger(__name__)

_MAX_RETRIES = 3
# A pinned publication that records who and why merges the source into a
# scratch branch at the pinned target hash, then fast-forwards the target to
# that merge commit. The branch prefix is not the WAP-owned prefix, so branch
# sweeps never mistake it for a run's branch.
# The provider named by this package's evidence profile contribution; WAP
# publication through this catalogue is evidence for it.
EVIDENCE_PROVIDER = "nessie"
PUBLISH_BRANCH_PREFIX = "phlo-publish-"
PUBLISHED_SOURCE_PROPERTY = "phlo.published_source_hash"
REBASE_BRANCH_PREFIX = "phlo-rebase-"
# The hash Nessie reports for a ref with no commits at all.
NO_ANCESTOR_HASH = "2e1cfa82b035c26cbbbdae632cea070514eb8b773f616aaeaf668e2f0be8f10d"
_BACKOFF_SCHEDULE = [0.5, 1.0]
# What the commit that brings a table back says: which commit had dropped it, and its name then.
UNDROP_PROPERTY = "phlo.undrop"
UNDROP_TABLE_PROPERTY = "phlo.undrop-table"
_CONTENT_READERS = 8
# How often the references are listed anew when one is deleted while they are read.
_LISTING_ATTEMPTS = 10


def _raise_if_failed(response: requests.Response) -> None:
    """Raise when Nessie failed. A refusal, which it answers with a 4xx, is no failure."""
    if response.status_code >= 500:
        response.raise_for_status()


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

    evidence_provider = EVIDENCE_PROVIDER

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

    def table_branches(self) -> NessieBranches:
        """Offer the branches to Observatory's pages and the API."""
        return NessieBranches(self.base_url)

    def wap_backend_identity(self) -> dict[str, str]:
        """Expose the catalogue route for WAP binding, without credentials."""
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
                raise ValueError(
                    "WAP Iceberg writer and catalogue have different backend endpoints"
                )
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
            if canonical_endpoint(route("nessie")) != f"{endpoint}/iceberg":
                raise ValueError("WAP query engine and catalogue have different backend endpoints")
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
                        created_at = datetime.fromisoformat(created_raw)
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

        Raises requests.HTTPError when Nessie refuses or fails to answer, so an
        outage never reads as a branch that is not there.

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
        response = self._request(
            "GET", self._url(f"/api/v1/trees/tree/{ref_segment(name)}"), timeout=10
        )
        status_code = self._status_code(response)
        if status_code == 404:
            logger.info(
                "nessie_resource_get_branch_hash_missing",
                branch_name=name,
                status_code=status_code,
            )
            return None
        if status_code >= 400:
            raise requests.HTTPError(
                f"Nessie answered {status_code} for branch {name!r}: {response.text[:200]}",
                response=response,
            )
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
            self._url(f"/api/v1/trees/branch/{ref_segment(name)}"),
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
        if deleted and not name.startswith(PUBLISH_BRANCH_PREFIX):
            # A publication whose answer was lost leaves its scratch branch.
            # It holds nothing the target does not, so remove it with the source.
            self._delete_publish_branch(name)
        return deleted

    def _delete_publish_branch(self, source: str) -> None:
        publish_branch = f"{PUBLISH_BRANCH_PREFIX}{source}"
        publish_hash = self.get_branch_hash(publish_branch)
        if publish_hash:
            self._request(
                "DELETE",
                self._url(f"/api/v1/trees/branch/{ref_segment(publish_branch)}"),
                params={"expectedHash": publish_hash},
                timeout=10,
            )

    def ensure_ref_history(self, ref: str) -> None:
        """Give a ref that has no commits yet a first one.

        A branch made from a ref with no history shares no common ancestor
        with it, so Nessie cannot merge or rebase it back once the ref has
        moved: on a brand-new lakehouse the first scheduled or watched runs
        would block each other. The bootstrap commit (a namespace created and
        dropped) gives every later branch a common ancestor.
        """
        if self.get_branch_hash(ref) != NO_ANCESTOR_HASH:
            return
        from phlo_nessie.hooks import _ensure_bootstrap_commit

        try:
            _ensure_bootstrap_commit(self.base_url, ref)
        except Exception:
            # Another launcher may be bootstrapping the same ref right now.
            logger.warning("nessie_resource_bootstrap_commit_failed", ref=ref, exc_info=True)
        if self.get_branch_hash(ref) == NO_ANCESTOR_HASH:
            raise RuntimeError(f"Nessie ref {ref!r} still has no commits after bootstrapping it")

    def create_branch(
        self, name: str, from_ref: str = "main", *, from_hash: str | None = None
    ) -> str | None:
        """Create a new branch from an existing reference, at ``from_hash`` when given.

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
        source_hash = from_hash or self.get_branch_hash(from_ref)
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
        commit_meta: CommitMetadata | None = None,
    ) -> bool:
        """Merge source branch into target branch.

        ``commit_meta`` records the authors and provenance properties on the
        merge commit. With pinned hashes, the target is fast-forwarded with
        strict CAS; ``commit_meta`` then makes it land on a merge commit of
        the pinned source onto the pinned target, whose content is exactly
        the source's (see ``published_source_hash``).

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
                "Independent review is required. This catalogue merge cannot prove non-gold "
                "classification or consume human review evidence; use a governed review pipeline."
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
            return self._publish_fast_forward(
                source,
                target,
                source_hash,
                expected_target_hash,
                message=message,
                commit_meta=commit_meta,
            )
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
            self._url(f"/api/v2/trees/{ref_segment(target)}@{target_hash}/history/merge"),
            json=_merge_body(
                source,
                source_hash,
                message if message is not None else f"Merge {source} into {target}",
                commit_meta,
            ),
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
                        self._url(f"/api/v1/trees/branch/{ref_segment(target)}"),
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
        self,
        source: str,
        target: str,
        source_hash: str,
        target_hash: str,
        *,
        message: str | None = None,
        commit_meta: CommitMetadata | None = None,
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
        publish_ref, publish_hash = source, source_hash
        if commit_meta is not None and source_hash != target_hash:
            publication = self._publication_commit(
                source,
                target,
                source_hash,
                target_hash,
                message=message or f"Publish {source} into {target}",
                commit_meta=commit_meta,
            )
            if publication is None:
                return False
            publish_ref, publish_hash = publication
        response = self._request(
            "PUT",
            self._url(f"/api/v1/trees/branch/{ref_segment(target)}"),
            params={"expectedHash": target_hash},
            json={"type": "BRANCH", "name": publish_ref, "hash": publish_hash},
            timeout=30,
            retry=False,
        )
        # A transport/5xx outcome may have committed. Never retry publication
        # or turn that uncertainty into a definitive rejection and expiry.
        _raise_if_failed(response)
        published = self._status_code(response) < 300
        if published and publish_ref != source:
            self._delete_publish_branch(source)
        return published

    def _publication_commit(
        self,
        source: str,
        target: str,
        source_hash: str,
        target_hash: str,
        *,
        message: str,
        commit_meta: CommitMetadata,
    ) -> tuple[str, str] | None:
        """Merge the pinned source onto the pinned target in a scratch branch.

        The source descends from the target, so the merge commit's content is
        exactly the source's; its first parent is the target hash, so the
        target's assignment to it stays a strict fast-forward. Returns the
        scratch branch and the merge commit hash, or None when Nessie did not
        produce exactly that commit. Raises when Nessie fails to answer.
        """
        publish_branch = f"{PUBLISH_BRANCH_PREFIX}{source}"
        stale_hash = self.get_branch_hash(publish_branch)
        if stale_hash:
            # Left by an attempt whose answer was lost: never reuse a commit
            # this attempt did not prove, start again from the pinned target.
            self._request(
                "DELETE",
                self._url(f"/api/v1/trees/branch/{ref_segment(publish_branch)}"),
                params={"expectedHash": stale_hash},
                timeout=10,
            )
        created = self._request(
            "POST",
            self._url("/api/v2/trees"),
            params={"name": publish_branch, "type": "BRANCH"},
            json={"type": "BRANCH", "name": target, "hash": target_hash},
            timeout=10,
        )
        _raise_if_failed(created)
        if self._status_code(created) >= 300:
            logger.warning(
                "nessie_resource_publish_branch_failed",
                branch_name=publish_branch,
                status_code=self._status_code(created),
                body=created.text[:200],
            )
            return None
        properties = {**commit_meta.properties, PUBLISHED_SOURCE_PROPERTY: source_hash}
        merged = self._request(
            "POST",
            self._url(f"/api/v2/trees/{ref_segment(publish_branch)}@{target_hash}/history/merge"),
            json=_merge_body(
                source, source_hash, message, CommitMetadata(commit_meta.authors, properties)
            ),
            timeout=30,
        )
        _raise_if_failed(merged)
        result = merged.json() if self._status_code(merged) < 300 else {}
        merge_hash = result.get("resultantTargetHash") if isinstance(result, dict) else None
        if not isinstance(merge_hash, str) or not merge_hash:
            logger.warning(
                "nessie_resource_publish_merge_failed",
                branch_name=publish_branch,
                status_code=self._status_code(merged),
                body=merged.text[:200],
            )
            return None
        entry = self._commit_entry(publish_branch, merge_hash)
        parents = (entry or {}).get("commitMeta", {}).get("parentCommitHashes")
        if parents != [target_hash, source_hash]:
            logger.warning(
                "nessie_resource_publish_merge_unexpected_parents",
                branch_name=publish_branch,
                merge_hash=merge_hash,
            )
            return None
        return publish_branch, merge_hash

    def rebase_branch(
        self,
        name: str,
        *,
        onto: str,
        expected_hash: str,
        onto_hash: str,
        message: str | None = None,
    ) -> str | None:
        """Replay a branch's changes on top of ``onto`` at ``onto_hash``; return its new hash.

        For a WAP staging branch whose target moved after launch: a scratch
        branch at ``onto_hash`` gets the branch's commits merged in, and the
        branch is moved there only while it still points at ``expected_hash``.
        The result's first parent is ``onto_hash``, so publishing it stays a
        strict fast-forward. Nessie refuses the merge when both sides changed
        the same content key, and so does this (``None``): only work on
        different tables is combined. Raises when Nessie fails to answer,
        since that is no refusal.
        """
        scratch = f"{REBASE_BRANCH_PREFIX}{name}"
        stale = self.get_branch_hash(scratch)
        if stale:
            self._delete_branch_at(scratch, stale)
        created = self._request(
            "POST",
            self._url("/api/v2/trees"),
            params={"name": scratch, "type": "BRANCH"},
            json={"type": "BRANCH", "name": onto, "hash": onto_hash},
            timeout=10,
        )
        _raise_if_failed(created)
        if self._status_code(created) >= 300:
            logger.warning(
                "nessie_resource_rebase_branch_failed",
                branch_name=name,
                status_code=self._status_code(created),
                body=created.text[:200],
            )
            return None
        try:
            merged = self._request(
                "POST",
                self._url(f"/api/v2/trees/{ref_segment(scratch)}@{onto_hash}/history/merge"),
                json=_merge_body(
                    name, expected_hash, message or f"Rebase {name} onto {onto}", None
                ),
                timeout=30,
            )
            _raise_if_failed(merged)
            result = merged.json() if self._status_code(merged) < 300 else {}
            rebased = result.get("resultantTargetHash") if isinstance(result, dict) else None
            if not isinstance(rebased, str) or not rebased:
                # 409: both sides changed the same table, so they cannot be combined.
                logger.warning(
                    "nessie_resource_rebase_conflict",
                    branch_name=name,
                    onto=onto,
                    status_code=self._status_code(merged),
                    body=merged.text[:500],
                )
                return None
            entry = self._commit_entry(scratch, rebased)
            parents = (entry or {}).get("commitMeta", {}).get("parentCommitHashes")
            # A branch that changed nothing has nothing to merge: the target is its result.
            if rebased != onto_hash and parents != [onto_hash, expected_hash]:
                logger.warning(
                    "nessie_resource_rebase_unexpected_parents",
                    branch_name=name,
                    rebased_hash=rebased,
                )
                return None
            moved = self._request(
                "PUT",
                self._url(f"/api/v1/trees/branch/{ref_segment(name)}"),
                params={"expectedHash": expected_hash},
                json={"type": "BRANCH", "name": scratch, "hash": rebased},
                timeout=30,
                retry=False,
            )
            _raise_if_failed(moved)
            if self._status_code(moved) >= 300:
                return None
            logger.info(
                "nessie_resource_rebase_branch_succeeded",
                branch_name=name,
                onto=onto,
                from_hash=expected_hash,
                to_hash=rebased,
            )
            return rebased
        finally:
            # The next rebase of this branch removes what stays behind here.
            with suppress(requests.RequestException):
                leftover = self.get_branch_hash(scratch)
                if leftover:
                    self._delete_branch_at(scratch, leftover)

    def _delete_branch_at(self, name: str, branch_hash: str) -> None:
        self._request(
            "DELETE",
            self._url(f"/api/v1/trees/branch/{ref_segment(name)}"),
            params={"expectedHash": branch_hash},
            timeout=10,
        )

    def _commit_entry(self, ref: str, commit_hash: str, **params: object) -> dict[str, Any] | None:
        response = self._request(
            "GET",
            self._url(f"/api/v2/trees/{quote(ref, safe='')}@{commit_hash}/history"),
            params={"max-records": 1, **params},
            timeout=30,
        )
        _raise_if_failed(response)
        if self._status_code(response) != 200:
            return None
        entries = (response.json() or {}).get("logEntries") or []
        entry = entries[0] if entries else None
        if not isinstance(entry, dict) or entry.get("commitMeta", {}).get("hash") != commit_hash:
            return None
        return entry

    def published_source_hash(self, ref: str, commit_hash: str) -> str | None:
        """Return the source hash that a publication commit made visible, if it is one.

        A publication commit is the merge commit ``merge_branch`` makes for a
        pinned publication with ``commit_meta``: its second parent is the
        published source hash, which its properties also name.
        """
        entry = self._commit_entry(ref, commit_hash)
        meta = (entry or {}).get("commitMeta", {})
        recorded = (meta.get("allProperties") or {}).get(PUBLISHED_SOURCE_PROPERTY)
        parents = meta.get("parentCommitHashes") or []
        if isinstance(recorded, list) and len(recorded) == 1 and parents[1:] == recorded:
            return str(recorded[0])
        return None

    def was_published(self, ref: str, *, source_hash: str, since_hash: str) -> bool | None:
        """Say whether ``ref`` published a pinned source after ``since_hash``.

        Reads the history of ``ref`` back to ``since_hash``. True when a commit
        there is the source or the publication commit that names it; False when
        every commit since is something else; None when ``since_hash`` is not in
        the history, so nothing is proven.
        """
        for entry in self._paged(f"/api/v2/trees/{ref_segment(ref)}/history", "logEntries", {}):
            meta = entry.get("commitMeta") or {}
            commit = meta.get("hash")
            if commit == source_hash:
                return True
            recorded = (meta.get("allProperties") or {}).get(PUBLISHED_SOURCE_PROPERTY)
            parents = meta.get("parentCommitHashes") or []
            if recorded == [source_hash] and parents[1:] == recorded:
                return True
            if commit == since_hash:
                return False
        return None

    def _has_ancestor(self, source: str, tip: str, ancestor: str) -> bool:
        """Prove first-parent ancestry from immutable hashes, not mutable HEAD."""
        token = None
        seen_tokens: set[str] = set()
        while tip != ancestor:
            response = self._request(
                "GET",
                self._url(f"/api/v2/trees/{ref_segment(source)}@{tip}/history"),
                params={"max-records": 100, **({"page-token": token} if token else {})},
                timeout=30,
            )
            _raise_if_failed(response)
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
                params={"max-records": 250, **params, **({"page-token": token} if token else {})},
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

    def table_versions(self, table_name: str, *, ref: str = "main") -> Iterator[TableVersion]:
        """Yield the versions of a table that ``ref`` committed, newest first.

        Nessie keeps a table's history in its own commit log: the Iceberg
        metadata it serves holds the current snapshot only. Stops where the
        table was dropped, so an older table of the same name is not mixed in.
        """
        for meta, content in self._table_commits(table_name, ref):
            yield TableVersion(
                commit=str(meta.get("hash")),
                committed_at=_parse_time(meta.get("commitTime")),
                snapshot_id=int(content["snapshotId"]),
                metadata_location=str(content["metadataLocation"]),
            )

    def _table_commits(
        self, table_name: str, ref: str
    ) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
        """Yield the commit and the content of each version of a table, newest first.

        A table that was brought back goes on where it was dropped, under the
        name that it had then. What the name stood for in between is left out.
        """
        key = table_name.split(".")
        last_snapshot: int | None = None
        dropped_in: str | None = None
        path = f"/api/v2/trees/{quote(ref, safe='@')}/history"
        for entry in self._paged(path, "logEntries", {"fetch": "ALL"}):
            meta = entry.get("commitMeta") or {}
            if dropped_in is not None:
                if meta.get("hash") == dropped_in:
                    dropped_in = None
                continue
            for operation in entry.get("operations") or []:
                if (operation.get("key") or {}).get("elements") != key:
                    continue
                if operation.get("type") == "DELETE":
                    return
                if undone := _undone_drop(meta):
                    dropped_in, old_name = undone
                    key = old_name.split(".")
                content = operation.get("content") or {}
                location, snapshot_id = content.get("metadataLocation"), content.get("snapshotId")
                # -1 is a table created and not yet written to.
                if not location or snapshot_id in (None, -1, last_snapshot):
                    continue
                last_snapshot = snapshot_id
                yield meta, content

    def restore_table_version(
        self,
        table_name: str,
        *,
        ref: str,
        snapshot_id: int,
        expected_metadata_location: str,
    ) -> None:
        """Commit an earlier version of a table as its current one.

        The new commit points the table at the metadata file it had then. Rows
        and files stay as they are, and so does the history, so the version
        that was current can be restored the same way.
        """
        name = quote(ref, safe="")
        head = self.get_branch_hash(ref)
        if not head:
            raise ValueError(f"Branch {ref!r} does not exist")
        restored: dict[str, Any] | None = None
        current_id: str | None = None
        for position, (_meta, content) in enumerate(
            self._table_commits(table_name, f"{ref}@{head}")
        ):
            if position == 0:
                if content["metadataLocation"] != expected_metadata_location:
                    raise StaleTableRevision("Table revision changed; refresh snapshot history.")
                current_id = content.get("id")
            if content["snapshotId"] == snapshot_id:
                # A table that was brought back has another id than before it was dropped.
                restored = {**content, "id": current_id}
                break
        if restored is None:
            raise ValueError(f"Table {table_name!r} never had snapshot {snapshot_id} on {ref!r}")
        response = self._request(
            "POST",
            self._url(f"/api/v2/trees/{name}@{head}/history/commit"),
            json={
                "commitMeta": {"message": f"Roll back {table_name} to snapshot {snapshot_id}"},
                "operations": [
                    {
                        "type": "PUT",
                        "key": {"elements": table_name.split(".")},
                        "content": restored,
                    }
                ],
            },
            timeout=30,
        )
        if self._status_code(response) == 409:
            raise StaleTableRevision("Table revision changed; refresh snapshot history.")
        response.raise_for_status()
        logger.info(
            "nessie_table_version_restored",
            table_name=table_name,
            ref=ref,
            snapshot_id=snapshot_id,
        )

    def dropped_tables(
        self,
        *,
        ref: str = "main",
        since: datetime | None = None,
        table_name: str | None = None,
        ignored: Callable[[str], bool] | None = None,
    ) -> Iterator[DroppedTable]:
        """Yield the tables dropped from ``ref``, the last one dropped first.

        Dropping a table is a commit that takes its name away. The commit
        before still says which metadata file the table had, and nothing
        deletes that file or the ones that it names.
        """
        seen: set[str] = set()
        candidates = self._drops(ref, since=since, table_name=table_name, ignored=ignored)
        # Of one table only the latest drop counts, so nothing is read ahead for it.
        ahead = 1 if table_name else 2 * _CONTENT_READERS
        with ThreadPoolExecutor(max_workers=_CONTENT_READERS) as readers:
            while batch := list(islice(candidates, ahead)):
                contents = readers.map(lambda drop: self._dropped_content(ref, *drop), batch)
                for (entry, key), content in zip(batch, contents, strict=True):
                    name = ".".join(key)
                    if name in seen or content is None:
                        continue
                    seen.add(name)
                    meta = entry["commitMeta"]
                    yield DroppedTable(
                        table=name,
                        drop_id=str(meta["hash"]),
                        dropped_at=_commit_time(meta),
                        dropped_by=next(filter(None, meta.get("authors") or []), None),
                        location=str(content["metadataLocation"]),
                    )

    def _drops(
        self,
        ref: str,
        *,
        since: datetime | None,
        table_name: str | None,
        ignored: Callable[[str], bool] | None,
    ) -> Iterator[tuple[dict[str, Any], list[str]]]:
        """Yield the commit and the key of whatever lost its name, unless it was brought back."""
        same_key = f" && op.key == {_cel_text(table_name)}" if table_name else ""
        wanted = [
            f"operations.exists(op, op.type == 'DELETE'{same_key})",
            f"{_cel_text(UNDROP_PROPERTY)} in commit.properties",
        ]
        if since is not None:
            # The first older commit ends the search, so that Nessie does not read the whole log.
            wanted.append(
                f"timestamp(commit.commitTime) < timestamp({_cel_text(_utc_text(since))})"
            )
        undone: set[tuple[str, str]] = set()
        path = f"/api/v2/trees/{quote(ref, safe='@')}/history"
        params: dict[str, object] = {"fetch": "ALL", "filter": " || ".join(wanted)}
        if table_name:
            # Nessie reads the log until a page is full.
            params["max-records"] = 1
        for entry in self._paged(path, "logEntries", params):
            meta = entry.get("commitMeta") or {}
            if since is not None and _commit_time(meta) < since:
                return
            if drop := _undone_drop(meta):
                undone.add(drop)
            for operation in entry.get("operations") or []:
                key = (operation.get("key") or {}).get("elements") or []
                name = ".".join(key)
                if (
                    operation.get("type") == "DELETE"
                    and table_name in (None, name)
                    and (meta.get("hash"), name) not in undone
                    and not (ignored is not None and ignored(name))
                ):
                    yield entry, key

    def _dropped_content(
        self, ref: str, entry: dict[str, Any], key: list[str]
    ) -> dict[str, Any] | None:
        """What ``key`` was before ``entry`` dropped it; None when no table was dropped.

        A view or a schema is not a table, and a table that has another name in
        the same commit was renamed.
        """
        parents = entry["commitMeta"].get("parentCommitHashes") or []
        if not parents:
            return None
        content = self._contents(f"{ref}@{parents[0]}", [key]).get(".".join(key))
        if content is None or content.get("type") != "ICEBERG_TABLE":
            return None
        renamed = any(
            (operation.get("content") or {}).get("id") == content.get("id")
            for operation in entry.get("operations") or []
            if operation.get("type") == "PUT"
        )
        return None if renamed else content

    def _contents(self, at: str, keys: list[list[str]]) -> dict[str, dict[str, Any]]:
        """Return what each of ``keys`` stands for at a reference, without those not there."""
        response = self._request(
            "POST",
            self._url(f"/api/v2/trees/{quote(at, safe='@')}/contents"),
            json={"requestedKeys": [{"elements": key} for key in keys]},
            timeout=30,
        )
        response.raise_for_status()
        return {
            ".".join(found["key"]["elements"]): found["content"]
            for found in (response.json() or {}).get("contents") or []
        }

    def names_in_use(self, names: Collection[str], *, ref: str = "main") -> set[str]:
        """Return those of ``names`` that a table, a view or a namespace has on ``ref``."""
        return set(self._contents(ref, [name.split(".") for name in names])) if names else set()

    def restore_dropped_table(
        self, dropped: DroppedTable, *, ref: str = "main", as_name: str, by: str | None = None
    ) -> None:
        """Commit a dropped table again, at the metadata file that it had.

        No file is copied. The commit notes which drop it takes back, so the
        table's history goes on before it, and the drop is not listed again.
        """
        head = self.get_branch_hash(ref)
        if not head:
            raise ValueError(f"Branch {ref!r} does not exist")
        latest = next(self.dropped_tables(ref=ref, table_name=dropped.table), None)
        entry = self._commit_entry(ref, dropped.drop_id, fetch="ALL")
        content = entry and self._dropped_content(ref, entry, dropped.table.split("."))
        if latest is None or latest.drop_id != dropped.drop_id or not content:
            raise LookupError(f"{dropped.table} was brought back, or dropped again, meanwhile.")
        key = as_name.split(".")
        # Nessie wants every schema around a table to exist, and a drop may have taken those too.
        schemas = [key[:end] for end in range(1, len(key))]
        there = self._contents(f"{ref}@{head}", [key, *schemas])
        if as_name in there:
            raise TableNameTaken(f"There is a table called {as_name} already.")
        added = [
            (schema, {"type": "NAMESPACE", "elements": schema})
            for schema in schemas
            if ".".join(schema) not in there
        ]
        # The id belonged to the name that is gone. Nessie gives a new one.
        added.append((key, {k: v for k, v in content.items() if k != "id"}))
        response = self._request(
            "POST",
            self._url(f"/api/v2/trees/{quote(ref, safe='')}@{head}/history/commit"),
            json={
                "commitMeta": {
                    "message": f"Bring back {dropped.table}"
                    + ("" if as_name == dropped.table else f" as {as_name}"),
                    **({"authors": [by]} if by else {}),
                    "allProperties": {
                        UNDROP_PROPERTY: [dropped.drop_id],
                        UNDROP_TABLE_PROPERTY: [dropped.table],
                    },
                },
                "operations": [
                    {"type": "PUT", "key": {"elements": elements}, "content": value}
                    for elements, value in added
                ],
            },
            timeout=30,
        )
        if self._status_code(response) in (400, 409) and self._contents(ref, [key]):
            raise TableNameTaken(f"There is a table called {as_name} already.")
        response.raise_for_status()
        logger.info(
            "nessie_table_undropped",
            table_name=dropped.table,
            restored_as=as_name,
            ref=ref,
            drop_id=dropped.drop_id,
        )

    def resolve_commit(self, ref: str, commit: str) -> str | None:
        """Return the full hash of the commit on ``ref`` that ``commit`` starts, if just one does."""
        wanted = commit.lower()
        matches: set[str] = set()
        for entry in self._paged(f"/api/v2/trees/{quote(ref, safe='')}/history", "logEntries", {}):
            found = str((entry.get("commitMeta") or {}).get("hash") or "")
            if found == wanted:
                return found
            if found.startswith(wanted):
                matches.add(found)
        return matches.pop() if len(matches) == 1 else None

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

        # A branch can be published and deleted while the references are read one by
        # one. What it had is then on another reference, which a new listing shows.
        seen: set[tuple[str, str]] = set()
        for _ in range(_LISTING_ATTEMPTS):
            try:
                for reference in list(self._paged("/api/v2/trees", "references", {})):
                    name, head = reference.get("name"), reference.get("hash")
                    if not name or not head:
                        raise RuntimeError(
                            f"Nessie reference without a name or hash: {reference!r}"
                        )
                    if (name, head) not in seen:
                        for content in self._contents_since(str(name), str(head), cutoff):
                            keep(content)
                        seen.add((name, head))
                break
            except requests.HTTPError as exc:
                if exc.response is None or exc.response.status_code != 404:
                    raise
                logger.info("nessie_reference_gone_while_listing", table_location=table_location)
        else:
            raise RuntimeError("Nessie's branches kept changing while they were listed")
        logger.info(
            "nessie_live_metadata_listed",
            table_location=table_location,
            reference_count=len(seen),
            live_metadata_count=len(live),
        )
        return sorted(live)

    def _contents_since(self, name: str, head: str, cutoff: datetime) -> Iterator[Any]:
        """Yield what a reference held at ``head``, and in each state it had since ``cutoff``."""
        pinned = f"/api/v2/trees/{quote(name, safe='')}@{head}"
        boundary: str | None = None
        for entry in self._paged(f"{pinned}/history", "logEntries", {"fetch": "ALL"}):
            meta = entry.get("commitMeta") or {}
            if _commit_time(meta) < cutoff:
                boundary = meta.get("hash")
                break
            for operation in entry.get("operations") or []:
                if operation.get("type") == "PUT":
                    yield operation.get("content")
        # The window starts in the middle of the state the boundary commit
        # left, and the head is live however old it is, so both are read
        # whole. With no boundary every commit was inside the window.
        for commit in {head} if boundary is None else {head, boundary}:
            ref_at = f"/api/v2/trees/{quote(name, safe='')}@{commit}/entries"
            for item in self._paged(ref_at, "entries", {"content": "true"}):
                yield item.get("content")


def _location_key(location: str) -> str:
    """Compare storage paths without their scheme (s3, s3a and s3n name one object)."""
    return location.split("://", 1)[-1]


def _undone_drop(meta: dict[str, Any]) -> tuple[str, str] | None:
    """The commit that dropped a table, and its name then, when ``meta`` is what brought it back."""
    properties = meta.get("allProperties") or {}
    drops, names = properties.get(UNDROP_PROPERTY), properties.get(UNDROP_TABLE_PROPERTY)
    return (str(drops[0]), str(names[0])) if drops and names else None


def _cel_text(value: str) -> str:
    """``value`` as a text in the language of Nessie's filters."""
    escaped = value.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"


def _utc_text(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _commit_time(meta: dict[str, Any]) -> datetime:
    committed = _parse_time(meta.get("commitTime"))
    if committed is None:
        raise RuntimeError(f"Nessie commit {meta.get('hash')!r} has no commit time")
    return committed


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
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


def _merge_body(
    source: str, source_hash: str, message: str, commit_meta: CommitMetadata | None
) -> dict[str, Any]:
    """Build a Nessie v2 merge request, with authors and properties when given."""
    body: dict[str, Any] = {"fromRefName": source, "fromHash": source_hash, "message": message}
    if commit_meta is not None:
        body["commitMeta"] = {
            "message": message,
            "authors": [author for author in commit_meta.authors if author],
            "properties": dict(commit_meta.properties),
        }
    return body
