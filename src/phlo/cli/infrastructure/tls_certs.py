"""Generate the local CA and per-service certificates for opt-in internal TLS.

Everything lives in ``.phlo/certs`` (git-ignored, private keys ``0600``)::

    ca.crt  ca.key  ca-bundle.crt  truststore.p12  SERVICE/server.crt  SERVICE/server.key

The CA is kept across regenerations unless it is missing; leaf certificates are
rewritten when they are missing, when ``force`` is set, or when the CA changed.
Leaves are valid for ``LEAF_VALID_DAYS`` and the CA for ``CA_VALID_DAYS``.
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import re
import warnings
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from phlo.cli.infrastructure.secure_files import write_sensitive_file
from phlo.config.tls import CA_BUNDLE_FILE, TRUSTSTORE_FILE, TRUSTSTORE_PASSWORD

CA_VALID_DAYS = 3650
LEAF_VALID_DAYS = 825
EXPIRY_WARNING_DAYS = 30
CA_NAME = "ca"
_KEY_SIZE = 2048
_EXTRA_SANS = ("localhost", "127.0.0.1")


@dataclass
class TlsResult:
    """What a generation run did."""

    certs_dir: Path
    ca_created: bool = False
    issued: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CertificateExpiry:
    """Expiry of one certificate in the certs directory."""

    name: str
    not_after: dt.datetime

    @property
    def days_left(self) -> int:
        return (self.not_after - dt.datetime.now(dt.UTC)).days


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _new_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=_KEY_SIZE)


def _key_pem(key: rsa.RSAPrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")


def _cert_pem(cert: x509.Certificate) -> str:
    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


def _write_public(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="ascii")
    path.chmod(0o644)


def _load_cert(path: Path) -> x509.Certificate | None:
    try:
        return x509.load_pem_x509_certificate(path.read_bytes())
    except (OSError, ValueError):
        return None


def _load_key(path: Path) -> rsa.RSAPrivateKey | None:
    try:
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    except (OSError, ValueError, TypeError):
        return None
    return key if isinstance(key, rsa.RSAPrivateKey) else None


def _build_ca() -> tuple[rsa.RSAPrivateKey, x509.Certificate]:
    key = _new_key()
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "phlo"),
            x509.NameAttribute(NameOID.COMMON_NAME, "phlo local CA"),
        ]
    )
    now = _now()
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=CA_VALID_DAYS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_cert_sign=True,
                crl_sign=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    return key, cert


def _subject_alt_names(service: str) -> list[x509.GeneralName]:
    names: list[x509.GeneralName] = []
    for host in (service, *_EXTRA_SANS):
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(host)))
        except ValueError:
            names.append(x509.DNSName(host))
    return names


def _build_leaf(
    service: str, ca_key: rsa.RSAPrivateKey, ca_cert: x509.Certificate
) -> tuple[rsa.RSAPrivateKey, x509.Certificate]:
    key = _new_key()
    now = _now()
    cert = (
        x509.CertificateBuilder()
        .subject_name(
            x509.Name(
                [
                    x509.NameAttribute(NameOID.ORGANIZATION_NAME, "phlo"),
                    x509.NameAttribute(NameOID.COMMON_NAME, service),
                ]
            )
        )
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=LEAF_VALID_DAYS))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=True,
                key_cert_sign=False,
                crl_sign=False,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage(
                [ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH]
            ),
            critical=False,
        )
        .add_extension(x509.SubjectAlternativeName(_subject_alt_names(service)), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    return key, cert


def _public_roots() -> list[tuple[str, x509.Certificate]]:
    """Public root certificates (PEM text and parsed), so a client pointed at the bundle
    can still reach the internet. A root that cannot be parsed is skipped."""
    try:
        import certifi

        text = Path(certifi.where()).read_text(encoding="ascii")
    except (ImportError, OSError, UnicodeError):
        return []
    roots: list[tuple[str, x509.Certificate]] = []
    for block in re.findall(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", text, re.S):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                roots.append((block + "\n", x509.load_pem_x509_certificate(block.encode("ascii"))))
        except ValueError:
            continue
    return roots


def _extra_roots(certs_dir: Path) -> list[tuple[str, x509.Certificate]]:
    """CA certificates the user placed in ``certs/`` as ``*.crt``, besides the phlo CA."""
    roots: list[tuple[str, x509.Certificate]] = []
    for path in sorted(certs_dir.glob("*.crt")):
        if path.name in ("ca.crt", CA_BUNDLE_FILE):
            continue
        cert = _load_cert(path)
        if cert is not None:
            roots.append((_cert_pem(cert), cert))
    return roots


def _write_trust_files(certs_dir: Path, ca_cert: x509.Certificate) -> None:
    """Write the trust material clients mount.

    ``ca-bundle.crt`` (PEM) and ``truststore.p12`` (Java) hold the phlo CA plus the
    public roots: a client that trusts only the phlo CA could no longer reach anything
    outside the stack. ``ca.crt`` stays the phlo CA alone, for the host and libpq.
    Extra CA certificates a user drops into ``certs/`` as ``*.crt`` (a corporate
    TLS-inspecting proxy, say) join the bundle too, so every client trusts them,
    as the Dagster containers already do.
    """
    roots = [*_extra_roots(certs_dir), *_public_roots()]
    bundle = _cert_pem(ca_cert) + "".join(pem for pem, _ in roots)
    _write_public(certs_dir / CA_BUNDLE_FILE, bundle)
    entries = [pkcs12.PKCS12Certificate(ca_cert, b"phlo-ca")]
    entries += [
        pkcs12.PKCS12Certificate(root, f"root-{index}".encode("ascii"))
        for index, (_, root) in enumerate(roots)
    ]
    data = pkcs12.serialize_java_truststore(
        entries, serialization.BestAvailableEncryption(TRUSTSTORE_PASSWORD.encode("ascii"))
    )
    path = certs_dir / TRUSTSTORE_FILE
    path.write_bytes(data)
    path.chmod(0o644)


def _leaf_is_current(service_dir: Path, ca_cert: x509.Certificate, service: str) -> bool:
    cert = _load_cert(service_dir / "server.crt")
    if cert is None or _load_key(service_dir / "server.key") is None:
        return False
    if cert.issuer != ca_cert.subject:
        return False
    try:
        cert.verify_directly_issued_by(ca_cert)
        sans = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except (ValueError, TypeError, x509.ExtensionNotFound):
        return False
    wanted = {name.value for name in _subject_alt_names(service) if isinstance(name, x509.DNSName)}
    return wanted <= set(sans.get_values_for_type(x509.DNSName))


def ensure_certificates(
    certs_dir: Path,
    services: Iterable[str],
    *,
    force: bool = False,
    allow_insecure: bool = False,
) -> TlsResult:
    """Create the CA when missing and (re)issue leaf certificates for ``services``.

    ``force`` reissues every leaf; the CA is only ever recreated when its files
    are missing or unreadable, so existing trust (``.phlo/certs/ca.crt`` imported
    on a host) keeps working across rotations.
    """
    certs_dir.mkdir(parents=True, exist_ok=True)
    certs_dir.chmod(0o700)
    result = TlsResult(certs_dir)

    ca_cert = _load_cert(certs_dir / "ca.crt")
    ca_key = _load_key(certs_dir / "ca.key")
    if ca_cert is None or ca_key is None:
        ca_key, ca_cert = _build_ca()
        write_sensitive_file(certs_dir / "ca.key", _key_pem(ca_key), allow_insecure=allow_insecure)
        _write_public(certs_dir / "ca.crt", _cert_pem(ca_cert))
        result.ca_created = True
        force = True  # leaves issued by a previous CA are useless
    _write_trust_files(certs_dir, ca_cert)

    for service in sorted(set(services)):
        service_dir = certs_dir / service
        if not force and _leaf_is_current(service_dir, ca_cert, service):
            result.kept.append(service)
            continue
        service_dir.mkdir(parents=True, exist_ok=True)
        service_dir.chmod(0o700)
        key, cert = _build_leaf(service, ca_key, ca_cert)
        write_sensitive_file(
            service_dir / "server.key", _key_pem(key), allow_insecure=allow_insecure
        )
        _write_public(service_dir / "server.crt", _cert_pem(cert))
        result.issued.append(service)
    _keep_out_of_build_contexts(certs_dir.parent, [*result.issued, *result.kept])
    return result


def _keep_out_of_build_contexts(phlo_dir: Path, services: Iterable[str]) -> None:
    """Exclude the generated material from image build contexts.

    Image builds use ``.phlo`` as their context and the Dagster Dockerfile copies
    ``certs/`` into the image's trust store, so without this the private keys would
    be baked into an image layer. Only the generated names are listed; extra CA
    certificates a user drops into ``certs/`` keep working.
    """
    names = ["ca.crt", "ca.key", CA_BUNDLE_FILE, TRUSTSTORE_FILE, *sorted(set(services))]
    begin, end = "# phlo tls: begin generated", "# phlo tls: end generated"
    block = "\n".join([begin, *(f"certs/{name}" for name in names), end]) + "\n"
    target = phlo_dir / ".dockerignore"
    try:
        current = target.read_text(encoding="utf-8")
    except OSError:
        current = ""
    pattern = re.compile(re.escape(begin) + r".*?" + re.escape(end) + r"\n?", re.S)
    target.write_text(pattern.sub("", current) + block if current else block, encoding="utf-8")


def certificate_expiries(certs_dir: Path) -> list[CertificateExpiry]:
    """Return the expiry of the CA and every leaf found in ``certs_dir``."""
    found: list[CertificateExpiry] = []
    paths: Sequence[tuple[str, Path]] = [(CA_NAME, certs_dir / "ca.crt")]
    if certs_dir.is_dir():
        paths = [
            *paths,
            *(
                (child.name, child / "server.crt")
                for child in sorted(certs_dir.iterdir())
                if child.is_dir()
            ),
        ]
    for name, path in paths:
        cert = _load_cert(path)
        if cert is not None:
            found.append(CertificateExpiry(name, cert.not_valid_after_utc))
    return found
