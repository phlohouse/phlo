# phlo-postgrest

PostgREST API service for phlo.

## Description

Automatically generates RESTful API from PostgreSQL schemas. Exposes published tables via REST endpoints.

## Installation

```bash
uv add phlo-postgrest
# or
phlo packages install postgrest
```

## Profile

Part of the `api` profile.

## Configuration

| Variable            | Default   | Description        |
| ------------------- | --------- | ------------------ |
| `POSTGREST_PORT`    | `3002`    | PostgREST API port |
| `POSTGREST_VERSION` | `v14.15` | PostgREST version  |
| `POSTGRES_USER`     | `phlo`    | Database user      |
| `POSTGRES_PASSWORD` | generated | Database password  |
| `POSTGRES_DB`       | `phlo`    | Database name      |
| `DBT_API_SOURCE_SCHEMA` | unset  | dbt model schema to expose; inferred only when the manifest contains exactly one model schema |

## Auto-Configuration

This package is **fully auto-configured**:

| Feature                 | How It Works                           |
| ----------------------- | -------------------------------------- |
| **Database Connection** | Auto-connects to phlo's PostgreSQL     |
| **Schema Exposure**     | Exposes the published marts schema (`POSTGRES_MART_SCHEMA`, default `marts`) and `api` |
| **Anonymous Role**      | A `NOLOGIN` `anon` role with read-only `SELECT` on published marts, including tables published later |
| **New Tables**          | An event trigger in PostgreSQL tells PostgREST about each new, changed or dropped table |
| **OpenAPI Docs**        | Auto-generates OpenAPI spec            |

Anonymous callers cannot write, and cannot see Dagster, Nessie, Polaris or
phlo's own tables, because those schemas are never exposed and `anon` has no
grants on them.

## Hardening

- To serve only chosen models, tag them in dbt (`public`, `analyst`, `admin`)
  and run `phlo postgrest generate-views`. The views land in `api` with
  matching grants.
- To turn off anonymous reads, copy `.phlo/postgrest/conf/postgrest.conf` into
  the project, set its `db-anon-role` to a database role with no grants, and
  name the copy in `phlo.yaml`. An edit under `.phlo/` itself does not last:
  `phlo services add` and `phlo services init` write those files again.

  ```yaml
  infrastructure:
    services:
      postgrest:
        enabled: true
        files:
          postgrest/conf/postgrest.conf:
            source: config/postgrest.conf
            mode: replace
  ```

- To let a program read the views for `analyst` or `admin`, add a line
  `jwt-secret = "..."` with at least 32 characters to that copy. Keep the copy
  out of git then. PostgREST accepts a token (JWT) that is signed with this
  secret and says `{"role": "analyst"}`. phlo does not hand out such tokens:
  your application or sign-in service makes them. The
  [PostgREST documentation](https://docs.postgrest.org/en/stable/references/auth.html)
  also shows how to use the keys of a sign-in service in place of a secret.
- `phlo services init --auth` puts the whole API behind phlo's sign-in page.

## Usage

```bash
# Start with API profile
phlo services add --profile api

# Or start individually
phlo services add postgrest
```

## Endpoints

- **API Base**: `http://localhost:3002`
- **OpenAPI Spec**: `http://localhost:3002/`

## Entry Points

- `phlo.plugins.services` - Provides `PostgrestServicePlugin`
- `phlo.plugins.cli` - Provides CLI commands for PostgREST
