"""Durable Dataset state store capability for phlo-postgres.

:class:`phlo.dataset_state.SettingsDatasetStateStore` has the rules. This
package only says where its record lives: in the project's PostgreSQL, through
the transactional settings service.
"""

from __future__ import annotations

from pathlib import Path

from phlo.capabilities import DatasetStateStoreSpec
from phlo.config.project import get_project_name_from_config
from phlo.dataset.store import state_store_namespace
from phlo.dataset_state import SettingsDatasetStateStore
from phlo.plugins.observatory_settings import get_settings_service


class DatasetStateStoreProvider:
    """Capability factory binding one project to its durable store."""

    def store(self, project_root: str) -> SettingsDatasetStateStore:
        """Return the store of the project in ``project_root``.

        The project's name says which it is, because its folder has another path
        inside a container than for a command on the host.
        """
        name = get_project_name_from_config(Path(project_root))
        return SettingsDatasetStateStore(
            settings_store=get_settings_service(),
            namespace=state_store_namespace(name or project_root),
        )


def get_dataset_state_stores() -> list[DatasetStateStoreSpec]:
    """Return capability specs for the PostgreSQL-backed Dataset state store."""
    return [DatasetStateStoreSpec(name="postgres", provider=DatasetStateStoreProvider())]
