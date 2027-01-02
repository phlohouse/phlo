# Plugin API

The classes a phlo plugin can use. [Write a plugin](../guides/write-a-plugin.md) builds one step by step, and [Packages and capabilities](../concepts/plugins-and-capabilities.md) explains the idea. Use this page to look up a class or a method.

A plugin is a Python class in a package. The package names the class in its `pyproject.toml`, and phlo finds it there once the package is installed.

## Choose a class

| To add this | Extend | Group in `pyproject.toml` |
| --- | --- | --- |
| A container or program that runs with the stack | [`ServicePlugin`](#services) | `phlo.plugins.services` |
| Assets that are ready to run | [`AssetProviderPlugin`](#assets) | `phlo.plugins.assets` |
| Somewhere to store or query tables, send alerts, keep secrets and so on | [`ResourceProviderPlugin`](#capabilities) | `phlo.plugins.resources` |
| A `phlo` command | [`CliCommandPlugin`](#commands) | `phlo.plugins.cli` |
| Code that runs when something happens | [`HookPlugin`](hooks-and-events.md) | `phlo.plugins.hooks` |
| A kind of quality check | [`QualityCheckPlugin`](#quality) | `phlo.plugins.quality` |
| Another tool that runs quality rules | [`QualityProviderPlugin`](#quality) | `phlo.plugins.quality_providers` |
| A way to load data | [`IngestionProviderPlugin`](#loading-data) | `phlo.plugins.ingestion_providers` |
| A source of records | [`SourceConnectorPlugin`](#loading-data) | `phlo.plugins.sources` |
| A tool for SQL models | [`TransformationProviderPlugin`](#sql-models) | `phlo.plugins.transformation_providers` |
| A catalogue for a query engine | [`CatalogPlugin`](#catalogues) | `phlo.plugins.catalogs` |
| An orchestrator | [`OrchestratorAdapterPlugin`](#orchestrators) | `phlo.plugins.orchestrators` |
| A template for `phlo init` | a function that returns templates | `phlo.project_templates` |

Import `HookPlugin` from `phlo.plugins.hooks` and the others from `phlo.plugins.base`. For example, this names a service:

```toml
[project.entry-points."phlo.plugins.services"]
widget = "acme_widget.plugin:WidgetService"
```

## Every plugin

| Member | Meaning |
| --- | --- |
| `metadata` | Required. A `PluginMetadata` that says what the plugin is. |
| `initialize(config)` | Runs when the plugin is loaded. |
| `cleanup()` | Runs when it is removed. |

`PluginMetadata` has a `name`, a `version` and a `plugin_api`, and optionally `description`, `author`, `license`, `homepage`, `tags` and `dependencies`. `requires_capabilities` lists what must be installed too, as `table_store` or `table_store:iceberg`.

### Plugin API version

`plugin_api` says which versions of this page the plugin works with. The version is now `1.0`, in `phlo.plugins.base.PLUGIN_API_VERSION`. The first number changes only when an existing plugin would break.

```python
PluginMetadata(name="mydb", version="0.1.0", plugin_api=">=1.0,<2")
```

A plugin without a range, or with one that leaves out the running version, is not loaded. phlo says which plugin it is and gives both versions. The [stability policy](stability-policy.md) says when the version changes.

### How plugins are loaded

1. `PLUGINS_ENABLED=false` turns all plugins off.
2. A name in `PLUGINS_BLACKLIST` is never loaded. If `PLUGINS_WHITELIST` has names, only those are loaded.
3. phlo imports the class, creates it without arguments, and checks that it has the right type.
4. If two plugins have the same name, the later one replaces the earlier one.

A plugin that fails is logged and left out, and the others still load. `uv run phlo plugin check` shows what is wrong.

## Services

`ServicePlugin` adds a container. `service_plugin_class` makes one from a `service.yaml` in your package, so you rarely write the class yourself:

```python
from phlo.plugins import service_plugin_class

WidgetService = service_plugin_class(
    "WidgetService",
    name="widget",
    version="1.0.0",
    plugin_api=">=1.0,<2",
    description="Widgets for the lakehouse",
    service_definition_file="service.yaml",
)
```

Put `service.yaml` next to the module, and make sure that the wheel contains it.

| Member | Meaning |
| --- | --- |
| `service_definition` | The contents of `service.yaml`. An optional `title` there, such as `Database`, is what people see while the service starts. |
| `category`, `is_default`, `profile` | Where the service is listed, and whether a new project gets it. |
| `requires_capabilities`, `optional_capabilities` | What it needs, and what it uses if it is there. |
| `get_dependencies()` | Services that start first. |
| `get_compose_fragment()` | The Docker Compose part. |
| `get_files()` | Files to generate. |
| `generate_service_files(project_config)` | Files that depend on `phlo.yaml`. |
| `validate_service_file(destination, content)` | Checks a file that [the project changed](change-generated-files.md). |
| `generate_provides(...)` | Values for other services that depend on `phlo.yaml`. |

## Assets

`AssetProviderPlugin` adds assets that a project can run at once:

```python
from phlo.capabilities import AssetSpec
from phlo.plugins import AssetProviderPlugin, PluginMetadata


class WidgetAssets(AssetProviderPlugin):
    metadata = PluginMetadata(name="widget", version="1.0.0", plugin_api=">=1.0,<2")

    def get_assets(self):
        return [
            AssetSpec(
                key="widget/orders",
                group="widget",
                description="Orders imported by Widget",
            )
        ]
```

| Member | Returns |
| --- | --- |
| `get_assets()` | `AssetSpec` values. |
| `get_checks()` | `AssetCheckSpec` values. |
| `requires_capabilities`, `optional_capabilities` | The names of what it needs, and of what it can use. |

## Capabilities

A *capability* is a job, such as storing tables. `ResourceProviderPlugin` says which jobs your package can do. Core phlo asks for a job, never for a package by name, so your package works everywhere that the job is needed.

```python
from phlo.capabilities import ObjectStoreSpec, ResourceSpec
from phlo.plugins import PluginMetadata, ResourceProviderPlugin


class WidgetResources(ResourceProviderPlugin):
    metadata = PluginMetadata(name="widget", version="1.0.0", plugin_api=">=1.0,<2")

    def get_resources(self):
        return [ResourceSpec(name="widget_client", resource=WidgetClient())]

    def get_object_stores(self):
        return [ObjectStoreSpec(name="widget", provider=WidgetObjectStore())]
```

Each method returns a list. Write only those that you need.

| Job | Method |
| --- | --- |
| Give assets an object to work with | `get_resources` |
| Store tables | `get_table_stores` |
| Keep the list of tables | `get_catalogs`, `get_catalog_scanners` |
| Keep branches of tables | [`get_catalogs`](#keep-branches-of-tables) |
| Run queries | `get_query_engines` |
| Run people's queries safely | `get_read_only_queries` |
| Run the changes that people write in SQL | `get_sql_writers` |
| Apply [`access_policies`](access-policies.md) | `get_access_policy_enforcers` |
| Store files | `get_object_stores` |
| Look after tables | `get_maintenance_executors`, `get_maintenance_read_models` |
| Change a table's columns | `get_schema_migrators` |
| Move data in from another system | `get_data_migration_sources` |
| Connect to a database outside the stack | `get_connection_types` |
| Publish tables | `get_publish_targets` |
| Run a project on a machine elsewhere | [`get_project_hosts`](#run-a-project-on-another-providers-machine) |
| Send exported files | [`get_export_destinations`](../guides/export-files.md#add-a-destination) |
| Draw reports | [`get_report_renderers`](#draw-reports) |
| Read workbooks that share a layout | [`get_workbook_readers`](#read-workbooks) |
| Send alerts | [`get_alert_destinations`](#a-place-for-alerts), `get_alert_sinks` |
| Raise alerts | `get_alert_sources` |
| Make issues in a tracker | [`get_issue_trackers`](#a-place-for-issues) |
| Keep secrets | [`get_secret_backends`](#a-vault-for-secrets) |
| Decide who someone is | `get_authentication_providers` |
| Decide what they may do | `get_authorization_policy_backends`, `get_governance_backends` |
| Run quality rules | `get_quality_backends` |
| Record where data came from | `get_lineage_sinks`, `get_metadata_catalogs` |
| Watch the stack | `get_monitoring_sources`, `get_observability_backends`, `get_event_sources` |
| Give metrics to a BI tool | `get_semantic_sinks` |
| Serve tables through an API | `get_api_backends` |
| Answer questions with a language model | [`get_model_providers`](#a-language-model) |
| Run a language model on this computer | [`get_model_servers`](#a-model-server) |
| Open Observatory to a private network | [`get_private_networks`](#a-private-network) |
| Explain how to connect a tool | `get_connect_endpoints`, `get_connect_clients` |
| Check that the setup is secure | `get_security_advisor_checks` |

What the provider object must be able to do is in [`phlo.capabilities.interfaces`](../../src/phlo/capabilities/interfaces.py). The values that these methods return are in [`phlo.capabilities.specs`](../../src/phlo/capabilities/specs.py).

A package that brings a new kind of endpoint can also teach the tools that phlo already knows to use it. Return a `ConnectClient` with the tool's name, such as `metabase`, and a `ClientRoute` for the endpoint's protocol. phlo adds it to the ways that the tool has.

### A language model

`get_model_providers` adds a choice for [`assistant.provider`](configuration.md#assistant), and for `assistant.chat_provider` when it has an address of its own. Return a `ModelProviderSpec` with a name and a provider that has:

- `title`, what people call it.
- `address`, or `None` when the project says where the server is.
- `needs_key`, whether it cannot do without a key.
- `models(endpoint)`, the names of the models it has.
- `ask(endpoint, question, on_text)`, which asks once and tells `on_text` each piece of the answer as it arrives.
- `read_web(endpoint, question, on_text)`, if the company can search the web itself. It works as `ask` does, and the answer's `pages` say what was read. The question has no tools of phlo.

The spec can also name a `key_page`, where someone makes a key, and the model that it `suggests` to someone without a preference. The guided setup shows both.

Raise `ModelUnavailable` with a sentence for people when there is no answer. The types are in [`phlo.capabilities.model_providers`](../../src/phlo/capabilities/model_providers.py).

A package that keeps descriptions of tables in files of its own, as dbt does, can write them too: see `plan_descriptions` of a transformation provider.

### A model server

`get_model_servers` adds a program that runs language models on the project's own computer. `phlo assistant use here` and the guided setup in Observatory use it to find a server that runs already, or else to add one as a service, get the model that suits the query engine, and make it read enough at a time. Return a `ModelServerSpec` with a provider. It names its service and the models that it recommends, and it can find, start and ask the server. The methods are in [`phlo.capabilities.model_servers`](../../src/phlo/capabilities/model_servers.py), and Ollama in `phlo-core-plugins` is an example.

### A private network

`get_private_networks` adds a network through which people open Observatory with [`phlo share on`](../guides/share-a-puddle.md). Return a `PrivateNetworkSpec` with a provider. It says what this computer is called in the network and whose it is, passes paths of that address on to local ports, and says who sent a request. Any program on the computer can send headers, so the provider has to check them with the network itself, and raise `NotRecognisedError` when it cannot. The methods are in [`phlo.capabilities.private_networks`](../../src/phlo/capabilities/private_networks.py), and Tailscale in `phlo-core-plugins` is an example.

A provider that also has the methods of `InstallsItself` works on a machine of [`phlo host add`](../guides/run-a-puddle-on-fly.md), which starts with nothing. `bring` installs the network's program there and runs it, `join` adds the machine to somebody's network by a link that they open, and `stop` ends the program. phlo never calls them on a person's own computer.

### A place for alerts

`get_alert_destinations` adds a place that alerts can go. Return an `AlertDestinationSpec` with a provider that has `match`, `check` and `send`. With two more methods, people can pick the place by name:

- `place()` returns an `AlertPlace`: what the place is called, and an `AlertField` for each thing to fill in. A field with the kind `password` is never shown again.
- `address(values)` makes the URL that `send` takes. Raise `ValueError` with a sentence for people when something is wrong, and do not repeat what they typed.

The place is then in Observatory's **Settings**, under **Alerts**, and in `phlo alerts places`. Without these methods it works too, but people have to write the URL themselves. The types are in [`phlo.capabilities.alerts`](../../src/phlo/capabilities/alerts.py), and `phlo-alerting` has five examples.

### A place for issues

`get_issue_trackers` adds a tool where a team keeps its work, as an `IssueTrackerSpec`. Observatory then shows **Create issue** on each problem, and people can ask for something new on the page of a table. Its provider follows `IssueTracker` in [`phlo.capabilities.issue_trackers`](../../src/phlo/capabilities/issue_trackers.py):

| Part | Meaning |
| --- | --- |
| `title` | What people call the product |
| `readers` | One sentence that says who can read an issue. People see it before they make one |
| `setup(root)` | What is still missing, as an `IssueSetup` with a sentence and the names of the secrets to set. `None` when it is ready |
| `places(root)` | The `IssuePlace`s that an issue can go to, such as repositories, with the likeliest first |
| `create(root, place, title, text)` | Makes the issue and returns a `MadeIssue`, with what people call it and its address. The text is Markdown |
| `close(root, place, label, why)` | Closes that issue and says `why` in it. If the issue is closed already, it adds nothing to the issue and returns `False` |

When something goes wrong, raise `IssueTrackerError` with a sentence for people. If `create` doesn't know whether the issue was made, say so and pass `unsure=True`, so that nobody makes it twice. A project can have several trackers, and people choose between them. `phlo-github` and `phlo-jira` are examples.

### A vault for secrets

`get_secret_backends` adds a place to keep a project's secrets. List the vaults that it works with in the `metadata` of its `SecretBackendSpec`, as `compatible`: `{"compatible": ["OpenBao", "HashiCorp Vault"]}`. The page **Passwords and keys** names them. It does not mention vaults when no installed package can use one.

### Which package is used

If two installed packages can do the same job, phlo chooses like this:

1. The one that the asset names in its own `capabilities`.
2. The one in `PHLO_DEFAULT_CAPABILITIES`.
3. The one in [`capabilities.defaults`](configuration.md#capabilities) in `phlo.yaml`.
4. For storing files, the one whose service you turned on, or else MinIO.
5. The only one that is installed.

If this gives no answer, phlo does not guess. The feature that needed it says what is missing.

Say honestly what your package can do: every spec has a `support` value for that, a `CapabilitySupport`. phlo refuses an option that the package does not declare, before any data is touched.

### Store tables

A table store says which [load options](load-options.md) it can do:

| To support | Declare | Implement |
| --- | --- | --- |
| `schema_policy` | `TableStoreSupport.schema_policies` | `SchemaPolicyTableStore` |
| `on_schema_change` | | `TableSchemaObserver.observe_table_schema` |
| `merge_strategy="history"` | `TableStoreSupport.supports_history` | `HistoryTableStore` |
| `change_tracking` | `TableStoreSupport.merge_policies` | `ChangeMergeTableStore.change_merge_parquet` |
| `rejected_rows` | | `ArrowSchemaTableStore` |
| `retention` | `CapabilitySupport.supports_row_delete`, `supports_snapshot_expiry` | `RetentionTableStore` |

A table store that implements `TableSizeStore` is also on Observatory's Storage page and in [`phlo storage`](../guides/maintain-a-table.md): `list_table_names` names every table, `lake_size` says what they take up, and `join_small_files` joins the files of one.

A table store can also do these jobs. Add the methods, and the feature works with your store. Without them, phlo says that the store cannot do it:

| Class | Methods | Used for |
| --- | --- | --- |
| `TableInventory` | `list_table_names`, `describe_table` | `phlo tables`: the tables there are, and what each is made of |
| `TableHistoryStore` | `table_snapshots` | The versions under **History** on a table's page |
| `TableRevisionStore` | `get_catalog`, `rollback_table` | Reading a table on a branch, and going back to an earlier version |
| `MovableFilesStore` | `files_home`, `plan_files_move` | [`phlo storage use`](../guides/run-a-puddle-or-pond.md#keep-the-data-in-a-bucket): where the files of the tables are, and moving them to a bucket or back |
| `MovableCatalogueStore` | `catalogue_services`, `catalogue_home`, `plan_catalogue_move` | [`phlo storage use NAME`](../guides/run-a-puddle-or-pond.md#keep-the-catalogue-in-motherduck) and a button on the Storage page for each service that `catalogue_services` returns. Each has its name, what an access token is and what changes |
| `TableTransferStore` | `list_table_names`, `export_table`, `import_table`, `count_rows` | [Moving to another stack](../guides/move-between-stacks.md), and [bringing back one table from a backup](../guides/back-up-and-restore.md#bring-back-one-table) |
| `OutsideTableStore` | `outside_backup` | Saying where the tables are when that is outside the project, so that no backup has them |
| `LakeCopyStore` | `create_lake_copy`, `list_lake_copies`, `drop_lake_copy` | [Trying a change to a model](../guides/try-a-model-change.md) on a private copy |
| `TableFolderStore` | `table_root` | [Rules for people who read the files](auth-and-access.md#what-each-service-does-with-the-rules) in the bucket |
| `TableRemovalStore` | `drop_table` | Taking back a file that somebody loaded |
| `DroppedTableStore` | `dropped_tables`, `names_in_use`, `restore_dropped_table` | [Bringing back a dropped table](../guides/maintain-a-table.md#bring-back-a-dropped-table) |
| `BuildSnapshotStore` | `build_snapshot_marker`, `squash_build_snapshots` | Removing the versions that a build leaves in between |

A catalogue that keeps the history of a table itself has `CatalogTableVersions`: `table_versions` and `restore_table_version`. One that remembers dropped tables has `CatalogDroppedTables`, with the same three methods as `DroppedTableStore`: Iceberg tables in that catalogue can then be brought back.

### Let other tools use your query engine

These are optional for a query engine:

| Class | Methods | Used for |
| --- | --- | --- |
| `SessionQueryEngine` | `engine_session` | Tools that run SQL in their own process, such as phlo-transform and notebooks. It says how to connect. |
| `RelationColumnsEngine` | `relation_columns` | Comparing the columns of two tables |
| `PublishedViewRebinder` | `rebind_published_views` | Views that a [checked run](write-audit-publish.md) puts live. They then read the live tables, not the run's private copy. |

### Run people's queries safely

Observatory's Query page and notebooks run SQL that people type. The engine needs a separate path that can only read. Return a `ReadOnlyQuerySpec` with the same name as your query engine. The provider has three methods:

| Method | What it does |
| --- | --- |
| `scope(env, ref)` | Says which catalogue and schemas a query may read. |
| `validate(sql, scope)` | Refuses anything but one query that reads inside the scope. |
| `run(...)` | Runs it, with a limit on rows, bytes and time. |

If the project's engine has no such path, the page says so. phlo does not use another engine instead.

### Protect tables in your query engine

`get_access_policy_enforcers` says that your engine applies `access_policies`. The provider needs `validate(policies)`, which raises `ValueError` with the key for a mask or filter that your engine cannot run. Your service plugin writes the rules into the engine's own files with `generate_service_files`.

- `surfaces` says where the rules apply and to whom: `readers` if phlo tells the engine who reads, `listed_users` if the engine knows its users, or else `everyone` or `nobody`. Where a rule that names roles hides nothing, say in `gap` who still sees everything and how to stop that. phlo shows your words next to the table, under **Who can see it**.
- If people sign in to your engine themselves, `phlo.security.accounts.people(settings)` lists each of them with the tables that they may read and change, and `hidden(policies)` gives what is hidden from them. Turn that into your engine's own rules, so that people get the same answer as in Observatory.
- `phlo.security.reader.current_reader()` says who reads now, with their names and roles. `policies.for_reader(reader)` gives the rules that count for them. If nobody is known, all of them count.
- If your engine reads the rules from files, add `change_while_running(before, after)`. It returns a `PolicyChange` with the new files, the services that have to restart, and `notes` for whoever makes the change. `settles` is the number of seconds that your engine needs to read the new files: phlo waits that long before it builds a table with new hidden columns.
- Your engine never sees labels. phlo turns a rule about [a label](access-policies.md#hide-everything-with-a-label) into a rule for each table that has such a column. Such a rule can name a column that the table does not have yet, or does not have any more. Skip those columns, and do not fail.
- If your engine's own table preview applies the rules, set `previews_apply_access_policies = True`. Otherwise Observatory does not show a preview of a protected table.

### Take changes in SQL

`get_sql_writers` returns a `SqlWriteSpec`. Its provider has `change(...)`, which runs one statement in one transaction and records who made it, and `rows_query(given)`, which writes a query that gives the rows of a data frame. Queries still use the read-only path.

### Connect a monitoring tool

`get_monitoring_sources` returns one `MonitoringSourceSpec` for each tool. The provider has the parts that its tool can do:

| Part | Methods | Used for |
| --- | --- | --- |
| `MonitoringLinks` | `dashboard_links`, `logs_query_link`, `metrics_query_link` | Links from Observatory into the tool. |
| `LogReader` | `log_store_status`, `read_logs`, `log_labels` | Reading logs in Observatory and the API. |

Raise `LogStoreUnavailableError` if the tool cannot be reached, and `LogStoreResponseError` if its answer makes no sense.

### Run a project on another provider's machine

[`phlo host add PROVIDER`](../guides/run-a-puddle-on-fly.md) makes a machine that sleeps between loads. A resource provider returns a `ProjectHostSpec` from `get_project_hosts()`, whose name is the PROVIDER. Its `ProjectHost`, in [`phlo.capabilities.hosts`](../../src/phlo/capabilities/hosts.py), has these parts:

| Member | Meaning |
| --- | --- |
| `title` | What people call the provider. |
| `regions`, `sizes` | What can be chosen, the default first. |
| `private_variables` | Variables on the machine that only `before_sleep` needs, such as a token. |
| `check(plan)`, `ready()` | Refuse a machine that cannot be made, or a computer that is not signed in. |
| `price(plan)` | What it costs, in sentences. phlo shows them before it asks. |
| `create(plan, boot, progress)` | Make what is missing. The machine starts with the files and the command in `boot`, keeps `boot.disk`, and cannot be reached from the internet. |
| `taken(plan)` | Whether something has the plan's name there already. phlo then refuses to make a new machine under it. |
| `resize`, `remove`, `state`, `wake` | Change it, delete it, say how it is, start it. |
| `command(plan, command, terminal=...)` | What to run on this computer to run `command` there. |
| `before_sleep(plan, wake_at)` | Runs on the machine. See that it starts again at `wake_at`. |

A method that fails raises `HostError`, with a `hint` that says what to do. `phlo_testing.fly_stand_in` is an example of a stand-in to test a provider against.

### Give metrics to a BI tool

`get_semantic_sinks` returns a `SemanticSinkSpec`. Its provider has `publish(layer, dry_run=False)`, which makes the tool match the project's metrics and returns a `SemanticPublishReport`. `phlo.semantic.compiler.build_dataset(layer, model, dialect)` writes the SQL for you. Raise `SemanticSinkUnavailable` if the tool cannot be used. `uv run phlo semantic publish` calls every installed one.

### Draw reports

`get_report_renderers` returns a `ReportRendererSpec`. Its provider is a `ReportRenderer` from [`phlo.capabilities.report_renderers`](../../src/phlo/capabilities/report_renderers.py), which turns the text of a [report](../guides/write-reports.md) into a page:

| Member | Meaning |
| --- | --- |
| `guide` | How to write a report in this format, in Markdown. People and agents read it. |
| `outline(path, text, root=...)` | The title, the queries and the parameters, without running anything. |
| `render(path, text, ...)` | The page, as one self-contained HTML file. It must get its rows from `run` and never open the data itself, because `run` applies phlo's rules about who sees what. |
| `pdf(html)` | The page as a PDF. |
| `starter(title, sql)` | The text of a new report based on one query. |

When the text is wrong, raise `ReportInvalid` with a message for the author. A project uses one renderer.

### Keep branches of tables

A branch is a copy of all tables to work in. A catalogue that has them, such as Nessie, gets Observatory's **Branches** page and the [branch routes](http-api.md) of the API.

Give the provider in your `CatalogSpec` a method `table_branches()`. It returns an object that follows `TableBranches` in `phlo.capabilities.table_branches`:

| Part | Meaning |
| --- | --- |
| `title` | What people call the product. Observatory shows it |
| `actions` | What it can do besides being read: `create`, `delete`, `move`, `update`, `merge` and `compare_columns`. Observatory has no button for the rest, and the API refuses it |
| `points()`, `point()` | The branches and tags |
| `history()`, `tables()`, `changes()`, `pin()` | What is on a branch |
| One method for each action | phlo calls only those that `actions` lists |

`compare_columns` returns a `TableDifference`: the columns that differ, and whether both branches still have the same rows. If the rows differ, a choice of columns cannot bring the table together, so Observatory does not offer one.

A method that cannot answer raises one of the errors in the same module, such as `BranchMoved` when somebody changed the branch meanwhile. The message is for people, so say in it what happened.

The project's table store must also write to a branch: its spec needs `supports_refs=True` in `CapabilitySupport`. A project has one catalogue, so these are always the branches of the selected one.

### Read workbooks

`get_workbook_readers` returns a `WorkbookReaderSpec`. Its provider is a `WorkbookReader` from [`phlo.capabilities.workbook_readers`](../../src/phlo/capabilities/workbook_readers.py), which reads [workbooks with a shared layout](../guides/load-excel-workbooks.md) for Observatory:

| Member | Meaning |
| --- | --- |
| `editor` | The folder of the page that makes a layout, with its `index.html`. Observatory shows it in a frame. |
| `layouts(root)` | The project's layouts. A layout that cannot be used has a `problem` that says why. |
| `layout_path(root, name)` | The file of a layout. |
| `tables(name, text)` | The tables that a layout fills. |
| `read(workbook, ...)` | The rows of one workbook and everything that is wrong with it. With `draw=True`, also a picture of each sheet. |

Raise `WorkbookInvalid` with a message for the person when the workbook or the layout cannot be read. Raise `NoLayoutFits` when no layout matches the workbook. To load the workbooks too, the package also needs a [file parser that fills tables](../guides/load-files.md#fill-typed-tables).

### Check that the setup is secure

`get_security_advisor_checks` returns a `SecurityAdvisorSpec`. Its provider has `advise(context)`, which returns `ok`, `finding` or `not_applicable` results from `phlo.security.advisor`. `uv run phlo doctor --security` calls it. It may only read `context`, and must not contact a running service.

## Loading data

`IngestionProviderPlugin` adds a decorator like `@phlo.ingest.dlt`:

| Member | Meaning |
| --- | --- |
| `get_decorator()` | The decorator. |
| `get_asset_retriever()` | A function that returns the assets it made. |
| `ingestion_support` | Whether `pii` and `on_schema_change` work: `in_flight`, `staged` or `none`. The default is `none`, and phlo then refuses the two options. |
| `check_pipeline(pipeline)` | Looks for mistakes in a pipeline file. An `error` makes the file invalid, a `warning` is shown. |
| `build_row_asset(request)` | Makes an asset that loads rows from Python, for other packages to use. |

Say which tables an asset writes in its `metadata`, with the schema: `"phlo/relation": "raw.orders"` for one table, or `"output_tables": ["raw.orders", "raw.customers"]` for several. Models that read those tables then run after it, whichever tool builds them, and checks on a table run with the asset that writes it.

`SourceConnectorPlugin` reads records from somewhere:

| Method | Returns |
| --- | --- |
| `fetch_data(config)` | The records, one dictionary each. |
| `get_schema(config)` | Column names and types, or `None`. |
| `test_connection(config)` | Whether the source answers. |

## Quality

`QualityCheckPlugin` has one method, `create_check(...)`, which returns a check.

`QualityProviderPlugin` runs quality rules with another tool:

| Method | Returns |
| --- | --- |
| `get_decorator()` | The decorator. |
| `get_check_classes()` | Check classes, by name. |
| `build_checks_from_rules(rules)` | Checks made from [phlo's own rules](quality-checks.md#rules). Without it, `@phlo.quality.rules` does not work with this tool. |
| `get_reconciliation_checks()` | Checks that compare tables. |
| `get_schema_extractor()`, `get_schema_base_import()`, `render_schema_field(...)`, `render_schema_module(...)` | What phlo needs to read and write schema files for this tool. |

## SQL models

`TransformationProviderPlugin`:

| Method | Returns |
| --- | --- |
| `get_asset_retriever()` | A function that returns the models as assets. Put the tables a model reads in `AssetSpec(reads={"raw.orders": None})`, and phlo finds the assets that write them. |
| `get_cli_plugin()` | Its commands. |
| `get_compiler()` | A function that turns a model into SQL. |
| `get_manifest_loader()` | A function that reads the tool's description of the project. |
| `get_view_builder()` | How to create views without running the models. |
| `get_model_folders(project)` | The folders that hold models. |
| `is_working_table(table)` | Whether a build makes this table and drops it again. The list of dropped tables leaves those out. |
| `get_model_promotion()` | How a query on the Query page becomes a model. |
| `get_model_queries(project)` | The SQL of each model, as it would run now. phlo follows [labels](access-policies.md#what-phlo-follows) through it. Return the same tuple while nothing changed, and raise if you cannot list the models. |
| `get_column_lineage(manifest)` | What each column is made from, for `phlo lineage column import-dbt`. |

If your tool builds tables, call `phlo.application.live_policies.follow_labels_before_build()` before it builds them. Otherwise, on Trino, a new table can show data that a label should hide.

Only the first is required.

## Catalogues

`CatalogPlugin` describes a catalogue to a query engine:

| Member | Meaning |
| --- | --- |
| `catalog_name` | Its name in the engine. |
| `targets` | The engines it works with. |
| `get_properties()` | The engine's settings for it. |
| `supports_target(target)` | Whether it works with this engine. |

## Commands

`CliCommandPlugin` has `get_cli_commands()`, which returns Click commands. Set `orchestrator` if a command is only for one orchestrator.

Print with `phlo.cli.show`, and your command looks like phlo's own:

```python
import click

from phlo.cli import show


@click.command("widgets")
@show.while_working(lambda **_: "Painting the widgets")
def paint() -> None:
    show.meanwhile("Mixing colours")
    count = 3
    show.done(
        "The widgets are painted",
        {"Widgets": count, "Open": "http://127.0.0.1:9000"},
        next=[("phlo widgets list", "see them")],
    )
```

| Function | Use it for |
| --- | --- |
| `while_working(title)` | The steps of a command that takes a while. They disappear when it worked. |
| `meanwhile(name)` | The step that begins now. |
| `done(title, facts, next=...)` | The result, with labelled facts and the next commands. |
| `table(columns, rows)` | A list. |
| `warning(text)` | Something to know that stops nothing. |
| `detail(text)` | What only `--verbose` shows. |

To fail, raise `phlo.cli.output.user_error(message, run="phlo ...")` with the command that puts it right.

## Orchestrators

`OrchestratorAdapterPlugin`:

| Member | Meaning |
| --- | --- |
| `build_definitions(...)` | Turns phlo's assets, checks and schedules into the orchestrator's own. |
| `load_user_pipelines()` | Imports the project's pipeline files. |
| `code_location` | The name under which it serves the assets. |
| `exec_service_name()` | The container that commands run in, if there is one. |
| `run_ref_tag_services` | The services that keep each run's branch. |
| `looks_after_tables()` | Whether it runs the `maintenance` settings for the tables. `False` unless you say so, and Observatory then leaves those settings out. |

An orchestrator can do more. Each of these is a class with a few methods, and each is optional:

| Class | Methods | Used for |
| --- | --- | --- |
| `OrchestratorReadModel` | One for each thing that a page shows | Runs, jobs and schedules in Observatory and `phlo monitor` |
| `ProjectReadTimes` | `project_read_at` | Waiting until an orchestrator that watches the files has read a changed one, before the next step of a plan |
| `CodeDeployOrchestrator` | `services_starting_runs`, `hold_runs`, `release_runs`, `loaded_assets` | [`phlo deploy`](../guides/put-a-version-live.md), which changes the code while nothing runs |
| `SleepingOrchestrator` | `activity`, `wake_times` | [A machine that sleeps between loads](../guides/run-a-puddle-on-fly.md): what runs now, and when the next run is due |
| `PrivateRunOrchestrator` | `run_privately` | Trying a change to a model without a trace in the live runs |
| `CodeReloadOrchestrator` | `reload_command` | Loading changed files again |
| `InterruptedRuns` | `interrupted_runs` | Runs whose process was killed: `phlo logs` and `phlo why` then say so, with the command that carries them on |
| `LoadHistory` | `list_loads`, `accept_loads` | [`phlo migrate history`](../guides/move-between-stacks.md) |

`OrchestratorReadModel` is in [`phlo.capabilities.orchestrator_reads`](../../src/phlo/capabilities/orchestrator_reads.py), and its `features` say which parts you have. `ProjectReadTimes` is there too, and belongs on the same class. `LoadHistory` is in [`phlo.capabilities.load_history`](../../src/phlo/capabilities/load_history.py), and so is `NewestLoads`, for an orchestrator whose runs cannot read its whole history. The others are in `phlo.capabilities.interfaces`.

To add ready-made definitions, such as a Dagster sensor, to an existing orchestrator, use `OrchestratorExtensionPlugin`. For Dagster, register it in the group `phlo.plugins.dagster`:

| Member | Meaning |
| --- | --- |
| `get_definitions()` | The definitions to add, in the orchestrator's own form, such as Dagster's `Definitions`. |
| `get_exports()` | Names to add to `phlo`, for people to use in their pipeline files. Optional. |
| `clear_registries()` | Forgets what the plugin collected, for when the code is reloaded. Optional. |

## A place for secrets

A package can keep a project's secrets in a secret manager, as `phlo-openbao` does. phlo needs the secrets before it loads plugins, so secret managers have an entry point group of their own:

```toml
[project.entry-points."phlo.secret_backends"]
my_vault = "my_package:backend"
```

The entry point refers to a `SecretBackendSpec`. A project chooses it by the entry point's name, in `secrets: {provider: my_vault}` in `phlo.yaml`. Its `provider` has these methods:

| Method | What it does |
| --- | --- |
| `validate(context)` | Refuses settings that it cannot use, without asking the secret manager |
| `describe(context)` | Says where the secrets are, in words |
| `read(context)` | Returns all secrets |
| `write(context, values)` | Replaces all secrets with these |
| `revision(context)` | Returns an id of the present set, or `None` if it keeps no old ones |
| `read_revision(context, revision)` | Returns the set as it was then |

No error message may contain a secret. `phlo.capabilities.secrets` has the class and its errors.

## Data that a new version cannot read

Some services, such as PostgreSQL, cannot read the files written by their previous major version. If your service is one of them, write `upgrade: {major_change: reload-from-backup}` in its `service.yaml`, and tell phlo how to load the data again. To do that, register a `phlo.upgrade.migrations.DataReload` in the group `phlo.upgrade_reloads`:

| Field | Meaning |
| --- | --- |
| `service` | The name of the service |
| `reload` | A function that starts the service empty, loads the backup into it and stops it again. It gets the project's folder, the id of the backup and a function that reports progress. |
| `restore_options` | Settings for the restore, if the upgrade is undone |

[`phlo-postgres`](../../packages/phlo-postgres/pyproject.toml) has one that you can copy.

## Observatory pages

There are two ways to get a page in Observatory.

### Fill a page that is there

Observatory has one page for a capability that several packages can provide. When your package fills it, the page appears and shows what your product can do. You write no code for a browser.

| Page | It is there when |
| --- | --- |
| **Branches** | The catalogue [keeps branches](#keep-branches-of-tables) |
| **Staging** | The catalogue keeps branches, and one environment feeds another |
| **Checked first** | `wap.enabled` is on |
| **Query** | The project's query engine has a `read_only_query` provider of the same name |
| **Notebooks** | The service that runs their cells is there (`PHLO_NOTEBOOK_KERNELS`) |
| **Reports** | A `report_renderer` is installed |
| **Models** | A transformation provider returns a folder of this project from `get_model_folders()`. **Make it a table** on an answer also needs `get_model_promotion()` |
| **Changes** | The project has Models, or somebody changed a description or a metric in Observatory |

To show something that only your product has, add it to the page in a slot. A slot is a named place for a React component:

| Slot | Where | What the component gets |
| --- | --- | --- |
| `branches.detail.actions` | Beside the buttons of a branch | `env`, `branch`, `target` |
| `branches.detail.panels` | Between the checks of a branch and its commits | `env`, `branch`, `target` |
| `asset.detail.actions` | Beside the buttons of a table | `env`, `asset` |
| `sources.tabs` | A tab of its own on **Sources** | `env` |

A slot for tabs also needs `tab`, which has the `name` of the tab in the address, its `title`, and a `button` for the top of the page if you want one.

### Bring a page of your own

A package can also bring a whole page. The page is in the menu while the package is installed, and an administrator can switch it off in **Settings**.

Register an `ObservatoryExtensionPlugin` in the group `phlo.plugins.observatory`. Its `manifest` lists the pages and slots, and its `asset_root` is the folder with their JavaScript:

```python
ObservatoryExtensionUI(
    routes=[ObservatoryExtensionRoute(path="/pruning", module="/orchard.js", export="PruningPage")],
    nav=[ObservatoryExtensionNavItem(title="Pruning", to="/pruning", area="build")],
    slots=[
        ObservatoryExtensionSlot(
            slot_id="branches.detail.actions", module="/orchard.js", export="PruneButton"
        )
    ],
)
```

| Field | Meaning |
| --- | --- |
| `path` | The address of the page. It also gets every address below that one. Observatory's own pages come first, so choose an address that it does not use |
| `module` | The JavaScript file in `asset_root` |
| `export` | The React component in that file |
| `whole_page` | `True` when the component draws its own heading. Otherwise Observatory puts the title above it |
| `title` | What the page is called, when it is not in the menu |
| `under` | The page of the menu that such a page belongs to, such as `/sources` |
| `area` | Where the menu shows it: `data`, `build`, `runs` or `lakehouse` |

Observatory lists a page in the menu only when a route has the same address as the menu entry. The component gets `env`, `path` (the part of the address below its own) and `search`. While it runs, `globalThis.__phloReact` is React, and `globalThis.__phloApiFetch(path)` asks the API as the person who is signed in.

Everyone who is signed in can load the page's files, so put no secret in them. Get data from the API, which checks each person's permissions.

[`phlo-observatory-example`](../../packages/phlo-observatory-example/README.md) is a small package that you can copy.

If your page is where people add a source, give the source's pipeline contribution `metadata={"browser_flow": "page", "page": "/pruning/new", "next": "What happens there."}`. **Add a source** then lists it and opens your page.

#### Use the parts of Observatory

A page can use Observatory's own buttons, tables and dialogs, so that it looks the same as the rest. That needs a build, which works in this repository only. [`phlo-stencil`](../../packages/phlo-stencil/README.md) does it:

1. Write the page in TypeScript in `packages/<name>/observatory_ui`, and export its components from `pages.tsx`.
2. Import the parts from `@phlo/observatory`. [`extension-kit.ts`](../../packages/phlo-observatory/src/phlo_observatory/src/lib/extension-kit.ts) lists them. You can import `react`, `@tanstack/react-router` and `zod` too. Observatory gives the page all of these while it runs, so they are not in your file.
3. Ask the API with `askApi`, in `observatory_ui/api.ts`. List every address you use in the `api` field of `ObservatoryExtensionUI`, such as `api=["/api/v1/workbooks"]`. That also covers the addresses below it. Observatory passes on no others.
4. Run `npm run extensions` in Observatory's folder. It writes `observatory_assets/pages.js` in your Python code. Commit that file, and add `observatory_assets/*` to the `package-data` in your `pyproject.toml`.
5. Put tests beside the page. `npm test` runs them. With an `observatory_ui/smoke.mjs`, the browser test opens the page too.

`npm run extensions -- --check` fails when the built file is out of date. CI runs it.
