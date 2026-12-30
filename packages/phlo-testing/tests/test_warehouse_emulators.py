"""Unit tests for the warehouse emulators that live tests run Snowflake, BigQuery and Databricks on."""

from __future__ import annotations

import datetime
import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any, cast

import pytest
from databricks.sql.thrift_api.TCLIService import TCLIService
from databricks.sql.thrift_api.TCLIService import ttypes as t
from thrift.protocol import TBinaryProtocol
from thrift.transport import TTransport

from phlo_testing import warehouse_emulators
from phlo_testing.warehouse_emulators import databricks_warehouse, front

if TYPE_CHECKING:
    from collections.abc import Iterator


class _Loopback(TTransport.TTransportBase):
    """A Thrift transport that hands each flushed request straight to the emulator."""

    def __init__(self, handler: databricks_warehouse.ThriftHandler) -> None:
        self.handler = handler
        self.outgoing = b""
        self.incoming = TTransport.TMemoryBuffer()

    def isOpen(self) -> bool:
        return True

    def write(self, buf: bytes) -> None:
        self.outgoing += buf

    def flush(self) -> None:
        self.incoming = TTransport.TMemoryBuffer(self.handler.handle(self.outgoing))
        self.outgoing = b""

    def read(self, sz: int) -> bytes:
        return self.incoming.read(sz)


@pytest.fixture
def client() -> TCLIService.Client:
    transport = _Loopback(databricks_warehouse.ThriftHandler())
    return TCLIService.Client(TBinaryProtocol.TBinaryProtocol(transport))


def _session(client: TCLIService.Client, catalog: str | None = None, schema: str | None = None):
    namespace = t.TNamespace(catalogName=catalog, schemaName=schema) if catalog or schema else None
    response = client.OpenSession(
        t.TOpenSessionReq(client_protocol_i64=0, initialNamespace=namespace)
    )
    assert response.status.statusCode == t.TStatusCode.SUCCESS_STATUS
    return response.sessionHandle


def _values(column: t.TColumn) -> list[Any]:
    for kind in ("stringVal", "i64Val", "i32Val", "doubleVal", "boolVal", "i16Val", "byteVal"):
        holder = getattr(column, kind)
        if holder is not None:
            return list(holder.values)
    raise AssertionError(f"empty column {column}")


def _rows(response: t.TFetchResultsResp) -> list[tuple[Any, ...]]:
    return list(zip(*(_values(column) for column in response.results.columns), strict=True))


def _run(client, session, statement: str, parameters=None, *, direct: bool = False):
    return client.ExecuteStatement(
        t.TExecuteStatementReq(
            sessionHandle=session,
            statement=statement,
            parameters=parameters,
            getDirectResults=t.TSparkGetDirectResults(maxRows=100) if direct else None,
        )
    )


def _fetch(client, handle) -> list[tuple[Any, ...]]:
    response = client.FetchResults(
        t.TFetchResultsReq(operationHandle=handle, orientation=0, maxRows=100)
    )
    assert response.status.statusCode == t.TStatusCode.SUCCESS_STATUS
    return _rows(response)


def test_statements_write_and_read_back_with_parameters(client) -> None:
    session = _session(client, "workspace", "shop")
    assert _run(client, session, "CREATE TABLE orders (id BIGINT, customer STRING, amount DOUBLE)")
    parameters = [
        t.TSparkParameter(name="id", type="BIGINT", value=t.TSparkParameterValue(stringValue="1")),
        t.TSparkParameter(
            name="customer", type="STRING", value=t.TSparkParameterValue(stringValue="ada")
        ),
        t.TSparkParameter(
            name="amount", type="DOUBLE", value=t.TSparkParameterValue(stringValue="12.5")
        ),
    ]
    inserted = _run(
        client, session, "INSERT INTO orders VALUES (:id, :customer, :amount)", parameters
    )
    assert inserted.status.statusCode == t.TStatusCode.SUCCESS_STATUS
    status = client.GetOperationStatus(
        t.TGetOperationStatusReq(operationHandle=inserted.operationHandle)
    )
    assert status.numModifiedRows == 1

    answer = _run(
        client, session, "SELECT id, customer, amount FROM workspace.shop.orders", direct=True
    )
    direct = answer.directResults
    assert direct.operationStatus.operationState == t.TOperationState.FINISHED_STATE
    names = [column.columnName for column in direct.resultSetMetadata.schema.columns]
    assert names == ["id", "customer", "amount"]
    assert _rows(direct.resultSet) == [(1, "ada", 12.5)]
    # Rows are handed out once; a second fetch finds the operation drained.
    assert _fetch(client, answer.operationHandle) == []

    metadata = client.GetResultSetMetadata(
        t.TGetResultSetMetadataReq(operationHandle=answer.operationHandle)
    )
    assert [c.columnName for c in metadata.schema.columns] == ["id", "customer", "amount"]
    client.CloseOperation(t.TCloseOperationReq(operationHandle=answer.operationHandle))
    client.CancelOperation(t.TCancelOperationReq(operationHandle=answer.operationHandle))
    missing = client.FetchResults(
        t.TFetchResultsReq(operationHandle=answer.operationHandle, orientation=0, maxRows=1)
    )
    assert missing.status.statusCode == t.TStatusCode.ERROR_STATUS
    client.CloseSession(t.TCloseSessionReq(sessionHandle=session))


def test_parameters_of_every_type_are_bound(client) -> None:
    session = _session(client)
    values = [
        ("BIGINT", "7"),
        ("DOUBLE", "1.5"),
        ("DECIMAL(10,2)", "2.25"),
        ("BOOLEAN", "true"),
        ("STRING", "x"),
        ("VOID", None),
    ]
    parameters = [
        t.TSparkParameter(
            type=kind, value=t.TSparkParameterValue(stringValue=value) if value else None
        )
        for kind, value in values
    ]
    answer = _run(client, session, "SELECT ?, ?, ?, ?, ?, ?", parameters)
    assert answer.status.statusCode == t.TStatusCode.SUCCESS_STATUS, answer.status
    row = _fetch(client, answer.operationHandle)[0]
    assert row[0] == 7 and row[1] == 1.5 and row[3] is True and row[4] == "x"


def test_use_show_and_describe_follow_the_session(client) -> None:
    session = _session(client)
    for statement in (
        "CREATE CATALOG IF NOT EXISTS sales",
        "USE CATALOG sales",
        "USE SCHEMA eu",
        "CREATE TABLE deals (id INT, closed DATE, value DECIMAL(10, 2), won BOOLEAN)",
        "USE sales.eu",
        "SET ansi_mode = true",
        "OPTIMIZE deals",
    ):
        response = _run(client, session, statement)
        assert response.status.statusCode == t.TStatusCode.SUCCESS_STATUS, statement

    catalogs = _fetch(client, _run(client, session, "SHOW CATALOGS").operationHandle)
    assert ("sales",) in catalogs and ("workspace",) in catalogs
    schemas = _fetch(client, _run(client, session, "SHOW SCHEMAS IN sales").operationHandle)
    assert ("eu",) in schemas
    tables = _fetch(client, _run(client, session, "SHOW TABLES IN sales.eu").operationHandle)
    assert tables == [("eu", "deals", False)]
    described = _fetch(client, _run(client, session, "DESCRIBE TABLE deals").operationHandle)
    assert [row[:2] for row in described] == [
        ("id", "int"),
        ("closed", "date"),
        ("value", "decimal(10,2)"),
        ("won", "boolean"),
    ]
    assert _fetch(client, _run(client, session, "SELECT current_catalog()").operationHandle) == [
        ("sales",)
    ]

    missing = _run(client, session, "DESCRIBE TABLE sales.eu.nothing")
    assert missing.status.statusCode == t.TStatusCode.ERROR_STATUS
    assert "TABLE_OR_VIEW_NOT_FOUND" in missing.status.errorMessage


def test_metadata_calls_answer_from_the_catalogue(client) -> None:
    session = _session(client, "workspace", "shop")
    _run(client, session, "CREATE TABLE orders (id BIGINT NOT NULL, note STRING)")

    catalogs = client.GetCatalogs(t.TGetCatalogsReq(sessionHandle=session))
    assert ("workspace",) in _fetch(client, catalogs.operationHandle)
    schemas = client.GetSchemas(t.TGetSchemasReq(sessionHandle=session, catalogName="workspace"))
    assert ("shop", "workspace") in _fetch(client, schemas.operationHandle)
    tables = client.GetTables(
        t.TGetTablesReq(sessionHandle=session, schemaName="shop", tableName="orders")
    )
    assert _fetch(client, tables.operationHandle) == [("workspace", "shop", "orders", "TABLE", "")]
    columns = client.GetColumns(
        t.TGetColumnsReq(sessionHandle=session, schemaName="shop", tableName="orders")
    )
    found = _fetch(client, columns.operationHandle)
    assert [(row[3], row[4], row[9]) for row in found] == [
        ("id", "BIGINT", "NO"),
        ("note", "STRING", "YES"),
    ]
    info = client.GetInfo(t.TGetInfoReq(sessionHandle=session, infoType=0))
    assert info.infoValue.stringValue == "Databricks"


def test_errors_come_back_as_statuses(client) -> None:
    unknown = t.TSessionHandle(sessionId=t.THandleIdentifier(guid=b"x" * 16, secret=b"y" * 16))
    assert _run(client, unknown, "SELECT 1").status.statusCode == t.TStatusCode.ERROR_STATUS
    session = _session(client)
    broken = _run(client, session, "SELECT * FROM no_such_table")
    assert broken.status.statusCode == t.TStatusCode.ERROR_STATUS
    assert broken.status.errorMessage.startswith("[EMULATOR]")
    handle = t.TOperationHandle(
        operationId=t.THandleIdentifier(guid=b"z" * 16, secret=b"z" * 16),
        operationType=t.TOperationType.EXECUTE_STATEMENT,
        hasResultSet=True,
    )
    for call, request in (
        (client.GetOperationStatus, t.TGetOperationStatusReq(operationHandle=handle)),
        (client.GetResultSetMetadata, t.TGetResultSetMetadataReq(operationHandle=handle)),
    ):
        assert call(request).status.statusCode == t.TStatusCode.ERROR_STATUS


def test_hive_types_cover_duckdb_types() -> None:
    hive = databricks_warehouse._hive_type
    assert hive("DECIMAL(18,3)") == "DECIMAL(18,3)"
    assert hive("TIMESTAMP WITH TIME ZONE") == "TIMESTAMP"
    assert hive("HUGEINT") == "BIGINT"
    assert hive("VARCHAR") == "STRING"


# The HTTPS front (served over plain HTTP here; the routing is the same).


class _FakeBigQuery(BaseHTTPRequestHandler):
    """Answers the emulator's tables API and echoes each query it is sent."""

    protocol_version = "HTTP/1.1"
    received: list[dict] = []

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Upstream", "bigquery")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        base = "/bigquery/v2/projects/p"
        listings = {
            f"{base}/datasets": {"datasets": [{"datasetReference": {"datasetId": "shop"}}]},
            f"{base}/datasets/shop/tables": {
                "tables": [
                    {"tableReference": {"tableId": "orders"}, "type": "TABLE"},
                    {"tableReference": {"tableId": "recent"}, "type": "VIEW"},
                ]
            },
            f"{base}/datasets/shop/tables/orders": {
                "schema": {
                    "fields": [
                        {"name": "id", "type": "INTEGER", "mode": "REQUIRED"},
                        {"name": "tags", "type": "STRING", "mode": "REPEATED"},
                        {"name": "note", "type": "STRING"},
                    ]
                }
            },
            f"{base}/datasets/shop/tables/recent": {"schema": {"fields": []}},
        }
        if self.path in listings:
            self._send(200, listings[self.path])
        else:
            self._send(404, {"error": self.path})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).received.append(body)
        self._send(200, {"echo": body})


def _serve(handler: type[BaseHTTPRequestHandler]) -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def upstream() -> Iterator[str]:
    _FakeBigQuery.received = []
    yield from _serve(_FakeBigQuery)


@pytest.fixture
def front_url(upstream: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setattr(front.Front, "bigquery", upstream)
    monkeypatch.setattr(front.Front, "snowflake", upstream)
    monkeypatch.setattr(front.Front, "databricks", databricks_warehouse.ThriftHandler())
    yield from _serve(front.Front)


def _request(
    url: str, host: str, method: str, path: str, body: bytes | None = None, **headers: str
) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection(url.removeprefix("http://"), timeout=30)
    connection.request(method, path, body=body, headers={"Host": host, **headers})
    response = connection.getresponse()
    payload = response.read()
    connection.close()
    return response.status, dict(response.getheaders()), payload


def test_front_issues_google_tokens_and_refuses_unknown_hosts(front_url: str) -> None:
    status, _, body = _request(front_url, "oauth2.googleapis.com", "POST", "/token", b"x=1")
    assert status == 200 and json.loads(body)["access_token"]
    status, _, body = _request(front_url, "example.com", "GET", "/")
    assert status == 404 and b"no emulator for example.com" in body


def test_front_proxies_snowflake_and_bigquery(front_url: str) -> None:
    status, headers, body = _request(
        front_url,
        "acme.snowflakecomputing.com",
        "POST",
        "/session",
        b'{"a": 1}',
        **{"Content-Type": "application/json"},
    )
    assert status == 200 and json.loads(body) == {"echo": {"a": 1}}
    assert headers["X-Upstream"] == "bigquery"

    plain = json.dumps({"query": "SELECT 1"}).encode()
    status, _, body = _request(
        front_url, "bigquery.googleapis.com", "POST", "/bigquery/v2/projects/p/queries", plain
    )
    assert json.loads(body) == {"echo": {"query": "SELECT 1"}}


def test_front_answers_bigquery_information_schema(front_url: str) -> None:
    query = (
        "SELECT * FROM `p.shop.INFORMATION_SCHEMA.COLUMNS`; "
        "SELECT * FROM shop.INFORMATION_SCHEMA.TABLES; "
        "SELECT * FROM INFORMATION_SCHEMA.SCHEMATA; "
        "SELECT * FROM shop.INFORMATION_SCHEMA.TABLE_CONSTRAINTS"
    )
    job = json.dumps({"configuration": {"query": {"query": query}}}).encode()
    status, _, body = _request(
        front_url, "www.googleapis.com", "POST", "/bigquery/v2/projects/p/jobs?alt=json", job
    )
    assert status == 200
    sent = json.loads(body)["echo"]["configuration"]["query"]["query"]
    assert "INFORMATION_SCHEMA" not in sent
    assert "STRUCT('p', 'shop', 'orders', 'id', 1, 'NO', 'INT64')" in sent
    assert "STRUCT('p', 'shop', 'orders', 'tags', 2, 'YES', 'ARRAY<STRING>')" in sent
    assert "STRUCT('p', 'shop', 'recent', 'VIEW')" in sent
    assert "STRUCT('p', 'shop')" in sent
    # A view the emulator holds nothing for reads as empty.
    assert "constraint_name STRING" in sent and "[]" in sent


def test_front_serves_databricks_discovery_and_thrift(front_url: str) -> None:
    host = "dbc-1.cloud.databricks.com"
    _, _, body = _request(front_url, host, "GET", "/.well-known/databricks-config")
    assert json.loads(body)["oidc_endpoint"] == f"https://{host}/oidc"
    _, _, body = _request(front_url, host, "GET", "/oidc/.well-known/oauth-authorization-server")
    assert json.loads(body)["token_endpoint"] == f"https://{host}/oidc/v1/token"
    _, _, body = _request(front_url, host, "POST", "/oidc/v1/token", b"grant_type=x")
    assert json.loads(body)["access_token"]

    request = TTransport.TMemoryBuffer()
    TCLIService.Client(TBinaryProtocol.TBinaryProtocol(request)).send_OpenSession(
        t.TOpenSessionReq(client_protocol_i64=0)
    )
    status, _, _ = _request(front_url, host, "POST", "/sql/1.0/warehouses/w", request.getvalue())
    assert status == 401

    # A chunked body, as the Go driver sends, reaches the emulator whole.
    payload = request.getvalue()
    chunked = f"{len(payload):x}\r\n".encode() + payload + b"\r\n0\r\n\r\n"
    status, headers, body = _request(
        front_url,
        host,
        "POST",
        "/sql/1.0/warehouses/w",
        chunked,
        Authorization="Bearer token",
        **{"Transfer-Encoding": "chunked"},
    )
    assert status == 200 and headers["Content-Type"] == "application/x-thrift"
    answer = TCLIService.Client(
        TBinaryProtocol.TBinaryProtocol(TTransport.TMemoryBuffer(body))
    ).recv_OpenSession()
    assert answer.status.statusCode == t.TStatusCode.SUCCESS_STATUS


# Credentials and certificates the emulators are reached with.


def test_service_account_key_signs_in_like_a_google_key() -> None:
    key = json.loads(warehouse_emulators.service_account_key("demo"))
    assert key["type"] == "service_account" and key["project_id"] == "demo"
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    loaded = serialization.load_pem_private_key(key["private_key"].encode(), None)
    assert isinstance(loaded, rsa.RSAPrivateKey)
    assert key["token_uri"] == "https://oauth2.googleapis.com/token"


def test_certificate_names_every_host_and_chains_to_the_project_ca(tmp_path) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    ca_key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "project CA")])
    now = datetime.datetime.now(datetime.UTC)
    ca = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(ca_key.public_key())
        .serial_number(1)
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(ca_key, hashes.SHA256())
    )
    (tmp_path / "ca.crt").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (tmp_path / "ca.key").write_bytes(
        ca_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    hosts = ["bigquery.googleapis.com", "oauth2.googleapis.com"]
    warehouse_emulators.sign_certificate(tmp_path, hosts, tmp_path / "out")

    cert = x509.load_pem_x509_certificate((tmp_path / "out" / "server.crt").read_bytes())
    names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert names.get_values_for_type(x509.DNSName) == hosts
    cert.verify_directly_issued_by(ca)
    assert (tmp_path / "out" / "server.key").stat().st_mode & 0o777 == 0o644


def test_unknown_warehouse_kinds_are_refused() -> None:
    with (
        pytest.raises(ValueError, match="no emulator for teradata"),
        warehouse_emulators.warehouse_emulators(cast(Any, None), ["teradata"]),
    ):
        pass
