"""Check results of the project's runs, read from its PostgreSQL service.

The services of a containerised project write run evidence to PostgreSQL. A
command on the host has no ``PHLO_RUN_EVIDENCE_DB_URL``, so without this it
would find no checks and refuse to publish a table that passed them.
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

import psycopg2
from phlo.capabilities import DataProductEvidenceSourceSpec
from phlo.capabilities.runtime import configured_project_id
from phlo.config.process import get_process_settings
from phlo.config.secrets import MissingSecretError
from phlo.data_product_projection import EVIDENCE_KIND_QUALITY, latest_quality_evidence
from phlo.logging import get_logger
from phlo.run_evidence.store import PostgresRunEvidenceStore

from phlo_postgres.settings import get_settings as get_postgres_settings

if TYPE_CHECKING:
    from collections.abc import Collection

    from phlo.data_product.evidence import EvidenceRecord

logger = get_logger(__name__)


class PostgresRunQualityEvidence:
    """The checks of each table's latest run, where only PostgreSQL has them."""

    def evidence(self, subject: str, kinds: Collection[str]) -> tuple[EvidenceRecord, ...]:
        """Return quality evidence, or nothing when phlo reads this database already."""
        project_id = configured_project_id()
        if (
            EVIDENCE_KIND_QUALITY not in kinds
            or not project_id
            or get_process_settings().phlo_run_evidence_db_url
        ):
            return ()
        try:
            dsn = get_postgres_settings().get_postgres_connection_string()
            if not _keeps_run_evidence(dsn):
                return ()
        except (MissingSecretError, psycopg2.OperationalError) as exc:
            # No evidence blocks the step, so the reason has to be in the log.
            logger.warning(
                "data_product_quality_evidence_unavailable", table=subject, error=str(exc)
            )
            return ()
        return latest_quality_evidence(_store(dsn), project_id, subject, source="run evidence")


def _keeps_run_evidence(dsn: str) -> bool:
    connection = psycopg2.connect(dsn)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('phlo.run_quality_result') IS NOT NULL")
            row = cursor.fetchone()
    finally:
        connection.close()
    return bool(row and row[0])


@lru_cache(maxsize=2)
def _store(dsn: str) -> PostgresRunEvidenceStore:
    return PostgresRunEvidenceStore(dsn)


def get_data_product_evidence_sources() -> list[DataProductEvidenceSourceSpec]:
    """Return the ``data_product_evidence`` capability of this package."""
    return [DataProductEvidenceSourceSpec(name="postgres", provider=PostgresRunQualityEvidence())]
