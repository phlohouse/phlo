# Install Phlo

This page gets your machine ready and checks that Phlo runs. When you finish, [build your first pipeline](first-pipeline.md).

## Before you start

You need:

- [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Phlo and the right Python for it.
- Docker with Compose v2. On macOS, both Docker Desktop and Colima work. You can also [use Podman](#use-podman-instead-of-docker).
- 8 GB of RAM and 20 GB of free disk space.

Phlo runs on Linux and macOS, on Intel and ARM machines. Its automated tests run on Linux. On Windows, run it inside WSL 2 and keep your project in the Linux filesystem, for example `~/projects`. Containers are slow and unreliable with files under `/mnt/c`.

## Check that Phlo runs

There is nothing to install by hand. `uvx` downloads Phlo and runs it:

```bash
uvx --from "phlo[defaults]" phlo --version
```

The first run takes a minute or two while it downloads. Phlo supports Python 3.12 to 3.14. If your default Python is newer and the command fails, add `--python 3.14` after `uvx`.

## How you run Phlo from here

You use `uvx` once, to create a project. The project then has its own copy of Phlo, and you run every other command from the project directory with `uv run`:

```bash
uvx --from "phlo[defaults]" phlo init my-lakehouse
cd my-lakehouse
uv sync
uv run phlo --help
```

You never have to activate a virtual environment.

`phlo[defaults]` includes everything the default stack needs: Dagster, dlt, dbt, Pandera, Iceberg, Nessie, MinIO, Trino, PostgreSQL and Observatory.

## Add or remove packages

Each integration is a separate package. Add one from the project directory:

```bash
uv add phlo-clickhouse
```

Use `uv add`, not `uv pip install`. `uv add` records the package in `pyproject.toml`. Without that record, the next `uv sync` removes the package.

For a project with fewer packages than the default, replace `phlo[defaults]` in `pyproject.toml` with the ones you want. [Choose your stack](../guides/choose-your-stack.md) shows how, and [Packages](../reference/packages.md) lists them all.

## Use the newest version, before it is released

These docs describe the newest version of Phlo. Some of it is not in a release yet, such as the puddle and pond stacks, running without Docker, and the [Learn course](../learn/index.md). If a command from these docs does not exist, compare `uv run phlo --version` with the [latest release](https://github.com/phlohouse/phlo/releases/latest).

To use the newest version, let uv take Phlo from GitHub. Put the extras you need between the brackets, here the ones for a puddle:

```bash
uvx --from "phlo[puddle,dbos,transform] @ git+https://github.com/phlohouse/phlo" phlo init shop --stack puddle
cd shop
uv add "phlo[puddle,dbos,transform] @ git+https://github.com/phlohouse/phlo"
```

The last command is needed because `phlo init` writes the name of the released package in `pyproject.toml`. `uv add` replaces it, and `uv.lock` then holds the exact version you got. To move to a later one, run `uv lock --upgrade-package phlo` and `uv sync`.

Use a release for anything that matters. The version on GitHub changes several times a day.

## Use Podman instead of Docker

1. Install `docker-compose`. Podman needs it to start a stack of several containers.
2. Start Podman. On Linux:

   ```bash
   systemctl --user enable --now podman.socket
   ```

   On macOS:

   ```bash
   podman machine start
   ```

3. In your project's `phlo.yaml`, choose Podman:

   ```yaml
   infrastructure:
     container_backend: podman
   ```

4. Check that Phlo can reach it:

   ```bash
   uv run phlo doctor
   ```

The setting in step 3 applies to one project. To use Podman for every project on your machine, put `export PHLO_CONTAINER_BACKEND=podman` in your shell profile instead. If both are set, the environment variable wins.

`podman-compose` is a different tool from `docker-compose`, and Phlo is not tested with it.

## Uninstall

Phlo lives in your project, so removing the project removes Phlo. First stop the stack and delete its data, from the project directory:

```bash
uv run phlo services stop --volumes --yes
```

Then delete the project directory.
