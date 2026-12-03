"""Ingestion, transformation, and operation-journal primitives for Phlo.

Exposes sync and async ingester/transformer base classes and the durable
operation journal (ADR 0049 §1). Whole-lakehouse backup and restore live in
:mod:`phlo.backup`.
"""

from phlo.operations.ingestion import AsyncIngester, BaseIngester, IngestionResult
from phlo.operations.journal import (
    InMemoryOperationJournalStore,
    OperationJournal,
    OperationJournalEntry,
    OperationJournalError,
    OperationJournalState,
    OperationJournalStore,
    maintenance_operation_id,
    maintenance_plan_token,
)
from phlo.operations.journal_store import FileOperationJournalStore
from phlo.operations.transformation import (
    AsyncTransformer,
    BaseTransformer,
    TransformationResult,
)

__all__ = [
    "AsyncIngester",
    "AsyncTransformer",
    "BaseIngester",
    "BaseTransformer",
    "FileOperationJournalStore",
    "InMemoryOperationJournalStore",
    "IngestionResult",
    "OperationJournal",
    "OperationJournalEntry",
    "OperationJournalError",
    "OperationJournalState",
    "OperationJournalStore",
    "TransformationResult",
    "maintenance_operation_id",
    "maintenance_plan_token",
]
