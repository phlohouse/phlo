"""
Pytest configuration and shared fixtures for phlo tests.

This conftest.py imports fixtures from phlo_testing and makes them available
to all tests in the repository.
"""

import atexit
import contextlib
import dataclasses
import functools
import importlib
import importlib.abc
import importlib.machinery
import importlib.metadata
import importlib.util
import logging
import os
import shutil
import signal
import sys
import tempfile
import threading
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
    # Skip the eager phlo_dlt import (~285ms) when entry points already expose it.
    try:
        if any(
            ep.name == "dlt" for ep in importlib.metadata.entry_points(group="phlo.plugins.assets")
        ):
            return
    except Exception:
        pass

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


def _log_to_no_file() -> None:
    """Keep phlo's log file out of this checkout.

    The first logger sets phlo's logging up, and here the project it finds is the checkout,
    so the tests would write to the developer's own ``.phlo/logs``. This comes before it.
    """
    try:
        from phlo.logging import LoggingSettings, setup_logging
    except ImportError:  # The release harness tests run without phlo.
        return
    settings = dataclasses.replace(LoggingSettings.from_settings(), log_file_template=None)
    setup_logging(settings, force=True)


_log_to_no_file()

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


_SLOW_FILES: dict[str, int] = {
    "tests/tooling/test_support_manifest.py": 26,
    "packages/phlo-duckdb/tests/test_access_policies.py": 23,
    "tests/security/test_production_preflight.py": 19,
    "packages/phlo-api/tests/test_v1_staging.py": 17,
    "packages/phlo-api/tests/test_v1_notebooks_api.py": 15,
    "packages/phlo-dbos/tests/test_cli.py": 15,
    "tests/cli/test_cli_services_upgrade.py": 15,
    "tests/cli/test_cli_services_containerless.py": 12,
    "tests/tooling/test_package_extra_artifacts.py": 12,
    "packages/phlo-dbt/tests/test_model_answers.py": 11,
    "tests/security/test_advisor.py": 11,
}


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """Skip importing tests/integration/ files when default '-m not integration' excludes them."""
    markexpr = (config.option.markexpr or "").strip()
    if markexpr != "not integration":
        return None
    if collection_path.name == "integration" and collection_path.parent.name == "tests":
        explicit = any("integration" in str(arg) for arg in config.invocation_params.args)
        if not explicit:
            return True
    return None


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]):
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
    # Schedule known slow files first under xdist so no worker is left stranded at the tail.
    if hasattr(config, "workerinput") and len(items) > 100:
        root = config.rootpath
        weights = {}
        for item in items:
            if item.path not in weights:
                try:
                    rel = item.path.relative_to(root).as_posix()
                except ValueError:
                    rel = ""
                weights[item.path] = -_SLOW_FILES.get(rel, 0)
        items.sort(key=lambda item: weights[item.path])


@pytest.fixture(autouse=True)
def restore_environment():
    """Put back every environment variable after the test.

    A command that runs in this process can set some for its own rest, such as a project's
    password. The next test would take that for a setting of its project.
    """
    saved = dict(os.environ)
    yield
    if os.environ != saved:
        for name in os.environ.keys() - saved.keys():
            del os.environ[name]
        os.environ.update(saved)


@pytest.fixture
def monkeypatch(restore_environment, monkeypatch):
    """Undone before the environment is put back: undoing sets again what a test took out."""
    return monkeypatch


@pytest.fixture(autouse=True)
def restore_logging():
    """Put back phlo's logging after a test that set it up again, as every Dagster run does.

    The next test would log to the project of this one, whose folder is gone by then.
    """
    module = sys.modules.get("phlo.logging")
    if module is None:
        yield
        return
    import structlog

    root = logging.getLogger()
    saved = [handler for handler in root.handlers if hasattr(handler, "_phlo_handler")]
    level, configured, config = root.level, module._LOGGING_CONFIGURED, structlog.get_config()
    yield
    if saved == [handler for handler in root.handlers if hasattr(handler, "_phlo_handler")]:
        return
    module._remove_phlo_handlers(root)
    root.handlers[:0] = saved
    root.setLevel(level)
    module._LOGGING_CONFIGURED = configured
    structlog.configure(**config)


@pytest.fixture(autouse=True)
def restore_signal_handlers():
    """Put back the handlers of stop signals: a Dagster run in this process keeps SIGTERM."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    names = [name for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]
    saved = {name: signal.getsignal(getattr(signal, name)) for name in names}
    yield
    for name, handler in saved.items():
        # None is a handler that was not set from Python, which Python cannot put back.
        if handler is not None and signal.getsignal(getattr(signal, name)) is not handler:
            signal.signal(getattr(signal, name), handler)


@pytest.fixture(autouse=True)
def reset_discovery_caches():
    """Keep mocked entry points, manifest inputs, and telemetry workers isolated between tests."""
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
    telemetry = sys.modules.get("phlo.telemetry")
    if telemetry is not None:
        telemetry.reset_for_tests()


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


_SQLITE_TARGETS = {
    "phlo.run_evidence.store": ("SQLiteRunEvidenceStore", lambda store: store.close()),
    "pyiceberg.catalog.sql": ("SqlCatalog", lambda catalog: catalog.engine.dispose()),
}
_ACTIVE_SQLITE_RESOURCES: list[tuple[object, object]] | None = None
_PATCHED_SQLITE_CLASSES: set[type] = set()


def _patch_sqlite_target(module: object, class_name: str, release: object) -> None:
    cls = getattr(module, class_name, None)
    if cls is None or cls in _PATCHED_SQLITE_CLASSES:
        return
    original_init = cls.__init__

    def tracking_init(self, *args, _init=original_init, _release=release, **kwargs):
        _init(self, *args, **kwargs)
        if _ACTIVE_SQLITE_RESOURCES is not None:
            _ACTIVE_SQLITE_RESOURCES.append((self, _release))

    cls.__init__ = tracking_init
    _PATCHED_SQLITE_CLASSES.add(cls)


class _LazySqliteTrackerFinder(importlib.abc.MetaPathFinder):
    """Hook tracked SQLite classes on first import instead of eagerly importing pyiceberg."""

    def find_spec(self, fullname, path, target=None):
        entry = _SQLITE_TARGETS.get(fullname)
        if entry is None:
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        if spec is None or spec.loader is None or not hasattr(spec.loader, "exec_module"):
            return spec
        class_name, release = entry
        original_exec = spec.loader.exec_module

        def exec_and_patch(module):
            original_exec(module)
            _patch_sqlite_target(module, class_name, release)

        spec.loader.exec_module = exec_and_patch
        return spec


if not any(isinstance(finder, _LazySqliteTrackerFinder) for finder in sys.meta_path):
    sys.meta_path.insert(0, _LazySqliteTrackerFinder())


@pytest.fixture(autouse=True)
def close_test_sqlite_connections():
    """Close the SQLite connections each test opens through run-evidence stores and catalogs.

    Python 3.13 reports unclosed SQLite connections as ResourceWarning, which the
    pytest configuration turns into errors. Patching lazily on import avoids
    paying pyiceberg's ~220ms import cost for tests that never touch it.
    """
    global _ACTIVE_SQLITE_RESOURCES
    for module_name, (class_name, release) in _SQLITE_TARGETS.items():
        module = sys.modules.get(module_name)
        if module is not None:
            _patch_sqlite_target(module, class_name, release)
    opened: list[tuple[object, object]] = []
    previous = _ACTIVE_SQLITE_RESOURCES
    _ACTIVE_SQLITE_RESOURCES = opened
    try:
        yield
    finally:
        _ACTIVE_SQLITE_RESOURCES = previous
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


@functools.lru_cache(maxsize=1)
def _phlo_installed() -> bool:
    """Whether the phlo distribution is installed (not just on the path)."""
    try:
        importlib.metadata.distribution("phlo")
    except importlib.metadata.PackageNotFoundError:
        return False
    return True


@pytest.fixture(scope="session", autouse=True)
def _session_test_env():
    """Set static test env defaults and host-mode network patch once per session."""
    os.environ["PHLO_ENV"] = "test"
    os.environ["PHLO_LOG_LEVEL"] = "DEBUG"
    os.environ["PHLO_OBSERVATORY_SETTINGS_BACKEND"] = "memory"
    os.environ["DLT__RUNTIME__DLTHUB_TELEMETRY"] = "False"
    os.environ["DLT_TELEMETRY_DISABLED"] = "1"
    os.environ["DAGSTER_TELEMETRY_ENABLED"] = "False"
    os.environ["DAGSTER_DISABLE_TELEMETRY"] = "True"
    if _phlo_installed():
        from phlo.config import network

        orig = network.inside_container
        network.inside_container = lambda: False
        try:
            yield
        finally:
            network.inside_container = orig
    else:
        yield


@pytest.fixture(autouse=True)
def reset_test_env():
    """Reset in-memory observatory settings before each test."""
    settings = sys.modules.get("phlo.plugins.observatory_settings")
    if settings is not None:
        settings._reset_memory_service()


@pytest.fixture(scope="session", autouse=True)
def mock_dns():
    """
    Mock DNS resolver once per session to block external calls and force localhost for telemetry.
    This prevents 'NameResolutionError' in restricted environments without per-test monkeypatching.
    """
    import socket

    real_getaddrinfo = socket.getaddrinfo

    def _host_text(host) -> str:
        if isinstance(host, bytes):
            return host.decode("ascii", "ignore").lower()
        return str(host).lower()

    def side_effect(host, port, family=0, type=0, proto=0, flags=0):
        text = _host_text(host)
        if text in ("localhost", "127.0.0.1", "::1"):
            return real_getaddrinfo(host, port, family, type, proto, flags)
        if any(x in text for x in ("scalevector", "dlthub", "dagster", "segment")):
            return real_getaddrinfo("127.0.0.1", port, family, type, proto, flags)
        try:
            return real_getaddrinfo(host, port, family, type, proto, flags)
        except socket.gaierror:
            if text in {"minio", "nessie"}:
                return real_getaddrinfo("127.0.0.1", port, family, type, proto, flags)
            raise

    socket.getaddrinfo = side_effect
    try:
        yield
    finally:
        socket.getaddrinfo = real_getaddrinfo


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
