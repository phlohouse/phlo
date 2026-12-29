# phlo-superset

Apache Superset BI service for phlo.

## Description

Charts and dashboards of your tables, on a puddle, a pond and a lake.

## Installation

```bash
uv add phlo-superset
# or
phlo packages install superset
```

## Configuration

| Variable                  | Default             | Description            |
| ------------------------- | ------------------- | ---------------------- |
| `SUPERSET_PORT`           | `10007`             | Superset web UI port   |
| `SUPERSET_VERSION`        | `6.1.0`             | Superset version       |
| `SUPERSET_SECRET_KEY`     | auto-generated      | Session encryption key |
| `SUPERSET_ADMIN_USER`     | `admin`             | Admin username         |
| `SUPERSET_ADMIN_PASSWORD` | auto-generated      | Admin password         |
| `SUPERSET_ADMIN_EMAIL`    | `admin@example.com` | Admin email            |
| `SUPERSET_API_TOKEN`      | auto-generated      | Token by which Superset reads tables through phlo's API |
| `SUPERSET_DATABASE_NAME`  | the engine's catalogue, such as `iceberg` or `lake` | Name of the connection in Superset |

## Auto-Configuration

This package is **fully auto-configured**:

| Feature            | How It Works                                   |
| ------------------ | ---------------------------------------------- |
| **Connection**     | Registered on startup by a post_start hook     |
| **Metrics Labels** | Exposes health endpoint for Prometheus         |
| **Admin User**     | Auto-created on first startup                  |

### How it reads tables

Superset asks for the role `sql_endpoint`, and the project's `query_engine` decides who answers:

- **Trino** answers for itself. Superset installs its driver on the first start.
- **phlo-api** answers for every other engine, such as DuckDB, which has no server. The driver for it comes with this package, in `container/driver`. The API runs each query on the engine's read-only path, so access policies apply, and no storage password goes to Superset.

A package with an engine that has a server of its own can declare `sql_endpoint` for it in its `service.yaml`, with `query_engine`, `uri` and `python_driver`. For another engine behind the API, `container/driver` needs an entry with the name that Superset has for its SQL.

## Usage

```bash
# Start Superset
phlo services start --service superset
```

## Endpoints

- **Web UI**: `http://localhost:10007`
- **Login**: `SUPERSET_ADMIN_USER` and `SUPERSET_ADMIN_PASSWORD` from the generated configuration. `phlo services init` stores the password with the project's secrets; read it with `phlo secrets get SUPERSET_ADMIN_PASSWORD`.

## Entry Points

- `phlo.plugins.services` - Provides `SupersetServicePlugin`
