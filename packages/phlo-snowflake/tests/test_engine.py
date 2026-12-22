"""Snowflake SQL API client and query engine, against a recorded fake of the API."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from phlo.capabilities.interfaces import SessionQueryEngine
from phlo.exceptions import PhloConfigError

from phlo_snowflake.client import SnowflakeClient, SnowflakeError, public_key_fingerprint, sign_jwt
from phlo_snowflake.engine import SnowflakeQueryEngine, quote_identifier
from phlo_snowflake.settings import SnowflakeSettings


class _Response:
    def __init__(self, status: int, payload: dict[str, Any]) -> None:
        self.status_code = status
        self._payload = payload
        self.reason = "reason"
        self.text = str(payload)

    def json(self) -> dict[str, Any]:
        return dict(self._payload)


class _FakeApi:
    """Answers SQL API requests from a queue and records what was sent."""

    def __init__(self, *responses: _Response) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> _Response:
        self.requests.append({"method": method, "url": url, **kwargs})
        return self.responses.pop(0)


def _settings(**overrides: str) -> SnowflakeSettings:
    values = {
        "snowflake_account": "myorg-acct",
        "snowflake_user": "phlo",
        "snowflake_warehouse": "WH",
        "snowflake_database": "ANALYTICS",
        "snowflake_token": "pat-secret",
        **overrides,
    }
    return SnowflakeSettings(**values)


ROW_TYPE = [
    {"name": "ID", "type": "fixed", "precision": 38, "scale": 0},
    {"name": "AMOUNT", "type": "fixed", "precision": 10, "scale": 2},
    {"name": "D", "type": "date"},
    {"name": "AT", "type": "timestamp_ntz"},
    {"name": "OK", "type": "boolean"},
    {"name": "NAME", "type": "text"},
]


def test_statements_run_with_the_token_and_convert_values() -> None:
    api = _FakeApi(
        _Response(202, {"statementHandle": "h1"}),
        _Response(
            200,
            {
                "statementHandle": "h1",
                "resultSetMetaData": {"rowType": ROW_TYPE, "partitionInfo": [{}, {}]},
                "data": [["1", "2.50", "20706", "1789000000.5", "true", "a"]],
            },
        ),
        _Response(200, {"data": [["2", None, None, None, "false", None]]}),
    )
    client = SnowflakeClient(_settings(), session=api)

    result = client.execute("select 1")

    assert result.columns == ["ID", "AMOUNT", "D", "AT", "OK", "NAME"]
    assert result.column_types[:2] == ["NUMBER(38,0)", "NUMBER(10,2)"]
    assert result.rows[0] == (
        1,
        Decimal("2.50"),
        date(2026, 9, 10),
        datetime(2026, 9, 10, 0, 26, 40, 500000, tzinfo=UTC).replace(tzinfo=None),
        True,
        "a",
    )
    assert result.rows[1] == (2, None, None, None, False, None)
    first = api.requests[0]
    assert first["url"] == "https://myorg-acct.snowflakecomputing.com/api/v2/statements"
    assert first["headers"]["Authorization"] == "Bearer pat-secret"
    assert first["headers"]["X-Snowflake-Authorization-Token-Type"] == ("PROGRAMMATIC_ACCESS_TOKEN")
    assert first["json"]["warehouse"] == "WH"
    assert first["json"]["database"] == "ANALYTICS"
    # The running statement is polled by handle, then the second partition fetched.
    assert api.requests[1]["url"].endswith("/statements/h1")
    assert api.requests[2]["params"] == {"partition": 1}


def test_failures_keep_snowflake_codes() -> None:
    api = _FakeApi(_Response(422, {"code": "002003", "message": "Object does not exist"}))
    client = SnowflakeClient(_settings(), session=api)
    with pytest.raises(SnowflakeError, match="002003") as error:
        client.execute("select * from missing")
    assert error.value.code == "002003"

    denied = SnowflakeClient(_settings(), session=_FakeApi(_Response(401, {"message": "bad"})))
    with pytest.raises(SnowflakeError) as auth:
        denied.execute("select 1")
    assert auth.value.code == "AUTH"
    assert "pat-secret" not in str(auth.value)


def test_exactly_one_credential_kind_is_required(tmp_path) -> None:
    with pytest.raises(PhloConfigError, match="SNOWFLAKE_TOKEN"):
        SnowflakeClient(_settings(snowflake_token=""))
    with pytest.raises(PhloConfigError, match="not both"):
        SnowflakeClient(_settings(snowflake_private_key="pem-text"))
    with pytest.raises(PhloConfigError, match="SNOWFLAKE_PRIVATE_KEY_FILE"):
        SnowflakeClient(
            _settings(snowflake_token="", snowflake_private_key_file=str(tmp_path / "missing.pem"))
        )


def test_key_pair_jwts_carry_the_public_key_fingerprint() -> None:
    jwt = pytest.importorskip("jwt")
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    now = datetime.now().astimezone()

    token, expires = sign_jwt(pem, "MYORG-ACCT", "PHLO", now)

    claims = jwt.decode(token, key.public_key(), algorithms=["RS256"])
    assert claims["sub"] == "MYORG-ACCT.PHLO"
    assert claims["iss"] == f"MYORG-ACCT.PHLO.{public_key_fingerprint(pem)}"
    assert public_key_fingerprint(pem).startswith("SHA256:")
    assert claims["exp"] - claims["iat"] == 3600
    assert expires > now

    api = _FakeApi(_Response(200, {"resultSetMetaData": {"rowType": []}, "data": []}))
    client = SnowflakeClient(
        _settings(snowflake_token="", snowflake_private_key=pem, snowflake_account="myorg-acct.eu"),
        session=api,
    )
    client.execute("select 1")
    headers = api.requests[0]["headers"]
    assert headers["X-Snowflake-Authorization-Token-Type"] == "KEYPAIR_JWT"
    sent = jwt.decode(
        headers["Authorization"].removeprefix("Bearer "), options={"verify_signature": False}
    )
    assert sent["sub"] == "MYORG-ACCT.PHLO"


def test_bad_private_keys_are_refused() -> None:
    with pytest.raises(PhloConfigError, match="PKCS#8"):
        sign_jwt("not a key", "A", "U", datetime.now().astimezone())


def test_the_engine_describes_its_session_for_other_tools() -> None:
    engine = SnowflakeQueryEngine(settings=_settings(snowflake_role="TRANSFORMER"))

    session = engine.engine_session()

    assert isinstance(engine, SessionQueryEngine)
    assert session.dialect == "snowflake"
    assert session.endpoint == "https://myorg-acct.snowflakecomputing.com"
    assert session.catalog == "ANALYTICS"
    assert session.password is None
    assert dict(session.options) == {
        "account": "myorg-acct",
        "warehouse": "WH",
        "role": "TRANSFORMER",
        "database": "ANALYTICS",
        "token": "pat-secret",
    }


def test_previews_quote_names_the_way_snowflake_stores_them() -> None:
    assert quote_identifier("shop__orders") == '"SHOP__ORDERS"'
    assert quote_identifier("Mixed Case") == '"Mixed Case"'
    api = _FakeApi(
        _Response(
            200,
            {
                "resultSetMetaData": {"rowType": [{"name": "ID", "type": "fixed", "scale": 0}]},
                "data": [["1"], ["2"], ["3"]],
            },
        )
    )
    engine = SnowflakeQueryEngine(settings=_settings())
    engine._client = SnowflakeClient(engine.settings, session=api)

    page = engine.preview("shop__orders", limit=2, schema="analytics")

    assert api.requests[0]["json"]["statement"] == (
        'SELECT * FROM "ANALYTICS"."SHOP__ORDERS" LIMIT 3 OFFSET 0'
    )
    assert page.rows == [{"ID": 1}, {"ID": 2}]
    assert page.has_more is True


def test_there_is_no_session_on_a_private_copy() -> None:
    with pytest.raises(PhloConfigError, match="no private copies"):
        SnowflakeQueryEngine(settings=_settings()).engine_session(ref="try-orders-1")
