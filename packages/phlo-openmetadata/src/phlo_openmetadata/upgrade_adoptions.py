"""Data ``phlo upgrade apply`` moves onto OpenMetadata's named volumes.

In earlier releases OpenMetadata's MySQL catalogue and search index lived inside
their containers, so taking the stack down lost them and backups missed them.
They now live on named volumes; an upgrade copies an existing project's data
across before the old containers go.
"""

from phlo.upgrade.migrations import DataAdoption

DATA_ADOPTIONS = (
    DataAdoption(
        id="phlo-openmetadata.mysql-data",
        service="openmetadata-mysql",
        path="/var/lib/mysql",
        volume="openmetadata-mysql-data",
        description="the OpenMetadata catalogue database",
    ),
    DataAdoption(
        id="phlo-openmetadata.search-data",
        service="openmetadata-elasticsearch",
        path="/usr/share/elasticsearch/data",
        volume="openmetadata-elasticsearch-data",
        description="the OpenMetadata search index",
    ),
)
