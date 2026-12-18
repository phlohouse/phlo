"""One HTTPS front for warehouse emulators, answering under the vendors' own host names.

Live tests give this server the real host names of Snowflake, BigQuery,
Google's token service and a Databricks workspace (as network aliases on the
stack's network) and a certificate for them signed by the stack's CA. The
clients phlo runs (Sling's Go drivers, the Python connectors, dlt) then take
their production code paths unchanged: no endpoint settings, no plain HTTP.

Routing is by the ``Host`` header:

* ``*.snowflakecomputing.com`` is proxied to fakesnow (``--snowflake``).
* ``bigquery.googleapis.com`` and ``www.googleapis.com`` are proxied to
  goccy's BigQuery emulator (``--bigquery``).
  The emulator has no ``INFORMATION_SCHEMA``, which Sling reads, so the
  front answers those views itself: it rewrites each reference into an inline
  table built from the emulator's tables API before forwarding the query.
* ``oauth2.googleapis.com`` issues a token for any service account key, so
  key-based sign-in works as on Google Cloud.
* ``*.cloud.databricks.com`` and ``*.azuredatabricks.net`` are answered by
  the DuckDB-backed Databricks emulator in this process.

Run it as a script, ``python front.py --cert c --key k``, beside
``databricks_warehouse.py``; it needs nothing from phlo.
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

TOKEN = json.dumps({"access_token": "emulator", "expires_in": 3600, "token_type": "Bearer"})
#: Headers that describe one hop and must not be forwarded.
HOP_HEADERS = {"connection", "keep-alive", "transfer-encoding", "host", "content-length"}


class Front(BaseHTTPRequestHandler):
    """Routes each request to the emulator for its host name."""

    protocol_version = "HTTP/1.1"
    snowflake: str = ""
    bigquery: str = ""
    databricks: object | None = None
    databricks_lock = threading.Lock()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 (stdlib name)
        print(f"{self.headers.get('Host', '-')} {format % args}", flush=True)

    def _body(self) -> bytes:
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            chunks = []
            while True:
                size = int(self.rfile.readline().strip() or b"0", 16)
                if size == 0:
                    self.rfile.readline()
                    break
                chunks.append(self.rfile.read(size))
                self.rfile.readline()
            return b"".join(chunks)
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def _reply(
        self, status: int, body: bytes, content_type: str, headers: dict[str, str] | None = None
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _route(self) -> None:
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        body = self._body()
        if host == "oauth2.googleapis.com":
            self._reply(200, TOKEN.encode(), "application/json")
        elif host.endswith(".snowflakecomputing.com") and self.snowflake:
            self._proxy(self.snowflake, body)
        elif host in ("bigquery.googleapis.com", "www.googleapis.com") and self.bigquery:
            self._proxy(self.bigquery, _with_information_schema(self.bigquery, self.path, body))
        elif (
            host.endswith(".cloud.databricks.com") or host.endswith(".azuredatabricks.net")
        ) and self.databricks:
            if self.path.split("?")[0].startswith(("/oidc/", "/.well-known/")):
                self._reply(200, _databricks_oidc(host, self.path).encode(), "application/json")
                return
            if not self.headers.get("Authorization", "").startswith(("Bearer ", "Basic ")):
                self._reply(401, b"credentials required", "text/plain")
                return
            with self.databricks_lock:
                answer = self.databricks.handle(body)  # type: ignore[attr-defined]  # reason: optional import
            self._reply(200, answer, "application/x-thrift")
        else:
            self._reply(404, f"no emulator for {host}".encode(), "text/plain")

    def _proxy(self, upstream: str, body: bytes) -> None:
        target = urlsplit(upstream)
        connection = http.client.HTTPConnection(target.hostname, target.port, timeout=300)
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_HEADERS}
        headers["Host"] = target.netloc
        headers["Content-Length"] = str(len(body))
        connection.request(self.command, self.path, body=body if body else None, headers=headers)
        response = connection.getresponse()
        payload = response.read()
        passed = {
            k: v
            for k, v in response.getheaders()
            if k.lower() not in HOP_HEADERS and k.lower() != "content-type"
        }
        self._reply(
            response.status,
            payload,
            response.getheader("Content-Type") or "application/json",
            passed,
        )
        connection.close()

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _route  # noqa: N815 (stdlib names)


def _databricks_oidc(host: str, path: str) -> str:
    """The workspace's discovery documents, and an OAuth token for any service principal."""
    if path.startswith("/.well-known/databricks-config"):
        return json.dumps({"oidc_endpoint": f"https://{host}/oidc", "cloud": "aws"})
    if path.split("?")[0].endswith("/token"):
        return json.dumps({"access_token": "emulated", "token_type": "Bearer", "expires_in": 3600})
    base = f"https://{host}/oidc/v1"
    return json.dumps(
        {
            "issuer": base,
            "authorization_endpoint": f"{base}/authorize",
            "token_endpoint": f"{base}/token",
        }
    )


# BigQuery INFORMATION_SCHEMA, answered from the emulator's tables API.

_INFO_VIEW = re.compile(
    r"(?:`?([\w-]+)`?\.)?(?:`?([\w-]+)`?\.)?`?INFORMATION_SCHEMA`?\.`?(\w+)`?", re.I
)
_VIEW_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "SCHEMATA": [("catalog_name", "STRING"), ("schema_name", "STRING")],
    "TABLES": [
        ("table_catalog", "STRING"),
        ("table_schema", "STRING"),
        ("table_name", "STRING"),
        ("table_type", "STRING"),
    ],
    "COLUMNS": [
        ("table_catalog", "STRING"),
        ("table_schema", "STRING"),
        ("table_name", "STRING"),
        ("column_name", "STRING"),
        ("ordinal_position", "INT64"),
        ("is_nullable", "STRING"),
        ("data_type", "STRING"),
    ],
}
#: Views the emulator never holds rows for; they read as empty.
_EMPTY_VIEW_COLUMNS = [
    ("table_catalog", "STRING"),
    ("table_schema", "STRING"),
    ("table_name", "STRING"),
    ("column_name", "STRING"),
    ("constraint_name", "STRING"),
    ("constraint_schema", "STRING"),
    ("constraint_type", "STRING"),
    ("ordinal_position", "INT64"),
    ("description", "STRING"),
    ("option_name", "STRING"),
    ("option_value", "STRING"),
]
_LEGACY_TYPES = {"INTEGER": "INT64", "FLOAT": "FLOAT64", "BOOLEAN": "BOOL", "RECORD": "STRUCT"}


def _emulator_json(base: str, path: str) -> dict:
    target = urlsplit(base)
    connection = http.client.HTTPConnection(target.hostname, target.port, timeout=60)
    connection.request("GET", path)
    response = connection.getresponse()
    payload = response.read()
    connection.close()
    return json.loads(payload or b"{}") if response.status == 200 else {}


def _quote(value: object) -> str:
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def _inline_view(base: str, project: str, dataset: str | None, view: str) -> str:
    columns = _VIEW_COLUMNS.get(view, _EMPTY_VIEW_COLUMNS)
    rows: list[tuple[object, ...]] = []
    datasets = (
        [dataset]
        if dataset
        else [
            item["datasetReference"]["datasetId"]
            for item in _emulator_json(base, f"/bigquery/v2/projects/{project}/datasets").get(
                "datasets", []
            )
        ]
    )
    if view == "SCHEMATA":
        rows = [(project, name) for name in datasets]
    elif view in ("TABLES", "COLUMNS"):
        for name in datasets:
            listing = _emulator_json(
                base, f"/bigquery/v2/projects/{project}/datasets/{name}/tables"
            )
            for item in listing.get("tables", []):
                table = item["tableReference"]["tableId"]
                if view == "TABLES":
                    kind = "VIEW" if item.get("type") == "VIEW" else "BASE TABLE"
                    rows.append((project, name, table, kind))
                    continue
                detail = _emulator_json(
                    base, f"/bigquery/v2/projects/{project}/datasets/{name}/tables/{table}"
                )
                for position, field in enumerate(detail.get("schema", {}).get("fields", []), 1):
                    kind = _LEGACY_TYPES.get(field["type"], field["type"])
                    if field.get("mode") == "REPEATED":
                        kind = f"ARRAY<{kind}>"
                    nullable = "NO" if field.get("mode") == "REQUIRED" else "YES"
                    rows.append((project, name, table, field["name"], position, nullable, kind))
    struct = ", ".join(f"{name} {kind}" for name, kind in columns)
    values = ", ".join("STRUCT(" + ", ".join(_quote(value) for value in row) + ")" for row in rows)
    return f"(SELECT * FROM UNNEST(ARRAY<STRUCT<{struct}>>[{values}]))"


def _with_information_schema(base: str, path: str, body: bytes) -> bytes:
    """Rewrite INFORMATION_SCHEMA references in a query request into inline tables."""
    match = re.search(r"/projects/([^/]+)/(queries|jobs)$", path.split("?")[0])
    if not match or b"INFORMATION_SCHEMA" not in body.upper():
        return body
    project = match.group(1)
    request = json.loads(body)
    holder = request.get("configuration", {}).get("query", request)
    sql = holder.get("query", "")

    def replace(found: re.Match[str]) -> str:
        first, second, view = found.group(1), found.group(2), found.group(3).upper()
        return _inline_view(base, project, second or first, view)

    holder["query"] = _INFO_VIEW.sub(replace, sql)
    return json.dumps(request).encode()


def main(argv: list[str] | None = None) -> None:
    """Serve the front over HTTPS until stopped."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cert", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--port", type=int, default=443)
    parser.add_argument("--snowflake", default="", help="fakesnow base URL")
    parser.add_argument("--bigquery", default="", help="BigQuery emulator base URL")
    parser.add_argument("--databricks", action="store_true", help="serve the Databricks emulator")
    args = parser.parse_args(argv)
    Front.snowflake = args.snowflake
    Front.bigquery = args.bigquery
    if args.databricks:
        # Run as a script inside an emulator container, beside its sibling module.
        from databricks_warehouse import ThriftHandler

        Front.databricks = ThriftHandler()
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Front)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(args.cert, args.key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    print(f"warehouse emulator front on :{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
