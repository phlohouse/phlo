# Write a plugin

A plugin is a Python package that adds something to phlo. This guide makes one that adds a service: a container that starts and stops together with the others. The first part gets a plugin working. The rest covers what a plugin needs before other people use it.

If you only want to load data from somewhere new, you do not need a plugin. Write an asset: see [Write a load in Python](ingest-data.md).

## Before you start

- You have a phlo project. If you have none, [create one](../getting-started/first-pipeline.md#create-the-project).
- You know Python, and you have written a Docker Compose file before.
- There is a Docker image for the program you want to add. This guide uses a made-up database called MyDB.
- Your project runs its services in containers. A [puddle](run-a-puddle-or-pond.md) does not: `phlo services add` accepts a service there only when it can also run [without a container](#run-without-a-container).

## 1. Create the package

In your project's folder:

```bash
uv run phlo plugin create mydb --type service --path plugins/mydb
uv add --editable plugins/mydb
```

The first command writes a small package in `plugins/mydb`. The second adds it to your project. With `--editable`, your changes take effect without installing it again.

## 2. Describe the service

Replace the contents of `plugins/mydb/src/phlo_mydb/plugin.py`. `metadata` says what the plugin is. `service_definition` says how to start the container, and its `compose` part is what you would write in a Docker Compose file.

```python
from __future__ import annotations

from phlo.plugins.base import PluginMetadata, ServicePlugin


class MydbPlugin(ServicePlugin):
    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="mydb",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="MyDB service for local development",
            author="Data Team",
            tags=["database"],
        )

    @property
    def service_definition(self) -> dict:
        return {
            "name": "mydb",
            "description": "MyDB service for local development",
            "category": "core",
            "default": False,
            "compose": {
                "image": "mydb/mydb:1.0",
                "ports": ["9000:9000"],
                "healthcheck": {
                    "test": ["CMD", "mydb", "health"],
                    "interval": "10s",
                    "timeout": "5s",
                    "retries": 5,
                },
            },
        }
```

The health check matters. phlo waits for it before it starts anything that needs your service.

## 3. Check that phlo finds it

```bash
uv run phlo packages list --type service
uv run phlo plugin check
uv run phlo services list
```

`mydb` should be in both lists, and `plugin check` should report no problem.

phlo finds it through these lines in the plugin's `pyproject.toml`, which `plugin create` wrote for you:

```toml
[project.entry-points."phlo.plugins.services"]
mydb = "phlo_mydb.plugin:MydbPlugin"
```

This is called an entry point. If you rename the class or move the file, change it here too, and run `uv sync --reinstall-package mydb`.

## 4. Start it

```bash
uv run phlo services add mydb
uv run phlo services status
```

`services add` turns the service on for this project and starts it. If it does not become healthy, read its log with `uv run phlo logs --all mydb`.

## Prepare it for other people

### Move the definition to a file

A long definition is easier to read as YAML. Put it in a file called `service.yaml` next to `plugin.py`, and let the class load it:

```python
from phlo.plugins.base import service_plugin_class

MydbPlugin = service_plugin_class(
    "MydbPlugin",
    name="mydb",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="MyDB service for local development",
)
```

The sections below add settings to this file.

### Show it on the Tools page

A service with a `tool` block is listed by `phlo services tools` and on Observatory's Tools page, where people add and remove it:

```yaml
tool:
  title: MyDB
  does: Keep small lookup tables that people edit by hand.
  group: look
  shows: A website of its own. Observatory's menu opens it.
  first: Make a table there.
  keeps: Your lookup tables are kept, and are back when you add it again.
  opens: "8080"
```

| Key | What to write |
| --- | --- |
| `title` | The name people know it by. |
| `does` | One sentence for someone who has never heard of it. |
| `group` | `look` (look at data), `bring_in`, `find`, `share` (share data with programs) or `run` (run the lakehouse). |
| `shows` | What someone sees in Observatory or the browser after the tool is added. If they see nothing, say so. |
| `first` | Optional. What someone has to do before they can use the tool. Leave it out if the tool works by itself. |
| `first_command` | Optional. The single `phlo` command that does the step in `first`. Observatory shows the command with a button that runs it. |
| `keeps` | Optional. What is still there after someone removes it. |
| `opens` | Optional. The port of its web page inside the container, in quotes, or a page of Observatory such as `/notebooks`. |
| `brings` | Optional. The tools that this one is not much use without, such as `[prometheus, loki]` for Grafana. Their packages are installed with it. List them in `depends_on` too, so that they start with it. |
| `guide` | Optional. The address of the page that says how to use it. |
| `add_as` | Optional. What to type after `phlo services add`, if that is not the service's name. |
| `no_use_without_containers` | Optional. Why the tool is no use on a puddle, in one or two sentences. People read it on the Tools page. |
| `needs` | Optional. The providers it cannot work without, such as `{query_engine: trino}`. A lakehouse that picks others does not offer the tool, and the Tools page names the stacks that have them. |
| `no_use_without_needs` | Optional. Why the tool is no use without the providers in `needs`. |

Leave the block out for a helper, such as a setup job. It then comes and goes with the tool that needs it.

### Let people change its settings

A `settings` block lists what people choose about your service. `phlo settings` and Observatory's Settings page show it while the project runs the service:

```yaml
settings:
  - key: env.MYDB_CONNECTIONS
    title: How many programs can connect at once
    does: Raise it if programs are turned away. Each one needs memory.
    group: machine
    default: 100
    at_least: 1
    choices:
      - {value: 100, label: "100"}
      - {value: 500, label: "500"}
```

| Key | What to write |
| --- | --- |
| `key` | Where it is in `phlo.yaml`. An environment variable is `env.` and its name. |
| `title` | What it does, in words that need no manual. |
| `does` | Optional. One more sentence. |
| `group` | `runs`, `changes`, `alerts`, `ask` (questions and notebooks), `machine` or `security`. |
| `default` | What happens when `phlo.yaml` does not say. |
| `choices` | The answers people pick from. Leave it out for on or off. |
| `at_least` | Optional. The lowest number that works. |
| `needs` | Optional. The key of a setting that has to be on first. |
| `read_by` | Optional. Services that read `phlo.yaml` themselves when they start, so they restart. phlo finds the ones whose container changes. |
| `containers` | Optional. `true` if it means nothing in a project without containers. |

### Keep passwords out of sight

Do not put a credential in `compose.environment`: Docker stores it in the
container configuration, where `docker inspect` shows it. Declare the variable
as `secret: true` under `env_vars` so `phlo services init` generates it, then
deliver it in one of these ways:

- If the image reads a `*_FILE` variable or a configuration file, declare a
  top-level `secrets` entry such as `my_password: {environment: MY_PASSWORD}`
  and mount it under `compose.secrets`.
- Otherwise declare `secret_env`. phlo wraps the image's entrypoint so the
  variables are exported from a file only the service's user can read:

```yaml
compose:
  # The image's own entrypoint and command must be explicit.
  entrypoint: ["/docker-entrypoint.sh"]
  command: ["serve"]

secret_env:
  user: "1000:1000"        # the image's runtime user, unless compose.user is set
  variables:
    DATABASE_URL: postgresql://phlo:${POSTGRES_PASSWORD:?Run phlo services init}@postgres:5432/phlo
  # Optional credentials: delivered only when the trigger variable is non-empty,
  # for images that switch a feature on as soon as its secret is set.
  conditional_variables:
    MYDB_OIDC_URL:
      MYDB_OIDC_CLIENT_SECRET: ${MYDB_OIDC_CLIENT_SECRET:-}
```

The image needs `/bin/sh`. A healthcheck runs outside the wrapper, so it must
not read these variables from its environment.

### Run without a container

A `dev` section lets the service run as a process on the host, with
`phlo services start --native` or in a project whose
`infrastructure.container_backend` is `none`:

```yaml
dev:
  command: ["mydb", "serve", "--port", "${MYDB_PORT:-9000}"]
  health_check: "http://localhost:${MYDB_PORT:-9000}/health"  # or tcp://
  packages: ["my-phlo-service[native]"]  # what brings the program, if it is on PyPI
  depends_on: [postgres]                 # defaults to the service's own depends_on
```

`not_in_containers_on: [darwin]` in this section keeps the service out of
containers on a Mac, also in a project that uses them. A program that needs the
graphics processor wants that, because containers on a Mac cannot reach it.

A credential that the service sets in its own data each time it starts goes in
`dev.sets_at_start`. Rotating it then only restarts the process.

A tool without `dev.command` runs in a container beside those processes, once
someone adds it. Two things make that work:

- **The tool reaches a process.** If your service runs as a process and a tool
  has it in `depends_on`, add `dev.for_containers`: an `image`, a `compose`
  block and `files` for a small container that passes connections on. It gets
  your service's name on the tool's network. `phlo-postgres` has an example.
- **A process reaches the tool.** Name the tool's address in
  `client_settings` or `provides` as other containers see it, such as
  `http://mydb:8080`. phlo gives processes the published port instead, so
  publish it under `compose.ports`. Python packages that the process needs for
  the tool go in the tool's own `dev.packages`.

### Open its web page from Observatory

A tool with a port in `opens` appears in Observatory's menu under **Open a tool**, and in search. A service without a `tool` block can appear there too, if you add a `web_page` block:

```yaml
web_page:
  title: MyDB
  port: 8081                     # the port inside the container
```

| Key | What to write |
| --- | --- |
| `title` | The name people know it by. Leave it out for a tool, because the tool's card already has it. |
| `port` | The port of the page inside the container. Publish it under `compose.ports`. Leave it out for a tool. |
| `path` | Optional. Where the page is, if that is not `/`. |
| `first` | Optional. What someone has to do there first, such as the name to sign in with. Leave it out for a tool. |
| `password` | Optional. The setting under `env_vars` with the password that signs someone in. Observatory links to it. |
| `public_url` | Optional. The setting under `env_vars` with the page's full address. Use it when a project gives the page a domain name. |
| `inside` | Optional. `true` if Observatory may show the page beside its own pages. Check this first. Some HTTP headers stop a page from showing inside another page. A page that sends `X-Frame-Options`, or `frame-ancestors` in its `Content-Security-Policy`, stays empty there. |

A tool needs the `web_page` block only for `path`, `password`, `public_url` and `inside`. Observatory finds the port that the project chose, and uses `https` for a service with a [certificate](secure-the-stack.md). People on another computer get a link only if the port is open to them.

### Say that only the stack may reach it

A database or a file store is for the other services, not for people. Say so:

```yaml
internal: true
```

`phlo services init --production` then publishes none of its ports and removes its Traefik route. A production or regulated stack that still does fails its checks.

### Say whether it fits in regulated mode

[Regulated mode](../reference/auth-and-access.md#regulated-mode) refuses a service that says nothing about itself. Check your own service, then write in its definition whether it fits, and why:

```yaml
regulated:
  supported: true
  because: Only the stack's own services reach it, and production opens none of its ports.
```

Ask whether anybody can read or change data through your service without passing phlo's permissions and audit. If they can, write `supported: false` and explain how. People see your reason when phlo refuses the service, and they can still accept it in `phlo.yaml`.

Only the definition in your package counts. A service written straight into `phlo.yaml` can't say this about itself.

### Keep Observatory within reach

Administrators can stop a service from Observatory. If your service is one that Observatory's pages come through, such as a proxy in front of it, nobody could start it again from there. Say so:

```yaml
carries_pages: true
```

Observatory then does not offer to stop it, or anything it needs. What a service only has under `uses`, it works without, so that can still be stopped.

### Say how a credential rotates

`phlo secrets rotate` replaces generated credentials, and it rotates only those
whose services say how. Declare `rotate` under each generated secret:

```yaml
env_vars:
  MYDB_TOKEN:
    secret: true
    rotate: restart              # read when the service starts
  MYDB_PASSWORD:
    secret: true
    rotate:
      # MyDB keeps the password in its own data: change it there first.
      apply: phlo_mydb.rotation:apply_password
      verify: phlo_mydb.rotation:verify_password   # optional, after the restart
      impact: "Sign in with the new password: phlo secrets get MYDB_PASSWORD"
  MYDB_HASH_KEY:
    secret: true
    rotate:
      refuse: rows hashed with the old key would no longer match
```

`apply` and `verify` are functions taking one context with `name`, `old`,
`new`, `service`, `root` and `values`. Use `context.exec(argv, input=...)` to
run a command in the service's running container, or `context.run(...)` for a
one-off container, and pass credentials on standard input, never as arguments.
`context.check(result, what)` raises when a command failed. phlo calls `apply`
again with `old` and `new` swapped to undo a failed rotation, so it must work
in both directions, and return early when the credential already has `new`
(the step that failed may or may not have changed it). A generated secret without `rotate` is not rotated.

If a credential is used only with another service, name that service in
`only_with`. The Passwords page then shows the credential only in projects that
have that service:

```yaml
env_vars:
  MYDB_TRINO_PASSWORD:
    secret: true
    only_with: trino
    rotate: restart
```

### Limit the memory

Say how much memory each container may use, so that it cannot take everything.
Measure it with `docker stats` while the service is busy, and add some room.
For a Java program, the limit must be larger than its heap. Projects can replace it
with `services.<name>.memory` or switch limits off; log rotation is applied to
every service by phlo, so plugins do not declare `logging`.

```yaml
compose:
  mem_limit: 512m
```

### Say when it belongs in the stack

| Key | What to write |
| --- | --- |
| `default` | `true` if every project that installs the package runs it. |
| `orchestrator` | The name of an orchestrator, such as `dagster`. The service is then a default only while the project uses that one. |
| `enabled_by` | A key of `phlo.yaml`, such as `alerts` or `trino.audit_log`. The service comes and goes with that setting. |

### Say what the settings of the project control

People can [change a generated file](../reference/change-generated-files.md), but some lines come from `phlo.yaml`. Name those lines, so that phlo can say which setting to use before it writes the file again:

```yaml
file_settings:
  mydb/mydb.conf:
    max_memory: mydb.max_memory
```

`hardening` holds settings that make your service safer. `phlo services init --secure` writes them to `phlo.yaml`, and leaves alone what the project already set:

```yaml
hardening:
  mydb:
    audit_log: true
```

### Write files as the person who runs phlo

A container that writes into the project's folder should not leave files there that belong to root. Name its home folder, and it runs as the user who started phlo. What phlo runs inside the container does too:

```yaml
host_identity:
  home: /opt/mydb
```

The image must start as root for this.

### Keep state across upgrades

A service that stores data declares how `phlo services upgrade` treats it.
Without a declaration, an upgrade renders the service from the new template.

```yaml
upgrade:
  # Keep the running volumes, command, entrypoint and user.
  retain_storage: true
  # When the image may change in place: blocked (default), same-major, or
  # in-place-from:<version> (that version or newer). Never to an older release.
  image_change: in-place-from:2.4.0
  label: MyDB                      # names the software in messages
  instructions: >-                 # optional, replaces the message for a blocked change
    back up with `mydb dump`, then follow MyDB's upgrade guide before replanning
```

An image change the policy does not allow blocks the upgrade plan with that
message. Bundled PostgreSQL, Nessie, MinIO and RustFS use the same keys.

## Extend a service image

A package that needs something inside another service's image (a native
engine, a system library) contributes it; the image's Dockerfile never names
the package. Images that accept contributions say so in their manifest with
`build.extension_point` (Dagster and the phlo API offer `phlo-runtime`) and mark
two places in their Dockerfile: `# phlo:image-build-stages` before the runtime
stage, and `# phlo:image-build-runtime` inside it.

A phlo installed from a git repository is newer than any published image. A
service whose image holds phlo itself says `build.holds_phlo: true`, and its
image is then built from the installed commit instead of pulled.

Register a function under the `phlo.image_builds` entry point group. `phlo
services init` calls it with the project root; return `None` when the project
does not need you, so other projects keep the published images:

```python
from pathlib import Path

from phlo.plugins.base.image_build import ImageBuildContribution


def image_build(project_root: Path) -> ImageBuildContribution | None:
    if not (project_root / "mytool.toml").exists():
        return None
    return ImageBuildContribution(
        name="mytool",
        extension_points=("phlo-runtime",),
        stages="FROM phlo-runtime-base AS mytool-build\nARG MYTOOL_REF\nRUN ...",
        runtime="COPY --from=mytool-build /out/mytool /usr/local/bin/\nRUN mytool --version",
        build_args={"MYTOOL_REF": "1.2.3"},
    )
```

```toml
[project.entry-points."phlo.image_builds"]
mytool = "mytool.image_build:image_build"
```

Stages may build `FROM phlo-runtime-base`, which matches the runtime's libc,
and read the project's extra certificate authorities from the
`phlo-build-context` stage's `/opt/phlo-build-context/certs/`. Runtime steps run
as root before the image drops privileges. Each build argument reaches the
build as `${NAME:-value}`, so `phlo.yaml` `env:` can override it. An image that
receives a contribution is built locally instead of pulled. A contribution that
fails to load stops `phlo services init` rather than building an image without
it. A project that replaces the Dockerfile through a file override keeps its
own file unchanged.

## Declare what your assets are

Shared phlo code never checks which engine built an asset. Schema contracts,
transform references and full refresh read declarations instead, so an
ingestion or transform plugin works everywhere once its `AssetSpec` sets them.
The keys live in `phlo.capabilities.asset_roles`.

| Declaration | Where | Meaning |
|---|---|---|
| `asset_type: ingestion` or `asset_type: transform` | tags | The asset's stage |
| `table_name` (one table) or `output_tables` (several) | metadata | Tables an ingestion asset lands |
| `phlo/full_refresh: supported` | tags | The asset can replace its whole table on request (`phlo run --full-refresh`) |

```python
from phlo.capabilities.asset_roles import ASSET_TYPE_TAG, INGESTION

AssetSpec(
    key="my_engine_orders",
    group="sales",
    description="Orders from the shop API",
    tags={ASSET_TYPE_TAG: INGESTION},
    metadata={"table_name": "orders"},
    run=RunSpec(fn=run),
)
```

Only declare `phlo/full_refresh` when your run honours it: ask
`phlo.capabilities.full_refresh.is_full_refresh(runtime.tags, asset_key)`. Such a run
has no partition.

## Offer a source in Observatory

Return a `PipelineWizardContribution` with `stage="source"` from
`get_pipeline_wizard_contributions()`, and Observatory's Sources page offers it
under **Add a source**. Its `metadata` says how it works:

| Key | Meaning |
|---|---|
| `browser_flow` | `fields` (a form, the default), `csv-table` (a table made from a file) or `file-upload` (a file that someone reviews on a branch) |
| `needs_branches` | `True` if it writes to a branch. Observatory then offers it only where the tables have branches, so not on a puddle or a pond |

The pages come with it: the one that makes a table from a file is there only when a
package offers `csv-table`, and the one for reviewed uploads only with `file-upload`.

## Related

- [Choose your stack](choose-your-stack.md) for provider capabilities and service selection.
- [Plugin API](../reference/plugin-api.md) for plugin base classes and lifecycle interfaces.
- [Project files and templates](../reference/project-layout.md) for project-local directories.
