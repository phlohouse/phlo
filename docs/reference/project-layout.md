# Project files and templates

What each file in a Phlo project is for, which ones you edit, and which templates `phlo init` can start from.

## Files you edit

`phlo init` makes these. All of them go in Git.

| File or folder | What it is for |
| --- | --- |
| `phlo.yaml` | The project's name and its [configuration](configuration.md). It can [include other files](configuration.md#split-phloyaml). |
| `pyproject.toml` | The Python packages that the project uses, and the settings of its tests |
| `workflows/ingestion/` | Your loads, written in Python |
| `workflows/schemas/` | The columns and rules that rows must keep to |
| `workflows/transforms/dbt/` | dbt models, if you use dbt |
| `transforms/` and `phlo.toml` | SQL models and their settings, if you use Phlo Transform |
| `contracts/` | Promises about tables that other people use. With Phlo Transform, [one file for each table](../guides/transform-with-phlo-transform.md#promise-a-models-columns). |
| `semantic/` | [Metrics](../guides/define-metrics.md), if you define any |
| `stencils/` | [Where the values are](../guides/load-excel-workbooks.md) in the Excel workbooks that you load, if you load any |
| `reports/` | [Reports](../guides/write-reports.md), if you write any |
| `descriptions/` | [Who owns a table](../guides/govern-a-dataset.md#name-an-owner-in-observatory), [which domain it is in](../guides/govern-a-dataset.md#say-which-domain-a-table-is-in), [when it is late](../concepts/freshness-and-service-levels.md#how-phlo-does-it), and what tables and columns are when nothing else in the project says it: [one file for each table](../guides/ask-phlo.md#descriptions-without-a-model). [What jobs are called](../guides/ask-phlo.md#name-a-job), in `descriptions/jobs/` |
| `access/` | Who may do what (`roles.yaml` and `policies.yaml`), once permissions are on, and [who sees which data](access-policies.md) (`tables/`) |
| `data/` | Small files that the project reads, such as a sample CSV |
| `plugins/` | Packages of your own that add to Phlo |
| `tests/` | The project's tests |
| `README.md` | The next steps for the template you chose |
| `AGENTS.md` | What a coding agent needs to know about the project |
| `.env.example` | The names of the passwords that the services use, with no values. `phlo services init` makes the values. |

Phlo finds every Python file below `workflows/`. You do not need to list them anywhere.

`uv.lock` appears the first time you run `uv run` or `uv add`. It records the exact version of every package, so put it in Git too.

## Files that Phlo makes

`.phlo/` belongs to Phlo. `phlo services init` writes most of it from `phlo.yaml` and the packages you installed. Do not edit these files, because the next `phlo services init` can replace them. To change one, see [Change generated files](change-generated-files.md).

| In `.phlo/` | What it is |
| --- | --- |
| `docker-compose.yml` | The services that Docker runs |
| `secrets/.env` | The passwords. **Never put this in Git.** |
| `secrets.sops.env` | The passwords, encrypted, once you run `phlo secrets encrypt`. This one goes in Git. See [Manage secrets](../guides/manage-secrets.md). |
| `overrides/` | Your additions to the generated files. Phlo keeps them. |
| `trino/`, `dagster/`, `minio/` and others | The files of each service |
| `volumes/`, `state/`, `logs/`, `audit/` | Data and records that services write while they run |

A puddle runs without Docker, so it has no `docker-compose.yml`, unless you add a tool that only runs in a container. The file then has that tool and what it needs. A puddle's tables are also in `.phlo/`: deleting that folder deletes your data.

`.phlo/.gitignore` already keeps passwords and data out of Git.

## Templates

A template is what a new project starts with. Without `--template` you get `minimal`.

```bash
uvx --python 3.14 --from "phlo[defaults]" phlo init my-project --template csv-batch
```

| Template | Starts with |
| --- | --- |
| `minimal` | The files above and nothing else |
| `online-shop` | A made-up shop in `shop.py` and its first week of sales in `source/`. The [course](../learn/index.md) uses it. |
| `csv-batch` | A CSV file, a load that reads it, and a schema that checks it |
| `api-ingestion` | A load that reads an API, and a schema that checks it |
| `basic` | A dbt project with no models |
| `dbt-medallion` | A dbt project with one model in each of three layers: bronze, silver and gold |
| `sling-replication` | A CSV file and a [Sling](packages.md#load-data) file that copies it to a table |
| `observability-demo` | `csv-batch`, and a second load that sends traces |

This lists them with the packages that each one needs:

```bash
uvx --python 3.14 --from "phlo[defaults]" phlo init --list-templates
```

`--template` decides what is in the project. `--stack` decides what runs it: a puddle, a pond or a lake. See [Choose your stack](../guides/choose-your-stack.md).

A package can add templates of its own through the `phlo.project_templates` [entry point](plugin-api.md).
