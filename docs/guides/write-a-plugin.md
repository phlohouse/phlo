# Write a plugin

This guide builds a complete service plugin, registers it with the verified entry-point group, and confirms that Phlo discovers its Compose definition.

## Before you start

- You have a package workspace with `src/my_phlo_service/` and a Python environment containing `phlo`.
- You have a Docker service image and a `service.yaml` definition that can run without project secrets.
- You want the service to be discoverable by `phlo services list`.

## 1. Write the service plugin

Create `src/my_phlo_service/plugin.py`. `ServicePlugin` requires a `metadata` property and a `service_definition` property. The latter has the same shape as a package `service.yaml`.

```python
from __future__ import annotations

from phlo.plugins.base import PluginMetadata, ServicePlugin


class MyDbServicePlugin(ServicePlugin):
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

The plugin now exposes a typed identity and a Compose fragment. The visible result is a service definition that the registry can validate before Docker starts.

## 2. Register the entry point

Add this exact group to `pyproject.toml`:

```toml
[project.entry-points."phlo.plugins.services"]
mydb = "my_phlo_service.plugin:MyDbServicePlugin"
```

Installing the package makes the entry point visible to `importlib.metadata`. Phlo discovers the class on the next process start.

## 3. Provide a package-local service file

For a larger definition, subclass `PackageYamlServicePlugin` and place `service.yaml` beside the package module:

```python
from phlo.plugins.base import PackageYamlServicePlugin


class MyDbYamlServicePlugin(PackageYamlServicePlugin):
    pass
```

The base class loads `service.yaml` from the subclass's top-level package, so the rendered service remains versioned with the plugin package.

### Pass credentials without exposing them

Do not put a credential in `compose.environment`: Docker stores it in the
container configuration, where `docker inspect` shows it. Declare the variable
as `secret: true` under `env_vars` so `phlo services init` generates it, then
deliver it in one of these ways:

- If the image reads a `*_FILE` variable or a configuration file, declare a
  top-level `secrets` entry such as `my_password: {environment: MY_PASSWORD}`
  and mount it under `compose.secrets`.
- Otherwise declare `secret_env`. Phlo wraps the image's entrypoint so the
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
`context.check(result, what)` raises when a command failed. Phlo calls `apply`
again with `old` and `new` swapped to undo a failed rotation, so it must work
in both directions, and return early when the credential already has `new`
(the step that failed may or may not have changed it). A generated secret without `rotate` is not rotated.

### Bound memory

Declare a memory limit for every container the plugin adds, sized for the
service's normal workload with headroom (measure peak usage with
`docker stats`). For a JVM, leave room above its heap. Projects can replace it
with `services.<name>.memory` or switch limits off; log rotation is applied to
every service by Phlo, so plugins do not declare `logging`.

```yaml
compose:
  mem_limit: 512m
```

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

## 4. Install and inspect discovery

Run these in the project that uses the plugin, with the path to your package:

```bash
uv add --editable ../phlo-mydb
uv run phlo plugin list --type services
uv run phlo plugin inspect mydb
uv run phlo plugin check
uv run phlo services list
```

`plugin list` shows the discovered entry point, `plugin inspect` shows metadata, `plugin check` runs plugin diagnostics, and `services list` includes the service when its plugin loaded successfully.

## 5. Use a project-local scaffold

The CLI can create a plugin package inside your project:

```bash
uv run phlo plugin create mydb --type service --path plugins/mydb
uv add --editable plugins/mydb
```

`--path` is the folder to create. `uv add` records the plugin in `pyproject.toml`, so `uv sync` keeps it installed, and your edits take effect without reinstalling.

## Extend a service image

A package that needs something inside another service's image (a native
engine, a system library) contributes it; the image's Dockerfile never names
the package. Images that accept contributions say so in their manifest with
`build.extension_point` (Dagster and the Phlo API offer `phlo-runtime`) and mark
two places in their Dockerfile: `# phlo:image-build-stages` before the runtime
stage, and `# phlo:image-build-runtime` inside it.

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

Shared Phlo code never checks which engine built an asset. Schema contracts,
transform references and full refresh read declarations instead, so an
ingestion or transform plugin works everywhere once its `AssetSpec` sets them.
The keys live in `phlo.capabilities.asset_roles`.

| Declaration | Where | Meaning |
|---|---|---|
| `asset_type: ingestion` or `asset_type: transform` | tags | The asset's stage |
| `table_name` (one table) or `output_tables` (several) | metadata | Tables an ingestion asset lands |
| `phlo/full_refresh: supported` | tags | The asset can replace its whole table when a run tag `phlo/full_refresh_asset` names it |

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

Only declare `phlo/full_refresh` when your run honours it.

## Verify

```bash
uv run phlo plugin list --type services --json
```

The JSON envelope contains an installed `mydb` entry with its package and plugin metadata. If it is absent, check the editable install and the entry-point group before changing service code.

## Related

- [Choose your stack](choose-your-stack.md) for provider capabilities and service selection.
- [Plugin API](../reference/plugin-api.md) for plugin base classes and lifecycle interfaces.
- [Project layout](../reference/project-layout.md) for project-local directories.
