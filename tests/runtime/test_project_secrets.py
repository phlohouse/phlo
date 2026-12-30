"""Project secrets are encrypted at rest and read the same way everywhere."""

from __future__ import annotations

import os
import subprocess
import sys
import tarfile
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner
from pyrage import x25519

from phlo.config import age_keys
from phlo.config import project_secrets as store
from phlo.config.layout import SHARED_LAYOUT_MARKER

if TYPE_CHECKING:
    from pathlib import Path

_PRINT_ENV = (
    "import os, sys; "
    "sys.exit(0 if os.environ['API_TOKEN'] == 'tok' "
    "and 'API_TOKEN=tok' in os.environ['PHLO_PROJECT_SECRETS'] else 3)"
)


@pytest.fixture
def key_file(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "home" / "keys.txt"
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(path))
    monkeypatch.delenv("SOPS_AGE_KEY", raising=False)
    return path


@pytest.fixture
def phlo_dir(tmp_path) -> Path:
    phlo_dir = tmp_path / "project" / ".phlo"
    (phlo_dir / "secrets").mkdir(parents=True)
    (phlo_dir / "overrides").mkdir()
    (phlo_dir / ".gitignore").write_text(SHARED_LAYOUT_MARKER + "\n*\n")
    return phlo_dir


def test_a_new_project_gets_encrypted_secrets_and_a_private_key(key_file, phlo_dir):
    path = store.write_project_secrets(
        phlo_dir, {"POSTGRES_PASSWORD": "pw-1", "TOKEN": "t"}, encrypt=True
    )

    assert path == phlo_dir / "secrets.sops.env"
    assert "pw-1" not in path.read_text()
    assert not (phlo_dir / "secrets" / ".env").exists()
    assert store.read_project_secrets(phlo_dir) == {"POSTGRES_PASSWORD": "pw-1", "TOKEN": "t"}
    if os.name == "posix":
        assert key_file.stat().st_mode & 0o777 == 0o600
        assert path.stat().st_mode & 0o777 == 0o600
    identity = age_keys.load_identities()[0]
    assert store.project_recipients(phlo_dir) == [age_keys.public_key(identity)]


def test_an_existing_key_is_reused_not_replaced(key_file, phlo_dir):
    identity = x25519.Identity.generate()
    key_file.parent.mkdir(parents=True)
    key_file.write_text(f"# existing\n{identity}\n")

    store.write_project_secrets(phlo_dir, {"A": "1"}, encrypt=True)

    assert key_file.read_text() == f"# existing\n{identity}\n"
    assert store.project_recipients(phlo_dir) == [str(identity.to_public())]


def test_rewriting_unchanged_secrets_keeps_the_file_and_a_change_touches_one_line(
    key_file, phlo_dir
):
    path = store.write_project_secrets(phlo_dir, {"A": "1", "B": "2"}, encrypt=True)
    before = path.read_bytes()

    store.write_project_secrets(phlo_dir, {"A": "1", "B": "2"}, encrypt=True)
    assert path.read_bytes() == before

    store.update_project_secrets(phlo_dir, {"B": "3"})
    old_lines = before.decode().splitlines()
    new_lines = path.read_text().splitlines()
    assert new_lines[0] == old_lines[0]  # A kept its ciphertext
    assert new_lines[1] != old_lines[1]
    assert store.read_project_secrets(phlo_dir) == {"A": "1", "B": "3"}


def test_the_same_secrets_in_another_order_keep_the_committed_file(key_file, phlo_dir):
    """Windows discovers plugins in another order; the shared layout must not change."""
    path = store.write_project_secrets(phlo_dir, {"A": "1", "B": "2", "C": "3"}, encrypt=True)
    before = path.read_bytes()

    store.write_project_secrets(phlo_dir, {"C": "3", "A": "1", "B": "2"}, encrypt=True)

    assert path.read_bytes() == before


def test_secrets_layer_is_decrypted_with_the_secrets_precedence(key_file, phlo_dir):
    (phlo_dir / "overrides" / ".env").write_text("SHARED=default\nONLY_DEFAULT=x\n")
    store.write_project_secrets(phlo_dir, {"SHARED": "secret"}, encrypt=True)

    assert store.project_env_values(phlo_dir) == {"SHARED": "secret", "ONLY_DEFAULT": "x"}


def test_both_forms_at_once_are_refused(key_file, phlo_dir):
    store.write_project_secrets(phlo_dir, {"A": "1"}, encrypt=True)
    (phlo_dir / "secrets" / ".env").write_text("A=2\n")

    with pytest.raises(store.ProjectSecretsError, match="both exist"):
        store.read_project_secrets(phlo_dir)


def test_without_the_key_reading_fails_closed_and_says_how_to_fix_it(
    key_file, phlo_dir, monkeypatch, tmp_path
):
    store.write_project_secrets(phlo_dir, {"A": "1"}, encrypt=True)
    recipient = store.project_recipients(phlo_dir)[0]
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(tmp_path / "elsewhere" / "keys.txt"))

    with pytest.raises(store.SecretsUnavailableError) as raised:
        store.read_project_secrets(phlo_dir)

    message = str(raised.value)
    assert recipient in message
    assert str(tmp_path / "elsewhere" / "keys.txt") in message


def test_a_tampered_file_is_refused(key_file, phlo_dir):
    path = store.write_project_secrets(phlo_dir, {"A": "1", "B": "2"}, encrypt=True)
    lines = path.read_text().splitlines()
    a_value = lines[0].split("=", 1)[1]
    b_value = lines[1].split("=", 1)[1]
    lines[0], lines[1] = f"A={b_value}", f"B={a_value}"
    path.write_text("\n".join(lines) + "\n")
    store._cache.clear()

    with pytest.raises(store.ProjectSecretsError, match="changed without its key"):
        store.read_project_secrets(phlo_dir)


def test_encrypt_folds_plaintext_in_and_decrypt_turns_it_back(key_file, phlo_dir):
    plaintext = phlo_dir / "secrets" / ".env"
    plaintext.write_text('# generated\nPOSTGRES_PASSWORD="quoted"\nOTHER=x\n')

    store.encrypt_project_secrets(phlo_dir)

    assert not plaintext.exists()
    assert store.secrets_form(phlo_dir) == "encrypted"
    assert store.read_project_secrets(phlo_dir) == {"POSTGRES_PASSWORD": "quoted", "OTHER": "x"}

    store.decrypt_project_secrets(phlo_dir)

    assert store.secrets_form(phlo_dir) == "plaintext"
    assert plaintext.read_text() == "POSTGRES_PASSWORD=quoted\nOTHER=x\n"


def test_legacy_layout_cannot_be_encrypted(key_file, tmp_path):
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env.local").write_text("A=1\n")

    with pytest.raises(store.ProjectSecretsError, match="services migrate"):
        store.encrypt_project_secrets(phlo_dir)


def test_recipients_can_be_added_and_removed_with_key_rotation(key_file, phlo_dir, monkeypatch):
    store.write_project_secrets(phlo_dir, {"A": "1"}, encrypt=True)
    mine = store.project_recipients(phlo_dir)[0]
    teammate = x25519.Identity.generate()

    store.add_recipient(phlo_dir, str(teammate.to_public()))
    assert store.project_recipients(phlo_dir) == [mine, str(teammate.to_public())]
    shared_copy = (phlo_dir / "secrets.sops.env").read_text()

    monkeypatch.setenv("SOPS_AGE_KEY", str(teammate))
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(key_file.parent / "absent.txt"))
    store._cache.clear()
    assert store.read_project_secrets(phlo_dir) == {"A": "1"}
    monkeypatch.delenv("SOPS_AGE_KEY")
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(key_file))

    with pytest.raises(store.ProjectSecretsError, match="only recipient whose key"):
        store.remove_recipient(phlo_dir, mine)
    store.remove_recipient(phlo_dir, str(teammate.to_public()))

    assert store.project_recipients(phlo_dir) == [mine]
    # The data key was rotated: the teammate's old key opens neither file version's new key.
    from phlo.config import sops_dotenv

    new = sops_dotenv.parse((phlo_dir / "secrets.sops.env").read_text())
    old = sops_dotenv.parse(shared_copy)
    with pytest.raises(sops_dotenv.SopsDecryptError):
        sops_dotenv.data_key(new, [str(teammate)])
    assert sops_dotenv.data_key(old, [str(teammate)]) != sops_dotenv.data_key(
        new, age_keys.load_identities()
    )


def test_inside_a_container_the_delivered_file_is_read(key_file, phlo_dir, monkeypatch, tmp_path):
    store.write_project_secrets(phlo_dir, {"A": "from-file"}, encrypt=True)
    delivered = tmp_path / "run" / "phlo-project-secrets.env"
    delivered.parent.mkdir()
    delivered.write_text("A=delivered\n")
    monkeypatch.setattr(store, "RUNTIME_SECRETS_PATH", delivered)
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(tmp_path / "no-key.txt"))

    assert store.read_project_secrets(phlo_dir) == {"A": "delivered"}


def test_settings_read_encrypted_secrets_below_the_process_environment(
    key_file, phlo_dir, monkeypatch
):
    from pydantic import Field

    from phlo.config.base import BaseConfig

    class _Settings(BaseConfig):
        postgres_password: str = Field(default="")
        minio_root_password: str = Field(default="")

    store.write_project_secrets(
        phlo_dir, {"POSTGRES_PASSWORD": "from-secrets", "MINIO_ROOT_PASSWORD": "m"}, encrypt=True
    )
    (phlo_dir / "overrides" / ".env").write_text("POSTGRES_PASSWORD=from-defaults\n")
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    monkeypatch.setenv("MINIO_ROOT_PASSWORD", "from-shell")

    settings = _Settings(_project_root=phlo_dir.parent)

    assert settings.postgres_password == "from-secrets"
    assert settings.minio_root_password == "from-shell"


def test_without_the_key_settings_load_and_the_cli_explains(
    key_file, phlo_dir, monkeypatch, tmp_path
):
    from pydantic import Field

    from phlo.cli.commands.secrets import secrets_group
    from phlo.config.base import BaseConfig

    class _Settings(BaseConfig):
        postgres_password: str = Field(default="")

    store.write_project_secrets(phlo_dir, {"POSTGRES_PASSWORD": "from-secrets"}, encrypt=True)
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(tmp_path / "elsewhere" / "keys.txt"))
    monkeypatch.chdir(phlo_dir.parent)

    # Settings load on import of the CLI, so a missing key must not break them.
    assert _Settings(_project_root=phlo_dir.parent).postgres_password == ""
    status = CliRunner().invoke(secrets_group, ["status"])
    assert status.exit_code == 0
    assert "No age key on this machine opens them" in status.output

    result = subprocess.run(
        [sys.executable, "-c", "from phlo.cli.main import main; main()", "secrets", "list"],
        cwd=phlo_dir.parent,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "no age key on this machine opens them" in result.stderr


def test_compose_gets_decrypted_secrets_through_its_environment(key_file, phlo_dir, monkeypatch):
    from phlo.infrastructure import container_backend

    (phlo_dir / "docker-compose.yml").write_text("services: {}\n")
    (phlo_dir / "overrides" / ".env").write_text("PHLO_ENVIRONMENT=development\n")
    store.write_project_secrets(
        phlo_dir, {"POSTGRES_PASSWORD": "pw", "SHELL_WINS": "file"}, encrypt=True
    )
    monkeypatch.setenv("SHELL_WINS", "shell")
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    monkeypatch.setattr(container_backend, "_exported_secrets", {})
    monkeypatch.setenv("PHLO_PROJECT_SECRETS", "")
    monkeypatch.setenv("PHLO_SECRETS_REVISION", "")

    command = container_backend._compose_base_cmd(
        binary="docker", phlo_dir=phlo_dir, project_name="demo"
    )

    assert not any("secrets" in part for part in command)
    assert os.environ["POSTGRES_PASSWORD"] == "pw"
    assert os.environ["SHELL_WINS"] == "shell"
    assert os.environ["PHLO_PROJECT_SECRETS"] == "POSTGRES_PASSWORD=pw\nSHELL_WINS=file\n"

    store.update_project_secrets(phlo_dir, {"POSTGRES_PASSWORD": "rotated"})
    container_backend._compose_base_cmd(binary="docker", phlo_dir=phlo_dir, project_name="demo")
    assert os.environ["POSTGRES_PASSWORD"] == "rotated"
    monkeypatch.delenv("POSTGRES_PASSWORD")


def test_restore_refuses_a_backup_whose_secrets_this_machine_cannot_open(
    key_file, phlo_dir, tmp_path, monkeypatch
):
    from phlo.backup import project_files

    store.write_project_secrets(phlo_dir, {"A": "1"}, encrypt=True)
    source = tmp_path / "backup"
    source.mkdir()
    with tarfile.open(source / project_files.ARCHIVE_NAME, "w:gz") as tar:
        tar.add(phlo_dir / "secrets.sops.env", arcname=".phlo/secrets.sops.env")

    assert project_files.unopenable_secrets(source) is None
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(tmp_path / "other.txt"))
    problem = project_files.unopenable_secrets(source)
    assert problem is not None and "cannot be opened here" in problem


def test_restoring_a_pre_encryption_backup_drops_the_encrypted_file(key_file, phlo_dir, tmp_path):
    from phlo.backup import project_files

    project = phlo_dir.parent
    (phlo_dir / "secrets" / ".env").write_text("A=old\n")
    source = tmp_path / "backup"
    source.mkdir()
    with tarfile.open(source / project_files.ARCHIVE_NAME, "w:gz") as tar:
        tar.add(phlo_dir / "secrets", arcname=".phlo/secrets")
    evidence = {"paths": [{"path": ".phlo/secrets", "kind": "dir"}]}
    (phlo_dir / "secrets" / ".env").unlink()
    store.write_project_secrets(phlo_dir, {"A": "new"}, encrypt=True)

    project_files.restore(project, source, evidence)

    assert store.secrets_form(phlo_dir) == "plaintext"
    assert store.read_project_secrets(phlo_dir) == {"A": "old"}


def test_secrets_cli_round_trip(key_file, phlo_dir, monkeypatch):
    from phlo.cli.commands.secrets import secrets_group

    monkeypatch.chdir(phlo_dir.parent)
    (phlo_dir / "secrets" / ".env").write_text("POSTGRES_PASSWORD=pw\n")
    runner = CliRunner()

    status = runner.invoke(secrets_group, ["status"])
    assert "not encrypted and not committed" in status.output
    assert runner.invoke(secrets_group, ["encrypt"]).exit_code == 0
    assert (
        runner.invoke(secrets_group, ["set", "API_TOKEN", "--stdin"], input="tok\n").exit_code == 0
    )
    assert runner.invoke(secrets_group, ["get", "API_TOKEN"]).output == "tok\n"
    assert runner.invoke(secrets_group, ["list"]).output == "API_TOKEN\nPOSTGRES_PASSWORD\n"
    status = runner.invoke(secrets_group, ["status"])
    assert "encrypted in .phlo/secrets.sops.env" in status.output
    assert "(this machine)" in status.output
    assert runner.invoke(secrets_group, ["export"]).output == (
        "POSTGRES_PASSWORD=pw\nAPI_TOKEN=tok\n"
    )
    executed = runner.invoke(
        secrets_group, ["exec", "--", sys.executable, "-c", _PRINT_ENV], catch_exceptions=False
    )
    assert executed.exit_code == 0
    refused = runner.invoke(secrets_group, ["unset", "API_TOKEN"])
    assert refused.exit_code == 2, refused.output
    assert "cannot be recovered" in refused.stderr
    assert runner.invoke(secrets_group, ["get", "API_TOKEN"]).output == "tok\n"
    assert runner.invoke(secrets_group, ["unset", "API_TOKEN", "--yes"]).exit_code == 0
    missing = runner.invoke(secrets_group, ["get", "API_TOKEN"])
    assert missing.exit_code != 0
    assert runner.invoke(secrets_group, ["recipients"]).output.endswith("(this machine)\n")


def test_secrets_key_makes_a_key_once_and_never_shows_the_private_part(key_file):
    from phlo.cli.commands.secrets import secrets_group

    first = CliRunner().invoke(secrets_group, ["key"])
    assert first.exit_code == 0, first.output
    assert first.stdout.startswith("age1")
    assert "Back it up" in first.stderr
    assert "AGE-SECRET-KEY" not in first.output
    again = CliRunner().invoke(secrets_group, ["key"])
    assert again.output == first.stdout


def test_secrets_key_skips_a_damaged_line_before_a_usable_key(key_file):
    from phlo.cli.commands.secrets import secrets_group

    shown = CliRunner().invoke(secrets_group, ["key"]).stdout
    key_file.write_text("AGE-SECRET-KEY-1DAMAGED\n" + key_file.read_text())
    again = CliRunner().invoke(secrets_group, ["key"])
    assert again.exit_code == 0, again.output
    assert again.output == shown


def test_secrets_key_says_what_to_do_about_a_damaged_key(key_file):
    from phlo.cli.commands.secrets import secrets_group

    key_file.parent.mkdir(parents=True, exist_ok=True)
    key_file.write_text("AGE-SECRET-KEY-1DAMAGED\n")
    result = CliRunner().invoke(secrets_group, ["key"])
    assert result.exit_code == 1
    assert f"the age key in {key_file} cannot be used" in result.output
    assert "Restore it from your backup" in result.output
    assert "DAMAGED" not in result.output


def test_encrypt_refuses_a_compose_file_that_reads_the_plaintext_file(
    key_file, phlo_dir, monkeypatch
):
    from phlo.cli.commands.secrets import secrets_group

    monkeypatch.chdir(phlo_dir.parent)
    (phlo_dir / "secrets" / ".env").write_text("A=1\n")
    (phlo_dir / "docker-compose.yml").write_text(
        "services: {}\nsecrets:\n  phlo-project-secrets:\n    file: secrets/.env\n"
    )

    result = CliRunner().invoke(secrets_group, ["encrypt"])

    assert result.exit_code != 0
    assert "services init --force" in result.output
    assert store.secrets_form(phlo_dir) == "plaintext"


def test_encrypting_for_a_colleague_keeps_this_machine_and_earlier_readers(key_file, phlo_dir):
    first, second = (str(x25519.Identity.generate().to_public()) for _ in range(2))
    (phlo_dir / "secrets" / ".env").write_text("A=1\n")

    store.encrypt_project_secrets(phlo_dir, [first])
    own = store.own_recipient()[0]
    assert store.project_recipients(phlo_dir) == [own, first]
    assert store.read_project_secrets(phlo_dir) == {"A": "1"}

    store.encrypt_project_secrets(phlo_dir, [second])
    assert store.project_recipients(phlo_dir) == [own, first, second]


def test_a_value_stays_as_it_is_and_comments_stay(key_file, phlo_dir):
    path = phlo_dir / "secrets" / ".env"
    path.write_text("# From the vault\nOLD=1  # rotate me\n")

    store.update_project_secrets(phlo_dir, {"NEW": " a$b #c\"'"})

    assert store.read_project_secrets(phlo_dir) == {"OLD": "1", "NEW": " a$b #c\"'"}
    assert path.read_text().startswith("# From the vault\nOLD=1  # rotate me\n")
    assert store.secrets_form(phlo_dir) == "plaintext"


@pytest.mark.parametrize("encrypt", [True, False])
def test_a_value_of_several_lines_is_refused_in_every_form(key_file, phlo_dir, encrypt):
    with pytest.raises(store.ProjectSecretsError, match="more than one line"):
        store.write_project_secrets(phlo_dir, {"KEY": "a\nb"}, encrypt=encrypt)


def test_changes_at_the_same_time_are_all_kept(key_file, phlo_dir):
    code = (
        "import sys; from pathlib import Path; from phlo.config import project_secrets as s; "
        "s.update_project_secrets(Path(sys.argv[1]), {sys.argv[2]: 'x'})"
    )
    running = [
        subprocess.Popen([sys.executable, "-c", code, str(phlo_dir), f"K{at}"]) for at in range(5)
    ]
    assert [process.wait(60) for process in running] == [0] * 5
    assert sorted(store.read_project_secrets(phlo_dir)) == [f"K{at}" for at in range(5)]
