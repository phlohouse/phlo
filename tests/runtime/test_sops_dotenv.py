"""phlo reads and writes the SOPS dotenv format that the sops command uses."""

from __future__ import annotations

import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pyrage
import pytest
from pyrage import x25519

from phlo.config import sops_dotenv

# From sops' own functional tests (getsops/sops functional-tests/res/format.enc.env,
# MPL-2.0), written by sops 3.13.1. The data key was opened with sops' published
# test PGP key; the PGP metadata is left out because phlo decrypts through age.
SOPS_WRITTEN = (
    "foo =ENC[AES256_GCM,data:XBV7lQ==,iv:d1FvB2AftTKfYFDO2XspPuv5IKcRhrljmRNCtbWoj7Q=,"
    "tag:pprVAdWf3q4Bb4oRPXZlBQ==,type:str]\n"
    "sops_lastmodified=2026-05-22T20:15:29Z\n"
    "sops_mac=ENC[AES256_GCM,data:evEAiDYeDG8/wtRoQbbpbjsGYvSct7SGOsFVKnph18e+6xQ9xqV6IwAtkxl"
    "fAizUpnkJSYvzebj5ZwI93DEl+lr8gA+JKTxw7YtEr9NejTz6lXaJtjKUZ9dmzqWkUoI/rexbaMncet9SLeKldrpG"
    "wA2DNdwjBYGj5FI8nRuN6DU=,iv:fQ864RUZhmoDzyLaYV1ET3faFHnlOszNAtddT1/nAoo=,"
    "tag:c98HSPfDpN7abMb66clDWw==,type:str]\n"
    "sops_unencrypted_suffix=_unencrypted\n"
    "sops_version=3.13.1\n"
)
SOPS_DATA_KEY = bytes.fromhex("322d9a97997823fb2bf42f55a6c26100cbaf0520cf88bb7ebee1cf47dd6d318d")

# From sops' age key source tests (getsops/sops age/keysource_test.go, MPL-2.0):
# an armoured data key written by age for this identity.
SOPS_AGE_IDENTITY = "AGE-SECRET-KEY-1G0Q5K9TV4REQ3ZSQRMTMG8NSWQGYT0T7TZ33RAZEE0GZYVZN0APSU24RK7"
SOPS_AGE_RECIPIENT = "age1lzd99uklcjnc0e7d860axevet2cz99ce9pq6tzuzd05l5nr28ams36nvun"
SOPS_AGE_ENCRYPTED = """-----BEGIN AGE ENCRYPTED FILE-----
YWdlLWVuY3J5cHRpb24ub3JnL3YxCi0+IFgyNTUxOSBvY2t2NkdLUGRvY3l2OGNy
MVJWcUhCOEZrUG8yeCtnRnhxL0I5NFk4YjJFCmE4SVQ3MEdyZkFqRWpSa2F0NVhF
VDUybzBxdS9nSGpHSVRVMUI0UEVqZkkKLS0tIGJjeGhNQ0Y5L2VZRVVYSm90djFF
bzdnQ3UwTGljMmtrbWNMV1MxYkFzUFUK4xjOZOTGdcbzuwUY/zeBXhcF+Md3e5PQ
EylloI7MNGbadPGb
-----END AGE ENCRYPTED FILE-----"""


def _identity() -> tuple[str, str]:
    identity = x25519.Identity.generate()
    return str(identity), str(identity.to_public())


def test_reads_a_file_written_by_sops():
    document = sops_dotenv.parse(SOPS_WRITTEN)

    assert sops_dotenv.decrypt_document(document, SOPS_DATA_KEY) == {"foo ": " bar"}


def test_rejects_a_sops_file_whose_value_was_swapped():
    tampered = SOPS_WRITTEN.replace("foo =", "bar =")

    with pytest.raises(sops_dotenv.SopsFormatError, match="changed without its key"):
        sops_dotenv.decrypt_document(sops_dotenv.parse(tampered), SOPS_DATA_KEY)


def test_opens_an_age_data_key_armoured_like_sops():
    document = sops_dotenv.SopsDotenv(
        items=[],
        metadata={"sops_mac": "", "sops_lastmodified": ""},
        age=[{"enc": SOPS_AGE_ENCRYPTED, "recipient": SOPS_AGE_RECIPIENT}],
    )

    # sops' fixture wraps the four bytes "data"; a real data key is 32 bytes.
    with pytest.raises(sops_dotenv.SopsFormatError, match="32 bytes"):
        sops_dotenv.data_key(document, [SOPS_AGE_IDENTITY])
    assert (
        pyrage.decrypt(SOPS_AGE_ENCRYPTED.encode(), [x25519.Identity.from_str(SOPS_AGE_IDENTITY)])
        == b"data"
    )


def test_round_trip_matches_sops_layout():
    identity, recipient = _identity()
    values = {"POSTGRES_PASSWORD": "s3cret=with=equals", "EMPTY": "", "NOTE_unencrypted": "plain"}

    text = sops_dotenv.encrypt(values, [recipient], now=datetime(2026, 12, 3, tzinfo=UTC))

    assert "s3cret" not in text
    assert "NOTE_unencrypted=plain\n" in text
    assert "EMPTY=\n" in text
    assert "sops_lastmodified=2026-12-03T00:00:00Z\n" in text
    assert f"sops_age__list_0__map_recipient={recipient}\n" in text
    assert "-----BEGIN AGE ENCRYPTED FILE-----\\n" in text
    assert text.splitlines()[0].startswith("POSTGRES_PASSWORD=ENC[AES256_GCM,data:")
    assert sops_dotenv.decrypt(text, [identity]) == values


def test_wrong_key_is_refused_and_names_the_recipients():
    _, recipient = _identity()
    other, _ = _identity()
    text = sops_dotenv.encrypt({"A": "b"}, [recipient])

    with pytest.raises(sops_dotenv.SopsDecryptError, match=recipient):
        sops_dotenv.decrypt(text, [other])


def test_rewrite_with_the_same_data_key_keeps_every_recipient():
    first, first_recipient = _identity()
    second, second_recipient = _identity()
    original = sops_dotenv.encrypt({"A": "1"}, [first_recipient, second_recipient])
    document = sops_dotenv.parse(original)
    key = sops_dotenv.data_key(document, [first])

    rewritten = sops_dotenv.encrypt(
        {"A": "1", "B": "2"}, document.recipients, key=key, previous=document
    )

    assert sops_dotenv.decrypt(rewritten, [second]) == {"A": "1", "B": "2"}


def test_unsupported_sops_features_are_refused():
    with pytest.raises(sops_dotenv.SopsFormatError, match="not supported"):
        sops_dotenv.parse("A=b\nsops_shamir_threshold=2\nsops_mac=x\nsops_lastmodified=y\n")


@pytest.mark.parametrize("name", ["sops_mac", "1BAD", "WITH SPACE", "A=B"])
def test_invalid_names_are_refused(name):
    _, recipient = _identity()
    with pytest.raises(ValueError):
        sops_dotenv.encrypt({name: "x"}, [recipient])


@pytest.mark.skipif(shutil.which("sops") is None, reason="the sops command is not installed")
def test_sops_command_decrypts_what_phlo_writes(tmp_path, monkeypatch):
    identity, recipient = _identity()
    (tmp_path / "keys.txt").write_text(identity + "\n")
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(tmp_path / "keys.txt"))
    path = tmp_path / "secrets.sops.env"
    path.write_text(sops_dotenv.encrypt({"A": "1", "B": "two words"}, [recipient]))

    result = subprocess.run(
        ["sops", "decrypt", str(path)], check=True, capture_output=True, text=True
    )

    assert result.stdout == "A=1\nB=two words\n"


def test_a_malformed_key_line_does_not_hide_a_valid_key():
    identity, recipient = _identity()
    text = sops_dotenv.encrypt({"A": "1"}, [recipient])

    assert sops_dotenv.decrypt(text, ["AGE-SECRET-KEY-1BROKEN", identity]) == {"A": "1"}
    with pytest.raises(sops_dotenv.SopsDecryptError, match="1 malformed"):
        sops_dotenv.decrypt(text, ["AGE-SECRET-KEY-1BROKEN"])


SOPS_COMMAND_FILE = (
    Path(__file__).parents[1] / "fixtures" / "sops" / "written-by-sops-3.13.3.env"
).read_text()


def _comments(text: str, key: bytes) -> list[str]:
    document = sops_dotenv.parse(text)
    return [
        sops_dotenv._decrypt_value(item.text, key, ":")[0]
        for item in document.items
        if isinstance(item, sops_dotenv._Comment)
    ]


def test_reads_an_age_file_the_sops_command_wrote():
    assert sops_dotenv.decrypt(SOPS_COMMAND_FILE, [SOPS_AGE_IDENTITY]) == {
        "POSTGRES_PASSWORD": "s3cret",
        "API_TOKEN": "two words",
        "EMPTY": "",
    }


def test_a_rewrite_keeps_the_comments_sops_wrote_in_place():
    document = sops_dotenv.parse(SOPS_COMMAND_FILE)
    key = sops_dotenv.data_key(document, [SOPS_AGE_IDENTITY])
    values = sops_dotenv.decrypt_document(document, key)

    rewritten = sops_dotenv.encrypt(
        {**values, "NEW": "x"},
        document.recipients,
        key=key,
        previous=document,
        previous_values=values,
    )

    lines = rewritten.splitlines()
    original = SOPS_COMMAND_FILE.splitlines()
    assert lines[:4] == original[:4]  # comments and unchanged values keep their bytes
    assert sops_dotenv.decrypt(rewritten, [SOPS_AGE_IDENTITY])["NEW"] == "x"


def test_a_comment_follows_its_value_and_moves_on_when_the_value_goes():
    document = sops_dotenv.parse(SOPS_COMMAND_FILE)
    key = sops_dotenv.data_key(document, [SOPS_AGE_IDENTITY])
    values = sops_dotenv.decrypt_document(document, key)
    del values["API_TOKEN"]

    rewritten = sops_dotenv.encrypt(
        values, document.recipients, key=key, previous=document, previous_values=values
    )

    names = [
        line.split("=", 1)[0] for line in rewritten.splitlines() if not line.startswith("sops_")
    ]
    assert names[:4] == [names[0], "POSTGRES_PASSWORD", names[2], "EMPTY"]
    assert names[0].startswith("#") and names[2].startswith("#")


def test_a_new_data_key_reencrypts_the_comments():
    document = sops_dotenv.parse(SOPS_COMMAND_FILE)
    old_key = sops_dotenv.data_key(document, [SOPS_AGE_IDENTITY])
    values = sops_dotenv.decrypt_document(document, old_key)
    identity, recipient = _identity()

    rotated = sops_dotenv.encrypt(values, [recipient], previous=document, previous_key=old_key)

    new_key = sops_dotenv.data_key(sops_dotenv.parse(rotated), [identity])
    assert new_key != old_key
    assert _comments(rotated, new_key) == _comments(SOPS_COMMAND_FILE, old_key)
    assert sops_dotenv.decrypt(rotated, [identity]) == values


@pytest.mark.skipif(shutil.which("sops") is None, reason="the sops command is not installed")
def test_sops_command_reads_phlos_rewrite_of_its_file_with_comments(tmp_path, monkeypatch):
    (tmp_path / "keys.txt").write_text(SOPS_AGE_IDENTITY + "\n")
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(tmp_path / "keys.txt"))
    document = sops_dotenv.parse(SOPS_COMMAND_FILE)
    old_key = sops_dotenv.data_key(document, [SOPS_AGE_IDENTITY])
    values = sops_dotenv.decrypt_document(document, old_key)
    path = tmp_path / "secrets.sops.env"
    path.write_text(
        sops_dotenv.encrypt(
            {**values, "NEW": "x"},
            [SOPS_AGE_RECIPIENT],
            previous=document,
            previous_key=old_key,
        )
    )

    result = subprocess.run(
        ["sops", "decrypt", str(path)], check=True, capture_output=True, text=True
    )

    assert result.stdout == (
        "# Generated credentials\nPOSTGRES_PASSWORD=s3cret\n"
        "# Comes before the token\nAPI_TOKEN=two words\nEMPTY=\nNEW=x\n"
    )
