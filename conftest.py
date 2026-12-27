"""
Pytest configuration and shared fixtures for Phlo tests.

This conftest.py imports fixtures from phlo_testing and makes them available
to all tests in the repository.
"""

import atexit
import contextlib
import importlib
import importlib.metadata
import importlib.util
import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import pytest

# Disable Telemetry aggressively at system level before any imports
# Note: Lowercase 'false' is safer for TOML-based config parsers in dlt
os.environ["DLT__RUNTIME__DLTHUB_TELEMETRY"] = "false"
os.environ["DLT__RUNTIME__DLTHUB_TELEMETRY_ENDPOINT"] = "http://localhost/donotcall"
os.environ["DLT_TELEMETRY_DISABLED"] = "1"
os.environ["DAGSTER_TELEMETRY_ENABLED"] = "False"
os.environ["DAGSTER_DISABLE_TELEMETRY"] = "True"
os.environ["DO_NOT_TRACK"] = "1"  # General standard
# Importing Airflow (phlo-airflow's tests, or dlt's Airflow secrets provider)
# otherwise configures Airflow's logging, replacing phlo's for later tests.
os.environ["_AIRFLOW__AS_LIBRARY"] = "1"

# `phlo services init` encrypts secrets with the age key it finds or creates in
# the user's sops key file. Tests get a throwaway key file so they never read
# or append to the developer's real one.
os.environ.pop("SOPS_AGE_KEY", None)
_TEST_AGE_DIR = Path(tempfile.mkdtemp(prefix="phlo-test-age-"))
atexit.register(shutil.rmtree, _TEST_AGE_DIR, ignore_errors=True)
os.environ["SOPS_AGE_KEY_FILE"] = str(_TEST_AGE_DIR / "keys.txt")

logger = logging.getLogger(__name__)

# Add src to path for imports
src_path = Path(__file__).parent / "src"
if str(src_path) not in sys.path:
    sys.path.insert(0, str(src_path))

# Add workspace package sources for local test runs (monorepo layout)
packages_dir = Path(__file__).parent / "packages"
if packages_dir.exists():
    for package_src in packages_dir.glob("*/src"):
        if str(package_src) not in sys.path:
            sys.path.insert(0, str(package_src))

_PHLO_TESTING_FIXTURE_MODULES = (
    "dagster",
    "dagster_graphql",
    "duckdb",
    "pandas",
)

# Load the shared fixture modules only when their heavy dependencies are
# installed; otherwise collection would fail on environments that have only
# the core package.
pytest_plugins = (
    ("phlo_testing.fixtures",)
    if all(
        importlib.util.find_spec(module_name) is not None
        for module_name in _PHLO_TESTING_FIXTURE_MODULES
    )
    else ()
)


def _register_workspace_plugins() -> None:
    # Best effort: workspaces without the phlo_dlt package installed must
    # still be able to collect and run the rest of the suite.
    try:
        from phlo_dlt.plugin import DltAssetProvider

        from phlo.plugins.discovery import get_global_registry
    except Exception:
        return

    registry = get_global_registry()
    try:
        registry.register("asset_provider", DltAssetProvider(), replace=True)
    except ValueError as exc:
        logger.debug(
            "Failed to register DltAssetProvider for workspace tests",
            exc_info=exc,
        )
        return


_register_workspace_plugins()

# The release harness tests run with only pytest installed.
if importlib.util.find_spec("hypothesis") is not None:
    from hypothesis import settings

    # The same examples on every run, so that a pull request fails only for its own change.
    # A slow runner must not fail a test, so no example has a deadline.
    settings.register_profile("phlo", derandomize=True, deadline=None, database=None)
    # Nightly looks for new examples: --hypothesis-profile=explore
    settings.register_profile("explore", max_examples=1000, derandomize=False, deadline=None)
    settings.load_profile("phlo")

# Import fixtures from phlo_testing - these are auto-discovered by pytest


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """Skip tests/integration before importing heavy service deps when integration tests are excluded."""
    markexpr = (getattr(config.option, "markexpr", "") or "").strip()
    if (
        collection_path.is_dir()
        and collection_path.name == "integration"
        and "not integration" in markexpr
        and "or " not in markexpr
    ):
        return True
    return None


def pytest_collection_modifyitems(items):
    """Service integration directories must not leak into the default unit lane."""
    missing = [
        item.nodeid
        for item in items
        if "integration" in item.path.parts and not item.get_closest_marker("integration")
    ]
    if missing:
        raise pytest.UsageError(
            "Integration paths require the integration marker:\n" + "\n".join(missing)
        )


@pytest.fixture(autouse=True)
def restore_color_environment():
    """``--no-color`` writes NO_COLOR for child tools; keep it inside the test that passed it."""
    saved = {name: os.environ.get(name) for name in ("NO_COLOR", "CLICOLOR")}
    yield
    for name, value in saved.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


@pytest.fixture(autouse=True)
def reset_discovery_caches():
    """Keep mocked entry points and manifest inputs isolated between tests."""
    discovery = sys.modules.get("phlo.plugins.discovery")
    if discovery is not None:
        discovery.refresh()
    metadata_schema = sys.modules.get("phlo.metadata_schema.ledger")
    if metadata_schema is not None:
        # Each test is its own process as far as schema checks go.
        metadata_schema.reset_ensured_cache()
    yield
    discovery = sys.modules.get("phlo.plugins.discovery")
    if discovery is not None:
        discovery.refresh()


@pytest.fixture(autouse=True)
def restore_capabilities():
    """Put back the capabilities that were registered before the test.

    A test's project can offer others, such as another orchestrator. The next test would
    keep those, because discovery does not look again while any are registered.
    """
    module = sys.modules.get("phlo.capabilities.registry")
    if module is None:
        yield
        return
    specs = module._GLOBAL_REGISTRY._live
    saved = {name: dict(family._items) for name, family in specs.families.items()}
    revision = specs.revision
    yield
    if module._GLOBAL_REGISTRY._live is not specs or specs.revision != revision:
        for name, items in saved.items():
            specs.families[name]._items = items
        specs.revision = revision
        module._GLOBAL_REGISTRY._live = specs


@pytest.fixture(autouse=True)
def close_test_sqlite_connections(monkeypatch):
    """Close the SQLite connections each test opens through run-evidence stores and catalogs.

    Python 3.13 reports unclosed SQLite connections as ResourceWarning, which the
    pytest configuration turns into errors. Tracking construction covers stores
    created indirectly by hooks and catalogs created inside fixtures.
    """
    opened = []
    for module_name, class_name, release in (
        ("phlo.run_evidence.store", "SQLiteRunEvidenceStore", lambda store: store.close()),
        ("pyiceberg.catalog.sql", "SqlCatalog", lambda catalog: catalog.engine.dispose()),
    ):
        # Lightweight lanes (for example the Windows contract tests) omit pyiceberg.
        try:
            cls = getattr(importlib.import_module(module_name), class_name)
        except ImportError:
            continue
        original_init = cls.__init__

        def tracking_init(self, *args, _init=original_init, _release=release, **kwargs):
            _init(self, *args, **kwargs)
            opened.append((self, _release))

        monkeypatch.setattr(cls, "__init__", tracking_init)
    yield
    for resource, release in opened:
        release(resource)


def _minio_container_endpoint(minio_service) -> str:
    """Return the HTTP endpoint for the current testcontainers MinIO API."""
    if hasattr(minio_service, "get_url"):
        return minio_service.get_url()
    if hasattr(minio_service, "get_config"):
        endpoint = (minio_service.get_config() or {}).get("endpoint")
        if isinstance(endpoint, str) and endpoint:
            return (
                endpoint if endpoint.startswith(("http://", "https://")) else f"http://{endpoint}"
            )
    host = minio_service.get_container_host_ip()
    port = minio_service.get_exposed_port(getattr(minio_service, "port_to_expose", 9000))
    return f"http://{host}:{port}"


@pytest.fixture
def configured_minio_object_store(minio_service, monkeypatch):
    """Register MinIO's object-store capability for tests that need S3 metadata."""
    if not minio_service:
        return None

    endpoint = _minio_container_endpoint(minio_service)
    parsed_endpoint = urlparse(endpoint)
    endpoint_host = parsed_endpoint.hostname or "127.0.0.1"
    endpoint_port = parsed_endpoint.port or 80

    monkeypatch.setenv("MINIO_HOST", endpoint_host)
    monkeypatch.setenv("MINIO_API_PORT", str(endpoint_port))
    monkeypatch.setenv("MINIO_ROOT_USER", minio_service.access_key)
    monkeypatch.setenv("MINIO_ROOT_PASSWORD", minio_service.secret_key)

    from phlo_minio.plugin import MinioResourceProvider
    from phlo_minio.settings import get_settings as get_minio_settings

    from phlo.capabilities import register_capability, resolve_capability

    get_minio_settings.cache_clear()
    register_capability("object_store", MinioResourceProvider().get_object_stores()[0])
    return resolve_capability("object_store", "minio")


def _phlo_installed() -> bool:
    """Whether the phlo distribution is installed (not just on the path)."""
    try:
        importlib.metadata.distribution("phlo")
    except importlib.metadata.PackageNotFoundError:
        return False
    return True


@pytest.fixture(autouse=True)
def reset_test_env(monkeypatch):
    """Reset environment variables before each test."""
    monkeypatch.setenv("PHLO_ENV", "test")
    monkeypatch.setenv("PHLO_LOG_LEVEL", "DEBUG")
    # Provider mutation unit tests need isolated governance settings, not a
    # connection to the production-default PostgreSQL settings store.
    monkeypatch.setenv("PHLO_OBSERVATORY_SETTINGS_BACKEND", "memory")
    settings = sys.modules.get("phlo.plugins.observatory_settings")
    if settings is not None:
        settings._reset_memory_service()
    # Tests run as on the host: service names that do not resolve fall back
    # to localhost there, even when the suite itself runs in a container.
    # The release harness tests run in a venv with only pytest (as an
    # operator's machine would), where phlo is not installed and nothing
    # resolves service hosts, so there is nothing to patch.
    if _phlo_installed():
        from phlo.config import network

        monkeypatch.setattr(network, "inside_container", lambda: False)
    # Disable DLT telemetry
    monkeypatch.setenv("DLT__RUNTIME__DLTHUB_TELEMETRY", "False")
    monkeypatch.setenv("DLT_TELEMETRY_DISABLED", "1")

    # Disable Dagster telemetry
    monkeypatch.setenv("DAGSTER_TELEMETRY_ENABLED", "False")
    monkeypatch.setenv("DAGSTER_DISABLE_TELEMETRY", "True")  # Older variants


@pytest.fixture(autouse=True)
def mock_dns(monkeypatch):
    """
    Mock DNS resolver to block external calls and force localhost for telemetry.
    This prevents 'NameResolutionError' in restricted environments.
    """
    import socket

    real_getaddrinfo = socket.getaddrinfo

    def _host_text(host) -> str:
        if isinstance(host, bytes):
            return host.decode("ascii", "ignore").lower()
        return str(host).lower()

    def side_effect(host, port, family=0, type=0, proto=0, flags=0):
        text = _host_text(host)
        # Allow local
        if text in ("localhost", "127.0.0.1", "::1"):
            return real_getaddrinfo(host, port, family, type, proto, flags)

        # Block telemetry domains by routing to localhost (fails fast)
        if any(x in text for x in ("scalevector", "dlthub", "dagster", "segment")):
            return real_getaddrinfo("127.0.0.1", port, family, type, proto, flags)

        # Fall back for internal service aliases commonly used in compose configs.
        # This removes hidden dependence on local DNS entries during host-side tests.
        try:
            return real_getaddrinfo(host, port, family, type, proto, flags)
        except socket.gaierror:
            if text in {"minio", "nessie"}:
                return real_getaddrinfo("127.0.0.1", port, family, type, proto, flags)
            raise

    monkeypatch.setattr(socket, "getaddrinfo", side_effect)


@pytest.fixture
def project_root() -> Path:
    """Return path to project root."""
    return Path(__file__).parent


@pytest.fixture(scope="session")
def minio_service():
    """Spin up a MinIO container for integration tests."""
    try:
        import docker
        from testcontainers.community.minio import MinioContainer

        # Try to verify docker access early
        client = docker.from_env()
        client.ping()
    except (ImportError, Exception):
        # Fallback to None if Docker is unavailable (very common in CI/Sandbox)
        yield None
        return

    try:
        # The bitnami image runs unprivileged and keeps its writable data dir
        # under /bitnami/minio/data; root credentials use the MINIO_ROOT_* names.
        container = (
            MinioContainer(
                "bitnamilegacy/minio:2025.7.23-debian-12-r5"
                "@sha256:6dabb4a2088c9a79908de3bc05f4586c23ad2182c8908e7e3acbf61c1467fb20"
            )
            .with_env("MINIO_ROOT_USER", "minioadmin")
            .with_env("MINIO_ROOT_PASSWORD", "minioadmin")
            .with_command("server /bitnami/minio/data --address :9000")
        )
        with container as minio:
            yield minio
    # A container that fails to start degrades to None exactly like the
    # no-Docker path, so integration tests fall back to the local filesystem.
    except Exception:
        yield None


@pytest.fixture
def iceberg_catalog(configured_minio_object_store, tmp_path):
    """
    Return a PyIceberg catalog.
    If minio_service is available, uses MinIO (S3).
    Otherwise, uses local filesystem.
    """
    from pyiceberg.catalog import load_catalog

    catalog_config = {
        "type": "sql",
        "uri": f"sqlite:///{tmp_path}/catalog.db",
    }

    if configured_minio_object_store:
        provider = configured_minio_object_store.provider
        config = provider.to_sling_connection()
        warehouse_path = "s3://warehouse"
        catalog_config.update(
            {
                "warehouse": warehouse_path,
                "s3.endpoint": config["endpoint"],
                "s3.access-key-id": config["access_key_id"],
                "s3.secret-access-key": config["secret_access_key"],
                "s3.region": config["region"],
                "py-io-impl": "pyiceberg.io.fsspec.FsspecFileIO",
            }
        )
    else:
        # Local fallback
        warehouse_path = f"file://{tmp_path}/warehouse"
        catalog_config.update(
            {
                "warehouse": warehouse_path,
            }
        )

    catalog = load_catalog("default", **catalog_config)

    # Init warehouse
    if configured_minio_object_store:
        import s3fs

        provider = configured_minio_object_store.provider
        config = provider.to_sling_connection()

        fs = s3fs.S3FileSystem(
            endpoint_url=config["endpoint"],
            key=config["access_key_id"],
            secret=config["secret_access_key"],
            client_kwargs={"region_name": config["region"]},
        )
        with contextlib.suppress(FileExistsError):
            fs.mkdir("warehouse")
    else:
        (tmp_path / "warehouse").mkdir(exist_ok=True)

    return catalog
