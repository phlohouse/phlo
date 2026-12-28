"""Hasura permission management and synchronization.

HasuraPermissionManager reads which role may do what from a YAML or JSON file
and sets it in Hasura.

Example:
    >>> from phlo_hasura.permissions import HasuraPermissionManager
    >>> manager = HasuraPermissionManager()
    >>> config = manager.load_config("permissions.yaml")
    >>> manager.sync_permissions(config)

"""

import json
from pathlib import Path
from typing import Any

from phlo.logging import get_logger
from phlo.yaml_reader import load_yaml

from phlo_hasura.client import HasuraClient, HasuraConflictError

logger = get_logger(__name__)


class HasuraPermissionManager:
    """Manages Hasura permissions from YAML/JSON config files.

    Provides methods for loading permission configurations and synchronizing
    them with Hasura.

    Example:
        >>> manager = HasuraPermissionManager()
        >>> config = manager.load_config("permissions.yaml")
        >>> manager.sync_permissions(config, verbose=True)
    """

    def __init__(self, client: HasuraClient | None = None):
        """Initialize permission manager.

        Example:
            >>> manager = HasuraPermissionManager()
            >>> custom_manager = HasuraPermissionManager(HasuraClient())
        """
        self.client = client or HasuraClient()

    def load_config(self, config_path: str | Path) -> dict[str, Any]:
        """Load permission config from YAML or JSON file.

        Reads a permission configuration file and returns it as a dictionary.
        Supports both .json and .yaml/.yml file extensions.

        Raises: ImportError if PyYAML is required but not installed (YAML files only).
        Raises: ValueError if the file format is not supported.
        Raises: FileNotFoundError if the config file does not exist.
        Example:
            >>> config = manager.load_config("permissions.yaml")
            >>> config = manager.load_config("/path/to/config.json")
        """
        config_path = Path(config_path)

        if config_path.suffix == ".json":
            with config_path.open() as f:
                return json.load(f)

        elif config_path.suffix in [".yaml", ".yml"]:
            with config_path.open() as f:
                return load_yaml(f) or {}

        else:
            raise ValueError(f"Unsupported config format: {config_path.suffix}")

    def sync_permissions(
        self,
        config: dict[str, Any],
        verbose: bool = True,
    ) -> dict[str, Any]:
        """Apply permissions from config to Hasura.

        Synchronizes permissions defined in the config dictionary with
        the actual Hasura instance. Creates or updates SELECT, INSERT,
        UPDATE, and DELETE permissions for all tables and roles specified.

        Example:
            >>> config = {
            ...     "tables": {
            ...         "api.orders": {
            ...             "select": {"anon": {"filter": {}, "columns": ["*"]}}
            ...         }
            ...     }
            ... }
            >>> results = manager.sync_permissions(config)
        """
        if verbose:
            logger.info("=" * 60)
            logger.info("Hasura Permission Sync")
            logger.info("=" * 60)

        results = {
            "select": {},
            "insert": {},
            "update": {},
            "delete": {},
        }

        tables = config.get("tables", {})

        for table_path, permissions in tables.items():
            schema, table = table_path.rsplit(".", 1)

            if verbose:
                logger.info("Syncing %s...", table_path)

            permission_syncers = {
                "select": lambda role, perm_config, schema=schema, table=table: (
                    self.client.create_select_permission(
                        schema,
                        table,
                        role,
                        filter=perm_config.get("filter", {}),
                        columns=perm_config.get("columns"),
                    )
                ),
                "insert": lambda role, perm_config, schema=schema, table=table: (
                    self.client.create_insert_permission(
                        schema,
                        table,
                        role,
                        check=perm_config.get("check", {}),
                        columns=perm_config.get("columns"),
                        set=perm_config.get("set"),
                    )
                ),
                "update": lambda role, perm_config, schema=schema, table=table: (
                    self.client.create_update_permission(
                        schema,
                        table,
                        role,
                        filter=perm_config.get("filter", {}),
                        check=perm_config.get("check", {}),
                        columns=perm_config.get("columns"),
                        set=perm_config.get("set"),
                    )
                ),
                "delete": lambda role, perm_config, schema=schema, table=table: (
                    self.client.create_delete_permission(
                        schema,
                        table,
                        role,
                        filter=perm_config.get("filter", {}),
                    )
                ),
            }

            for perm_type, sync_permission in permission_syncers.items():
                for role, perm_config in permissions.get(perm_type, {}).items():
                    if perm_config is False:
                        continue

                    try:
                        if verbose:
                            logger.info("  %s for %s...", perm_type.upper(), role)

                        try:
                            sync_permission(role, perm_config)
                        except HasuraConflictError:
                            # The file is the source of truth: replace what is there.
                            self.client.drop_permission(schema, table, role, perm_type)
                            sync_permission(role, perm_config)

                        results[perm_type][(table_path, role)] = True
                        if verbose:
                            logger.info("  %s for %s ✓", perm_type.upper(), role)
                    except Exception as e:
                        results[perm_type][(table_path, role)] = False
                        if verbose:
                            logger.warning(
                                "  %s for %s ✗ (%s)",
                                perm_type.upper(),
                                role,
                                str(e)[:200],
                            )

        if verbose:
            logger.info("=" * 60)
            flat_results = [ok for group in results.values() for ok in group.values()]
            success_count = sum(1 for ok in flat_results if ok)
            total_count = len(flat_results)
            logger.info("✓ Permission sync completed (%s/%s)", success_count, total_count)
            logger.info("=" * 60)

        return results
