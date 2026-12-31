# Project files and templates

What each file in a phlo project is for, which ones you edit, and which templates `phlo init` can start from.

## Files you edit

`phlo init` makes these. All of them go in Git.

| File or folder | What it is for |
| --- | --- |
| `phlo.yaml` | The project's name and its [configuration](configuration.md). It can [include other files](configuration.md#split-phloyaml). |
| `pyproject.toml` | The Python packages that the project uses, and the settings of its tests |
| `domains/` | Your code, in [one folder for each domain](#the-folder-of-a-domain) |
| `dbt/` | dbt models, if you use dbt |
| `phlo.toml` | The settings of your SQL models, if you use phlo-transform |
| `stencils/` | [Where the values are](../guides/load-excel-workbooks.md) in the Excel workbooks that you load, if you load any |
| `contracts/` | Promises about tables that other people use. With phlo-transform, [one file for each table](../guides/transform-with-phlo-transform.md#promise-a-models-columns). |
| `descriptions/` | [Who owns a table](../guides/govern-a-data-product.md#name-an-owner-in-observatory), [which domain it is in](../guides/govern-a-data-product.md#say-which-domain-a-table-is-in), [when it is late](../concepts/freshness-and-service-levels.md#how-phlo-does-it), and what tables and columns are when nothing else in the project says it: [one file for each table](../guides/ask-flo.md#descriptions-without-a-model). [What jobs are called](../guides/ask-flo.md#name-a-job), in `descriptions/jobs/` |
| `observatory/` | [Which graphs are on Observatory's Home](../guides/define-metrics.md#choose-the-graphs-on-home), in `home.yml`, once you choose them |
| `access/` | Who may do what (`roles.yaml` and `policies.yaml`), once permissions are on, and [who sees which data](access-policies.md) (`tables/`) |
| `data/` | Small files that the project reads, such as a sample CSV |
| `plugins/` | Packages of your own that add to phlo |
| `tests/` | The project's tests |
| `README.md` | The next steps for the template you chose |
| `AGENTS.md` | What a coding agent needs to know about the project |
| `.env.example` | The names of the passwords that the services use, with no values. `phlo services init` makes the values. |

phlo finds every Python file below `domains/`. You do not need to list them anywhere.

### The folder of a domain

A domain is everything about one topic, such as sales. Its folder has a part for each kind of file, and you make only the parts that you need:

| In `domains/sales/` | What it is for |
| --- | --- |
| `ingest/` | Your loads, written in Python |
| `transform/` | SQL models, if you use phlo-transform. A folder in it, such as `gold/`, is the [schema](sql-models.md#where-a-model-lives) of the tables. |
| `checks/` | [Checks](quality-checks.md) in Python, and SQL tests of your models |
| `metrics/` | [Metrics](../guides/define-metrics.md) |
| `reports/` | [Reports](../guides/write-reports.md) |
| `exports/` | [Files that you send to others](../guides/export-files.md) |
| `schemas.py` | The columns and rules that rows must keep to |

`ingest/` and `transform/` are the domain's pipeline. The rest is how you check and use its data. What several domains need goes in `domains/shared/`.

phlo sorts its lists by these domains, so a table loaded in `domains/sales/ingest/` is in the domain Sales. You can [say it differently](../guides/govern-a-data-product.md#say-which-domain-a-table-is-in) for one table.

If your project keeps its code in `workflows/`, phlo can move it for you. The first command shows what would change, and the second changes it:

```bash
uv run phlo migrate domains
uv run phlo migrate domains --write
```

It moves the files, and changes the imports, settings and commands that named the old places. No table gets another name.

`uv.lock` appears the first time you run `uv run` or `uv add`. It records the exact version of every package, so put it in Git too.

## Files that phlo makes

`.phlo/` belongs to phlo. `phlo services init` writes most of it from `phlo.yaml` and the packages you installed. Do not edit these files, because the next `phlo services init` can replace them. To change one, see [Change generated files](change-generated-files.md).

| In `.phlo/` | What it is |
| --- | --- |
| `docker-compose.yml` | The services that Docker runs |
| `secrets/.env` | The passwords. **Never put this in Git.** |
| `secrets.sops.env` | The passwords, encrypted, once you run `phlo secrets encrypt`. This one goes in Git. See [Manage secrets](../guides/manage-secrets.md). |
| `overrides/` | Your additions to the generated files. phlo keeps them. |
| `trino/`, `dagster/`, `minio/` and others | The files of each service |
| `volumes/`, `state/`, `logs/`, `audit/` | Data and records that services write while they run |

A puddle runs without Docker, so it has no `docker-compose.yml`, unless you add a tool that only runs in a container. The file then has that tool and what it needs. A puddle's tables are also in `.phlo/`: deleting that folder deletes your data.

`.phlo/.gitignore` already keeps passwords and data out of Git.

## Templates

A template is what a new project starts with. Without `--template` you get `minimal`.

```bash
uvx --python 3.14 --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo" phlo init my-project --template csv-batch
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
uvx --python 3.14 --from "phlo[puddle,dbt] @ git+https://github.com/phlohouse/phlo" phlo init --list-templates
```

`--template` decides what is in the project. `--stack` decides what runs it: a puddle, a pond or a lake. Without `--stack`, you get a puddle. The templates `sling-replication`, `observability-demo` and `retail-files` are exceptions: they need services, so they create a lake. See [Choose your stack](../guides/choose-your-stack.md).

A package can add templates of its own through the `phlo.project_templates` [entry point](plugin-api.md).
