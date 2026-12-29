"""Connection recipes for a DuckLake: tools that carry DuckDB open the lakehouse themselves.

A DuckLake has no server. A tool reads it when it has a DuckDB driver inside:
the driver opens the catalogue and reads the Parquet files.

Most drivers take one address. ``ducklake:<catalogue>`` is enough for a lakehouse
whose catalogue and files are on disk. A lakehouse that also needs a schema name, a
password or bucket keys does not fit in an address, so the recipe has the user
save those once as DuckDB secrets, and the address is then ``ducklake:<name>``.

A lakehouse whose catalogue is in MotherDuck is a database there, ``md:<name>``. The drivers
open that with an access token, and MotherDuck reads the files.

DuckDB 2 and DuckLake 1.1 were used to check these: see ADR 0184.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import PurePosixPath, PureWindowsPath

from phlo.connect.model import (
    ClientRecipe,
    ConnectEndpoint,
    RecipeField,
    RecipeUnavailable,
    secret_ref,
)
from phlo.connect.storage import storage_host

Endpoints = Mapping[str, ConnectEndpoint]

_BUCKET_SCHEMES = ("s3://", "s3a://", "s3n://")
_S3_ADDRESS = ("region", "endpoint", "url_style", "use_ssl")
# The JDBC driver streams results from a lakehouse by default, and then refuses a second
# query while the first result is open, which SQL clients do all the time.
_JDBC_OPTIONS = ";access_mode=READ_ONLY;jdbc_stream_results=false"


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


@dataclass(frozen=True, slots=True)
class _Lake:
    """What a recipe says about one DuckLake endpoint."""

    endpoint: ConnectEndpoint
    endpoints: Endpoints

    @property
    def catalog(self) -> str:
        return self.endpoint.properties.get("catalog_name", "lake")

    @property
    def data_path(self) -> str:
        return self.endpoint.properties.get("data_path", "")

    @property
    def metadata_schema(self) -> str:
        return self.endpoint.properties.get("metadata_schema", "")

    @property
    def in_bucket(self) -> bool:
        return self.data_path.startswith(_BUCKET_SCHEMES)

    @property
    def has_password(self) -> bool:
        return "{{secret:" in self.endpoint.url or "***" in self.endpoint.url

    @property
    def motherduck(self) -> str:
        """The lakehouse's database in MotherDuck, or nothing."""
        return self.endpoint.properties.get("motherduck_database", "")

    @property
    def motherduck_token(self) -> str:
        return secret_ref(self.endpoint.properties["motherduck_token_secret"])

    @property
    def saved(self) -> bool:
        """Whether tools need the lakehouse's details saved first: one address cannot hold them."""
        if self.motherduck:
            return False
        return bool(self.metadata_schema) or self.in_bucket or self.has_password

    @property
    def saved_name(self) -> str:
        return self.endpoint.properties.get("connection_name", "phlo_lake")

    @property
    def address(self) -> str:
        """The database a DuckDB driver opens."""
        if self.motherduck:
            return f"md:{self.motherduck}"
        return f"ducklake:{self.saved_name}" if self.saved else self.endpoint.url

    @property
    def ca_file(self) -> str | None:
        """The certificate authority DuckDB must trust to read the bucket, if it is the stack's."""
        store = self.endpoints.get("s3")
        if self.in_bucket and store and self.endpoint.properties.get("storage_address") == "stack":
            return store.ca_file if store.tls else None
        return None

    @property
    def version(self) -> str:
        """The oldest DuckDB that surely reads the lakehouse: older ones refuse newer catalogues."""
        version = self.endpoint.properties.get("duckdb_version")
        return f"DuckDB {version} or later" if version else "the DuckDB version the project uses"

    def bucket_secret(self, *, persistent: bool = False) -> str:
        """The DuckDB secret for the bucket the lakehouse's files are in, or nothing."""
        if not self.in_bucket:
            return ""
        endpoint, address = (
            self.endpoint,
            {key: self.endpoint.properties.get(f"s3_{key}") for key in _S3_ADDRESS},
        )
        store = self.endpoints.get("s3")
        if store and endpoint.properties.get("storage_address") == "stack":
            # The lakehouse's own address and key names are those of the process that asked,
            # which may be a container. The store's endpoint says what works outside.
            endpoint = replace(endpoint, credential=store.credential)
            address |= {
                "endpoint": storage_host(store),
                "use_ssl": "true" if store.tls else "false",
            }
        lines = ["    TYPE s3"]
        if endpoint.properties.get("s3_provider") == "credential_chain":
            lines.append("    PROVIDER credential_chain")
        else:
            secret = endpoint.credential.secret
            key_id = endpoint.credential.user or secret_ref(
                endpoint.properties.get("s3_key_id_secret", "S3_ACCESS_KEY_ID")
            )
            lines.append(f"    KEY_ID {_literal(key_id)}")
            lines.append(f"    SECRET {_literal(secret_ref(secret) if secret else '')}")
        lines += [
            f"    {key.upper()} {value if key == 'use_ssl' else _literal(value)}"
            for key, value in address.items()
            if value
        ]
        lines.append(f"    SCOPE {_literal(self.data_path)}")
        create = (
            f"CREATE OR REPLACE PERSISTENT SECRET {self.saved_name}_files"
            if persistent
            else "CREATE OR REPLACE SECRET phlo_lake"
        )
        return f"INSTALL httpfs;\n{create} (\n" + ",\n".join(lines) + "\n);\n"

    def save_sql(self) -> str:
        """The SQL, run once, that saves the lakehouse's address and keys for every DuckDB tool."""
        settings = [
            "    TYPE ducklake",
            f"    METADATA_PATH {_literal(self.endpoint.url.removeprefix('ducklake:'))}",
        ]
        if self.data_path:
            settings.append(f"    DATA_PATH {_literal(self.data_path)}")
        if self.metadata_schema:
            settings.append(f"    METADATA_SCHEMA {_literal(self.metadata_schema)}")
        return (
            "INSTALL ducklake;\n"
            f"{self.bucket_secret(persistent=True)}"
            f"CREATE OR REPLACE PERSISTENT SECRET {self.saved_name} (\n"
            + ",\n".join(settings)
            + "\n);\n"
        )

    def attach_sql(self) -> str:
        """The SQL that opens the lakehouse read-only in a DuckDB that is already running."""
        # The catalogue records where the files were at the first load. Where they are
        # now wins, or a project whose folder moved could not be read.
        options = (
            [f"DATA_PATH {_literal(self.data_path)}", "OVERRIDE_DATA_PATH true"]
            if self.data_path
            else []
        )
        if self.metadata_schema:
            options.append(f"METADATA_SCHEMA {_literal(self.metadata_schema)}")
        options.append("READ_ONLY")
        trust = f"SET ca_cert_file = {_literal(self.ca_file)};\n" if self.ca_file else ""
        sign_in = (
            "INSTALL motherduck;\nLOAD motherduck;\n"
            f"SET motherduck_token = {_literal(self.motherduck_token)};\n"
            "SET motherduck_attach_mode = 'single';\n"
            if self.motherduck
            else ""
        )
        return (
            "INSTALL ducklake;\n"
            f"{sign_in}{self.bucket_secret()}{trust}"
            f"ATTACH {_literal(self.endpoint.url)} AS {self.catalog} ({', '.join(options)});\n"
        )

    def save_step(self) -> tuple[str, ...]:
        if not self.saved:
            return ()
        return (
            f"Once on this computer, run the SQL below in the DuckDB command line ({self.version}). "
            f"It saves the lakehouse's address and keys under the name {self.saved_name}.",
        )

    def notes(self, *, through_motherduck: bool = False) -> tuple[str, ...]:
        """What to know whichever tool opens the lakehouse."""
        notes: list[str] = []
        local = [
            path
            for path in (self.endpoint.properties.get("catalog_file", ""), self.data_path)
            if path and "://" not in path
        ]
        if any(
            not PurePosixPath(path).is_absolute() and not PureWindowsPath(path).is_absolute()
            for path in local
        ):
            notes.append(
                "The paths start in the project's folder: put that folder's full path in front."
            )
        if through_motherduck:
            notes.append(
                "MotherDuck reads the files for this tool, so it must have the bucket's keys. It "
                "has none after phlo storage use motherduck --keep-keys."
            )
        if "***" in self.endpoint.url:
            notes.append("Put the catalogue's password in place of ***.")
        return tuple(notes)

    def saved_notes(self) -> tuple[str, ...]:
        """What to know about the details that :meth:`save_sql` saves."""
        if not self.saved:
            return ()
        notes = [
            "DuckDB keeps the saved keys unencrypted in .duckdb/stored_secrets in your home "
            "folder. To remove them, run DROP PERSISTENT SECRET "
            f"{self.saved_name}"
            + (f" and DROP PERSISTENT SECRET {self.saved_name}_files" if self.in_bucket else "")
            + "."
        ]
        if self.endpoint.properties.get("s3_provider") == "credential_chain":
            notes.append(
                "The bucket's keys are copied from this computer's AWS sign-in: run the SQL again "
                "when they expire."
            )
        return tuple(notes)

    def driver_recipe(
        self,
        *steps: str,
        fields: tuple[RecipeField, ...],
        notes: tuple[str, ...] = (),
        snippet: tuple[str, str] | None = None,
    ) -> ClientRecipe:
        """A recipe for a tool whose DuckDB driver opens :attr:`address`."""
        code, language = (self.save_sql(), "sql") if self.saved else snippet or (None, None)
        return ClientRecipe(
            endpoint=self.endpoint.name,
            steps=(*self.save_step(), *steps),
            fields=fields,
            snippet=code,
            snippet_language=language,
            notes=(
                *notes,
                *self.notes(through_motherduck=bool(self.motherduck)),
                *self.saved_notes(),
            ),
        )

    def jdbc_url(self) -> str:
        if self.motherduck:
            options = f";motherduck_token={self.motherduck_token};jdbc_stream_results=false"
            return f"jdbc:duckdb:{self.address}{options}"
        trust = f";ca_cert_file={self.ca_file}" if self.ca_file else ""
        return f"jdbc:duckdb:{self.address}{_JDBC_OPTIONS}{trust}"


def power_bi(endpoint: ConnectEndpoint, endpoints: Endpoints) -> ClientRecipe:
    lake = _Lake(endpoint, endpoints)
    if lake.ca_file:
        raise RecipeUnavailable(
            "its DuckDB connector has no setting to trust the stack's own certificate authority"
        )
    return lake.driver_recipe(
        f"Install the DuckDB ODBC driver for Windows ({lake.version}).",
        "Put MotherDuck's duckdb-power-query-connector.mez in Documents\\Power BI Desktop\\"
        "Custom Connectors. In Power BI, under Options > Security > Data Extensions, allow any "
        "extension to load, then restart Power BI.",
        "Choose Get Data > More... > DuckDB, and fill in these values.",
        "Pick the tables to load.",
        fields=(
            RecipeField("Database Location", lake.address),
            RecipeField(
                "MotherDuck Token", lake.motherduck_token if lake.motherduck else "localtoken"
            ),
            RecipeField("Read Only", "true"),
        ),
        notes=(
            "Power BI Desktop runs only on Windows.",
            "The connector is made by MotherDuck, not Microsoft."
            + (
                ""
                if lake.motherduck
                else " It needs some text as the token, but sends nothing to MotherDuck for a "
                "lake of your own."
            ),
        ),
    )


def tableau(endpoint: ConnectEndpoint, endpoints: Endpoints) -> ClientRecipe:
    lake = _Lake(endpoint, endpoints)
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=(
            f"Put the DuckDB JDBC driver ({lake.version}) in Tableau's Drivers folder, and "
            "MotherDuck's signed connector (the .taco file) in My Tableau Repository/Connectors. "
            "Restart Tableau.",
            "Choose Connect > To a Server > DuckDB by MotherDuck, and pick In-memory database.",
            "Paste the SQL below under Initial SQL, and sign in.",
            f"Pick the database {lake.catalog}, then a schema.",
        ),
        fields=(
            RecipeField("DuckDB Server", "In-memory database"),
            RecipeField("Database", lake.catalog),
        ),
        snippet=lake.attach_sql(),
        snippet_language="sql",
        notes=(
            "The connector is made by MotherDuck, not Tableau.",
            "Tableau Cloud cannot read this lakehouse. Publish an extract instead.",
            *(
                ("Tableau saves the Initial SQL in the workbook, with the keys in it.",)
                if lake.saved or lake.motherduck
                else ()
            ),
            *lake.notes(),
        ),
    )


def metabase(endpoint: ConnectEndpoint, endpoints: Endpoints) -> ClientRecipe:
    lake = _Lake(endpoint, endpoints)
    fields = [
        RecipeField("Database file", lake.address),
        RecipeField("Establish a read-only connection", "on"),
    ]
    if lake.motherduck:
        fields.append(RecipeField("MotherDuck Token", lake.motherduck_token))
    if lake.ca_file:
        fields.append(
            RecipeField(
                "Additional DuckDB connection string options", f"ca_cert_file={lake.ca_file}"
            )
        )
    docker = "Metabase in Docker sees only what you mount: " + (
        "it needs your .duckdb folder in its own home folder, and host.docker.internal instead "
        "of localhost in the SQL."
        if lake.saved
        else "mount the project's folder at the same path."
    )
    return lake.driver_recipe(
        f"Put MotherDuck's DuckDB driver for Metabase ({lake.version}) in Metabase's plugins "
        "folder as duckdb.metabase-driver.jar, and restart Metabase.",
        "Go to Admin settings > Databases > Add database, choose DuckDB, and fill in these values.",
        fields=tuple(fields),
        notes=(
            "The driver is made by MotherDuck, not Metabase.",
            *(() if lake.motherduck else (docker,)),
        ),
    )


def dbeaver(endpoint: ConnectEndpoint, endpoints: Endpoints) -> ClientRecipe:
    lake = _Lake(endpoint, endpoints)
    return lake.driver_recipe(
        "Choose Database > New Database Connection > DuckDB.",
        "Set Connect by to URL, and paste the JDBC URL. Leave the user name and password empty.",
        f"If DBeaver says the catalogue version does not match, its driver is too old: choose "
        f"{lake.version} under Driver Settings > Libraries.",
        fields=(RecipeField("JDBC URL", lake.jdbc_url()),),
    )


def jdbc(endpoint: ConnectEndpoint, endpoints: Endpoints) -> ClientRecipe:
    lake = _Lake(endpoint, endpoints)
    code = f'Connection connection = DriverManager.getConnection("{lake.jdbc_url()}");\n'
    return lake.driver_recipe(
        f"Add the org.duckdb:duckdb_jdbc driver ({lake.version}) to the tool or application.",
        "Connect to the JDBC URL. There is no user name or password.",
        fields=(RecipeField("JDBC URL", lake.jdbc_url()),),
        snippet=(code.replace("\\", "\\\\"), "java"),
    )


def python(endpoint: ConnectEndpoint, endpoints: Endpoints) -> ClientRecipe:
    lake = _Lake(endpoint, endpoints)
    snippet = (
        "import duckdb\n\n"
        "connection = duckdb.connect()\n"
        f'connection.execute(r"""\n{lake.attach_sql()}""")\n'
        'print(connection.sql("SHOW ALL TABLES"))\n'
    )
    version = endpoint.properties.get("duckdb_version")
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=(f'pip install "duckdb>={version}"' if version else "pip install duckdb",),
        fields=_lake_fields(lake),
        snippet=snippet,
        snippet_language="python",
        notes=lake.notes(),
    )


def duckdb(endpoint: ConnectEndpoint, endpoints: Endpoints) -> ClientRecipe:
    lake = _Lake(endpoint, endpoints)
    return ClientRecipe(
        endpoint=endpoint.name,
        steps=(
            f"Start the DuckDB command line, or any DuckDB client ({lake.version}).",
            "Attach the lakehouse read-only, as below.",
        ),
        fields=_lake_fields(lake),
        snippet=f"{lake.attach_sql()}SHOW ALL TABLES;\n",
        snippet_language="sql",
        notes=lake.notes(),
    )


def _lake_fields(lake: _Lake) -> tuple[RecipeField, ...]:
    return (
        RecipeField("Catalogue", lake.endpoint.url),
        RecipeField("Data path", lake.data_path),
    )
