# phlo-catalog-plugin

Fills [Phlo Catalog](https://github.com/phlohouse/phlo-catalog), a light catalogue where people look tables up, from a Phlo project. It is the page **Catalogue** in Observatory.

[Fill a data catalogue](../../docs/guides/fill-a-data-catalogue.md) shows what it looks like and has the steps.

## Installation

```bash
uv run phlo services add catalog
```

This adds the package, starts the service, and puts **Catalogue** under **Data** in Observatory. The service itself answers on `http://localhost:8085`, only to programs. It needs PostgreSQL with the extension `pg_trgm`, which the PostgreSQL container of Phlo has. A puddle or a pond without containers does not.

## What it sends

After each run, the package sends the tables that the run built, with their columns, descriptions, owners and checks, and what they were built from. If the catalogue does not answer, the run goes on.

It never overwrites what people wrote in the catalogue.

## Commands

| Command | What it does |
| --- | --- |
| `phlo catalog status` | Says whether the catalogue answers, and how much it holds |
| `phlo catalog sync` | Sends every table of the project now |
| `phlo catalog sync --prune` | Also hides tables that no longer exist |
| `phlo catalog export-yaml` | Writes what people added to a YAML file |

## Settings

| Variable | Default | Description |
| --- | --- | --- |
| `PHLO_CATALOG_URL` | `http://catalog:8085` | Address of the catalogue. Set it to use one that runs elsewhere. |
| `PHLO_CATALOG_INGEST_TOKEN` | generated | Token that Phlo sends tables with |
| `PHLO_CATALOG_PROXY_KEY` | generated | Key that the Phlo API signs its requests with |
| `PHLO_CATALOG_PORT` | `8085` | Port on this computer |
| `PHLO_CATALOG_AUTH_MODE` | follows the project's sign-in | `dev` lets anyone in, `hardened` asks for a sign-in |
| `PHLO_CATALOG_SOFT_DELETE_RETENTION_DAYS` | `90` | Days until a hidden table is removed for good |
