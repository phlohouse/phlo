# Use notebooks in Observatory

A notebook answers a question with SQL and Python side by side, and keeps the working. In Observatory, SQL cells run on your lakehouse, and each result is ready to use in Python as a pandas data frame. SQL cells can also [change tables](change-tables-with-sql.md) that your role lets you. Notebooks are saved as ordinary Jupyter files in your project's `notebooks/` folder.

Notebooks are a preview feature. They are off until you add them.

## 1. Add notebooks to your stack

In a project that already runs [Observatory](set-up-observatory-locally.md):

```bash
uv run phlo services add notebooks
```

This starts one more service, `phlo-notebook-kernels`, which runs the Python cells, and rebuilds the API with notebook support. In local development there is nothing else to set.

Python cells always run in a container, so this needs Docker or Podman, also [on a puddle](add-a-tool.md#on-a-puddle). There, nothing else runs in one.

For a new project, choose the profile at the start instead: `phlo services init --profile notebooks`, then `phlo services start`.

## 2. Write a notebook

1. Open Observatory at `http://localhost:3001` and choose **Notebooks**, then **New notebook**.
2. Name it, for example `order-check`, and choose **Create notebook**. It is saved as `notebooks/order-check.ipynb`.
3. The new notebook has one SQL cell, named `query_1`. Replace its query with one on a table of yours:

   ```sql
   SELECT id, updated_at, amount FROM raw.orders ORDER BY id
   ```

   Leave the catalog out: write `raw.orders`, not `iceberg.raw.orders`. The environment you have open decides which catalog and branch the cell reads.
4. Choose **+ Python**, and use the SQL result by its name:

   ```python
   query_1.groupby(query_1["updated_at"].dt.date)["amount"].sum()
   ```

5. Choose **Run all**. The rows appear under the SQL cell, with **Chart** and **Pivot** views, and the totals under the Python cell. Beside the notebook you see which tables it reads and what Python holds in memory.
6. Choose **Save**.

Shift+Enter runs one cell. To run a cell on another query engine, or to query this notebook's own results with DuckDB, use the picker in the cell's header.

## 3. Do more with a notebook

| To | Use |
| --- | --- |
| Install Python packages | **Share > Packages** |
| Run it on a timetable | **Choose a time**, beside the notebook |
| Start from a query you already have | **Add to a notebook**, under its answer on the Query page |
| Keep a SQL cell's answer as a table | The cell's **...** menu, [**Make it a table**](change-a-model.md#make-a-table-from-a-query) |
| Save a data frame as a table | A SQL cell with `CREATE TABLE scratch.scores AS SELECT * FROM scores` ([more](change-tables-with-sql.md#save-a-data-frame)) |
| Run its SQL in one of your roles | The role at the top of the notebook, or `USE ROLE` in a cell ([how roles work](../reference/auth-and-access.md#work-in-one-role)) |
| Commit it from the browser | **Share > Commit to git**, once it is [turned on](#commit-notebooks-to-git) |
| Clear the Python state | The **Python 3** menu, **Restart kernel** |

You can also commit the file with git, or open it in JupyterLab or VS Code, where the SQL cells do not run.

## What adding notebooks changes

- Running Python, installing packages and schedules are turned on. To keep one off, set it to `0` in the `env:` block of `phlo.yaml`, for example `PHLO_NOTEBOOK_PACKAGES: "0"`, and run `phlo services init` again.
- Phlo generates two more secrets, which you do not need to touch.
- In local development, `dev_user` (or the local account, with `--auth`) may edit, run and query notebooks.

If you [decide yourself who may do what](secure-the-stack.md#decide-who-may-do-what), people need these permissions:

| To | A person needs |
| --- | --- |
| Open and save notebooks | `object.read` and `object.write` |
| Start a kernel | `run.execute` |
| Run SQL cells | `dataset.query`, and `dataset.write` to change tables |
| Schedule a notebook | `run.manage` |
| Make a table from a cell | `object.write`, and `asset.manage` to put it live |

## Which engine SQL cells use

Cells use your project's query engine. Queries take a path that can only read:

- **Trino:** the read-only `trino-preview` server, in every environment. The [Query page](set-up-observatory-locally.md#query-page) uses the same one.
- **ClickHouse:** the server's `readonly` mode, in the default environment only, because ClickHouse has no branches.
- **DuckDB:** inside the API.

SQL that [changes a table](change-tables-with-sql.md) takes another path, on Trino and DuckDB.

A cell can use another engine if you have added one, for example with `phlo services add clickhouse`. Choose it in the cell's header. If you remove that engine later, the cell fails and says so.

Only cells that use the project's own engine can be made into a table.

## Commit notebooks to git

To commit notebooks, and the models promoted from them, with **Share > Commit to git**, turn it on in `phlo.yaml`:

```yaml
env:
  PHLO_NOTEBOOK_GIT_COMMIT: "1"
```

Then run `phlo services init` and `phlo services start`. The project must be a git repository. A commit contains only the notebook and model files you choose, has the signed-in person as its author, and never goes to a protected branch.

## How Python cells are kept apart

Each open notebook has its own Python process, called a kernel. This section is for people who decide whether notebooks are safe to offer.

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

By default, Python cells cannot open any network connection. To allow it, set this in `phlo.yaml`:

```yaml
notebooks:
  kernel_network: sealed # sealed | lakehouse | open
```

| Mode | Kernel code can reach | When to use it |
| --- | --- | --- |
| `sealed` (default) | Nothing. | Notebooks you do not fully trust. |
| `lakehouse` | The stack's own services on the Compose network by name (`trino:8080`, MinIO's S3 API, Nessie, Postgres) and Docker's DNS, but not the internet, loopback or the Docker host. | Notebooks that should query or read the lakehouse directly. |
| `open` | Whatever the container can: the internet and every service on the network. | Notebooks you trust, such as calling external APIs. |

After changing it, run `phlo services init` and `phlo services start`, which recreates the kernel host with the new policy. An unknown value stops the command and lists the allowed ones.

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

A schedule runs a notebook unattended as the person who set it, at a time in the
project's [time zone](../concepts/assets-partitions-and-schedules.md#time-zone). The schedule is
signed over the notebook path, the schedule and the notebook's code. If anyone
else edits a scheduled notebook, the schedule pauses until its owner saves the
notebook or sets the schedule again. A schedule also pauses if its owner loses
`run.execute`, the role that the notebook uses or, for notebooks with SQL
cells, `dataset.query`.

## Limits

- At most 8 kernels run at once. A kernel stops after 35 minutes idle.
- `PHLO_NOTEBOOK_KERNELS_MEMORY` caps the kernel host container (default `4g`).
- `PHLO_NOTEBOOK_CELL_TIMEOUT` stops a cell after this many seconds (default
  1800). `PHLO_NOTEBOOK_MAX_ROWS` caps SQL results (default 10000).
- Kernels share one container. The isolation above separates users from each
  other and from the platform, but it is not a virtual machine boundary. Do not
  give notebook access to people you would not let run jobs.
- The kernel host runs on one machine. Kernels are not spread across workers.
