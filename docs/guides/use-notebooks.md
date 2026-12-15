# Use notebooks in Observatory

Observatory notebooks mix SQL cells, which run on the project's query engine
(Trino by default) through the Phlo API, with Python cells, which run in Jupyter kernels. Kernels run in a separate
`phlo-notebook-kernels` service, never inside the API. Notebooks are files in
`notebooks/`, so they are reviewed and versioned with the rest of the project.

Notebooks are a preview feature. They are off until you add them.

## Turn notebooks on

Add notebooks to the project's stack. In a project that already runs Observatory:

```bash
phlo services add notebooks
```

When you set up a new project, choose the profile at the start instead:

```bash
phlo services init --profile notebooks
phlo services start
```

`phlo services init` records the profile's services under `services.enabled` in
`phlo.yaml`, so every later `phlo services start` runs the kernel host too.
Then open **Notebooks** in Observatory. There is nothing else to set.

Adding notebooks:

- adds the `phlo-notebook-kernels` service and builds the API with notebook support;
- turns on kernels, notebook packages and schedules, and records that the
  generated API runs as one process, which kernels need;
- writes two generated secrets to the project's secrets (`phlo secrets list` shows them): the token the API uses
  to reach the kernel host, and the key that signs schedules;
- with the local Observatory that `phlo services init` sets up in development, lets `dev_user`
  (or the local account, with `--auth`) edit, run and query notebooks in each configured environment.

To keep a part off, set it to `0` in the `env:` block of `phlo.yaml`, for
example `PHLO_NOTEBOOK_PACKAGES: "0"`, and run `phlo services init` again.

SQL cells run on whichever query engine is selected (`capabilities.defaults.query_engine`
in `phlo.yaml`, or the only one installed), through that engine's read-only path.
With Trino that is the read-only `trino-preview` service the Query page uses, which
phlo adds with the API, so cells work without setup in every environment in
`phlo.yaml`. See [Query page](set-up-observatory-locally.md#query-page).
With ClickHouse, cells run with the server's `readonly` mode inside the ClickHouse
database, and only for the project's default environment, because ClickHouse has
no refs. An engine with no read-only path is refused, and the notebook says so;
see [Add a read-only query path](../reference/capabilities-and-plugins.md#read-only-query-paths).
Python and DuckDB cells need only the kernel host. Notebooks saved before engines
were selectable say `trino` in their SQL cells; they run on the selected engine
unchanged.

A stack can have more than one query engine. Each SQL cell has an engine picker
in its header listing the selected engine (marked default), every other installed
engine with a read-only path that can serve this environment, and DuckDB on the
notebook's own results. A cell that picks an engine stores its name as
`query_engine` in the cell's `metadata.phlo` and always runs there: if that engine
is not installed, the cell fails with a message saying so, instead of running
somewhere else. A cell that picks none follows the selected engine. A schedule's
signature covers each cell's engine, so changing it pauses the schedule like any
other edit. Only cells on the selected engine can be promoted to a model,
because the project's transformation provider (dbt, for example) runs on that
engine. A project whose provider takes no notebook models cannot promote cells.

Adding an engine's service, for example `phlo services add clickhouse`, is all
the setup a cell needs: the engine's service hands the API the credentials its
read-only path uses (see [ADR 0095](../architecture/decisions/0095-notebook-cells-pick-query-engine.md)).

With your own authorization setup, the person using notebooks needs
`object.read` and `object.write` on the environment to open and save them,
`run.execute` to start kernels, and `dataset.query` for SQL cells. Scheduling
needs `run.manage` as well, and promoting a cell to a model needs
`asset.manage`.

## Commit notebooks to git

To commit notebooks and the models promoted from them from Observatory (Share,
Commit to git), turn it on in `phlo.yaml` and regenerate the stack:

```yaml
env:
  PHLO_NOTEBOOK_GIT_COMMIT: "1"
```

`phlo services init` then binds the project's `.git` directory writable into
the API; the rest of the project stays read-only there. The project must be a
git checkout with its own `.git` directory. Commits hold only the chosen
notebook and model files, never go to a protected branch, and name the
signed-in person as author (and as committer when the repository sets no
`user.name` and `user.email`).

## How kernels are isolated

Each kernel runs as its own Unix user, from a pool of 64, in a folder only that
user can read. The kernel host applies these rules before it accepts requests:

- A kernel's connection file and key are readable only by its own user, so one
  kernel cannot attach to another.
- By default (`sealed`) firewall rules reject every new connection a kernel user
  opens. Kernels cannot reach each other, the kernel host's own API, the Phlo
  API, Trino, MinIO, Postgres or the internet. The host checks this at startup
  and exits if a kernel user can connect out. You can widen this; see
  [Choose what kernels can reach](#choose-what-kernels-can-reach).
- The kernel host holds no Phlo secrets. Its only secret is the token the API
  uses to call it.
- The container drops every Linux capability it does not need, cannot gain new
  privileges, has a read-only root filesystem and limits memory and process
  counts.
- The API forwards only `execute`, `complete`, `inspect` and `kernel_info`
  requests to a kernel and signs them with that kernel's key.

SQL cells never run in a kernel. The API runs them on the query engine as the signed-in
user, and their results reach the kernel as data frames. A kernel has no
credentials of its own.

## Choose what kernels can reach

Kernel network access is your choice. Set it in `phlo.yaml`:

```yaml
notebooks:
  kernel_network: sealed # sealed | lakehouse | open
```

| Mode | Kernel code can reach | When to use it |
| --- | --- | --- |
| `sealed` (default) | Nothing. | Notebooks you do not fully trust. |
| `lakehouse` | The stack's own services on the Compose network by name (`trino:8080`, MinIO's S3 API, Nessie, Postgres) and Docker's DNS, but not the internet, loopback or the Docker host. | Notebooks that should query or read the lakehouse directly. |
| `open` | Whatever the container can: the internet and every service on the network. | Notebooks you trust, such as calling external APIs. |

After changing it, run `phlo services add notebooks` to re-render the stack (or
`phlo services init --profile notebooks` in a project you have not started
yet), then `phlo services start`, which recreates the kernel host with the new
policy. An unknown value stops either command with the allowed values. A bare
`phlo services init` does not re-render notebook settings.

What each mode does and does not do:

- The host proves the mode at startup. `sealed` must fail every kernel
  connection; `lakehouse` must let a kernel reach the container's own Compose
  network and fail loopback and an internet address; the host exits if either
  check fails. `open` has no rules to prove, so it is not probed and the host
  logs a warning (the command that renders the setting prints one too).
- Kernels get no API credentials in any mode. In `lakehouse` they can reach the
  services, but not log in to them: MinIO, Nessie and Postgres need credentials
  the kernel does not have, and the Phlo API needs a token it does not have.
  Trino in the default stack accepts any user name, so a kernel in `lakehouse`
  mode can run SQL there. Give notebook users only data you are content for them
  to read through Trino.
- `lakehouse` allows Docker's DNS so service names resolve. That resolver also
  forwards lookups for outside names, so a kernel can still send small amounts
  of data out through DNS queries. Use `sealed` if that matters.
- `lakehouse` is IPv4 only. IPv6 stays sealed for kernels.
- Package installs are unchanged: they run as the installer user with the rules
  described below, whatever the mode.

## Packages

When packages are allowed, a notebook lists the packages it needs. The kernel
host installs them as a separate installer user into an environment shared by
notebooks with the same package list. Installs accept wheels only, so no
package build code runs. The installer user can reach DNS and HTTPS, plus the
index and proxy you configure. Kernel users get the network you chose above
(none, by default).

Point installs at your own index with `PHLO_NOTEBOOK_PACKAGE_INDEX`, or pass an
`HTTPS_PROXY` to the kernel host. Both are allowed through the firewall.

## Schedules

A schedule runs a notebook unattended as the person who set it. The schedule is
signed over the notebook path, the schedule and the notebook's code. If anyone
else edits a scheduled notebook, the schedule pauses until its owner saves the
notebook or sets the schedule again. A schedule also pauses if its owner loses
`run.execute` or, for notebooks with SQL cells, `dataset.query`.

## Limits

- At most 8 kernels run at once. A kernel stops after 35 minutes idle.
- `PHLO_NOTEBOOK_KERNELS_MEMORY` caps the kernel host container (default `4g`).
- `PHLO_NOTEBOOK_CELL_TIMEOUT` stops a cell after this many seconds (default
  1800). `PHLO_NOTEBOOK_MAX_ROWS` caps SQL results (default 10000).
- Kernels share one container. The isolation above separates users from each
  other and from the platform, but it is not a virtual machine boundary. Do not
  give notebook access to people you would not let run jobs.
- The kernel host runs on one machine. Kernels are not spread across workers.
