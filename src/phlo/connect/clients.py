"""Connection recipes for common tools, keyed by the endpoint protocols they use.

Protocols used here, each registered by the package that brings the service:

* ``trino``: a Trino SQL endpoint; ``properties["catalog"]`` is the catalogue
  tools open by default.
* ``iceberg_rest``: an Iceberg REST catalogue; ``properties["warehouse"]``.
* ``s3``: the S3-compatible object store holding the table files;
  ``properties["region"]``, ``properties["path_style"]``, and
  ``properties["cloud"] == "aws"`` for a bucket on AWS itself.
* ``gcs``: a Google Cloud Storage bucket holding the table files;
  ``properties["project"]``, ``properties["emulated"]``; the credential's
  secret is the service account's JSON key.
* ``azure``: an Azure storage container holding the table files;
  ``properties["account"]``; the credential's secret is the account key.
* ``ducklake``: a DuckLake, opened by a DuckDB inside the tool; ``url`` is the
  ``ducklake:`` connection string, ``properties["data_path"]`` the Parquet files,
  ``properties["connection_name"]`` the name tools save it under and
  ``properties["duckdb_version"]`` the DuckDB the project uses. Its recipes are
  in :mod:`phlo.connect.ducklake`.

A tool lists the protocols it can use in the order it prefers them. A SQL server
comes before the files behind it, because only a server can check who is asking.

A package adds a tool by registering a ``connect_client`` capability. One with
the name of a tool here adds its ways to connect to that tool, ahead of these.
"""

from __future__ import annotations

from collections.abc import Mapping

from phlo.connect import ducklake
from phlo.connect.model import (
    ClientRecipe,
    ClientRoute,
    ConnectClient,
    ConnectEndpoint,
    RecipeField,
    RecipeUnavailable,
    secret_ref,
)
from phlo.connect.storage import storage_host

Endpoints = Mapping[str, ConnectEndpoint]


def _user(endpoint: ConnectEndpoint) -> str:
    return endpoint.credential.user or "phlo"


def _password(endpoint: ConnectEndpoint) -> str | None:
    secret = endpoint.credential.secret
    return secret_ref(secret) if secret else None


def _signed_in(endpoint: ConnectEndpoint) -> bool:
    return endpoint.credential.sign_in == "password"


def _trino_fields(endpoint: ConnectEndpoint, *, server: str = "Host") -> list[RecipeField]:
    fields = [
        RecipeField(server, endpoint.host or ""),
        RecipeField("Port", str(endpoint.port or "")),
        RecipeField("Catalog", endpoint.properties.get("catalog", "iceberg")),
        RecipeField("User name", _user(endpoint)),
    ]
    password = _password(endpoint)
    if password:
        fields.append(RecipeField("Password", password))
    fields.append(RecipeField("SSL / HTTPS", "on" if endpoint.tls else "off"))
    return fields


def _ca_step(endpoint: ConnectEndpoint, how: str) -> list[str]:
    if not endpoint.tls:
        return []
    return [f"Trust the stack's certificate authority ({endpoint.ca_file}): {how}"]


def _power_bi(endpoint: ConnectEndpoint, _: Endpoints) -> ClientRecipe:
    auth = (
        "Basic, with the user name and password below"
        if _signed_in(endpoint)
        else "Anonymous (this Trino has no sign-in)"
    )
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=(
            "Install the Starburst ODBC driver (version 3) on the machine running Power BI "
            "Desktop; the Starburst connector speaks to any Trino.",
            *_ca_step(endpoint, "import it into Windows' Trusted Root Certification Authorities."),
            "In Power BI Desktop choose Get Data > More... > Starburst, and enter "
            f"{endpoint.host}:{endpoint.port} as the server.",
            "Pick Import or DirectQuery, then sign in with " + auth + ".",
            "Open the catalogue below and choose the tables or views to load.",
        ),
        fields=(
            RecipeField("Server", f"{endpoint.host}:{endpoint.port}"),
            *(item for item in _trino_fields(endpoint) if item.label not in {"Host", "Port"}),
        ),
        notes=(
            "Scheduled refresh in the Power BI service needs an on-premises data gateway "
            "with the same driver, on a machine that can reach the stack.",
        ),
    )


def _tableau(endpoint: ConnectEndpoint, _: Endpoints) -> ClientRecipe:
    auth = "LDAP, with the user name and password below" if _signed_in(endpoint) else "Username"
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=(
            "Download the Trino JDBC driver jar and put it in Tableau's Drivers folder.",
            *_ca_step(endpoint, "add it to the Java trust store Tableau uses."),
            "In Tableau choose Connect > To a Server > Presto.",
            f"Enter the server and port, the catalogue, and authentication {auth}"
            + (", and tick Require SSL." if endpoint.tls else "."),
        ),
        fields=tuple(_trino_fields(endpoint, server="Server")),
    )


def _looker(endpoint: ConnectEndpoint, _: Endpoints) -> ClientRecipe:
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=(
            "In Looker go to Admin > Database > Connections > Add Connection.",
            "Choose the Trino dialect and enter the values below; the catalogue goes in Database.",
            *(("Tick SSL and Verify SSL.",) if endpoint.tls else ()),
            "Test the connection, then build a LookML project on it.",
        ),
        fields=tuple(_trino_fields(endpoint)),
        notes=(
            "A Looker instance hosted by Google must reach this host over the internet: "
            "set connect.host in phlo.yaml to the name it uses and allow Looker's IP "
            "addresses through your firewall.",
        ),
    )


def _metabase(endpoint: ConnectEndpoint, _: Endpoints) -> ClientRecipe:
    fields = _trino_fields(endpoint)
    steps = [
        "In Metabase go to Admin settings > Databases > Add database.",
        "Choose Starburst (Trino) and enter the values below.",
    ]
    if endpoint.tls:
        fields.append(
            RecipeField("Additional JDBC options", f"SSLTrustStorePath={endpoint.ca_file}")
        )
        steps.append(
            "Turn on Use a secure connection (SSL). Metabase must be able to read the "
            "certificate authority file named in the JDBC options; mount it into its container "
            "and use the path it has there."
        )
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=tuple(steps),
        fields=tuple(fields),
        notes=(
            "Metabase running in Docker reaches the host as host.docker.internal, not localhost.",
        ),
    )


def _jdbc_url(endpoint: ConnectEndpoint) -> str:
    catalog = endpoint.properties.get("catalog", "iceberg")
    url = f"jdbc:trino://{endpoint.host}:{endpoint.port}/{catalog}"
    if endpoint.tls:
        url += f"?SSL=true&SSLVerification=FULL&SSLTrustStorePath={endpoint.ca_file}"
    return url


def _dbeaver(endpoint: ConnectEndpoint, _: Endpoints) -> ClientRecipe:
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=(
            "In DBeaver choose Database > New Database Connection > Trino.",
            "Paste the JDBC URL (or the host, port and catalogue) and the user name"
            + (" and password." if _signed_in(endpoint) else "; leave the password empty."),
        ),
        fields=(RecipeField("JDBC URL", _jdbc_url(endpoint)), *_trino_fields(endpoint)),
    )


def _jdbc(endpoint: ConnectEndpoint, _: Endpoints) -> ClientRecipe:
    password = _password(endpoint)
    snippet = (
        f'String url = "{_jdbc_url(endpoint)}";\n'
        "Properties props = new Properties();\n"
        f'props.setProperty("user", "{_user(endpoint)}");\n'
        + (f'props.setProperty("password", "{password}");\n' if password else "")
        + "Connection connection = DriverManager.getConnection(url, props);\n"
    )
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=("Add the io.trino:trino-jdbc driver to the tool or application.",),
        fields=(RecipeField("JDBC URL", _jdbc_url(endpoint)), *_trino_fields(endpoint)),
        snippet=snippet,
        snippet_language="java",
    )


def _python(endpoint: ConnectEndpoint, _: Endpoints) -> ClientRecipe:
    catalog = endpoint.properties.get("catalog", "iceberg")
    lines = [
        "import trino",
        "",
        "connection = trino.dbapi.connect(",
        f'    host="{endpoint.host}",',
        f"    port={endpoint.port},",
        f'    user="{_user(endpoint)}",',
        f'    catalog="{catalog}",',
    ]
    if endpoint.tls:
        lines += ['    http_scheme="https",', f'    verify="{endpoint.ca_file}",']
    password = _password(endpoint)
    if password:
        lines.append(f'    auth=trino.auth.BasicAuthentication("{_user(endpoint)}", "{password}"),')
    lines += [
        ")",
        "cursor = connection.cursor()",
        'cursor.execute("SHOW SCHEMAS")',
        "print(cursor.fetchall())",
    ]
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=("pip install trino",),
        fields=tuple(_trino_fields(endpoint)),
        snippet="\n".join(lines) + "\n",
        snippet_language="python",
    )


# Object store protocols a catalogue recipe can combine with, in this order.
STORAGE_PROTOCOLS = ("s3", "gcs", "azure")


def _storage(endpoints: Endpoints) -> ConnectEndpoint:
    for protocol in STORAGE_PROTOCOLS:
        storage = endpoints.get(protocol)
        if storage is not None:
            return storage
    raise RecipeUnavailable(
        "the catalogue's table files are in an object store this stack does not publish"
    )


def _reachable_storage(endpoint: ConnectEndpoint, endpoints: Endpoints) -> ConnectEndpoint:
    """The object store, for engines that take its address from the catalogue.

    Iceberg clients (PyIceberg, Spark) let the address in a table's catalogue
    config win over their own setting, so the catalogue must give one they can
    reach. The stack's own catalogue gives its internal address.
    """
    storage = _storage(endpoints)
    # Only an S3 store has a separate internal address; Cloud Storage and Azure
    # are reached at the same endpoint from everywhere.
    if storage.protocol == "s3" and endpoint.properties.get("storage_address") == "internal":
        raise RecipeUnavailable(
            "this engine reads table files at the address the catalogue gives, and the "
            "stack's catalogue gives its internal one: run phlo connect --catalog on for a "
            "read-only catalogue that gives one outside tools can reach"
        )
    return storage


def _path_style(storage: ConnectEndpoint) -> bool:
    # In-stack stores want path-style requests; an AWS bucket wants virtual-hosted ones.
    return storage.properties.get("path_style", "true") == "true"


def _duckdb(endpoint: ConnectEndpoint, endpoints: Endpoints) -> ClientRecipe:
    storage = _storage(endpoints)
    if storage.protocol != "s3":
        return _duckdb_fsspec(endpoint, storage)
    use_ssl = "true" if storage.tls else "false"
    secret = storage.credential.secret
    ca_file = endpoint.ca_file or storage.ca_file
    trust = ""
    if (endpoint.tls or storage.tls) and ca_file:
        # DuckDB's HTTP client keeps its own trust list: point it at the stack's CA.
        trust = f"LOAD httpfs; SET ca_cert_file = '{ca_file}';\n"
    snippet = (
        "INSTALL iceberg; INSTALL httpfs;\n"
        f"{trust}"
        "CREATE SECRET phlo_storage (\n"
        "    TYPE s3,\n"
        f"    KEY_ID '{storage.credential.user or ''}',\n"
        f"    SECRET '{secret_ref(secret) if secret else ''}',\n"
        f"    ENDPOINT '{storage_host(storage)}',\n"
        f"    REGION '{storage.properties.get('region', 'us-east-1')}',\n"
        f"    URL_STYLE '{'path' if _path_style(storage) else 'vhost'}',\n"
        f"    USE_SSL {use_ssl}\n"
        ");\n"
        f"ATTACH '{endpoint.properties.get('warehouse', 'warehouse')}' AS phlo (\n"
        "    TYPE iceberg,\n"
        f"    ENDPOINT '{endpoint.url.rstrip('/')}',\n"
        "    AUTHORIZATION_TYPE 'none',\n"
        "    ACCESS_DELEGATION_MODE 'none'\n"
        ");\n"
        "SHOW ALL TABLES;\n"
    )
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=("Run the DuckDB CLI (1.4 or later) and paste the SQL below.",),
        fields=(
            RecipeField("Catalogue endpoint", endpoint.url),
            RecipeField("Warehouse", endpoint.properties.get("warehouse", "warehouse")),
            RecipeField("Storage endpoint", storage.url),
        ),
        snippet=snippet,
        snippet_language="sql",
    )


def _key_file_step(storage: ConnectEndpoint) -> tuple[str, ...]:
    """Where a Cloud Storage recipe's service account key comes from."""
    if storage.credential.secret is None:
        return ()
    return (
        "Save the service account's JSON key as key.json "
        f"(`phlo secrets get {storage.credential.secret} > key.json` in the project) "
        "and set GOOGLE_APPLICATION_CREDENTIALS=key.json.",
    )


def _key_files(storage: ConnectEndpoint) -> tuple[str, ...]:
    """The secret :func:`_key_file_step` asks the user to save, for ``ClientRecipe.key_files``."""
    if storage.protocol != "gcs" or storage.credential.secret is None:
        return ()
    return (storage.credential.secret,)


def _fsspec_filesystem(storage: ConnectEndpoint) -> tuple[str, str, list[str]]:
    """The pip package, constructor and arguments of the fsspec filesystem for ``storage``."""
    if storage.protocol == "gcs":
        arguments = ['token="key.json"' if storage.credential.secret else 'token="anon"']
        if storage.properties.get("project"):
            arguments.append(f'project="{storage.properties["project"]}"')
        if storage.properties.get("emulated") == "true":
            arguments.append(f'endpoint_url="{storage.url}"')
        return "gcsfs", "gcsfs.GCSFileSystem", arguments
    if storage.protocol == "azure":
        secret = storage.credential.secret
        return (
            "adlfs",
            "adlfs.AzureBlobFileSystem",
            [
                f'account_name="{storage.properties.get("account", storage.credential.user or "")}"',
                f'account_key="{secret_ref(secret) if secret else ""}"',
            ],
        )
    raise RecipeUnavailable(f"no recipe reads table files from a {storage.protocol} store")


def _duckdb_fsspec(endpoint: ConnectEndpoint, storage: ConnectEndpoint) -> ClientRecipe:
    """DuckDB from Python, reading table files through an fsspec filesystem.

    DuckDB's own Cloud Storage support takes only HMAC keys, and its Azure
    support reads ``abfss://`` through the Data Lake API alone, so the table
    files go through the same Python filesystems phlo itself uses.
    """
    package, constructor, arguments = _fsspec_filesystem(storage)
    lines = [
        "import duckdb",
        f"import {package}",
        "",
        "con = duckdb.connect()",
        f"con.register_filesystem({constructor}({', '.join(arguments)}))",
        'con.execute("INSTALL iceberg; LOAD iceberg")',
    ]
    ca_file = endpoint.ca_file
    if endpoint.tls and ca_file:
        # DuckDB's HTTP client keeps its own trust list: point it at the stack's CA.
        lines.append(
            f"con.execute(\"INSTALL httpfs; LOAD httpfs; SET ca_cert_file = '{ca_file}'\")"
        )
    warehouse = endpoint.properties.get("warehouse", "warehouse")
    lines += [
        "con.execute(",
        f"    \"ATTACH '{warehouse}' AS phlo (TYPE iceberg, ENDPOINT '{endpoint.url.rstrip('/')}', \"",
        "    \"AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none')\"",
        ")",
        'print(con.sql("SHOW ALL TABLES"))',
    ]
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=(
            f"pip install duckdb {package}",
            *(_key_file_step(storage) if storage.protocol == "gcs" else ()),
            "Run the Python below (DuckDB 1.4 or later).",
        ),
        fields=(
            RecipeField("Catalogue endpoint", endpoint.url),
            RecipeField("Warehouse", warehouse),
            RecipeField("Storage endpoint", storage.url),
        ),
        snippet="\n".join(lines) + "\n",
        snippet_language="python",
        key_files=_key_files(storage),
    )


def _iceberg_properties(endpoint: ConnectEndpoint, storage: ConnectEndpoint) -> dict[str, str]:
    secret = storage.credential.secret
    catalogue = {
        "uri": endpoint.url,
        "warehouse": endpoint.properties.get("warehouse", "warehouse"),
    }
    if storage.protocol == "gcs":
        return {
            **catalogue,
            **(
                {"gcs.project-id": storage.properties["project"]}
                if storage.properties.get("project")
                else {}
            ),
            **(
                {"gcs.service.host": storage.url}
                if storage.properties.get("emulated") == "true"
                else {}
            ),
        }
    if storage.protocol == "azure":
        return {
            **catalogue,
            "adls.account-name": storage.properties.get("account", storage.credential.user or ""),
            "adls.account-key": secret_ref(secret) if secret else "",
        }
    return {
        **catalogue,
        "s3.endpoint": storage.url,
        "s3.region": storage.properties.get("region", "us-east-1"),
        "s3.path-style-access": "true" if _path_style(storage) else "false",
        "s3.access-key-id": storage.credential.user or "",
        "s3.secret-access-key": secret_ref(secret) if secret else "",
    }


def _pyiceberg(endpoint: ConnectEndpoint, endpoints: Endpoints) -> ClientRecipe:
    storage = _reachable_storage(endpoint, endpoints)
    properties = _iceberg_properties(endpoint, storage)
    io = {}
    if storage.protocol == "gcs":
        # fsspec's gcsfs reads the key from GOOGLE_APPLICATION_CREDENTIALS, or
        # sends nothing with the "anon" token.
        io = {"py-io-impl": "pyiceberg.io.fsspec.FsspecFileIO"}
        if storage.credential.secret is None:
            io["gcs.oauth2.token"] = "anon"
    elif storage.protocol == "azure":
        io = {"py-io-impl": "pyiceberg.io.fsspec.FsspecFileIO"}
    lines = [
        "from pyiceberg.catalog import load_catalog",
        "",
        "catalog = load_catalog(",
        '    "phlo",',
        "    **{",
        '        "type": "rest",',
        *(f'        "{key}": "{value}",' for key, value in {**properties, **io}.items()),
    ]
    if endpoint.tls:
        lines.append(f'        "ssl": {{"cabundle": "{endpoint.ca_file or ""}"}},')
    lines += [
        "    },",
        ")",
        "print(catalog.list_namespaces())",
        '# catalog.load_table("<namespace>.<table>").scan().to_pandas()',
    ]
    extra = {"gcs": "gcsfs", "azure": "adlfs"}.get(storage.protocol, "s3fs")
    steps = [f'pip install "pyiceberg[{extra},pyarrow]"']
    if storage.protocol == "gcs":
        steps.extend(_key_file_step(storage))
    if storage.protocol == "s3" and storage.tls:
        # ssl.cabundle covers the catalogue only; table files go through botocore.
        steps.append(
            f"Set AWS_CA_BUNDLE={storage.ca_file or endpoint.ca_file} so reading table files "
            "trusts the stack's certificates."
        )
    steps.append("Run the Python below.")
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=tuple(steps),
        fields=tuple(RecipeField(key, value) for key, value in properties.items()),
        snippet="\n".join(lines) + "\n",
        snippet_language="python",
        key_files=_key_files(storage),
    )


def _spark_conf(endpoint: ConnectEndpoint, storage: ConnectEndpoint) -> list[tuple[str, str]]:
    properties = _iceberg_properties(endpoint, storage)
    prefix = "spark.sql.catalog.phlo"
    if storage.protocol == "gcs":
        # GCSFileIO signs with Google's application default credentials
        # (GOOGLE_APPLICATION_CREDENTIALS), or with nothing for gcs.no-auth.
        files = [(f"{prefix}.io-impl", "org.apache.iceberg.gcp.gcs.GCSFileIO")]
        files += [
            (f"{prefix}.{key}", value)
            for key, value in properties.items()
            if key.startswith("gcs.")
        ]
        if storage.credential.secret is None:
            files.append((f"{prefix}.gcs.no-auth", "true"))
    elif storage.protocol == "azure":
        files = [
            (f"{prefix}.io-impl", "org.apache.iceberg.azure.adlsv2.ADLSFileIO"),
            (f"{prefix}.adls.auth.shared-key.account.name", properties["adls.account-name"]),
            (f"{prefix}.adls.auth.shared-key.account.key", properties["adls.account-key"]),
        ]
    else:
        files = [
            (f"{prefix}.io-impl", "org.apache.iceberg.aws.s3.S3FileIO"),
            (f"{prefix}.s3.endpoint", properties["s3.endpoint"]),
            (f"{prefix}.s3.path-style-access", properties["s3.path-style-access"]),
            (f"{prefix}.s3.access-key-id", properties["s3.access-key-id"]),
            (f"{prefix}.s3.secret-access-key", properties["s3.secret-access-key"]),
            (f"{prefix}.client.region", properties["s3.region"]),
        ]
    return [
        (
            "spark.sql.extensions",
            "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions",
        ),
        (prefix, "org.apache.iceberg.spark.SparkCatalog"),
        (f"{prefix}.type", "rest"),
        (f"{prefix}.uri", properties["uri"]),
        (f"{prefix}.warehouse", properties["warehouse"]),
        *files,
        # Iceberg's vectorised Parquet reader rejects the DELTA_LENGTH_BYTE_ARRAY
        # strings Trino writes.
        ("spark.sql.iceberg.vectorization.enabled", "false"),
    ]


# The Iceberg bundle that brings each store's FileIO and its client libraries.
_ICEBERG_BUNDLES = {
    "s3": "iceberg-aws-bundle",
    "gcs": "iceberg-gcp-bundle",
    "azure": "iceberg-azure-bundle",
}


def _spark(endpoint: ConnectEndpoint, endpoints: Endpoints) -> ClientRecipe:
    storage = _reachable_storage(endpoint, endpoints)
    conf = _spark_conf(endpoint, storage)
    bundle = _ICEBERG_BUNDLES[storage.protocol]
    snippet = (
        "spark-sql \\\n"
        "  --packages org.apache.iceberg:iceberg-spark-runtime-3.5_2.12:1.10.0,"
        f"org.apache.iceberg:{bundle}:1.10.0 \\\n"
        + " \\\n".join(f"  --conf {key}={value}" for key, value in conf)
        + " \\\n  -e 'SHOW NAMESPACES IN phlo'\n"
    )
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=(
            *(_key_file_step(storage) if storage.protocol == "gcs" else ()),
            "Start Spark with the Iceberg runtime and the catalogue settings below.",
        ),
        fields=tuple(RecipeField(key, value) for key, value in conf),
        snippet=snippet,
        snippet_language="bash",
        notes=_tls_java_note(endpoint),
        key_files=_key_files(storage),
    )


def _tls_java_note(endpoint: ConnectEndpoint) -> tuple[str, ...]:
    if not endpoint.tls:
        return ()
    return (
        "Spark must trust the stack's certificate authority: copy your Java cacerts file, "
        f"add {endpoint.ca_file} with keytool -importcert -alias phlo -file {endpoint.ca_file} "
        "-keystore <copy>, and start Spark with "
        "--driver-java-options -Djavax.net.ssl.trustStore=<copy>.",
    )


def _remote_note(service: str) -> str:
    return (
        f"{service} runs in the cloud: it must reach the catalogue and the object store over "
        "the internet. Set connect.host in phlo.yaml to the public name, publish the ports "
        "(phlo services init --publish-all-interfaces) behind TLS, and allow the service's "
        "addresses through your firewall."
    )


def _databricks(endpoint: ConnectEndpoint, endpoints: Endpoints) -> ClientRecipe:
    storage = _reachable_storage(endpoint, endpoints)
    conf = [item for item in _spark_conf(endpoint, storage) if item[0] != "spark.sql.extensions"]
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=(
            "Create a cluster with the Maven libraries org.apache.iceberg:"
            f"iceberg-spark-runtime-3.5_2.12 and org.apache.iceberg:"
            f"{_ICEBERG_BUNDLES[storage.protocol]}.",
            *(
                (
                    "Put the service account's JSON key on the cluster and set the "
                    "environment variable GOOGLE_APPLICATION_CREDENTIALS to its path.",
                )
                if storage.protocol == "gcs" and storage.credential.secret
                else ()
            ),
            "Paste the settings below into the cluster's Spark config (Advanced options); "
            "keep the secret in a Databricks secret scope.",
            "Query tables as phlo.<namespace>.<table>.",
        ),
        fields=tuple(RecipeField(key, value) for key, value in conf),
        snippet="\n".join(f"{key} {value}" for key, value in conf) + "\n",
        snippet_language="properties",
        notes=(_remote_note("Databricks"),),
        key_files=_key_files(storage),
    )


def _snowflake_volume(
    storage: ConnectEndpoint, location: str
) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """The external volume's storage settings, and the steps before and after creating it."""
    scheme, _, rest = location.partition("://")
    path = rest.rstrip("/") + "/"
    secret = storage.credential.secret
    if storage.protocol == "gcs":
        if storage.properties.get("emulated") == "true":
            raise RecipeUnavailable("Snowflake reaches Cloud Storage only at Google's endpoint")
        return (
            f"    STORAGE_PROVIDER = 'GCS'\n    STORAGE_BASE_URL = 'gcs://{path}'\n",
            (),
            (
                "Run DESC EXTERNAL VOLUME phlo_lake and give its STORAGE_GCP_SERVICE_ACCOUNT "
                f"the Storage Object Viewer role on {location}.",
            ),
        )
    if storage.protocol == "azure":
        # abfss://<container>@<account>.dfs.<suffix>/<path> -> azure://<account>.blob.<suffix>/<container>/<path>
        container, _, host = rest.partition("@")
        host, _, prefix = host.partition("/")
        account, _, suffix = host.partition(".dfs.")
        base = f"{account}.blob.{suffix}/{container}/{prefix}".rstrip("/") + "/"
        return (
            "    STORAGE_PROVIDER = 'AZURE'\n"
            f"    STORAGE_BASE_URL = 'azure://{base}'\n"
            "    AZURE_TENANT_ID = '<your Microsoft Entra tenant ID>'\n",
            (),
            (
                "Run DESC EXTERNAL VOLUME phlo_lake, open its AZURE_CONSENT_URL to grant access, "
                "and give its AZURE_MULTI_TENANT_APP_NAME the Storage Blob Data Reader role on "
                f"the {container} container.",
            ),
        )
    if storage.properties.get("cloud") == "aws":
        # Snowflake reaches an AWS bucket through an IAM role it assumes, not keys.
        return (
            "    STORAGE_PROVIDER = 'S3'\n"
            f"    STORAGE_BASE_URL = 's3://{path}'\n"
            "    STORAGE_AWS_ROLE_ARN = '<arn:aws:iam::ACCOUNT:role/ROLE>'\n",
            (
                f"In AWS, create an IAM role that may list and read {location}; put its ARN "
                "in STORAGE_AWS_ROLE_ARN below.",
            ),
            (
                "Run DESC EXTERNAL VOLUME phlo_lake and add its STORAGE_AWS_IAM_USER_ARN "
                "and STORAGE_AWS_EXTERNAL_ID to the role's trust policy.",
            ),
        )
    return (
        "    STORAGE_PROVIDER = 'S3COMPAT'\n"
        f"    STORAGE_BASE_URL = 's3compat://{path}'\n"
        f"    STORAGE_ENDPOINT = '{storage_host(storage)}'\n"
        "    CREDENTIALS = (\n"
        f"      AWS_KEY_ID = '{storage.credential.user or ''}'\n"
        f"      AWS_SECRET_KEY = '{secret_ref(secret) if secret else ''}'\n"
        "    )\n",
        (),
        (),
    )


_PLACEHOLDER_LOCATIONS = {
    "s3": "s3://<bucket>/<path>",
    "gcs": "gs://<bucket>/<path>",
    "azure": "abfss://<container>@<account>.dfs.core.windows.net/<path>",
}


def _snowflake(endpoint: ConnectEndpoint, endpoints: Endpoints) -> ClientRecipe:
    storage = _storage(endpoints)
    warehouse = endpoint.properties.get("warehouse", "warehouse")
    # The catalogue says where its tables live; without that, the person fills it in.
    location = endpoint.properties.get("location") or _PLACEHOLDER_LOCATIONS[storage.protocol]
    volume, before, after = _snowflake_volume(storage, location)
    snippet = (
        "CREATE EXTERNAL VOLUME phlo_lake\n"
        "  STORAGE_LOCATIONS = ((\n"
        "    NAME = 'phlo'\n"
        f"{volume}"
        "  ))\n"
        "  ALLOW_WRITES = FALSE;\n\n"
        "CREATE CATALOG INTEGRATION phlo_catalog\n"
        "  CATALOG_SOURCE = ICEBERG_REST\n"
        "  TABLE_FORMAT = ICEBERG\n"
        "  REST_CONFIG = (\n"
        f"    CATALOG_URI = '{endpoint.url}'\n"
        f"    CATALOG_NAME = '{warehouse}'\n"
        "    ACCESS_DELEGATION_MODE = EXTERNAL_VOLUME_CREDENTIALS\n"
        "  )\n"
        "  REST_AUTHENTICATION = (TYPE = BEARER BEARER_TOKEN = 'unused')\n"
        "  ENABLED = TRUE;\n\n"
        "CREATE ICEBERG TABLE my_table\n"
        "  EXTERNAL_VOLUME = 'phlo_lake'\n"
        "  CATALOG = 'phlo_catalog'\n"
        "  CATALOG_NAMESPACE = '<namespace>'\n"
        "  CATALOG_TABLE_NAME = '<table>';\n"
    )
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=(
            *before,
            "As ACCOUNTADMIN, create an external volume for the object store and a catalogue "
            "integration for the Iceberg REST catalogue, as below.",
            *after,
            "Create one Iceberg table per phlo table you want to read; Snowflake refreshes "
            "them from the catalogue.",
        ),
        fields=(
            RecipeField("Catalogue URI", endpoint.url),
            RecipeField("Catalogue name", warehouse),
            RecipeField("Storage endpoint", storage_host(storage)),
        ),
        snippet=snippet,
        snippet_language="sql",
        notes=(
            _remote_note("Snowflake"),
            "Snowflake needs a bearer token even when the catalogue checks none; any value works "
            "until the catalogue has sign-in.",
        ),
    )


_NO_SERVER = "it reads tables only through a SQL server that it knows, such as Trino"
_ICEBERG_ONLY = "it reads Iceberg tables only"
_EXPORT_TO_DATABASE = (
    "Or send it a copy: @phlo.export can fill a table in a database that Looker reads."
)
_EXPORT_TO_WAREHOUSE = "Or send it a copy: @phlo.export can fill a table there."
_TRINO_JDBC = "https://trino.io/docs/current/client/jdbc.html"
_DUCKDB_JDBC = "https://duckdb.org/docs/current/clients/java/connecting"
_ICEBERG_SPARK = "https://iceberg.apache.org/docs/latest/spark-configuration/"

BUILTIN_CLIENTS: tuple[ConnectClient, ...] = (
    ConnectClient(
        "powerbi",
        "Power BI",
        "bi",
        {
            "trino": ClientRoute(
                _power_bi,
                "Reports and dashboards over the SQL endpoint, through the Starburst connector.",
                "https://learn.microsoft.com/power-query/connectors/starburst",
            ),
            "ducklake": ClientRoute(
                ducklake.power_bi,
                "Reports and dashboards, through the DuckDB connector.",
                "https://github.com/motherduckdb/duckdb-power-query-connector",
            ),
        },
        "Reports and dashboards.",
    ),
    ConnectClient(
        "tableau",
        "Tableau",
        "bi",
        {
            "trino": ClientRoute(
                _tableau,
                "Workbooks over the SQL endpoint, through the Presto connector and Trino driver.",
                _TRINO_JDBC,
            ),
            "ducklake": ClientRoute(
                ducklake.tableau,
                "Workbooks, through the DuckDB connector.",
                "https://github.com/motherduckdb/duckdb-tableau-connector",
            ),
        },
        "Workbooks and dashboards.",
    ),
    ConnectClient(
        "looker",
        "Looker",
        "bi",
        {
            "trino": ClientRoute(
                _looker,
                "LookML models over the SQL endpoint, with Looker's Trino dialect.",
                "https://cloud.google.com/looker/docs/db-config-trino",
            ),
        },
        "LookML models.",
        "https://cloud.google.com/looker/docs/dialects",
        limits=_NO_SERVER,
        instead=_EXPORT_TO_DATABASE,
    ),
    ConnectClient(
        "metabase",
        "Metabase",
        "bi",
        {
            "trino": ClientRoute(
                _metabase,
                "Questions and dashboards with Metabase's built-in Starburst (Trino) driver.",
                "https://www.metabase.com/docs/latest/databases/connections/starburst",
            ),
            "ducklake": ClientRoute(
                ducklake.metabase,
                "Questions and dashboards, through the DuckDB driver.",
                "https://github.com/motherduckdb/metabase_duckdb_driver",
            ),
        },
        "Questions and dashboards.",
    ),
    ConnectClient(
        "dbeaver",
        "DBeaver",
        "sql",
        {
            "trino": ClientRoute(
                _dbeaver, docs_url="https://dbeaver.com/docs/dbeaver/Database-driver-Trino/"
            ),
            "ducklake": ClientRoute(
                ducklake.dbeaver,
                docs_url="https://duckdb.org/docs/current/guides/sql_editors/dbeaver",
            ),
        },
        "A desktop SQL client.",
    ),
    ConnectClient(
        "jdbc",
        "JDBC",
        "sql",
        {
            "trino": ClientRoute(
                _jdbc, "Any Java tool or application, with the Trino JDBC driver.", _TRINO_JDBC
            ),
            "ducklake": ClientRoute(
                ducklake.jdbc,
                "Any Java tool or application, with the DuckDB JDBC driver.",
                _DUCKDB_JDBC,
            ),
        },
        "Any Java tool or application.",
    ),
    ConnectClient(
        "python",
        "Python",
        "sql",
        {
            "trino": ClientRoute(
                _python,
                "Scripts and notebooks, with the trino client library.",
                "https://github.com/trinodb/trino-python-client",
            ),
            "ducklake": ClientRoute(
                ducklake.python,
                "Scripts and notebooks, with the duckdb library.",
                "https://duckdb.org/docs/current/clients/python/overview",
            ),
        },
        "Scripts and notebooks.",
    ),
    ConnectClient(
        "duckdb",
        "DuckDB",
        "engine",
        {
            "ducklake": ClientRoute(ducklake.duckdb),
            "iceberg_rest": ClientRoute(_duckdb),
        },
        "Read the lakehouse's tables directly from DuckDB.",
        "https://duckdb.org/docs/stable/clients/overview",
    ),
    ConnectClient(
        "pyiceberg",
        "PyIceberg",
        "engine",
        {"iceberg_rest": ClientRoute(_pyiceberg)},
        "Read Iceberg tables into Arrow, pandas or Polars from Python.",
        "https://py.iceberg.apache.org/configuration/",
        limits=_ICEBERG_ONLY,
    ),
    ConnectClient(
        "spark",
        "Apache Spark",
        "engine",
        {"iceberg_rest": ClientRoute(_spark)},
        "Spark SQL and DataFrames over the Iceberg catalogue.",
        _ICEBERG_SPARK,
        limits=_ICEBERG_ONLY,
    ),
    ConnectClient(
        "databricks",
        "Databricks",
        "engine",
        {"iceberg_rest": ClientRoute(_databricks)},
        "A Databricks cluster reading the Iceberg catalogue.",
        _ICEBERG_SPARK,
        limits=_ICEBERG_ONLY,
        instead=_EXPORT_TO_WAREHOUSE,
    ),
    ConnectClient(
        "snowflake",
        "Snowflake",
        "engine",
        {"iceberg_rest": ClientRoute(_snowflake)},
        "Snowflake Iceberg tables backed by the phlo catalogue.",
        "https://docs.snowflake.com/en/sql-reference/sql/create-catalog-integration-rest",
        limits=_ICEBERG_ONLY,
        instead=_EXPORT_TO_WAREHOUSE,
    ),
)
