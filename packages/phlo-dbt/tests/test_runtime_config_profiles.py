"""Tests for engine-aware dbt profile generation and preservation."""

from __future__ import annotations

import pytest
import yaml
from phlo.exceptions import PhloConfigError

from phlo_dbt.runtime_config import (
    GENERATED_PROFILE_MARKER,
    DbtRuntimeConfig,
    write_dbt_profile,
)

# ---------------------------------------------------------------------------
# Engine-aware payload + foreign-engine preservation (#772 / #773)
# ---------------------------------------------------------------------------


def test_an_engine_that_no_package_describes_is_refused() -> None:
    config = DbtRuntimeConfig(engine_type="sparrow", password="secret")
    with pytest.raises(PhloConfigError, match="how dbt connects to 'sparrow'"):
        config.to_profile_payload()


def test_a_users_own_profile_for_an_engine_that_phlo_does_not_know_is_kept(tmp_path) -> None:
    own = "phlo:\n  target: dev\n  outputs:\n    dev:\n      type: sparrow\n      nest: tree\n"
    (tmp_path / "profiles.yml").write_text(own, encoding="utf-8")
    path = write_dbt_profile(DbtRuntimeConfig(engine_type="sparrow"), tmp_path)
    assert path.read_text(encoding="utf-8") == own


def test_trino_payload_shape_unchanged() -> None:
    config = DbtRuntimeConfig()
    output = config.to_profile_payload()[config.profile_name]["outputs"][config.target_name]
    assert output["type"] == "trino"
    assert {"method", "catalog", "http_scheme", "user", "host", "port"} <= set(output)


def test_write_dbt_profile_preserves_foreign_engine(tmp_path) -> None:
    profiles_dir = tmp_path / "profiles"
    existing = (
        "myproj:\n"
        "  target: prod\n"
        "  outputs:\n"
        "    prod:\n"
        "      type: clickhouse\n"
        "      user: svc\n"
        "      password: pw\n"
        "      host: ch\n"
        "      port: 8123\n"
        "      schema: marts\n"
    )
    profiles_dir.mkdir()
    (profiles_dir / "profiles.yml").write_text(existing, encoding="utf-8")

    config = DbtRuntimeConfig()  # trino defaults
    result = write_dbt_profile(config, profiles_dir)

    assert result == profiles_dir / "profiles.yml"
    assert "type: clickhouse" in result.read_text(encoding="utf-8")


def test_write_dbt_profile_overwrites_same_engine(tmp_path) -> None:
    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "profiles.yml").write_text(
        "dev:\n  target: dev\n  outputs:\n    dev:\n      type: trino\n",
        encoding="utf-8",
    )

    write_dbt_profile(DbtRuntimeConfig(), profiles_dir)
    content = (profiles_dir / "profiles.yml").read_text(encoding="utf-8")
    assert "type: trino" in content


def test_trino_sign_in_puts_the_password_in_the_profile() -> None:
    config = DbtRuntimeConfig(
        method="ldap", user="phlo-dagster", password="secret", http_scheme="https"
    )
    output = config.to_profile_payload()[config.profile_name]["outputs"][config.target_name]
    assert output["method"] == "ldap"
    assert output["user"] == "phlo-dagster"
    assert output["password"] == "secret"


def test_trino_without_sign_in_carries_no_password() -> None:
    config = DbtRuntimeConfig(password="secret")
    output = config.to_profile_payload()[config.profile_name]["outputs"][config.target_name]
    assert "password" not in output


# Project-added targets survive regeneration (#1541)


def test_project_added_targets_are_kept_next_to_phlos(tmp_path) -> None:
    path = write_dbt_profile(DbtRuntimeConfig(), tmp_path)
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    payload["phlo"]["outputs"]["snowflake"] = {"type": "snowflake", "account": "acme"}
    payload["other_project"] = {"target": "x", "outputs": {"x": {"type": "postgres"}}}
    path.write_text(GENERATED_PROFILE_MARKER + "\n" + yaml.safe_dump(payload), encoding="utf-8")

    write_dbt_profile(DbtRuntimeConfig(schema="marts"), tmp_path)

    merged = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert merged["phlo"]["outputs"]["snowflake"] == {"type": "snowflake", "account": "acme"}
    assert merged["phlo"]["outputs"]["dev"]["schema"] == "marts"
    assert merged["phlo"]["target"] == "dev"
    assert merged["other_project"]["outputs"]["x"]["type"] == "postgres"


def test_a_users_own_profile_with_phlos_engine_keeps_its_other_targets(tmp_path) -> None:
    (tmp_path / "profiles.yml").write_text(
        "phlo:\n"
        "  target: dev\n"
        "  outputs:\n"
        "    dev:\n      type: trino\n      host: old\n"
        "    warehouse:\n      type: snowflake\n      account: acme\n",
        encoding="utf-8",
    )

    write_dbt_profile(DbtRuntimeConfig(), tmp_path)

    merged = yaml.safe_load((tmp_path / "profiles.yml").read_text(encoding="utf-8"))
    assert merged["phlo"]["outputs"]["warehouse"]["account"] == "acme"
    assert merged["phlo"]["outputs"]["dev"]["host"] == "trino"


def test_each_target_phlo_runs_is_kept(tmp_path) -> None:
    write_dbt_profile(DbtRuntimeConfig(target_name="dev"), tmp_path)
    write_dbt_profile(DbtRuntimeConfig(target_name="prod"), tmp_path)

    merged = yaml.safe_load((tmp_path / "profiles.yml").read_text(encoding="utf-8"))
    assert set(merged["phlo"]["outputs"]) == {"dev", "prod"}
    assert merged["phlo"]["target"] == "prod"


def test_an_unreadable_users_profile_is_refused_not_replaced(tmp_path) -> None:
    (tmp_path / "profiles.yml").write_text("phlo: [unclosed\n", encoding="utf-8")

    with pytest.raises(ValueError, match="not valid YAML"):
        write_dbt_profile(DbtRuntimeConfig(), tmp_path)
    assert (tmp_path / "profiles.yml").read_text(encoding="utf-8") == "phlo: [unclosed\n"


def test_a_profile_from_an_older_release_is_still_phlos(tmp_path) -> None:
    old_marker = (
        "# Generated by phlo for the project's query engine; delete this line to keep your edits."
    )
    (tmp_path / "profiles.yml").write_text(
        old_marker + "\nphlo:\n  target: dev\n  outputs:\n    dev:\n      type: clickhouse\n",
        encoding="utf-8",
    )

    write_dbt_profile(DbtRuntimeConfig(), tmp_path)

    text = (tmp_path / "profiles.yml").read_text(encoding="utf-8")
    assert text.startswith(GENERATED_PROFILE_MARKER)
    assert yaml.safe_load(text)["phlo"]["outputs"]["dev"]["type"] == "trino"


def test_a_users_own_profile_keeps_its_comments_and_stays_theirs(tmp_path) -> None:
    """Rewriting phlo's target leaves the user's notes in place and adds no marker."""
    text = (
        "# Our warehouse targets: ask the data team before changing them.\n"
        "phlo:\n"
        "  target: dev\n"
        "  outputs:\n"
        "    dev:\n      type: trino\n      host: old\n"
        "    # Finance reads from Snowflake.\n"
        "    warehouse:\n      type: snowflake\n      account: acme\n"
    )
    (tmp_path / "profiles.yml").write_text(text, encoding="utf-8")

    write_dbt_profile(DbtRuntimeConfig(), tmp_path)

    written = (tmp_path / "profiles.yml").read_text(encoding="utf-8")
    assert written.startswith("# Our warehouse targets: ask the data team before changing them.\n")
    assert "    # Finance reads from Snowflake.\n" in written
    assert GENERATED_PROFILE_MARKER not in written
    assert yaml.safe_load(written)["phlo"]["outputs"]["dev"]["host"] == "trino"


def test_notes_added_to_a_generated_profile_are_kept(tmp_path) -> None:
    write_dbt_profile(DbtRuntimeConfig(target_name="dev"), tmp_path)
    path = tmp_path / "profiles.yml"
    marker, _, body = path.read_text(encoding="utf-8").partition("\n")
    path.write_text(f"{marker}\n# Prod is for the nightly run only.\n{body}", encoding="utf-8")

    write_dbt_profile(DbtRuntimeConfig(target_name="prod"), tmp_path)

    written = path.read_text(encoding="utf-8")
    assert written.startswith(f"{GENERATED_PROFILE_MARKER}\n# Prod is for the nightly run only.\n")
    assert set(yaml.safe_load(written)["phlo"]["outputs"]) == {"dev", "prod"}
