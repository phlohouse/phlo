"""CLI tests for OpenMetadata commands.

Proves the sync command resolves its catalogue scanner through the capability
helper, passing the scanner name configured in settings.
"""

from unittest.mock import Mock, patch

from click.testing import CliRunner

from phlo_openmetadata.cli_openmetadata import openmetadata


def test_sync_uses_catalog_scanner_capability():
    """Sync command resolves its scanner through the capability helper."""
    runner = CliRunner()
    scanner = Mock()
    client = Mock()
    client.health_check.return_value = True

    with (
        patch("phlo_openmetadata.cli_openmetadata.OpenMetadataClient", return_value=client),
        patch("phlo_openmetadata.cli_openmetadata.resolve_catalog_scanner", return_value=scanner),
        patch(
            "phlo_openmetadata.cli_openmetadata.get_settings",
            return_value=Mock(
                openmetadata_catalog_scanner="catalog-a",
                openmetadata_database=Mock(return_value="warehouse"),
                openmetadata_database_service_type=Mock(return_value="Trino"),
            ),
        ),
        patch(
            "phlo_openmetadata.cli_openmetadata.sync_nessie_tables_to_openmetadata",
            return_value={"created": 2, "failed": 0},
        ) as sync_mock,
    ):
        result = runner.invoke(openmetadata, ["sync", "--no-dbt"])

    assert result.exit_code == 0
    sync_mock.assert_called_once()
    assert sync_mock.call_args.args[0] is scanner


def test_sync_uses_configured_catalog_scanner_name():
    """Sync command passes the configured capability name into resolution."""
    runner = CliRunner()
    client = Mock()
    client.health_check.return_value = True

    with (
        patch("phlo_openmetadata.cli_openmetadata.OpenMetadataClient", return_value=client),
        patch(
            "phlo_openmetadata.cli_openmetadata.get_settings",
            return_value=Mock(
                openmetadata_catalog_scanner="catalog-a",
                openmetadata_database=Mock(return_value="warehouse"),
                openmetadata_database_service_type=Mock(return_value="Trino"),
            ),
        ),
        patch(
            "phlo_openmetadata.cli_openmetadata.resolve_catalog_scanner",
            return_value=Mock(),
        ) as resolve_mock,
        patch(
            "phlo_openmetadata.cli_openmetadata.sync_nessie_tables_to_openmetadata",
            return_value={"created": 0, "failed": 0},
        ),
    ):
        result = runner.invoke(openmetadata, ["sync", "--no-dbt"])

    assert result.exit_code == 0
    resolve_mock.assert_called_once_with("catalog-a")


def test_sync_fails_cleanly_when_catalog_scanner_missing():
    """Sync command exits with a clear error when no scanner capability is available."""
    runner = CliRunner()
    client = Mock()
    client.health_check.return_value = True

    with (
        patch("phlo_openmetadata.cli_openmetadata.OpenMetadataClient", return_value=client),
        patch(
            "phlo_openmetadata.cli_openmetadata.get_settings",
            return_value=Mock(
                openmetadata_catalog_scanner=None,
                openmetadata_database=Mock(return_value="warehouse"),
                openmetadata_database_service_type=Mock(return_value="Trino"),
            ),
        ),
        patch(
            "phlo_openmetadata.cli_openmetadata.resolve_catalog_scanner",
            side_effect=RuntimeError("No catalogue scanner capability is available."),
        ),
    ):
        result = runner.invoke(openmetadata, ["sync", "--no-dbt"])

    assert result.exit_code == 1
    assert "No catalogue scanner capability is available." not in result.output
    assert "Error: OpenMetadata catalogue scanner is unavailable" in result.output
    assert "Scanner: None" in result.output
    assert "Run: phlo services status" in result.output


def test_health_fails_cleanly_when_database_name_cannot_be_resolved():
    """Health command exits with a clear error when no database source exists."""
    runner = CliRunner()

    with (
        patch(
            "phlo_openmetadata.cli_openmetadata.get_settings",
            return_value=Mock(
                openmetadata_database=Mock(
                    side_effect=RuntimeError("No query engine capability is available.")
                ),
                openmetadata_database_service_type=Mock(return_value="Trino"),
            ),
        ),
    ):
        result = runner.invoke(openmetadata, ["health"])

    assert result.exit_code == 1
    assert "No query engine capability is available." not in result.output
    assert "Error: OpenMetadata database is not configured" in result.output
    assert "Set OPENMETADATA_DATABASE_NAME" in result.output


def test_health_fails_cleanly_when_service_type_cannot_be_resolved():
    """Health command exits with a clear error when service type cannot be inferred."""
    runner = CliRunner()

    with (
        patch(
            "phlo_openmetadata.cli_openmetadata.get_settings",
            return_value=Mock(
                openmetadata_database=Mock(return_value="warehouse"),
                openmetadata_database_service_type=Mock(
                    side_effect=RuntimeError(
                        "Query engine capability 'duckdb' does not declare service_type metadata."
                    )
                ),
            ),
        ),
    ):
        result = runner.invoke(openmetadata, ["health"])

    assert result.exit_code == 1
    assert "does not declare service_type metadata" not in result.output
    assert "Error: OpenMetadata service type is not configured" in result.output
    assert "Set OPENMETADATA_SERVICE_TYPE" in result.output


def _health_settings() -> Mock:
    return Mock(
        openmetadata_database=Mock(return_value="iceberg"),
        openmetadata_database_service_type=Mock(return_value="Trino"),
        openmetadata_uri=Mock(return_value="http://openmetadata:8585/api"),
        openmetadata_username="admin",
        admin_password=Mock(return_value="Phlo1!generated"),
        openmetadata_verify_ssl=False,
        openmetadata_service_name="phlo",
    )


def test_health_signs_in_with_the_generated_admin_password():
    """Health uses the generated password and reports a reachable server."""
    client = Mock(health_check=Mock(return_value=True))
    with (
        patch("phlo_openmetadata.cli_openmetadata.get_settings", return_value=_health_settings()),
        patch("phlo_openmetadata.cli_openmetadata.OpenMetadataClient", return_value=client) as cls,
    ):
        result = CliRunner().invoke(openmetadata, ["health"])

    assert result.exit_code == 0
    assert "OpenMetadata answers" in result.output
    assert cls.call_args.kwargs["password"] == "Phlo1!generated"


def test_health_exits_1_when_the_server_is_unreachable():
    client = Mock(health_check=Mock(return_value=False))
    with (
        patch("phlo_openmetadata.cli_openmetadata.get_settings", return_value=_health_settings()),
        patch("phlo_openmetadata.cli_openmetadata.OpenMetadataClient", return_value=client),
    ):
        result = CliRunner().invoke(openmetadata, ["health"])

    assert result.exit_code == 1
    assert "OpenMetadata does not answer" in result.output
