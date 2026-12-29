# Install Phlo

This page gets your machine ready and checks that Phlo runs. When you finish, [try Phlo in ten minutes](first-pipeline.md). [The course](../learn/index.md) does not need this page: its first chapter installs what it uses.

## Before you start

You need:

- [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Phlo and the right Python for it.
- About 2 GB of free disk space.

You do not need Docker. Phlo has three [stacks](../guides/choose-your-stack.md). A stack is the set of programs that store your tables, run your queries and start your loads. You start with the smallest one, a *puddle*, which runs completely on your machine. The two bigger ones, a *pond* and a *lake*, [need Docker or Podman](#use-docker-or-podman).

Phlo runs on Linux and macOS, on Intel and ARM machines. Its automated tests run on Linux. On Windows, run it inside WSL 2 and keep your project in the Linux filesystem, for example `~/projects`. Containers are slow and unreliable with files under `/mnt/c`.

## Check that Phlo runs

There is nothing to install by hand. `uvx` downloads Phlo and runs it:

```bash
uvx --python 3.14 --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo" phlo --version
```

This command gets Phlo from GitHub. That is because these docs describe a newer version than the [last release](#use-the-last-release). The first run takes a few minutes, because Phlo has to download. Phlo supports Python 3.12 to 3.14. `--python 3.14` chooses one of these, because uv may otherwise use a newer Python that some of the packages do not support yet. If you do not have Python 3.14, uv downloads it.

## How you run Phlo from here

You use `uvx` once, to create a project. The project then has its own copy of Phlo, and you run every other command from the project directory with `uv run`:

```bash
uvx --python 3.14 --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo" phlo init my-lakehouse
cd my-lakehouse
uv sync
uv run phlo --help
```

You never have to activate a virtual environment.

Here, `phlo init` makes a puddle. You can use `phlo[puddle]` in this command for every stack. `phlo init` writes the packages that your stack needs into `pyproject.toml`, and `uv sync` installs them.

## Add or remove packages

Each integration is a separate package. Add one from the project directory:

```bash
uv add phlo-clickhouse
```

Use `uv add`, not `uv pip install`. `uv add` records the package in `pyproject.toml`. Without that record, the next `uv sync` removes the package.

To use fewer packages than your stack includes, replace `phlo[...]` in `pyproject.toml` with the ones you want. [Choose your stack](../guides/choose-your-stack.md) shows how, and [Packages](../reference/packages.md) lists them all.

## Get a newer version

A project that you create this way also gets Phlo from GitHub. A file in your project, `uv.lock`, records the exact version you have. The version on GitHub changes several times a day. Yours stays the same until you move to a later one. How you do that depends on your project:

- **In a project without containers**, run `uv run phlo upgrade packages`, or choose **Upgrade** under **Lakehouse**, **Upgrades** in Observatory. Phlo makes a backup and stops the services, which are the programs in your stack. It then gets the newest packages and starts the services again. If the upgrade fails, Phlo puts the old packages back.
- **With Docker**, run `uv run phlo services stop`, `uv lock --upgrade` and `uv sync`. Then [review and apply the changes to the generated files](../reference/upgrade-details.md#review-generated-stack-changes) and start the services again with `uv run phlo services start`. The first start after each change of version takes a few minutes longer. This is because Docker runs each service from an image, which is a packaged copy of the program. The published images contain a released version, so Phlo builds the images of its own services from the version you have.

Do not try to upgrade only `phlo` with the `--upgrade-package` option of uv. This does nothing, because the other Phlo packages stay at the version in `uv.lock`.

## Use the last release

The last release, 0.20.0, is older than these docs. It does not have puddle or pond, which are two stacks that these docs describe. It cannot run without Docker. It also gives some commands and folders different names. For example, its command `materialize` is `run` in these docs, and its folder `workflows` is `domains`. To use this release, leave the GitHub address out of the command:

```bash
uvx --python 3.14 --from "phlo[defaults]" phlo init my-lakehouse
```

Then read the docs [as they were for that release](https://github.com/phlohouse/phlo/tree/v0.20.0/docs).

## Use Docker or Podman

A pond, a lake, and [some tools on a puddle](../guides/add-a-tool.md#on-a-puddle) run in containers. A container is a packaged program that runs separately from the rest of your machine. To run containers, you need Docker with Compose v2, or Podman. On macOS, both Docker Desktop and Colima work. A lake needs 8 GB of RAM and 20 GB of free disk space.

To use Podman instead of Docker:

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

Phlo lives in your project, so removing the project removes Phlo. If your project has services (programs that Phlo keeps running), first stop them and delete their data. Run this in the project directory:

```bash
uv run phlo services stop --volumes --yes
```

Then delete the project directory. On a puddle, this also deletes your tables.
