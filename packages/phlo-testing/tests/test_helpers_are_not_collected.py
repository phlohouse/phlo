"""A project test that imports a helper runs only its own tests."""

import subprocess
import sys


def test_imported_helpers_are_not_collected_as_tests(tmp_path) -> None:
    (tmp_path / "test_asset.py").write_text(
        "from phlo_testing import (\n"
        "    TestAssetExecutor, test_asset_execution, test_asset_with_catalog,\n"
        "    test_asset_with_trino,\n"
        ")\n\n"
        "def test_asset_can_run():\n"
        "    result = test_asset_execution(lambda partition_date: [{'day': partition_date}], partition='2025-01-15')\n"
        "    assert result.success\n"
    )

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", str(tmp_path)],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=False,
    )

    assert "1 passed" in result.stdout, result.stdout
    assert "warning" not in result.stdout, result.stdout
