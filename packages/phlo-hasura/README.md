# phlo-hasura

Hasura GraphQL engine for phlo.

## Description

GraphQL API engine with real-time subscriptions. Exposes PostgreSQL tables as GraphQL endpoints.

## Installation

```bash
uv add phlo-hasura
# or
phlo packages install hasura
```

## Profile

Part of the `api` profile.

## Configuration

| Variable              | Default                    | Description             |
| --------------------- | -------------------------- | ----------------------- |
| `HASURA_PORT`         | `8082`                     | Hasura API port |
| `HASURA_IMAGE`        | `hasura/graphql-engine:v2.51.11@sha256:...` | Complete immutable Hasura image reference |
| `HASURA_ADMIN_SECRET` | auto-generated | Admin secret            |

## Auto-Configuration

This package is **fully auto-configured**:

| Feature            | How It Works                                           |
| ------------------ | ------------------------------------------------------ |
| **Table Tracking** | A post_start hook tracks the published tables (`POSTGRES_MART_SCHEMA`, default `marts`) |
| **Anonymous Role** | Callers without credentials act as `anon`, which may only read published tables |

Dagster, Nessie and phlo keep tables in the same database. Hasura does not
track them, so no GraphQL client can read them.

The hook runs when the service starts. After you publish a new table, run
`phlo hasura auto-setup` to serve it. To give a role fewer rows or columns,
describe the permissions in a file and run `phlo hasura sync-permissions`.

## Usage

```bash
# Start with API profile
phlo services add --profile api

# Or start individually
phlo services add hasura
```

## Endpoints

- **GraphQL**: `http://localhost:8082/v1/graphql`
- **Console**: off. To turn it on at `http://localhost:8082/console`, set
  `HASURA_GRAPHQL_ENABLE_CONSOLE: "true"` under `services.hasura.environment` in
  `phlo.yaml`. Then run `phlo services init` and `phlo services start`.

## Entry Points

- `phlo.plugins.services` - Provides `HasuraServicePlugin`
- `phlo.plugins.cli` - Provides Hasura CLI commands
