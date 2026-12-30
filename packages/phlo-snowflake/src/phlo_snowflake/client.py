"""A small client for the Snowflake SQL API (v2).

One statement per request: ``POST /api/v2/statements``. A statement that
outlives the API's synchronous window answers 202 and is polled by handle;
results that span several partitions are fetched in full. Authentication is a
programmatic access token or a key-pair JWT signed with the user's RSA key
(re-signed before it expires). Values arrive as text and are converted to
Python types from the result's column metadata.
"""

from __future__ import annotations

import base64
import hashlib
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import requests
from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from phlo_snowflake.settings import SnowflakeSettings

_JWT_LIFETIME = timedelta(hours=1)
_JWT_REFRESH = timedelta(minutes=5)
_RETRYABLE = {408, 429, 500, 502, 503, 504}


class HttpSession(Protocol):
    """The part of ``requests.Session`` the client uses (tests pass a fake)."""

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        """Send one request and return its response."""
        ...


class SnowflakeError(RuntimeError):
    """A statement Snowflake refused or failed, with its SQL API code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"Snowflake {code}: {message}")
        self.code = code


@dataclass(frozen=True, slots=True)
class StatementResult:
    """Columns, Snowflake type names and converted rows of one statement."""

    columns: list[str]
    column_types: list[str]
    rows: list[tuple[Any, ...]]


def _account_for_jwt(account: str) -> str:
    """Return the account part of JWT claims: upper case, without a region."""
    return account.split(".", 1)[0].upper()


class _Auth:
    def __init__(self, settings: SnowflakeSettings) -> None:
        token = settings.snowflake_token
        key = settings.snowflake_private_key
        if settings.snowflake_private_key_file:
            if key:
                raise PhloConfigError(
                    "Set SNOWFLAKE_PRIVATE_KEY_FILE or SNOWFLAKE_PRIVATE_KEY, not both"
                )
            try:
                with Path(settings.snowflake_private_key_file).open(encoding="utf-8") as handle:
                    key = handle.read()
            except OSError as exc:
                raise PhloConfigError(
                    f"SNOWFLAKE_PRIVATE_KEY_FILE {settings.snowflake_private_key_file}: {exc}"
                ) from exc
        if token and key:
            raise PhloConfigError(
                "Set either SNOWFLAKE_TOKEN or a Snowflake private key for key-pair "
                "authentication, not both"
            )
        if not token and not key:
            raise PhloConfigError(
                "Snowflake needs SNOWFLAKE_TOKEN (a programmatic access token) or "
                "SNOWFLAKE_PRIVATE_KEY_FILE (key-pair authentication)"
            )
        if not settings.snowflake_account or not settings.snowflake_user:
            raise PhloConfigError("Snowflake needs SNOWFLAKE_ACCOUNT and SNOWFLAKE_USER")
        self.token = token or None
        self.private_key_pem = key or None
        self._account = _account_for_jwt(settings.snowflake_account)
        self._user = settings.snowflake_user.upper()
        self._jwt: tuple[str, datetime] | None = None

    def headers(self) -> dict[str, str]:
        if self.token:
            return {
                "Authorization": f"Bearer {self.token}",
                "X-Snowflake-Authorization-Token-Type": "PROGRAMMATIC_ACCESS_TOKEN",
            }
        return {
            "Authorization": f"Bearer {self._signed_jwt()}",
            "X-Snowflake-Authorization-Token-Type": "KEYPAIR_JWT",
        }

    def _signed_jwt(self) -> str:
        now = datetime.now(UTC)
        if self._jwt is not None and self._jwt[1] - _JWT_REFRESH > now:
            return self._jwt[0]
        token, expires = sign_jwt(self.private_key_pem or "", self._account, self._user, now)
        self._jwt = (token, expires)
        return token


def public_key_fingerprint(private_key_pem: str) -> str:
    """Return ``SHA256:<base64>`` of the key's public half, as Snowflake shows it."""
    from cryptography.hazmat.primitives import serialization

    key = serialization.load_pem_private_key(private_key_pem.encode(), password=None)
    der = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return "SHA256:" + base64.b64encode(hashlib.sha256(der).digest()).decode()


def sign_jwt(private_key_pem: str, account: str, user: str, now: datetime) -> tuple[str, datetime]:
    """Sign a one-hour key-pair JWT for ``account``/``user``."""
    import jwt
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

    try:
        key = serialization.load_pem_private_key(private_key_pem.encode(), password=None)
    except (ValueError, TypeError) as exc:
        raise PhloConfigError(
            "The Snowflake private key is not an unencrypted PKCS#8 PEM key"
        ) from exc
    if not isinstance(key, RSAPrivateKey):
        raise PhloConfigError("Snowflake key-pair authentication needs an RSA private key")
    qualified = f"{account}.{user}"
    expires = now + _JWT_LIFETIME
    token = jwt.encode(
        {
            "iss": f"{qualified}.{public_key_fingerprint(private_key_pem)}",
            "sub": qualified,
            "iat": int(now.timestamp()),
            "exp": int(expires.timestamp()),
        },
        key,
        algorithm="RS256",
    )
    return token, expires


def _convert(value: str | None, column: dict[str, Any]) -> Any:
    if value is None:
        return None
    kind = str(column.get("type") or "").lower()
    if kind == "fixed":
        scale = int(column.get("scale") or 0)
        return int(value) if scale == 0 else Decimal(value)
    if kind == "real":
        return float(value)
    if kind == "boolean":
        return value.lower() in {"true", "1"}
    if kind == "date":
        return date(1970, 1, 1) + timedelta(days=int(value))
    if kind in {"timestamp_ntz", "timestamp_ltz"}:
        return datetime.fromtimestamp(float(value), UTC).replace(
            tzinfo=None if kind == "timestamp_ntz" else UTC
        )
    if kind == "timestamp_tz":
        seconds, _, offset = value.partition(" ")
        moment = datetime.fromtimestamp(float(seconds), UTC)
        if offset:
            from datetime import timezone

            minutes = int(offset) - 1440
            moment = moment.astimezone(timezone(timedelta(minutes=minutes)))
        return moment
    return value


class SnowflakeClient:
    """Runs statements through the Snowflake SQL API."""

    def __init__(self, settings: SnowflakeSettings, session: HttpSession | None = None):
        self.settings = settings
        self._auth = _Auth(settings)
        self._http = session or requests.Session()

    def execute(
        self,
        sql: str,
        *,
        bindings: list[Any] | None = None,
        database: str | None = None,
        schema: str | None = None,
    ) -> StatementResult:
        """Run one statement and return its columns, types and converted rows."""
        body: dict[str, Any] = {
            "statement": sql,
            "timeout": self.settings.snowflake_request_timeout_seconds,
        }
        for key, value in (
            ("warehouse", self.settings.snowflake_warehouse),
            ("database", database or self.settings.snowflake_database),
            ("schema", schema or self.settings.snowflake_schema),
            ("role", self.settings.snowflake_role),
        ):
            if value:
                body[key] = value
        if bindings:
            body["bindings"] = {
                str(index): _binding(value) for index, value in enumerate(bindings, start=1)
            }
        base = f"{self.settings.endpoint()}/api/v2/statements"
        payload = self._send("POST", base, params={"requestId": str(uuid.uuid4())}, json=body)
        handle = payload.get("statementHandle")
        delay = 0.1
        while payload.get("_status") == 202:
            time.sleep(delay)
            delay = min(delay * 2, 2.0)
            payload = self._send("GET", f"{base}/{handle}")
        metadata = payload.get("resultSetMetaData") or {}
        columns_meta = metadata.get("rowType") or []
        data = list(payload.get("data") or [])
        partitions = metadata.get("partitionInfo") or []
        for partition in range(1, len(partitions)):
            extra = self._send("GET", f"{base}/{handle}", params={"partition": partition})
            data.extend(extra.get("data") or [])
        return StatementResult(
            columns=[str(column.get("name")) for column in columns_meta],
            column_types=[_type_name(column) for column in columns_meta],
            rows=[
                tuple(
                    _convert(value, column)
                    for value, column in zip(row, columns_meta, strict=False)
                )
                for row in data
            ],
        )

    def _send(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        attempts = 0
        while True:
            response = self._http.request(
                method,
                url,
                headers={
                    **self._auth.headers(),
                    "Accept": "application/json",
                    "User-Agent": "phlo-snowflake",
                },
                timeout=self.settings.snowflake_request_timeout_seconds,
                **kwargs,
            )
            if response.status_code in _RETRYABLE and attempts < 3:
                attempts += 1
                time.sleep(0.5 * 2**attempts)
                continue
            break
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if response.status_code in {200, 202}:
            payload = payload if isinstance(payload, dict) else {}
            payload["_status"] = response.status_code
            return payload
        if response.status_code in {401, 403}:
            raise SnowflakeError("AUTH", str(payload.get("message") or response.reason))
        code = str(payload.get("code") or response.status_code)
        raise SnowflakeError(code, str(payload.get("message") or response.text[:500]))


def _binding(value: Any) -> dict[str, str]:
    if isinstance(value, bool):
        return {"type": "BOOLEAN", "value": str(value).lower()}
    if isinstance(value, int):
        return {"type": "FIXED", "value": str(value)}
    if isinstance(value, float):
        return {"type": "REAL", "value": repr(value)}
    return {"type": "TEXT", "value": str(value)}


def _type_name(column: dict[str, Any]) -> str:
    kind = str(column.get("type") or "text").upper()
    if kind == "FIXED":
        precision, scale = column.get("precision"), column.get("scale")
        return f"NUMBER({precision},{scale})" if precision is not None else "NUMBER"
    return kind
