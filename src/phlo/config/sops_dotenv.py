"""Read and write SOPS-encrypted dotenv files with age recipients.

The files are the ones the ``sops`` command writes for a ``.env`` path, so
``sops decrypt`` and ``sops edit`` work on them and phlo reads files that
``sops`` wrote. phlo implements the format itself, so a project needs no
``sops`` binary:

* Each value is AES-256-GCM encrypted under one random 32-byte data key, with
  a 32-byte IV and the key name plus ``:`` as additional data:
  ``KEY=ENC[AES256_GCM,data:...,iv:...,tag:...,type:str]``.
* The data key is age-encrypted (ASCII armoured) to every recipient and stored
  as ``sops_age__list_<n>__map_enc`` next to ``..._map_recipient``.
* ``sops_mac`` is the upper-case hex SHA-512 of the plaintext values in file
  order, AES-GCM encrypted with ``sops_lastmodified`` as additional data. A
  file whose MAC does not match is rejected: someone changed it without the key.

Only what phlo needs is supported: age master keys in a single key group,
the default ``_unencrypted`` suffix and the suffix/regex selection options.
Anything else (Shamir key groups, comment-based selection) is refused rather
than half-read.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets as _random
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SOPS_PREFIX = "sops_"
# The sops release whose dotenv layout this module writes. sops only uses it
# to decide whether an edit should bump it, so any later sops reads the file.
SOPS_FORMAT_VERSION = "3.9.0"
DEFAULT_UNENCRYPTED_SUFFIX = "_unencrypted"
_IV_BYTES = 32
_TAG_BYTES = 16
# Prepended to the MAC input when only encrypted values are authenticated, so
# such a MAC never equals one over every value (sops.MACOnlyEncryptedInitialization).
_MAC_ONLY_ENCRYPTED_INIT = bytes.fromhex(
    "8a3fd2ad54ce66527b1034f3d147be0b0b975b3bf44f72c6fdadec8176f27d69"
)
_ENC = re.compile(r"^ENC\[AES256_GCM,data:(.+),iv:(.+),tag:(.+),type:(.+)\]")
_AGE_ENTRY = re.compile(r"^sops_age__list_(\d+)__map_(enc|recipient)$")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
_SUPPORTED_METADATA = {
    "sops_lastmodified",
    "sops_mac",
    "sops_version",
    "sops_unencrypted_suffix",
    "sops_encrypted_suffix",
    "sops_unencrypted_regex",
    "sops_encrypted_regex",
    "sops_mac_only_encrypted",
}
_SELECTION_OPTIONS = (
    "sops_unencrypted_suffix",
    "sops_encrypted_suffix",
    "sops_unencrypted_regex",
    "sops_encrypted_regex",
)
# Other master key types may sit beside the age keys: they wrap the same data
# key, so phlo keeps them when it rewrites the file and decrypts through age.
_FOREIGN_KEY_TYPES = ("sops_pgp__", "sops_kms__", "sops_gcp_kms__", "sops_azure_kv__")
_UNSUPPORTED_PREFIXES = ("sops_key_groups__", "sops_shamir_threshold", "sops_hc_vault__")


class SopsFormatError(ValueError):
    """The file is not a SOPS dotenv file phlo can read, or it was tampered with."""


class SopsDecryptError(RuntimeError):
    """None of the available age identities can open the file's data key."""


@dataclass(frozen=True)
class _Comment:
    text: str


@dataclass
class SopsDotenv:
    """A parsed SOPS dotenv file: its items in order and its metadata."""

    items: list[tuple[str, str] | _Comment]
    metadata: dict[str, str]
    age: list[dict[str, str]] = field(default_factory=list)

    @property
    def recipients(self) -> list[str]:
        """The age recipients the data key is encrypted to, in file order."""
        return [entry["recipient"] for entry in self.age if entry.get("recipient")]


def is_sops_dotenv(text: str) -> bool:
    """Whether ``text`` looks like a SOPS dotenv file (has its MAC entry)."""
    return any(line.startswith("sops_mac=") for line in text.splitlines())


def parse(text: str) -> SopsDotenv:
    """Split a SOPS dotenv file into its items and metadata without decrypting."""
    items: list[tuple[str, str] | _Comment] = []
    metadata: dict[str, str] = {}
    age: dict[int, dict[str, str]] = {}
    for line in text.split("\n"):
        if not line:
            continue
        if line.startswith("#"):
            items.append(_Comment(line[1:]))
            continue
        key, sep, value = line.partition("=")
        if not sep:
            raise SopsFormatError(f"invalid dotenv line without '=': {key[:40]!r}")
        value = value.replace("\\n", "\n")
        if key.startswith(SOPS_PREFIX):
            if match := _AGE_ENTRY.match(key):
                age.setdefault(int(match.group(1)), {})[match.group(2)] = value
            elif key.startswith(_UNSUPPORTED_PREFIXES):
                raise SopsFormatError(
                    f"{key} is not supported by phlo; use the sops command for this file"
                )
            else:
                metadata[key] = value
            continue
        items.append((key, value))
    for key in metadata:
        if key not in _SUPPORTED_METADATA and not key.startswith(_FOREIGN_KEY_TYPES):
            raise SopsFormatError(
                f"{key} is not supported by phlo; use the sops command for this file"
            )
    if "sops_mac" not in metadata or "sops_lastmodified" not in metadata:
        raise SopsFormatError("not a SOPS file: sops_mac or sops_lastmodified is missing")
    return SopsDotenv(items, metadata, [age[index] for index in sorted(age)])


def _should_encrypt(key: str, metadata: Mapping[str, str]) -> bool:
    # Mirrors sops.Tree.shouldBeEncrypted for a flat dotenv path of one key.
    encrypted = True
    suffix = metadata.get("sops_unencrypted_suffix")
    if suffix and key.endswith(suffix):
        encrypted = False
    if suffix := metadata.get("sops_encrypted_suffix"):
        encrypted = key.endswith(suffix)
    pattern = metadata.get("sops_unencrypted_regex")
    if pattern and re.search(pattern, key):
        encrypted = False
    if pattern := metadata.get("sops_encrypted_regex"):
        encrypted = re.search(pattern, key) is not None
    return encrypted


def _mac_only_encrypted(metadata: Mapping[str, str]) -> bool:
    return metadata.get("sops_mac_only_encrypted", "").strip().lower() in {"true", "1"}


def _decrypt_value(ciphertext: str, key: bytes, aad: str) -> tuple[str, str]:
    if not ciphertext:
        return "", "str"
    match = _ENC.match(ciphertext)
    if match is None:
        raise SopsFormatError("value is not in sops' ENC[AES256_GCM,...] format")
    try:
        data, iv, tag = (base64.b64decode(part, validate=True) for part in match.groups()[:3])
    except ValueError as exc:
        raise SopsFormatError("value is not valid base64") from exc
    try:
        plain = AESGCM(key).decrypt(iv, data + tag, aad.encode())
    except InvalidTag as exc:
        raise SopsFormatError(
            "a value failed authentication: the file was changed without its key"
        ) from exc
    return plain.decode("utf-8"), match.group(4)


# sops encrypts a top-level comment with the path "" plus its ":" separator.
_COMMENT_AAD = ":"


def _comment_layout(
    document: SopsDotenv, key: bytes, *, same_key: bool, new_key: bytes
) -> dict[str | None, list[str]]:
    """Comments to write, keyed by the value they come before (``None``: the end).

    With the same data key a comment keeps its ciphertext; under a new key an
    encrypted comment is encrypted again. A comment whose value is gone moves
    to the next value that remains.
    """
    layout: dict[str | None, list[str]] = {}
    pending: list[str] = []
    for item in document.items:
        if isinstance(item, _Comment):
            # sops leaves a comment unencrypted when its selection options say so.
            if same_key or _ENC.match(item.text) is None:
                pending.append(item.text)
            else:
                plain = _decrypt_value(item.text, key, _COMMENT_AAD)[0]
                pending.append(_encrypt_value(plain, new_key, _COMMENT_AAD, kind="comment"))
            continue
        if pending:
            layout.setdefault(item[0], []).extend(pending)
            pending = []
    if pending:
        layout.setdefault(None, []).extend(pending)
    return layout


def _encrypt_value(plaintext: str, key: bytes, aad: str, *, kind: str = "str") -> str:
    if not plaintext:
        return ""
    iv = _random.token_bytes(_IV_BYTES)
    sealed = AESGCM(key).encrypt(iv, plaintext.encode("utf-8"), aad.encode())
    data, tag = sealed[:-_TAG_BYTES], sealed[-_TAG_BYTES:]
    return (
        f"ENC[AES256_GCM,data:{base64.b64encode(data).decode()},"
        f"iv:{base64.b64encode(iv).decode()},tag:{base64.b64encode(tag).decode()},type:{kind}]"
    )


def _mac(values: Iterable[tuple[str, str]], metadata: Mapping[str, str]) -> str:
    digest = hashlib.sha512()
    only_encrypted = _mac_only_encrypted(metadata)
    if only_encrypted:
        digest.update(_MAC_ONLY_ENCRYPTED_INIT)
    for key, value in values:
        if not only_encrypted or _should_encrypt(key, metadata):
            digest.update(value.encode("utf-8"))
    return digest.hexdigest().upper()


def age_modules():
    """Return the ``pyrage`` module and its ``x25519`` submodule."""
    import importlib

    import pyrage

    # x25519 lives in pyrage's compiled extension; importing it by name keeps
    # static type checkers from looking for a Python file.
    return pyrage, importlib.import_module("pyrage.x25519")


def data_key(document: SopsDotenv, identities: Sequence[str]) -> bytes:
    """Open the file's data key with any of ``identities`` (AGE-SECRET-KEY-1... strings)."""
    pyrage, x25519 = age_modules()
    if not document.age:
        raise SopsDecryptError("the file has no age recipients; phlo decrypts only through age")
    parsed = []
    malformed = 0
    for identity in identities:
        try:
            parsed.append(x25519.Identity.from_str(identity))
        except pyrage.IdentityError:
            # One damaged line must not hide a valid key elsewhere in the file.
            malformed += 1
    skipped = f"; {malformed} malformed age key line(s) were skipped" if malformed else ""
    if not parsed:
        raise SopsDecryptError(f"no age identity is available{skipped}")
    for entry in document.age:
        armoured = entry.get("enc", "")
        if not armoured:
            continue
        try:
            key = pyrage.decrypt(armoured.encode("ascii"), parsed)
        except pyrage.DecryptError:
            # Not one of our recipients; try the next.
            continue
        if len(key) != 32:
            raise SopsFormatError("the decrypted data key is not 32 bytes")
        return key
    raise SopsDecryptError(
        "none of the available age keys is a recipient of this file "
        f"(recipients: {', '.join(document.recipients) or 'none'}){skipped}"
    )


def decrypt(text: str, identities: Sequence[str]) -> dict[str, str]:
    """Decrypt every value and verify the file's MAC; return names to values in file order."""
    document = parse(text)
    return decrypt_document(document, data_key(document, identities))


def decrypt_document(document: SopsDotenv, key: bytes) -> dict[str, str]:
    """Decrypt ``document`` with its data key and verify its MAC."""
    values: list[tuple[str, str]] = []
    for item in document.items:
        if isinstance(item, _Comment):
            continue
        name, raw = item
        if _should_encrypt(name, document.metadata):
            value, kind = _decrypt_value(raw, key, f"{name}:")
            if kind != "str":
                raise SopsFormatError(f"{name} has unsupported sops type {kind!r}")
        else:
            value = raw
        values.append((name, value))
    stored_mac, _ = _decrypt_value(document.metadata["sops_mac"], key, _last_modified(document))
    if not hmac.compare_digest(stored_mac, _mac(values, document.metadata)):
        raise SopsFormatError("the file's MAC does not match: it was changed without its key")
    return dict(values)


def _last_modified(document: SopsDotenv) -> str:
    return document.metadata["sops_lastmodified"]


def _armoured(key: bytes, recipient: str) -> str:
    pyrage, x25519 = age_modules()
    try:
        parsed = x25519.Recipient.from_str(recipient)
    except pyrage.RecipientError as exc:
        raise ValueError(f"{recipient!r} is not an age recipient (age1...): {exc}") from None
    return pyrage.encrypt(key, [parsed], armored=True).decode("ascii")


def validate_recipient(recipient: str) -> str:
    """Return ``recipient`` stripped when it is a valid age X25519 recipient."""
    pyrage, x25519 = age_modules()
    value = recipient.strip()
    try:
        x25519.Recipient.from_str(value)
    except pyrage.RecipientError as exc:
        raise ValueError(f"{recipient!r} is not an age recipient (age1...): {exc}") from None
    return value


def encrypt(
    values: Mapping[str, str],
    recipients: Sequence[str],
    *,
    key: bytes | None = None,
    previous: SopsDotenv | None = None,
    previous_values: Mapping[str, str] | None = None,
    previous_key: bytes | None = None,
    now: datetime | None = None,
) -> str:
    """Render ``values`` as a SOPS dotenv file encrypted to ``recipients``.

    ``key`` reuses an existing data key (and ``previous`` its other master
    keys and selection options), so a rewrite keeps every recipient able to
    read the file. Without one, a fresh data key is generated. With
    ``previous_values`` (``previous`` decrypted), an unchanged value keeps its
    ciphertext, as sops does, so a committed file's diff shows only what changed.
    Comments in ``previous`` are kept in place; ``previous_key`` (its data key)
    lets them move to a new data key.
    """
    if not recipients:
        raise ValueError("at least one age recipient is required")
    unique_recipients = list(dict.fromkeys(validate_recipient(item) for item in recipients))
    data_key_bytes = key if key is not None else _random.token_bytes(32)
    if len(data_key_bytes) != 32:
        raise ValueError("a sops data key is 32 bytes")
    metadata: dict[str, str] = {}
    if previous is not None and key is not None:
        metadata = {
            name: value
            for name, value in previous.metadata.items()
            if name not in {"sops_mac", "sops_lastmodified", "sops_version"}
        }
    if not any(name in metadata for name in _SELECTION_OPTIONS):
        metadata["sops_unencrypted_suffix"] = DEFAULT_UNENCRYPTED_SUFFIX

    reuse: dict[str, str] = {}
    if previous is not None and key is not None and previous_values is not None:
        for item in previous.items:
            if isinstance(item, _Comment):
                continue
            name, raw = item
            if name in previous_values:
                reuse[name] = raw
    old_key = key if previous is not None and key is not None else previous_key
    comments: dict[str | None, list[str]] = {}
    if previous is not None and old_key is not None:
        comments = _comment_layout(
            previous, old_key, same_key=old_key == data_key_bytes, new_key=data_key_bytes
        )
        comments = _reanchor(comments, previous, values)
    lines: list[str] = []
    ordered: list[tuple[str, str]] = []
    for name, value in values.items():
        _check_name(name)
        lines.extend(f"#{text}" for text in comments.get(name, ()))
        text = "" if value is None else str(value)
        ordered.append((name, text))
        if not _should_encrypt(name, metadata):
            stored = text
        elif name in reuse and previous_values is not None and previous_values[name] == text:
            stored = reuse[name]
        else:
            stored = _encrypt_value(text, data_key_bytes, f"{name}:")
        lines.append(f"{name}={stored.replace(chr(10), chr(92) + 'n')}")
    lines.extend(f"#{text}" for text in comments.get(None, ()))

    stamp = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    metadata["sops_lastmodified"] = stamp
    metadata["sops_mac"] = _encrypt_value(_mac(ordered, metadata), data_key_bytes, stamp)
    metadata["sops_version"] = SOPS_FORMAT_VERSION
    reusable = previous.age if previous is not None and key is not None else []
    existing = {entry.get("recipient"): entry.get("enc", "") for entry in reusable}
    for index, recipient in enumerate(unique_recipients):
        enc = existing.get(recipient) or _armoured(data_key_bytes, recipient)
        metadata[f"sops_age__list_{index}__map_enc"] = enc
        metadata[f"sops_age__list_{index}__map_recipient"] = recipient
    for name in sorted(metadata):
        lines.append(f"{name}={metadata[name].replace(chr(10), chr(92) + 'n')}")
    return "\n".join(lines) + "\n"


def _reanchor(
    layout: dict[str | None, list[str]], previous: SopsDotenv, values: Mapping[str, str]
) -> dict[str | None, list[str]]:
    """Move comments whose value was removed to the next value that remains."""
    order = [item[0] for item in previous.items if not isinstance(item, _Comment)]
    moved: dict[str | None, list[str]] = {}
    for anchor, texts in layout.items():
        target: str | None = anchor
        if anchor is not None and anchor not in values:
            later = order[order.index(anchor) + 1 :]
            target = next((name for name in later if name in values), None)
        moved.setdefault(target, []).extend(texts)
    return moved


def _check_name(name: str) -> None:
    if not isinstance(name, str) or not _NAME.match(name):
        raise ValueError(f"{name!r} is not a valid environment variable name")
    if name.startswith(SOPS_PREFIX) or name == "sops":
        raise ValueError(f"{name!r} is reserved for sops metadata")
