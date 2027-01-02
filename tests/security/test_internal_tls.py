"""Opt-in internal TLS: certificate generation, Compose overlay, client scheme switching."""

from __future__ import annotations

import datetime as dt
import stat
import warnings
from pathlib import Path

import pytest
import yaml
from cryptography import x509

from phlo.cli.commands.security_advisor import _check_internal_tls, build_context
from phlo.cli.infrastructure import tls_certs
from phlo.cli.infrastructure.tls_certs import (
    CA_VALID_DAYS,
    LEAF_VALID_DAYS,
    certificate_expiries,
    ensure_certificates,
)
from phlo.config import tls as tls_config
from phlo.config.tls import TRUSTSTORE_PASSWORD
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.compose.tls import TLS_SETUP_SERVICE, apply_tls, tls_services
from phlo.plugins.discovery import ServiceDiscovery
from phlo.security.advisor import AdvisorState
from phlo.security.gating import validate_service_selection

CORE = ("postgres", "minio", "nessie", "trino")


def _services(*names: str):
    discovery = ServiceDiscovery()
    return discovery, [discovery.get_service(name) for name in names]


def _render(services, tmp_path: Path, discovery) -> dict:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir(exist_ok=True)
    text = ComposeGenerator(discovery, host_identity=(1000, 1000)).generate_compose(
        services,
        phlo_dir,
        env_values={
            "POSTGRES_PASSWORD": "pw",
            "MINIO_ROOT_PASSWORD": "pw",
        },
    )
    return yaml.safe_load(text)


# --- certificates -------------------------------------------------------------------


def test_certificates_have_service_sans_private_keys_and_documented_lifetimes(tmp_path) -> None:
    certs = tmp_path / "certs"
    result = ensure_certificates(certs, ["postgres", "trino"])

    assert result.ca_created and sorted(result.issued) == ["postgres", "trino"]
    ca = x509.load_pem_x509_certificate((certs / "ca.crt").read_bytes())
    leaf = x509.load_pem_x509_certificate((certs / "trino" / "server.crt").read_bytes())
    sans = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert set(sans.get_values_for_type(x509.DNSName)) == {"trino", "localhost"}
    assert [str(ip) for ip in sans.get_values_for_type(x509.IPAddress)] == ["127.0.0.1"]
    leaf.verify_directly_issued_by(ca)
    assert (leaf.not_valid_after_utc - leaf.not_valid_before_utc).days == pytest.approx(
        LEAF_VALID_DAYS, abs=1
    )
    assert (ca.not_valid_after_utc - ca.not_valid_before_utc).days == pytest.approx(
        CA_VALID_DAYS, abs=1
    )
    for key in (
        certs / "ca.key",
        certs / "trino" / "server.key",
        certs / "postgres" / "server.key",
    ):
        assert stat.S_IMODE(key.stat().st_mode) == 0o600
    assert stat.S_IMODE(certs.stat().st_mode) == 0o700


def test_trust_files_carry_the_ca_and_keep_public_roots(tmp_path) -> None:
    certs = tmp_path / "certs"
    ensure_certificates(certs, ["nessie"])
    ca_pem = (certs / "ca.crt").read_text().strip()
    bundle = (certs / "ca-bundle.crt").read_text()
    assert bundle.startswith(ca_pem)
    assert bundle.count("BEGIN CERTIFICATE") > 1  # public roots stay reachable
    assert (certs / "truststore.p12").stat().st_size > 0
    assert TRUSTSTORE_PASSWORD  # the public CA truststore password is documented


def test_trust_files_carry_extra_cas_dropped_into_certs(tmp_path) -> None:
    """A corporate proxy's CA in certs/*.crt is trusted by every client, not just Dagster."""
    from cryptography.hazmat.primitives.serialization import pkcs12

    certs = tmp_path / "certs"
    ensure_certificates(certs, ["nessie"])
    other = tmp_path / "other"
    ensure_certificates(other, [])
    proxy_pem = (other / "ca.crt").read_text().strip()
    (certs / "corporate-proxy.crt").write_text(proxy_pem + "\n")
    (certs / "not-a-cert.crt").write_text("garbage")

    ensure_certificates(certs, ["nessie"])

    bundle = (certs / "ca-bundle.crt").read_text()
    assert bundle.startswith((certs / "ca.crt").read_text().strip())
    assert proxy_pem in bundle
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # some public roots carry a negative serial
        store = pkcs12.load_pkcs12(
            (certs / "truststore.p12").read_bytes(), TRUSTSTORE_PASSWORD.encode()
        )
    subjects = {entry.certificate.subject for entry in store.additional_certs}
    assert x509.load_pem_x509_certificate(proxy_pem.encode()).subject in subjects


def test_rerun_keeps_everything_and_force_reissues_leaves_but_keeps_the_ca(tmp_path) -> None:
    certs = tmp_path / "certs"
    ensure_certificates(certs, ["postgres"])
    ca_before = (certs / "ca.crt").read_bytes()
    leaf_before = (certs / "postgres" / "server.crt").read_bytes()

    again = ensure_certificates(certs, ["postgres"])
    assert again.issued == [] and again.kept == ["postgres"] and not again.ca_created
    assert (certs / "postgres" / "server.crt").read_bytes() == leaf_before

    rotated = ensure_certificates(certs, ["postgres"], force=True)
    assert rotated.issued == ["postgres"] and not rotated.ca_created
    assert (certs / "ca.crt").read_bytes() == ca_before
    assert (certs / "postgres" / "server.crt").read_bytes() != leaf_before


def test_missing_ca_is_recreated_with_new_leaves_and_new_services_get_certificates(
    tmp_path,
) -> None:
    certs = tmp_path / "certs"
    ensure_certificates(certs, ["postgres"])
    (certs / "ca.key").unlink()

    result = ensure_certificates(certs, ["postgres", "minio"])
    assert result.ca_created and sorted(result.issued) == ["minio", "postgres"]
    ca = x509.load_pem_x509_certificate((certs / "ca.crt").read_bytes())
    x509.load_pem_x509_certificate(
        (certs / "minio" / "server.crt").read_bytes()
    ).verify_directly_issued_by(ca)


def test_expiries_report_the_ca_and_every_leaf(tmp_path) -> None:
    certs = tmp_path / "certs"
    ensure_certificates(certs, ["postgres", "trino"])
    expiries = {item.name: item for item in certificate_expiries(certs)}
    assert set(expiries) == {"ca", "postgres", "trino"}
    assert expiries["postgres"].days_left in range(LEAF_VALID_DAYS - 2, LEAF_VALID_DAYS + 1)
    assert expiries["ca"].days_left > LEAF_VALID_DAYS


# --- Compose rendering ----------------------------------------------------------------


def test_tls_off_leaves_services_untouched() -> None:
    _, services = _services(*CORE)
    assert apply_tls(services, False) is services


def test_tls_on_serves_core_services_over_tls_with_private_mounts(tmp_path) -> None:
    discovery, services = _services("postgres-volume-setup", "minio-volume-setup", *CORE)
    overlaid = apply_tls(services, True)
    assert tls_services(overlaid) == sorted(CORE)
    compose = _render(overlaid, tmp_path, discovery)["services"]

    assert TLS_SETUP_SERVICE in compose
    assert validate_service_selection(compose, containers=compose).refused == {}
    for name in CORE:
        mounts = [m for m in compose[name]["volumes"] if isinstance(m, dict)]
        assert mounts == [
            {
                "type": "volume",
                "source": "phlo-tls",
                "target": "/etc/phlo/tls",
                "read_only": True,
                "volume": {"subpath": name},
            }
        ]
        assert compose[name]["depends_on"][TLS_SETUP_SERVICE] == {
            "condition": "service_completed_successfully"
        }
    assert "ssl=on" in compose["postgres"]["command"]
    trino_health = compose["trino"]["healthcheck"]["test"][1]
    assert "https://localhost:8080/v1/info" in trino_health
    assert "http://" not in trino_health
    assert "--certs-dir" in compose["minio"]["command"]
    nessie_env = compose["nessie"]["environment"]
    assert nessie_env["QUARKUS_HTTP_INSECURE_REQUESTS"] == "disabled"
    assert "sslmode=verify-full" in nessie_env["QUARKUS_DATASOURCE_JDBC_URL"]
    assert nessie_env["QUARKUS_HTTP_SSL_PORT"] == "19120"


def test_certificates_are_never_in_images_or_environment(tmp_path) -> None:
    discovery, services = _services(*CORE)
    rendered = yaml.safe_dump(_render(apply_tls(services, True), tmp_path, discovery))
    assert "BEGIN" not in rendered
    setup = _render(apply_tls(services, True), tmp_path, discovery)["services"][TLS_SETUP_SERVICE]
    assert "./certs:/src:ro" in setup["volumes"]
    assert "ca.key" not in setup["entrypoint"][-1]


def test_setup_gives_each_service_key_to_its_own_user() -> None:
    _, services = _services(*CORE)
    script = apply_tls(services, True)[-1].compose["entrypoint"][-1]
    assert "chown -R 70:70 /out/postgres" in script
    assert "chown -R 1000:1000 /out/trino" in script
    assert "chown -R 1001:0 /out/minio" in script
    assert "chown -R 10000:10001 /out/nessie" in script
    assert "chmod 0400 /out/postgres/server.key" in script
    assert "$" not in script  # Compose would interpolate it


def test_trino_config_files_are_replaced_only_with_tls() -> None:
    _, services = _services("trino")
    plain = {f["dest"]: f["source"] for f in services[0].files}
    tls = {f["dest"]: f["source"] for f in apply_tls(services, True)[0].files}
    assert plain["trino/config.properties"] == "config.properties"
    assert tls["trino/config.properties"] == "tls/config.properties"
    assert set(plain) == set(tls)
    source = services[0].source_path
    config = (source / "tls" / "config.properties").read_text()
    assert "http-server.http.enabled=false" in config
    assert "http-server.https.port=8080" in config
    assert "https://nessie:19120" in (source / "tls" / "catalog" / "iceberg.properties").read_text()


def test_preview_trino_trusts_the_ca_it_reaches_nessie_with(tmp_path) -> None:
    """The preview copies Trino's TLS catalogue, so its JVM must trust the stack CA too."""
    discovery, services = _services("postgres", "minio", "nessie", "trino", "trino-preview")
    overlaid = {service.name: service for service in apply_tls(services, True)}
    files = {f["dest"]: f["source"] for f in overlaid["trino-preview"].files}
    assert files["trino-preview/jvm.config"] == "tls/jvm.config"
    source = overlaid["trino"].source_path
    jvm = (source / "tls" / "jvm.config").read_text()
    assert "-Djavax.net.ssl.trustStore=/etc/phlo/tls/truststore.p12" in jvm
    compose = _render(list(overlaid.values()), tmp_path, discovery)["services"]
    assert any(
        isinstance(m, dict)
        and m["target"] == "/etc/phlo/tls"
        and m["volume"] == {"subpath": "client"}
        for m in compose["trino-preview"]["volumes"]
    )
    plain = {f["dest"]: f["source"] for f in services[-1].files}
    assert plain["trino-preview/jvm.config"] == "jvm.config"


def test_client_services_trust_the_ca_without_a_private_key(tmp_path) -> None:
    discovery, services = _services(
        "postgres", "minio", "nessie", "trino", "dagster", "dagster-code", "dagster-daemon"
    )
    compose = _render(apply_tls(services, True), tmp_path, discovery)["services"]
    for name in ("dagster", "dagster-code", "dagster-daemon"):
        env = compose[name]["environment"]
        assert env["PHLO_TLS_ENABLED"] == "true"
        assert env["PGSSLMODE"] == "verify-full"
        assert env["AWS_S3_ENDPOINT"] == "https://minio:9000"
        assert env["SSL_CERT_FILE"] == "/etc/phlo/tls/ca-bundle.crt"
        assert any(
            isinstance(m, dict) and m["volume"] == {"subpath": "client"}
            for m in compose[name]["volumes"]
        )
    assert "tls" not in compose["postgres"]["environment"]


def test_every_postgres_client_verifies_tls_when_it_is_on() -> None:
    """Clients that pin sslmode in a URL get verify-full; the rest get PGSSLMODE."""
    _discovery, services = _services(
        "postgres", "pgweb", "postgres-exporter", "postgrest", "hasura"
    )
    tls_on = {service.name: service for service in apply_tls(services, True)}
    for name, variable in (("pgweb", "DATABASE_URL"), ("postgres-exporter", "DATA_SOURCE_NAME")):
        plain = next(s for s in services if s.name == name).secret_env["variables"][variable]
        assert plain.endswith("?sslmode=disable")
        url = tls_on[name].secret_env["variables"][variable]
        assert url.endswith("?sslmode=verify-full&sslrootcert=/etc/phlo/tls/ca-bundle.crt")
        assert url.split("?")[0] == plain.split("?")[0]
        assert (
            tls_on[name].secret_env["user"]
            == next(s for s in services if s.name == name).secret_env["user"]
        )
    for name in ("postgrest", "hasura"):
        assert tls_on[name].tls.get("client") is True


def test_every_packaged_postgres_client_declares_tls() -> None:
    """A new Postgres client must say how it verifies the CA, or postgres.tls flags it."""
    from phlo.plugins.discovery.services import ServiceDiscovery

    missing = sorted(
        service.name
        for service in ServiceDiscovery().discover().values()
        if "postgres" in service.depends_on and not service.tls
    )
    assert missing == []


def test_jdbc_and_sqlx_clients_verify_the_ca_when_tls_is_on() -> None:
    names = ("polaris", "polaris-bootstrap", "catalog")
    _discovery, services = _services("postgres", *names)
    for service in apply_tls(services, True):
        environment = service.compose.get("environment") or {}
        urls = [
            value
            for key, value in {**environment, **service.secret_env.get("variables", {})}.items()
            if key in ("QUARKUS_DATASOURCE_JDBC_URL", "DATABASE_URL", "CONFIG_DATABASE_REPLICA_URL")
        ]
        if service.name in names:
            assert urls, service.name
            assert all(
                url.endswith("sslmode=verify-full&sslrootcert=/etc/phlo/tls/ca-bundle.crt")
                for url in urls
            ), service.name


# --- client scheme switching -------------------------------------------------------------


@pytest.fixture
def tls_project(tmp_path, monkeypatch):
    project = tmp_path / "proj"
    (project / ".phlo" / "certs").mkdir(parents=True)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(project))
    for name in ("PHLO_TLS_ENABLED", "PHLO_TLS_CA_FILE"):
        monkeypatch.delenv(name, raising=False)
    return project


def test_runtime_settings_default_to_plain_http(tls_project) -> None:
    assert not tls_config.tls_enabled()
    assert tls_config.http_scheme() == "http"
    assert tls_config.ca_file() is None
    assert tls_config.verify_arg() is True
    assert tls_config.postgres_ssl_params() == {}
    assert tls_config.ssl_context() is None


def test_runtime_settings_switch_with_the_project_switch(tls_project, monkeypatch) -> None:
    monkeypatch.setenv("PHLO_TLS_ENABLED", "true")
    assert tls_config.http_scheme() == "https"
    host_ca = str(tls_project / ".phlo" / "certs" / "ca.crt")
    assert tls_config.ca_file() == host_ca
    assert tls_config.postgres_ssl_params() == {"sslmode": "verify-full", "sslrootcert": host_ca}
    monkeypatch.setenv("PHLO_TLS_CA_FILE", "/etc/phlo/tls/ca-bundle.crt")
    assert tls_config.verify_arg() == "/etc/phlo/tls/ca-bundle.crt"


def test_trino_nessie_minio_postgres_and_iceberg_settings_follow_the_switch(
    tls_project, monkeypatch
) -> None:
    from phlo_iceberg.settings import IcebergSettings
    from phlo_minio.settings import MinioSettings
    from phlo_nessie.settings import NessieSettings
    from phlo_postgres.settings import PostgresSettings
    from phlo_trino.settings import TrinoSettings

    def build():
        return (
            TrinoSettings(trino_host="localhost"),
            NessieSettings(nessie_host="localhost"),
            MinioSettings(minio_host="localhost"),
            PostgresSettings(postgres_host="localhost", postgres_password="pw"),
            IcebergSettings(iceberg_s3_secret_key="pw"),
        )

    trino, nessie, minio, postgres, iceberg = build()
    assert trino.trino_endpoint().startswith("http://") and trino.trino_connect_args() == {}
    assert nessie.nessie_uri().startswith("http://") and nessie.nessie_verify() is True
    assert minio.minio_url().startswith("http://") and minio.minio_ca_bundle() is None
    assert "sslmode" not in postgres.get_postgres_connection_string()
    plain = iceberg.get_pyiceberg_catalog_config("main")
    assert plain["uri"].startswith("http://") and "ssl" not in plain

    monkeypatch.setenv("PHLO_TLS_ENABLED", "true")
    ca = str(tls_project / ".phlo" / "certs" / "ca.crt")
    trino, nessie, minio, postgres, iceberg = build()
    assert trino.trino_endpoint().startswith("https://")
    args = trino.trino_connect_args()
    assert args["http_scheme"] == "https"
    assert args["http_session"].verify == ca and args["http_session"].trust_env is False
    assert nessie.nessie_uri().startswith("https://")
    assert nessie.nessie_iceberg_rest_uri().startswith("https://")
    assert nessie.nessie_verify() == ca
    assert minio.minio_url().startswith("https://") and minio.minio_ca_bundle() == ca
    assert "sslmode=verify-full&sslrootcert=" in postgres.get_postgres_connection_string()
    secure = iceberg.get_pyiceberg_catalog_config("main")
    assert secure["uri"].startswith("https://") and secure["s3.endpoint"].startswith("https://")
    assert secure["ssl"] == {"cabundle": ca}


def test_dbt_profile_uses_https_and_the_ca_when_tls_is_on(tls_project, monkeypatch) -> None:
    from phlo_dbt.runtime_config import DbtRuntimeConfig

    plain = DbtRuntimeConfig().to_profile_payload()["phlo"]["outputs"]["dev"]
    assert plain["http_scheme"] == "http" and "cert" not in plain
    secure = DbtRuntimeConfig(http_scheme="https", cert="/ca.crt").to_profile_payload()["phlo"]
    assert secure["outputs"]["dev"]["cert"] == "/ca.crt"


# --- security advisor --------------------------------------------------------------------


def _advisor_project(tmp_path: Path, *, enabled: bool):
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump({"tls": {"enabled": enabled}}))
    return tmp_path


def test_advisor_reports_tls_off_as_info(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("PHLO_TLS_ENABLED", raising=False)
    check = _check_internal_tls(build_context(_advisor_project(tmp_path, enabled=False)))
    assert check.state == AdvisorState.INFO and "init --tls" in (check.fix or "")


def test_advisor_warns_when_certificates_expire_within_thirty_days(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("PHLO_TLS_ENABLED", raising=False)
    project = _advisor_project(tmp_path, enabled=True)
    ensure_certificates(project / ".phlo" / "certs", ["postgres"])

    ok_check = _check_internal_tls(build_context(project))
    assert ok_check.state == AdvisorState.OK

    soon = dt.datetime.now(dt.UTC) + dt.timedelta(days=10)
    monkeypatch.setattr(
        tls_certs,
        "certificate_expiries",
        lambda _dir: [tls_certs.CertificateExpiry("postgres", soon)],
    )
    warn = _check_internal_tls(build_context(project))
    assert warn.state == AdvisorState.WARN
    assert "postgres" in warn.message and "init --tls --force" in (warn.fix or "")


def test_advisor_warns_when_tls_is_on_but_certificates_are_missing(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("PHLO_TLS_ENABLED", raising=False)
    check = _check_internal_tls(build_context(_advisor_project(tmp_path, enabled=True)))
    assert check.state == AdvisorState.WARN


def test_generated_material_is_kept_out_of_image_build_contexts(tmp_path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".dockerignore").write_text("mine/")  # Without an end of line.
    ensure_certificates(phlo_dir / "certs", ["postgres", "trino"])
    ensure_certificates(phlo_dir / "certs", ["postgres", "trino", "minio"])

    lines = (phlo_dir / ".dockerignore").read_text().splitlines()
    assert lines[0] == "mine/"
    for name in ("ca.key", "ca.crt", "postgres", "trino", "minio"):
        assert f"certs/{name}" in lines
    assert lines.count("# phlo tls: begin generated") == 1


def test_the_projects_data_and_secrets_are_kept_out_of_image_builds(tmp_path) -> None:
    from phlo.cli.commands.services.init import create_shared_layout

    phlo_dir = tmp_path / ".phlo"
    create_shared_layout(phlo_dir)
    ensure_certificates(phlo_dir / "certs", ["postgres"])
    create_shared_layout(phlo_dir)
    lines = (phlo_dir / ".dockerignore").read_text().splitlines()
    for name in ("ducklake", "postgres", "secrets", "certs/postgres"):
        assert lines.count(name) == 1


def test_tls_endpoints_come_from_the_object_store_role(tmp_path) -> None:
    """Consumers read the TLS endpoint from whichever service provides object storage."""
    from phlo.plugins.discovery.service_roles import ServiceRoleError

    discovery, services = _services("postgres", "rustfs", "nessie", "trino")
    # A provider without a TLS endpoint renders normally with TLS off...
    compose = _render(services, tmp_path, discovery)["services"]
    assert compose["trino"]["environment"]["S3_ENDPOINT"] == "http://rustfs:9000"
    # ...and fails closed, naming what is missing, with TLS on.
    with pytest.raises(ServiceRoleError, match="rustfs does not declare 'tls_endpoint'"):
        _render(apply_tls(services, True), tmp_path, discovery)


def test_every_object_store_client_switches_to_the_tls_endpoint() -> None:
    """A service given the object store's plain endpoint must get its TLS one with TLS on.

    MinIO serves only TLS once it is on, so a variable left on the plain endpoint
    makes that service (or a catalogue it creates, issue 1601) fail to read the lakehouse.
    """
    from phlo.plugins.discovery.services import ServiceDiscovery

    missing = []
    for service in ServiceDiscovery().discover().values():
        environment = (service.compose or {}).get("environment") or {}
        if not isinstance(environment, dict):
            continue
        overlay = ((service.tls or {}).get("compose") or {}).get("environment") or {}
        for key, value in environment.items():
            if "{{object_store.endpoint}}" in str(
                value
            ) and "{{object_store.tls_endpoint}}" not in str(overlay.get(key, "")):
                missing.append(f"{service.name}.{key}")
    assert missing == []


@pytest.mark.parametrize("orchestrator", ["dagster", "airflow", "dbos"])
def test_orchestrator_and_trino_reach_the_store_at_the_same_endpoint(
    tmp_path, orchestrator
) -> None:
    """Catalogues created from the orchestrator must match Trino's own (issue 1601)."""
    discovery = ServiceDiscovery()
    names = [
        definition.name
        for definition in discovery.discover().values()
        if definition.name == orchestrator or definition.name.startswith(f"{orchestrator}-")
    ]
    _discovery, services = _services(*CORE, *names)
    compose = _render(apply_tls(services, True), tmp_path, discovery)["services"]

    trino = compose["trino"]["environment"]["S3_ENDPOINT"]
    assert trino.startswith("https://")
    for name in names:
        environment = compose[name].get("environment") or {}
        if "S3_ENDPOINT" in environment:
            assert environment["S3_ENDPOINT"] == trino, name
