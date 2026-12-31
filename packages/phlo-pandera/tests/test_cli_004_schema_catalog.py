"""
Tests for spec 004: Schema & Catalogue Management CLI commands.

Tests cover:
- phlo schema commands (list, show, diff, validate)
- phlo tables commands (list, inspect, history)
- phlo branch commands (list, create, delete, merge, diff)
"""

import importlib
import json
import re
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner
from phlo.cli.main import cli

from phlo_pandera.cli_schema_utils import classify_schema_change, discover_pandera_schemas
from phlo_pandera.plugin import PanderaSchemaDiscoveryProvider

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
SCHEMA_ENV = {"PHLO_SCHEMA_SEARCH_PATHS": str(FIXTURES_DIR)}


class TestSchemaCommands:
    """Test phlo schema commands."""

    def test_schema_list(self):
        """Test phlo schema list command."""
        runner = CliRunner()
        result = runner.invoke(cli, ["schema", "list"], env=SCHEMA_ENV)

        assert result.exit_code == 0
        assert "RawGlucoseEntries" in result.output
        assert "FactGlucoseReadings" in result.output
        assert "Schema               Columns  Module" in result.output

    def test_schema_list_domain_filter(self):
        """A domain filter must exclude schemas from other domains."""
        runner = CliRunner()
        matching = runner.invoke(cli, ["schema", "list", "--domain", "glucose"], env=SCHEMA_ENV)
        unknown = runner.invoke(
            cli, ["schema", "list", "--domain", "does-not-exist"], env=SCHEMA_ENV
        )

        assert matching.exit_code == 0
        assert "RawGlucoseEntries" in matching.output
        # If the filter were ignored, the unknown domain would list every schema.
        assert "RawGlucoseEntries" not in unknown.output

    def test_schema_list_json_format(self):
        """Test phlo schema list with JSON output."""
        runner = CliRunner()
        result = runner.invoke(cli, ["schema", "list", "--json"], env=SCHEMA_ENV)

        assert result.exit_code == 0
        data = json.loads(result.output)["data"]
        assert isinstance(data, dict)
        assert "RawGlucoseEntries" in data

    def test_schema_show(self):
        """Test phlo schema inspect command."""
        runner = CliRunner()
        result = runner.invoke(cli, ["schema", "inspect", "RawGlucoseEntries"], env=SCHEMA_ENV)

        assert result.exit_code == 0
        assert "RawGlucoseEntries" in result.output
        assert "_id" in result.output
        assert "sgv" in result.output
        assert "Column  Type  Required" in result.output

    def test_schema_show_not_found(self):
        """Test phlo schema inspect with invalid schema."""
        runner = CliRunner()
        result = runner.invoke(cli, ["schema", "inspect", "NonExistentSchema"], env=SCHEMA_ENV)

        assert result.exit_code == 1
        assert "not found" in result.output.lower()

    def test_schema_show_iceberg(self):
        """Test phlo schema inspect with Iceberg output."""
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["schema", "inspect", "RawGlucoseEntries", "--iceberg"],
            env=SCHEMA_ENV,
        )

        assert result.exit_code == 0
        assert "As an Iceberg schema" in result.output

    @staticmethod
    def _write_old_schema(tmp_path: Path) -> Path:
        """Write a previous-generation glucose fixture for diff comparisons."""
        current = (FIXTURES_DIR / "schemas" / "glucose.py").read_text()
        old = current.replace("    date: int = Field(ge=0)\n", "")
        old_path = tmp_path / "glucose_previous.py"
        old_path.write_text(old)
        return old_path

    def test_schema_diff(self, tmp_path: Path):
        """Test phlo schema diff command against an explicit old schema file."""
        runner = CliRunner()
        result = runner.invoke(
            cli,
            [
                "schema",
                "diff",
                "RawGlucoseEntries",
                "--old",
                str(self._write_old_schema(tmp_path)),
            ],
            env=SCHEMA_ENV,
        )

        assert result.exit_code == 0
        assert "RawGlucoseEntries  BREAKING" in result.output

    def test_schema_diff_json(self, tmp_path: Path):
        """Test phlo schema diff with JSON output."""
        runner = CliRunner()
        result = runner.invoke(
            cli,
            [
                "schema",
                "diff",
                "RawGlucoseEntries",
                "--old",
                str(self._write_old_schema(tmp_path)),
                "--json",
            ],
            env=SCHEMA_ENV,
        )

        assert result.exit_code == 0
        data = json.loads(result.output)["data"]
        assert "classification" in data
        assert "details" in data

    def test_schema_diff_with_old_file(self, tmp_path):
        """Test phlo schema diff against an explicit old schema file."""
        old_schema_file = tmp_path / "glucose_previous.py"
        old_schema_file.write_text(
            """
from pandera.pandas import Field
from phlo_pandera.schemas import PhloSchema


class RawGlucoseEntries(PhloSchema):
    _id: str = Field(unique=True)
    sgv: int = Field(ge=0)
"""
        )

        runner = CliRunner()
        result = runner.invoke(
            cli,
            [
                "schema",
                "diff",
                "RawGlucoseEntries",
                "--old",
                str(old_schema_file),
                "--json",
            ],
            env=SCHEMA_ENV,
        )

        assert result.exit_code == 0
        data = json.loads(result.output)["data"]
        assert data["old_schema"] == {"_id": "str", "sgv": "int"}
        assert "Added columns: date" in data["details"]

    def test_schema_diff_generated_series_schema_exact_copy_is_safe(self, tmp_path):
        """Diffs generated Series annotations without runtime string false positives."""
        pipelines = tmp_path / "domains"
        schemas_dir = pipelines / "schemas"
        schemas_dir.mkdir(parents=True)
        (pipelines / "__init__.py").write_text("")
        (schemas_dir / "__init__.py").write_text("")
        schema_file = schemas_dir / "weather.py"
        schema_file.write_text(
            """
from datetime import datetime

import pandera as pa
from pandera.typing import Series
from phlo_pandera.schemas import PhloSchema


class RawObservations(PhloSchema):
    id: Series[int] = pa.Field(description="Unique key", nullable=False)
    observed_at: Series[datetime] = pa.Field(nullable=True)
"""
        )
        old_schema_file = tmp_path / "weather_previous.py"
        old_schema_file.write_text(schema_file.read_text())

        runner = CliRunner()
        result = runner.invoke(
            cli,
            [
                "schema",
                "diff",
                "RawObservations",
                "--old",
                str(old_schema_file),
                "--json",
            ],
            env={"PHLO_SCHEMA_SEARCH_PATHS": str(pipelines)},
        )

        assert result.exit_code == 0, result.output
        data = json.loads(result.output)["data"]
        assert data["classification"] == "SAFE"
        assert data["details"] == ["No changes detected"]
        assert data["old_schema"] == data["new_schema"]

    def test_schema_validate(self):
        """Test phlo schema validate command."""
        runner = CliRunner()

        # Use actual schema file that exists
        schema_file = str(FIXTURES_DIR / "schemas" / "glucose.py")
        result = runner.invoke(cli, ["schema", "validate", schema_file], env=SCHEMA_ENV)

        assert result.exit_code == 0, result.output
        assert "are valid" in result.output
        assert "RawGlucoseEntries" in result.output
        assert "PhloSchema" not in result.output
        assert "The 2 schemas are valid" in result.output
        assert "suggestions above" in result.output

    def test_schema_validate_not_found(self):
        """Test phlo schema validate with nonexistent file."""
        runner = CliRunner()
        result = runner.invoke(cli, ["schema", "validate", "nonexistent.py"])

        assert result.exit_code == 1
        assert "not found" in result.output.lower()


class TestDiscoverPanderaSchemas:
    """Test schema discovery utility."""

    def test_discover_schemas(self):
        """Test discovering Pandera schemas."""
        schemas = discover_pandera_schemas(search_paths=[SCHEMA_ENV["PHLO_SCHEMA_SEARCH_PATHS"]])

        assert isinstance(schemas, dict)
        assert len(schemas) > 0
        assert "RawGlucoseEntries" in schemas

    def test_discovered_schema_is_class(self):
        """Test that discovered schemas are classes."""
        schemas = discover_pandera_schemas(search_paths=[SCHEMA_ENV["PHLO_SCHEMA_SEARCH_PATHS"]])

        for name, schema_cls in schemas.items():
            assert isinstance(name, str)
            assert isinstance(schema_cls, type)

    def test_schema_has_annotations(self):
        """Test that schemas have field annotations."""
        schemas = discover_pandera_schemas(search_paths=[SCHEMA_ENV["PHLO_SCHEMA_SEARCH_PATHS"]])

        raw_glucose = schemas.get("RawGlucoseEntries")
        assert raw_glucose is not None
        assert hasattr(raw_glucose, "__annotations__")
        assert len(raw_glucose.__annotations__) > 0

    def test_discovery_imports_pipelines_from_project_root(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        """Discovers generated project schemas even when cwd is not already importable."""
        pipelines = tmp_path / "domains"
        schemas_dir = pipelines / "schemas"
        schemas_dir.mkdir(parents=True)
        (pipelines / "__init__.py").write_text("")
        (schemas_dir / "__init__.py").write_text("")
        (schemas_dir / "commerce.py").write_text(
            "from phlo_pandera.schemas import PhloSchema\n\n"
            "class RawProducts(PhloSchema):\n"
            "    id: int\n"
        )
        monkeypatch.chdir(tmp_path.parent)

        schemas = discover_pandera_schemas(search_paths=[str(pipelines)])

        assert "RawProducts" in schemas

    @pytest.mark.parametrize("layout", ["pipelines", "standalone.schemas"])
    def test_cli_and_provider_discover_each_schema_once(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layout: str
    ):
        """Both entry points execute once and expose only locally defined schemas."""
        root = tmp_path / layout
        schemas_dir = root / "schemas"
        schemas_dir.mkdir(parents=True)
        executions = tmp_path / "executions.txt"
        schema_file = schemas_dir / "orders.py"
        schema_file.write_text(
            "from pathlib import Path\n"
            "from phlo_pandera.schemas import PhloSchema\n"
            "from pandera.pandas import DataFrameModel\n"
            f"with Path({str(executions)!r}).open('a') as marker:\n"
            "    marker.write('loaded\\n')\n"
            "class Orders(PhloSchema):\n"
            "    order_id: int\n"
        )
        monkeypatch.setenv("PHLO_SCHEMA_SEARCH_PATHS", str(root))
        monkeypatch.chdir(tmp_path.parent)
        before_path = list(sys.path)

        listed = CliRunner().invoke(cli, ["schema", "list", "--json"])

        assert listed.exit_code == 0, listed.output
        assert set(json.loads(listed.output)["data"]) == {"Orders"}
        assert executions.read_text().splitlines() == ["loaded"]

        discovered = PanderaSchemaDiscoveryProvider().discover_schemas()

        assert (set(discovered), executions.read_text().splitlines()) == (
            {"Orders"},
            ["loaded", "loaded"],
        )
        assert discovered["Orders"].__phlo_schema_source_path__ == str(schema_file.resolve())
        assert set(discovered["Orders"].to_schema().columns) == {"order_id"}
        assert discovered["Orders"].__module__ not in sys.modules
        assert sys.path == before_path

    @pytest.mark.parametrize("root_already_present", [False, True])
    @pytest.mark.parametrize("redirect_package", [False, True])
    def test_discovery_uses_selected_root_and_verified_provenance(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        root_already_present: bool,
        redirect_package: bool,
    ):
        """Select configured code even behind an installed copy, rejecting redirected origins."""
        installed = tmp_path / "installed"
        configured = tmp_path / "configured"
        for parent, column in ((installed, "wrong_installed"), (configured, "selected_id")):
            package = parent / "review_project"
            schemas = package / "schemas"
            schemas.mkdir(parents=True)
            (package / "__init__.py").write_text("")
            (schemas / "__init__.py").write_text("")
            (schemas / "orders.py").write_text(
                "from phlo_pandera.schemas import PhloSchema\n"
                f"class Orders(PhloSchema):\n    {column}: int\n"
            )
        root = configured / "review_project"
        if redirect_package:
            (root / "__init__.py").write_text(
                f"__path__ = [{str(installed / 'review_project')!r}]\n"
            )
        search_path = [str(installed)]
        if root_already_present:
            search_path.extend([str(configured), str(configured)])
        monkeypatch.setattr(sys, "path", search_path + sys.path)
        monkeypatch.setenv("PHLO_SCHEMA_SEARCH_PATHS", str(root))
        before_path = list(sys.path)

        direct = discover_pandera_schemas([str(root)])
        provided = PanderaSchemaDiscoveryProvider().discover_schemas()

        for discovered in (direct, provided):
            if redirect_package:
                assert discovered == {}
            else:
                assert set(discovered) == {"Orders"}
                assert set(discovered["Orders"].to_schema().columns) == {"selected_id"}
                assert discovered["Orders"].__phlo_schema_source_path__ == str(
                    root / "schemas" / "orders.py"
                )
        assert sys.path == before_path

    @pytest.mark.parametrize("dependent", ["A", "B"])
    def test_discovery_shares_imported_schema_identity_within_each_session(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dependent: str
    ):
        """Importing another schema must not cause a second execution or class identity."""
        root = tmp_path / "linked_schemas"
        schemas_dir = root / "schemas"
        schemas_dir.mkdir(parents=True)
        (root / "__init__.py").write_text("")
        (schemas_dir / "__init__.py").write_text("")
        executions = tmp_path / "executions.txt"
        base = "B" if dependent == "A" else "A"
        sources = {
            dependent.lower(): f"from .{base.lower()} import {base}\n"
            f"class {dependent}({base}):\n    detail: str\n",
            base.lower(): "from phlo_pandera.schemas import PhloSchema\n"
            f"class {base}(PhloSchema):\n    id: int\n",
        }
        for name, source in sources.items():
            (schemas_dir / f"{name}.py").write_text(
                "from pathlib import Path\n"
                f"with Path({str(executions)!r}).open('a') as marker:\n"
                f"    marker.write('{name}\\n')\n" + source
            )
        monkeypatch.setenv("PHLO_SCHEMA_SEARCH_PATHS", str(root))
        provider = PanderaSchemaDiscoveryProvider()

        for session in range(1, 3):
            discovered = provider.discover_schemas()

            assert set(discovered) == {"A", "B"}
            assert discovered[dependent].__bases__ == (discovered[base],)
            assert issubclass(discovered[dependent], discovered[base])
            assert sorted(executions.read_text().splitlines()) == ["a"] * session + ["b"] * session
            for name in ("A", "B"):
                assert discovered[name].__phlo_schema_source_path__ == str(
                    schemas_dir / f"{name.lower()}.py"
                )

    def test_discovery_preserves_relative_imports_refresh_and_process_imports(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        """Search paths select fresh project code without replacing existing imports."""
        installed = tmp_path / "installed"
        original_package = installed / "schema_project"
        original_package.mkdir(parents=True)
        (original_package / "__init__.py").write_text("")
        (original_package / "schemas").mkdir()
        (original_package / "schemas" / "__init__.py").write_text("")
        (original_package / "schemas" / "orders.py").write_text("installed = True\n")
        (original_package / "base.py").write_text(
            "from phlo_pandera.schemas import PhloSchema as Base\n"
            "class PhloSchema(Base):\n    installed_only: str\n"
        )
        monkeypatch.syspath_prepend(str(installed))
        original = importlib.import_module("schema_project")
        importlib.import_module("schema_project.schemas.orders")
        importlib.import_module("schema_project.base")
        try:
            root = tmp_path / "configured" / "schema_project"
            schemas_dir = root / "schemas"
            schemas_dir.mkdir(parents=True)
            (root / "__init__.py").write_text("")
            (schemas_dir / "__init__.py").write_text("")
            (root / "base.py").write_text("from phlo_pandera.schemas import PhloSchema\n")
            schema_file = schemas_dir / "orders.py"
            schema_file.write_text(
                "from ..base import PhloSchema\nclass Orders(PhloSchema):\n    order_id: int\n"
            )
            monkeypatch.setenv("PHLO_SCHEMA_SEARCH_PATHS", str(root))
            monkeypatch.chdir(tmp_path.parent)
            before_path = list(sys.path)
            before_modules = {
                name: module
                for name, module in sys.modules.items()
                if name == "schema_project" or name.startswith("schema_project.")
            }
            provider = PanderaSchemaDiscoveryProvider()

            first = provider.discover_schemas()
            assert set(first) == {"Orders"}
            assert set(first["Orders"].to_schema().columns) == {"order_id"}
            schema_file.write_text(
                "from ..base import PhloSchema\n"
                "class Orders(PhloSchema):\n"
                "    refreshed_order_id: str\n"
            )
            refreshed = provider.discover_schemas()

            assert set(refreshed) == {"Orders"}
            assert set(refreshed["Orders"].to_schema().columns) == {"refreshed_order_id"}
            assert refreshed["Orders"].__phlo_schema_source_path__ == str(schema_file.resolve())
            assert sys.path == before_path
            assert sys.modules["schema_project"] is original
            assert {
                name: module
                for name, module in sys.modules.items()
                if name == "schema_project" or name.startswith("schema_project.")
            } == before_modules
        finally:
            for name in list(sys.modules):
                if name == "schema_project" or name.startswith("schema_project."):
                    sys.modules.pop(name, None)


class TestClassifySchemaChange:
    """Test schema change classification."""

    def test_safe_change_added_column(self):
        """Test that adding a nullable column is classified as SAFE."""
        old_schema = {"id": "int", "name": "str"}
        new_schema = {"id": "int", "name": "str", "description": "str"}

        classification, details = classify_schema_change(old_schema, new_schema)

        assert classification == "SAFE"
        assert "Added columns" in " ".join(details)

    def test_breaking_change_removed_column(self):
        """Test that removing a column is classified as BREAKING."""
        old_schema = {"id": "int", "name": "str"}
        new_schema = {"id": "int"}

        classification, details = classify_schema_change(old_schema, new_schema)

        assert classification == "BREAKING"
        assert "Removed columns" in " ".join(details)

    def test_breaking_change_type_change(self):
        """Test that changing column type is classified as BREAKING."""
        old_schema = {"id": "int", "name": "str"}
        new_schema = {"id": "str", "name": "str"}

        classification, details = classify_schema_change(old_schema, new_schema)

        assert classification == "BREAKING"
        assert any("Type changes" in detail for detail in details)

    def test_nulls_decide_whether_a_change_breaks(self):
        """A column may start to allow nulls, not stop; and a new one must allow them."""
        ids = {"id": "int"}
        both = {"id": "int", "name": "str"}

        assert classify_schema_change(ids, ids, old_nullable=["id"], new_nullable=[]) == (
            "BREAKING",
            ["No longer accepts nulls: id"],
        )
        assert classify_schema_change(ids, ids, new_nullable=["id"])[0] == "SAFE"
        assert classify_schema_change(ids, both, new_nullable=[])[0] == "BREAKING"
        assert classify_schema_change(ids, both, new_nullable=["name"])[0] == "SAFE"

    def test_no_change(self):
        """Test classification when schemas are identical."""
        schema = {"id": "int", "name": "str"}

        classification, details = classify_schema_change(schema, schema)

        assert classification == "SAFE"
        assert "No changes" in " ".join(details)


SHOP_SCHEMA = """
from datetime import datetime

from pandera.pandas import Field

from phlo_pandera.schemas import PhloSchema


class ShopOrders(PhloSchema):
    order_id: int = Field(ge=1, description="Number on the receipt")
    note: str | None = Field(nullable=True)
    bought_at: datetime
"""


@pytest.fixture
def shop(tmp_path: Path) -> dict[str, str]:
    folder = tmp_path / "schemas"
    folder.mkdir()
    (folder / "shop_orders.py").write_text(SHOP_SCHEMA)
    return {"PHLO_SCHEMA_SEARCH_PATHS": str(tmp_path)}


def test_schema_inspect_says_what_the_schema_says(shop) -> None:
    result = CliRunner().invoke(cli, ["schema", "inspect", "ShopOrders", "--json"], env=shop)

    assert result.exit_code == 0, result.output
    fields = {field["name"]: field for field in json.loads(result.output)["data"]["fields"]}
    assert fields["order_id"]["description"] == "Number on the receipt"
    assert fields["order_id"]["constraints"] == ["greater_than_or_equal_to(1)"]
    assert (fields["order_id"]["nullable"], fields["note"]["nullable"]) == (False, True)


def test_schema_inspect_iceberg_has_the_types_phlo_creates(shop) -> None:
    result = CliRunner().invoke(cli, ["schema", "inspect", "ShopOrders", "--iceberg"], env=shop)

    shown = " ".join(re.sub(r"[^\w:]", " ", result.output).split())
    shown = re.sub(r" \d+ ", " ", shown.partition("As an Iceberg schema")[2])
    assert "order_id: type: long required: true" in shown
    assert "note: type: string required: false" in shown
    assert "bought_at: type: timestamptz required: true" in shown


def test_schema_diff_sees_a_column_that_stops_taking_nulls(shop, tmp_path: Path) -> None:
    old = tmp_path / "old.py"
    old.write_text(SHOP_SCHEMA.replace("bought_at: datetime", "bought_at: datetime | None"))

    result = CliRunner().invoke(
        cli, ["schema", "diff", "ShopOrders", "--old", str(old), "--json"], env=shop
    )

    data = json.loads(result.output)["data"]
    assert data["classification"] == "BREAKING"
    assert data["details"] == ["No longer accepts nulls: bought_at"]


def test_schema_diff_says_why_it_cannot_read_the_old_schema(shop) -> None:
    result = CliRunner().invoke(cli, ["schema", "diff", "ShopOrders", "--old", "nope"], env=shop)

    assert result.exit_code != 0
    assert "Reason:" in result.output


def test_the_iceberg_type_of_a_decimal() -> None:
    from decimal import Decimal

    import pandera.pandas as pa

    from phlo_pandera.cli_schema import _pandera_to_iceberg_example

    class Prices(pa.DataFrameModel):
        price: Decimal

    assert "type: decimal(38,9)" in _pandera_to_iceberg_example(Prices)


def test_schema_diff_knows_a_column_by_its_alias(shop, tmp_path: Path) -> None:
    old = tmp_path / "old.py"
    renamed = 'when: datetime = Field(alias="bought_at")'
    old.write_text(SHOP_SCHEMA.replace("bought_at: datetime", renamed))

    result = CliRunner().invoke(
        cli, ["schema", "diff", "ShopOrders", "--old", str(old), "--json"], env=shop
    )

    assert json.loads(result.output)["data"]["details"] == ["No changes detected"]
