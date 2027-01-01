"""Acceptance-driver contracts, not live installed-artifact qualification.

These tests need the normal workspace dependencies. The separate Windows
golden-path portability harness intentionally needs only pytest and stdlib.
"""

import json
import os
import subprocess
import sys
from contextlib import nullcontext
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import pytest
import yaml


@pytest.fixture
def observatory(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import release_observatory_acceptance

    return release_observatory_acceptance


@pytest.fixture
def config(tmp_path, observatory):
    return observatory.golden.RunConfig(
        repo_root=tmp_path,
        project_dir=tmp_path / "project",
        wheelhouse=tmp_path / "wheelhouse",
        operator_env=tmp_path / "operator-env",
        project_name="phlo-acceptance-contract",
    )


def test_every_page_of_the_browser_journey_exists(observatory):
    pages = (
        Path(__file__).resolve().parents[2]
        / "packages/phlo-observatory/src/phlo_observatory/src/routes/_app"
    )
    missing = [
        route
        for route in observatory.ROUTES
        if not (pages / f"{route or 'index'}.tsx").exists()
        and not (pages / route / "index.tsx").exists()
    ]
    assert missing == []


def test_private_acceptance_files_are_exclusive_and_private(tmp_path, observatory):
    path = tmp_path / "private" / "backup"
    observatory.private_file(path, "original")
    with pytest.raises(FileExistsError):
        observatory.private_file(path, "replacement")
    assert path.read_text() == "original"
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.parent.stat().st_mode & 0o777 == 0o700


def test_preview_tls_uses_a_signed_server_leaf(tmp_path, observatory):
    root = tmp_path / "tls"
    observatory.tls_material(root)
    verified = subprocess.run(
        [
            "openssl",
            "verify",
            "-x509_strict",
            "-purpose",
            "sslserver",
            "-verify_hostname",
            "trino-preview",
            "-CAfile",
            str(root / "ca.pem"),
            str(root / "server.pem"),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert verified.stdout.strip().endswith("server.pem: OK")
    from cryptography import x509

    leaf = x509.load_pem_x509_certificate((root / "server.pem").read_bytes())
    assert leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is False
    if os.name == "posix":
        assert root.stat().st_mode & 0o777 == 0o700
        for name in ("ca.key", "server.key", "server.p12"):
            assert (root / name).stat().st_mode & 0o777 == 0o600


def test_initialize_runs_real_cli_and_persists_onboarding_and_upgrade_contract(
    config, observatory, monkeypatch
):
    """Prove workspace CLI compatibility, not released-artifact qualification."""
    config = replace(
        config,
        operator_env=Path(sys.executable).parent.parent,
        project_dir=config.project_dir.parent / config.project_name,
    )
    monkeypatch.setattr(observatory.golden, "pin_candidate_images", lambda config: None)

    observatory.initialize(config)

    project = yaml.safe_load((config.project_dir / "phlo.yaml").read_text())
    assert project["name"] == config.project_name
    assert any((config.project_dir / "domains").rglob("*.py"))
    assert project["authentication"] == {"provider": "jwt"}
    for name in ("observatory", "oauth2-proxy", "dex", "gateway"):
        assert project["services"][name]["enabled"] is True
    # The issuer names the sign-in port, so it is chosen before init.
    dex_port = project["env"]["DEX_PORT"]
    assert isinstance(dex_port, int) and dex_port > 0
    overrides = (config.project_dir / ".phlo/overrides/.env").read_text()
    assert f"PHLO_SIGN_IN_ISSUER=http://localhost:{dex_port}/dex" in overrides
    assert project["api"]["authorization"]["mode"] == "required"
    assert project["api"]["authorization"]["backend"] == "default"
    assert project["default_environment"] in project["environments"]
    baseline = json.loads((config.project_dir / ".phlo/upgrade-baseline.json").read_text())
    assert ".phlo/docker-compose.yml" in baseline["files"]


@pytest.mark.parametrize(
    "state",
    [
        {"path": "/", "problem": True, "text": "Couldn't load this page"},
        {"path": "/join", "problem": False, "text": "Join the lakehouse"},
        {"path": "/", "problem": False, "text": "Sign in to access phlo."},
        {"path": "/", "problem": False, "text": " "},
        {"path": "/", "problem": False, "text": None},
        {},
    ],
)
def test_browser_rejects_packaged_error_and_sign_in_pages(
    config, observatory, monkeypatch, tmp_path, state
):
    """A rendered heading is not proof of a usable route or actual sign-in."""
    monkeypatch.setattr(observatory.golden, "service_url", lambda *args: "http://synthetic.invalid")
    monkeypatch.setattr(
        observatory,
        "_browser",
        lambda session, *args: {"result": state},
    )
    with pytest.raises(observatory.golden.CandidateError, match="route failed"):
        observatory.browser_journey(
            config, {"env": "analytics", "nessie_ref": "main"}, tmp_path / "screenshots"
        )


def test_preview_layer_preserves_provider_private_volumes(config, observatory, monkeypatch):
    """Layer transformation only; this does not verify image UID access."""
    overrides = config.project_dir / ".phlo/overrides"
    overrides.mkdir(parents=True)
    layer_path = overrides / "compose.yaml"
    layer_path.write_text(
        "volumes:\n  retained-data: {}\nservices:\n  phlo-api:\n"
        "    environment:\n      RETAIN_ME: 'yes'\n"
        "    depends_on:\n      postgres:\n        condition: service_healthy\n"
        "    volumes:\n      - retained-data:/retained\n"
    )
    output = config.project_dir / "private/generated"
    output.mkdir(parents=True)
    provider = {
        "services": {
            "trino-preview-init": {
                "image": "example.invalid/trino@sha256:synthetic",
                "network_mode": "none",
                "volumes": ["./trino:/source/trino:ro", "preview-config:/target/trino"],
            },
            "trino-preview": {
                "image": "example.invalid/trino@sha256:synthetic",
                "volumes": ["preview-config:/etc/trino:ro"],
                "networks": ["preview"],
                "depends_on": {
                    "trino-preview-init": {"condition": "service_completed_successfully"}
                },
            },
        },
        "volumes": {"preview-config": {}},
        "networks": {"preview": {"external": True, "name": "owned-network"}},
    }
    provider_path = output / "compose.yaml"
    provider_path.write_text(yaml.safe_dump(provider))
    original = provider_path.read_bytes()
    (output / "api-settings.json").write_text("{}")
    inputs = output.parent / "preview.json"
    monkeypatch.chdir(config.project_dir)
    monkeypatch.setattr(observatory, "preview_config", lambda *args: inputs)
    monkeypatch.setattr(
        observatory.golden, "run", lambda *args, **kwargs: SimpleNamespace(stdout="[100,101]")
    )
    monkeypatch.setattr(observatory.golden, "pin_candidate_images", lambda _: ({}, []))
    monkeypatch.setattr(
        observatory.golden,
        "compose_config_json",
        lambda _: {
            "networks": {"default": {"name": "owned-network"}},
            "services": {
                **provider["services"],
                "phlo-api": {"image": "example.invalid/api@sha256:synthetic"},
            },
        },
    )

    def run_installed_layer(_config, source, *args):
        monkeypatch.setattr(sys, "argv", ["-c", *args])
        exec(source, {})
        return {}

    monkeypatch.setattr(observatory, "installed", run_installed_layer)
    monkeypatch.setattr(observatory, "compose", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        observatory.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0)
    )
    observatory.provision_preview(config, {"env": "analytics"})

    result = yaml.safe_load(layer_path.read_text())
    assert result["volumes"] == {
        "retained-data": {},
        "preview-config": {},
        "preview-api-secrets": {},
    }
    coordinator = result["services"]["trino-preview"]
    assert coordinator["volumes"] == ["preview-config:/etc/trino:ro"]
    assert coordinator["depends_on"] == provider["services"]["trino-preview"]["depends_on"]
    assert coordinator["ports"] == ["127.0.0.1::8443"]
    init = result["services"]["trino-preview-init"]
    assert init["network_mode"] == "none"
    assert init["volumes"] == [
        f"{output}/trino:/source/trino:ro",
        "preview-config:/target/trino",
    ]
    assert result["services"]["phlo-api"]["volumes"] == [
        "retained-data:/retained",
        "preview-api-secrets:/opt/phlo-preview/api-secrets:ro",
    ]
    api = result["services"]["phlo-api"]
    assert api["environment"]["RETAIN_ME"] == "yes"
    assert api["depends_on"]["postgres"] == {"condition": "service_healthy"}
    assert api["depends_on"]["phlo-api-preview-init"] == {
        "condition": "service_completed_successfully"
    }
    private_init = result["services"]["phlo-api-preview-init"]
    assert private_init["network_mode"] == "none"
    assert private_init["read_only"] is True
    assert private_init["volumes"] == [
        f"{output}/api-secrets:/source:ro",
        "preview-api-secrets:/target",
    ]
    assert provider_path.read_bytes() == original


def test_http_request_handles_json_denials_and_redacts_errors(observatory):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(403 if self.path == "/denied" else 200)
            self.end_headers()
            self.wfile.write(b'{"private":"synthetic-secret"}' if self.path == "/denied" else b"")

        def do_POST(self):
            received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(202)
            self.end_headers()
            self.wfile.write(b'{"id":"execution-19"}')

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            assert observatory.request(base) == {}
            assert observatory.request(base, payload={"sql": "SELECT 19"}, expected=(202,)) == {
                "id": "execution-19"
            }
            assert received == [{"sql": "SELECT 19"}]
            assert observatory.request(base + "/denied", expected=(403,)) == {
                "private": "synthetic-secret"
            }
            with pytest.raises(observatory.golden.CandidateError) as error:
                observatory.request(base + "/denied")
            assert str(error.value) == "Observatory request failed with HTTP 403"
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.parametrize(
    ("capability", "state"),
    [
        ("query_preview", "configured"),
        ("query_preview", "ready"),
        ("query_preview", "disabled"),
        ("query_preview", "unavailable"),
        ("query_preview", "empty"),
        ("query_preview", "unprobed"),
        ("orchestration", "configured"),
        ("problems", "unavailable"),
        ("query_usage", "disabled"),
    ],
)
def test_readiness_separates_mandatory_health_from_preview_configuration(
    capability, state, observatory, monkeypatch
):
    capabilities = {
        name: [{"state": "ready"}] for name in ("orchestration", "problems", "query_usage")
    }
    capabilities["query_preview"] = [{"state": "configured", "reason_code": "backend_reachable"}]
    capabilities[capability] = (
        []
        if state == "empty"
        else [
            {
                "state": "configured" if state == "unprobed" else state,
                "reason_code": "enforcement_unverified"
                if state == "unprobed"
                else "backend_reachable",
            }
        ]
    )
    report = {"capabilities": capabilities}
    monkeypatch.setattr(observatory, "request", lambda *_: report)
    if (capability, state) == ("query_preview", "configured"):
        assert (
            observatory.verify_readiness("http://synthetic.invalid", {"env": "analytics"}) == report
        )
    else:
        with pytest.raises(observatory.golden.CandidateError, match=capability):
            observatory.verify_readiness("http://synthetic.invalid", {"env": "analytics"})


@pytest.mark.parametrize("outage", [True, False])
@pytest.mark.parametrize("authorization_unavailable", [True, False])
def test_database_outage_requires_db_failure_not_configured_preview(
    config, observatory, monkeypatch, outage, authorization_unavailable
):
    capabilities = {
        name: [
            {
                "state": "unavailable" if outage else "ready",
                "reason_code": "backend_unavailable" if outage else "ready",
            }
        ]
        for name in ("problems", "query_usage")
    }
    capabilities.update(
        {"orchestration": [{"state": "ready"}], "query_preview": [{"state": "configured"}]}
    )
    monkeypatch.setattr(observatory.golden, "service_url", lambda *args: "http://synthetic.invalid")
    monkeypatch.setattr(
        observatory,
        "compose",
        lambda *args, **kwargs: SimpleNamespace(
            stdout=json.dumps({"capabilities": capabilities})
            if "exec" in args
            else "api-container\n"
        ),
    )
    monkeypatch.setattr(observatory, "wait_ready", lambda *args: None)
    monkeypatch.setattr(observatory, "verify_data", lambda *args: None)
    monkeypatch.setattr(
        observatory,
        "request",
        lambda url, **kwargs: (
            {"result": {"rows": observatory.ROWS}, "evidence_available": True}
            if "/queries/" in url
            else {"error": {"code": "authorization_unavailable"}}
            if authorization_unavailable
            else {"capabilities": capabilities}
        ),
    )
    if outage:
        assert observatory.recover(config, {"env": "analytics"}, "q19")["feature_outage_detected"]
    else:
        with pytest.raises(observatory.golden.CandidateError, match="outage was not detected"):
            observatory.recover(config, {"env": "analytics"}, "q19")


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "0.0.0.0", None])
def test_published_ports_require_explicit_loopback(host, config, observatory, monkeypatch):
    monkeypatch.setattr(
        observatory.golden,
        "compose_config_json",
        lambda _: {"services": {"api": {"ports": [{"host_ip": host}]}, "private": {}}},
    )
    if host in ("127.0.0.1", "::1"):
        observatory.verify_ports(config)
    else:
        with pytest.raises(observatory.golden.CandidateError, match="beyond loopback"):
            observatory.verify_ports(config)


@pytest.mark.parametrize("fault", [None, "failed", "rows", "evidence", "ref", "change", "history"])
def test_query_acceptance_requires_retained_rows_and_durable_history(
    fault, observatory, monkeypatch
):
    completed = {
        "status": "completed",
        "result": {
            "rows": [
                {"id": 19, "label": "synthetic", "active": False},
                {"id": 7, "label": "retained", "active": True},
            ]
        },
        "evidence_available": True,
        "nessie_ref": "candidate-ref",
    }
    if fault == "failed":
        completed["status"] = "failed"
    elif fault == "rows":
        completed["result"]["rows"][0]["label"] = "changed"
    elif fault == "evidence":
        completed["evidence_available"] = False
    elif fault == "ref":
        completed["nessie_ref"] = "wrong-ref"
    responses = iter(
        [
            {"id": "query-19"},
            {"status": "queued"},
            completed,
            {},
            {},
            {"id": "change-1"},
            {"status": "failed" if fault == "change" else "completed", "error": "refused"},
            {"id": "change-2"},
            {"status": "completed"},
            {"items": [] if fault == "history" else [{"id": "query-19"}]},
        ]
    )
    monkeypatch.setattr(observatory, "request", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(observatory, "time", SimpleNamespace(sleep=lambda _: None))
    if fault is not None:
        with pytest.raises(
            observatory.golden.CandidateError, match="evidence|history|Change with SQL"
        ):
            observatory.query_contract(
                "http://synthetic.invalid", {"env": "analytics", "nessie_ref": "candidate-ref"}
            )
    else:
        assert observatory.query_contract(
            "http://synthetic.invalid", {"env": "analytics", "nessie_ref": "candidate-ref"}
        ) == {
            "query_id": "query-19",
            "durable_evidence": True,
            "read_only_write_denied": True,
            "session_override_denied": True,
            "changed_with_sql": True,
        }


@pytest.mark.parametrize("fault", ["cursor loop", "bounded pagination", "seeded commits"])
def test_history_rejects_incomplete_or_unbounded_pages(fault, observatory, monkeypatch):
    pages = iter(
        [
            {
                "items": [{"hash": str(i)}],
                "next_cursor": "repeated" if fault == "cursor loop" else str(i),
            }
            for i in range(10)
        ]
        if fault != "seeded commits"
        else [{"items": [{"hash": "only-one"}], "next_cursor": None}]
    )
    monkeypatch.setattr(observatory, "request", lambda _: next(pages))
    with pytest.raises(observatory.golden.CandidateError, match=fault):
        observatory.verify_history(
            "http://synthetic.invalid", {"env": "analytics", "nessie_ref": "candidate-ref"}
        )


def test_oidc_setup_has_distinct_targets_private_credentials_and_no_dev_identity(
    config, observatory, monkeypatch
):
    """Fixture provisioning contract only, not a login or artifact qualification."""
    import release_observatory_oidc as oidc
    from click.testing import CliRunner

    from phlo.cli.commands.services.init import init_cmd
    from phlo.config_schema import ProjectConfig

    config.project_dir.mkdir(parents=True)
    monkeypatch.chdir(config.project_dir)
    initialized = CliRunner().invoke(init_cmd, ["--observatory-dev"])
    assert initialized.exit_code == 0, initialized.output
    overrides = config.project_dir / ".phlo/overrides/compose.yaml"
    overrides.write_text("services: {}\n")
    monkeypatch.setattr(
        observatory.golden,
        "compose_config_json",
        lambda _: {
            "networks": {"default": {"name": "owned-test-network"}},
            "services": {"phlo-api": {"image": "example.invalid/api@sha256:synthetic"}},
        },
    )
    monkeypatch.setattr(
        observatory.golden, "service_url", lambda *args: "https://synthetic.invalid"
    )
    monkeypatch.setattr(observatory, "request", lambda *args, **kwargs: {"hash": "a" * 64})

    def installed(_config, source, *args):
        monkeypatch.setattr(sys, "argv", ["-c", *args])
        exec(source, {})
        return {}

    monkeypatch.setattr(observatory, "installed", installed)
    root, issuer, _base, private_ref = oidc.prepare(
        config, {"env": "sandbox", "nessie_ref": "main"}, "example.invalid/proxy@sha256:synthetic"
    )
    project = ProjectConfig.model_validate(
        yaml.safe_load((config.project_dir / "phlo.yaml").read_text())
    )
    assert project.authentication.provider == "jwt"
    assert project.environments["denied"].nessie_ref == private_ref != "main"
    assert project.environments["denied"].dagster_location == private_ref
    assert project.environments["denied"].compose_project is None
    assert project.services.overrides["phlo-api"].environment["PHLO_AUTH_DEV_MODE"] == "false"
    fixture = json.loads((root / "fixture.json").read_text())
    proxy = fixture["services"]["login-proxy"]
    assert proxy["environment"]["OAUTH2_PROXY_OIDC_ISSUER_URL"] == issuer
    assert proxy["environment"]["OAUTH2_PROXY_COOKIE_SECURE"] == "true"
    assert "OAUTH2_PROXY_SSL_INSECURE_SKIP_VERIFY" not in proxy["environment"]
    assert proxy["environment"]["OAUTH2_PROXY_CLIENT_SECRET"] not in json.dumps(
        [definition.get("command", []) for definition in fixture["services"].values()]
    )
    if os.name == "posix":
        assert (root / "fixture.json").stat().st_mode & 0o077 == 0
        assert (root / "login.json").stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("fault", [None, "identity", "denial", "receipt"])
def test_oidc_acceptance_requires_verified_role_denial_and_honest_receipt(
    config, observatory, monkeypatch, tmp_path, fault
):
    """Controlled driver boundary; real browser/TLS proof is a separate run."""
    import release_observatory_oidc as oidc

    root = tmp_path / "owned-oidc"
    root.mkdir()
    (root / "public").mkdir()
    (root / "login.json").write_text(json.dumps({"password": "synthetic-private-password"}))
    receipt = config.project_dir / ".phlo/observatory-ready.json"
    receipt.parent.mkdir(parents=True)
    receipt.write_text(
        json.dumps(
            {
                "state": "ready" if fault == "receipt" else "verification_required",
                "browser_login_verified": False,
            }
        )
    )
    monkeypatch.setattr(
        oidc,
        "prepare",
        lambda *args: (root, "https://issuer.invalid", "https://ui.invalid", "actual-private"),
    )
    monkeypatch.setattr(oidc.Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(oidc.ssl, "create_default_context", lambda **kwargs: None)
    monkeypatch.setattr(oidc.urllib.request, "urlopen", lambda *args, **kwargs: nullcontext())
    monkeypatch.setattr(
        oidc.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(stdout="", stderr="", returncode=0),
    )
    monkeypatch.setattr(oidc.golden, "service_url", lambda *args: "https://dagster.invalid")
    monkeypatch.setattr(
        oidc.golden,
        "graphql",
        lambda *args: {
            "data": {"repositoriesOrError": {"nodes": [{"location": {"name": "actual-private"}}]}}
        },
    )
    monkeypatch.setattr(observatory, "compose", lambda *args, **kwargs: None)

    def browser(_session, *args):
        if args[0] == "eval":
            if "/api/v1/me" in args[1]:
                return {
                    "result": {
                        "status": 200,
                        "body": {
                            "subject": oidc.VIEWER,
                            "roles": ["admin" if fault == "identity" else "viewer"],
                        },
                    }
                }
            return {
                "result": 401 if "/oauth2/auth" in args[1] else 200 if fault == "denial" else 403
            }
        return {}

    monkeypatch.setattr(observatory, "_browser", browser)
    if fault:
        with pytest.raises(observatory.golden.CandidateError, match="viewer|receipt|browser login"):
            oidc.run(config, {"env": "sandbox"}, tmp_path, "synthetic-proxy")
    else:
        result = oidc.run(config, {"env": "sandbox"}, tmp_path, "synthetic-proxy")
        assert result["api_jwt_verified"] and result["browser_password_login"]
        assert result["canonical_role"] == "viewer"
        assert result["environment_denied"] and result["admin_denied"]
        assert result["logout_denied"] and result["api_no_token_denied"]


def test_minio_migration_carries_provider_rewrite_into_baseline(
    tmp_path, observatory, config, monkeypatch
) -> None:
    project = config.project_dir / ".phlo"
    project.mkdir(parents=True)
    pristine = tmp_path / "pristine"
    (pristine / ".phlo").mkdir(parents=True)
    generated = b"services:\n  minio:\n    image: ghcr.io/phlohouse/phlo-minio:0.17.1\n"
    (project / "docker-compose.yml").write_bytes(generated)
    (pristine / ".phlo/docker-compose.yml").write_bytes(generated)
    migrated = b"services:\n  minio:\n    image: ghcr.io/phlohouse/phlo-minio:0.17.4\n"
    pinned_api = "ghcr.io/phlohouse/phlo-api@sha256:" + "d" * 64
    (project / "compose.candidate.json").write_text(
        json.dumps(
            {
                "services": {
                    "minio": {"image": "ghcr.io/phlohouse/phlo-minio@sha256:" + "1" * 64},
                    "minio-setup": {"image": "ghcr.io/phlohouse/phlo-minio@sha256:" + "1" * 64},
                    "phlo-api": {"image": pinned_api},
                }
            }
        )
    )
    (project / "compose.local.yaml").write_text("# owned pins\n")
    restored = []
    calls = []

    def run(args, **_):
        calls.append(args[1:])
        if "--apply" in args:
            (project / "docker-compose.yml").write_bytes(migrated)

    def start_pins(_config, *, remove=False):
        if remove:
            (project / "compose.local.yaml").unlink()
        else:
            restored.append(json.loads((project / "compose.candidate.json").read_text()))

    monkeypatch.setattr(observatory, "installed_start_pins", start_pins)
    monkeypatch.setattr(observatory.golden, "run", run)

    observatory.migrate_minio_image(config, config, pristine)

    assert calls == [["minio", "migrate-image"], ["minio", "migrate-image", "--apply"]]
    # The pristine baseline is left alone; the migration's own rewrite record covers it.
    assert (pristine / ".phlo/docker-compose.yml").read_bytes() == generated
    # Every other service stays digest-pinned; MinIO keeps the migrated image.
    assert restored == [{"services": {"phlo-api": {"image": pinned_api}}}]


def test_minio_migration_refuses_a_customized_generated_compose(
    tmp_path, observatory, config, monkeypatch
) -> None:
    (config.project_dir / ".phlo").mkdir(parents=True)
    pristine = tmp_path / "pristine"
    (pristine / ".phlo").mkdir(parents=True)
    (config.project_dir / ".phlo/docker-compose.yml").write_text("services: {custom: {}}\n")
    (pristine / ".phlo/docker-compose.yml").write_text("services: {}\n")
    monkeypatch.setattr(
        observatory.golden, "run", lambda *_, **__: pytest.fail("migration must not run")
    )

    with pytest.raises(observatory.golden.CandidateError, match="unmodified generated Compose"):
        observatory.migrate_minio_image(config, config, pristine)


def test_login_return_wait_retries_only_browser_timeouts(observatory, monkeypatch) -> None:
    import release_observatory_oidc as oidc

    calls = []

    def browser(*args):
        calls.append(args)
        if len(calls) < 3:
            raise subprocess.CalledProcessError(1, "agent-browser", output="Wait timed out")
        return {}

    monkeypatch.setattr(oidc.observatory, "_browser", browser)
    oidc.wait_for_login_return("session")
    assert len(calls) == 3

    def denied(*args):
        raise subprocess.CalledProcessError(1, "agent-browser", output="net::ERR_CERT")

    monkeypatch.setattr(oidc.observatory, "_browser", denied)
    with pytest.raises(subprocess.CalledProcessError):
        oidc.wait_for_login_return("session")


def test_installed_start_streams_pull_output_and_keeps_other_output_private(
    monkeypatch, observatory, config
):
    calls = []
    monkeypatch.setattr(observatory, "installed_start_pins", lambda _config: None)
    monkeypatch.setattr(
        observatory.golden,
        "compose_config_json",
        lambda _config: {"services": {"api": {"image": "ghcr.io/example/api@sha256:" + "0" * 64}}},
    )

    def run(args, *, cwd, capture_output=False, env=None):
        calls.append((args, capture_output))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(observatory.golden, "run", run)
    observatory.start(config)
    pull = [capture for args, capture in calls if args[-1] == "pull"]
    assert pull == [False]
    starts = [capture for args, capture in calls if args[-2:] == ["services", "start"]]
    assert starts == [True]


@pytest.mark.parametrize(
    ("provenance", "accepted"),
    [
        ({"rehearsal": True}, True),
        ({"rehearsal": False}, False),
        ({"rehearsal": "true"}, False),
        ({}, False),
        (None, False),
    ],
)
def test_only_a_rehearsal_may_shorten_the_upgrade_journey(
    tmp_path, config, observatory, provenance, accepted
):
    staging = tmp_path / "candidate"
    staging.mkdir()
    if provenance is not None:
        (staging / "provenance.json").write_text(json.dumps(provenance))
    staged = replace(config, staging_dir=staging)
    observatory.require_upgrade_scope(staged, "full")
    observatory.require_upgrade_scope(replace(config, staging_dir=None), "full")
    with pytest.raises(observatory.golden.CandidateError, match="Unknown upgrade scope"):
        observatory.require_upgrade_scope(staged, "partial")
    if accepted:
        observatory.require_upgrade_scope(staged, "upgrade")
    else:
        with pytest.raises(observatory.golden.CandidateError, match="rehearsal candidate"):
            observatory.require_upgrade_scope(staged, "upgrade")


@pytest.mark.parametrize("scope", ["full", "upgrade"])
def test_upgrade_scope_stops_after_the_upgrade_only_checks(
    tmp_path, config, observatory, monkeypatch, scope
):
    """Synthetic call-order contract: the shortened upgrade still proves the upgrade."""
    calls: list[str] = []

    def record(name, value=None):
        def action(*_args, **_kwargs):
            calls.append(name)
            return value if value is not None else {name: True}

        return action

    golden = observatory.golden
    monkeypatch.setattr(golden, "verify_candidate_bom", record("verify_bom"))
    monkeypatch.setattr(golden, "install_operator_from_bom", record("install", (None, ["w"])))
    monkeypatch.setattr(golden, "run", record("run"))
    monkeypatch.setattr(golden, "service_url", lambda *_args: "http://api")
    monkeypatch.setattr(observatory, "initialize", record("initialize"))
    monkeypatch.setattr(observatory, "installed", record("installed", {"phlo": "0.19.0"}))
    monkeypatch.setattr(observatory, "verify_ports", record("ports"))
    monkeypatch.setattr(observatory, "start", record("start"))
    monkeypatch.setattr(observatory, "binds_environments", lambda _config: False)
    monkeypatch.setattr(observatory, "legacy_target", record("legacy_target", {"env": "dev"}))
    monkeypatch.setattr(observatory, "target", record("target", {"env": "dev"}))
    monkeypatch.setattr(observatory, "seed", record("seed"))
    monkeypatch.setattr(observatory, "transition", record("transition"))
    monkeypatch.setattr(observatory, "verify_data", record("verify_data"))
    monkeypatch.setattr(observatory, "compose", record("compose"))
    monkeypatch.setattr(observatory, "wait_ready", record("wait_ready"))
    monkeypatch.setattr(observatory, "verify_overview", record("overview"))
    ready = {
        "capabilities": {
            "query_preview": [{"state": "configured", "reason_code": "backend_reachable"}]
        }
    }
    disabled = {"capabilities": {"query_preview": [{"state": "disabled"}]}}
    responses = iter([ready, disabled])
    monkeypatch.setattr(observatory, "request", lambda *_args, **_kwargs: next(responses))
    monkeypatch.setattr(observatory, "provision_preview", record("provision", ["image"]))
    monkeypatch.setattr(observatory, "verify_preview_runtime", record("preview_runtime"))

    class Stop(Exception):
        pass

    def browser(*_args, **_kwargs):
        calls.append("browser_journey")
        raise Stop

    monkeypatch.setattr(observatory, "browser_journey", browser)
    old = replace(config, project_dir=tmp_path / "upgrade", bom={"artifacts": []})
    (old.project_dir / ".phlo").mkdir(parents=True)
    candidate = replace(old, operator_env=tmp_path / "candidate-operator")

    def go():
        return observatory.run_one(
            old, candidate=candidate, artifacts=tmp_path / "artifacts", upgrade_scope=scope
        )

    if scope == "upgrade":
        result, wheels = go()
        assert wheels == ["w"]
        assert result["upgrade_scope"] == "upgrade"
        assert {"seed", "transition", "readiness", "overview"} <= set(result)
        assert "verify_data" in calls
        assert "provision" not in calls and "browser_journey" not in calls
    else:
        # The full journey carries on to provisioning, browser and OIDC.
        with pytest.raises(Stop):
            go()
        assert calls.index("provision") < calls.index("browser_journey")


@pytest.mark.parametrize("bound", [False, True])
def test_upgrade_keeps_the_environment_a_bound_release_already_wrote(
    tmp_path, config, observatory, monkeypatch, bound
):
    """0.20.0 on writes its own environment binding; only older releases get one appended."""
    golden = observatory.golden
    seen: dict = {}
    monkeypatch.setattr(golden, "verify_candidate_bom", lambda *_a, **_k: None)
    monkeypatch.setattr(golden, "install_operator_from_bom", lambda *_a, **_k: (None, ["w"]))
    monkeypatch.setattr(observatory, "initialize", lambda *_a, **_k: None)
    monkeypatch.setattr(observatory, "installed", lambda *_a, **_k: {"phlo": "0.20.0"})
    monkeypatch.setattr(observatory, "verify_ports", lambda *_a, **_k: None)
    monkeypatch.setattr(observatory, "start", lambda *_a, **_k: None)
    monkeypatch.setattr(observatory, "binds_environments", lambda _config: bound)
    monkeypatch.setattr(observatory, "legacy_target", lambda _config: {"env": "retained"})
    monkeypatch.setattr(observatory, "target", lambda _config: {"env": "sandbox"})
    monkeypatch.setattr(
        observatory, "seed", lambda _config, binding: seen.setdefault("seed", binding)
    )

    class Stop(Exception):
        pass

    def transition(_old, _new, binding, _pristine, *, bound):
        seen["transition"] = (binding["env"], bound)
        raise Stop

    monkeypatch.setattr(observatory, "transition", transition)
    old = replace(config, project_dir=tmp_path / "upgrade", bom={"artifacts": []})
    (old.project_dir / ".phlo").mkdir(parents=True)
    candidate = replace(old, operator_env=tmp_path / "candidate-operator")
    with pytest.raises(Stop):
        observatory.run_one(old, candidate=candidate, artifacts=tmp_path / "artifacts")
    env = "sandbox" if bound else "retained"
    assert seen == {"seed": {"env": env}, "transition": (env, bound)}


def test_requests_sign_in_only_through_the_gateway(config, observatory, monkeypatch):
    """The local token goes to gateway-published URLs and nowhere else."""
    seen = {}

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return b"{}"

    def urlopen(request, timeout):
        seen[request.full_url] = request.get_header("Authorization")
        return Response()

    monkeypatch.setattr(observatory.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(observatory.golden, "local_access_token", lambda: "local-token")
    monkeypatch.setitem(observatory._SIGN_IN, "origins", {"http://127.0.0.1:4100"})
    observatory.request("http://127.0.0.1:4100/api/v1/me")
    observatory.request("http://127.0.0.1:19120/api/v2/trees")
    # Dagster's GraphQL behind the gateway takes the local token in place of
    # the service token, which the gateway does not accept.
    observatory.golden.graphql("http://127.0.0.1:4100/graphql", "{x}", {}, "service-token")
    observatory.golden.graphql("http://127.0.0.1:19120/graphql", "{x}", {}, "service-token")
    assert seen == {
        "http://127.0.0.1:4100/api/v1/me": "Bearer local-token",
        "http://127.0.0.1:19120/api/v2/trees": None,
        "http://127.0.0.1:4100/graphql": "Bearer local-token",
        "http://127.0.0.1:19120/graphql": "Bearer service-token",
    }


def _project_that_reads_runtime_secrets(project_dir: Path) -> None:
    """A generated Compose file that takes secrets from PHLO_PROJECT_SECRETS."""
    phlo_dir = project_dir / ".phlo"
    phlo_dir.mkdir(parents=True)
    (phlo_dir / "docker-compose.yml").write_text(
        "services: {}\n# PHLO_PROJECT_SECRETS\n", encoding="utf-8"
    )


def _operator_that_needs_the_project(operator_env: Path) -> None:
    """Stand in for `phlo secrets exec`, which resolves `.phlo` from the cwd."""
    bindir = operator_env / "bin"
    bindir.mkdir(parents=True)
    script = bindir / "phlo"
    script.write_text(
        """#!/usr/bin/env python3
import sys
from pathlib import Path

args = sys.argv[1:]
if args[:2] != ["secrets", "exec"]:
    raise SystemExit(2)
if not (Path.cwd() / ".phlo").is_dir():
    sys.stderr.write("No .phlo directory here\\n")
    raise SystemExit(1)
command = args[2:]
if command[:1] == ["--"]:
    command = command[1:]
if any("metadata_schema" in part for part in command):
    sys.stdout.write('{"state": "current"}\\n')
raise SystemExit(0)
""",
        encoding="utf-8",
    )
    script.chmod(0o755)


def test_database_restore_reads_secrets_from_the_project(
    config, observatory, monkeypatch, tmp_path
):
    """Restore must run Compose in the project so `phlo secrets exec` finds `.phlo`."""
    _project_that_reads_runtime_secrets(config.project_dir)
    _operator_that_needs_the_project(config.operator_env)
    backup = tmp_path / "postgres-before.dump"
    backup.write_bytes(b"dump")
    snapshots = {"public.items": {"rows": 2, "digest": "abc"}}
    monkeypatch.setattr(observatory, "database_snapshot", lambda *_args: snapshots)
    monkeypatch.setattr(observatory, "compose", lambda *args, **kwargs: None)
    assert observatory.verify_database_restore(config, backup) == {
        "restored_and_compared": True,
        "tables": 1,
    }


def test_upgrade_backup_and_schema_check_read_secrets_from_the_project(
    config, observatory, monkeypatch
):
    """Dump listing and the metadata-schema check need the retained project cwd."""
    previous = config
    candidate = replace(config, operator_env=config.operator_env.parent / "candidate-operator")
    _project_that_reads_runtime_secrets(previous.project_dir)
    _operator_that_needs_the_project(previous.operator_env)
    _operator_that_needs_the_project(candidate.operator_env)
    (previous.project_dir / "phlo.yaml").write_text("name: acceptance\n", encoding="utf-8")
    for name in ("retained-jvm.config", "retained-dagster.yaml"):
        (previous.project_dir / name).write_text("retained\n", encoding="utf-8")
    (previous.project_dir / ".phlo/retained-provider-note.txt").write_text(
        "retained\n", encoding="utf-8"
    )
    monkeypatch.setattr(observatory.golden, "compose_config_json", lambda _: {"services": {}})
    monkeypatch.setattr(observatory, "compose", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        observatory,
        "verify_database_restore",
        lambda *_args, **_kwargs: {"restored_and_compared": True, "tables": 1},
    )
    monkeypatch.setattr(observatory.golden, "verify_candidate_bom", lambda *_a, **_k: None)
    monkeypatch.setattr(
        observatory.golden, "install_operator_from_bom", lambda *_a, **_k: (None, ["w"])
    )
    monkeypatch.setattr(
        observatory,
        "review_upgrade_plan",
        lambda *_a, **_k: {"migrations": [], "conflict": False, "token": "t"},
    )
    monkeypatch.setattr(observatory.golden, "run", lambda *_a, **_k: None)
    monkeypatch.setattr(observatory, "installed", lambda *_a, **_k: {})
    monkeypatch.setattr(observatory, "installed_start_pins", lambda *_a, **_k: None)
    monkeypatch.setattr(observatory.golden, "pin_candidate_images", lambda *_a, **_k: None)
    assert observatory.transition(
        previous, candidate, {"env": "sandbox"}, previous.project_dir, bound=True
    ) == {
        "reviewed_plan_applied_twice": True,
        "minio_image_migrated": False,
        "verified_database_backup": True,
        "database_restore": {"restored_and_compared": True, "tables": 1},
        "retained_project": True,
        "schema": "compatible",
    }
