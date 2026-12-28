# phlo-pgweb

pgweb database browser service plugin for Phlo.

## Description

Web-based PostgreSQL database browser for exploring metadata, lineage store, and operational data.

## Installation

```bash
uv add phlo-pgweb
# or
phlo plugin install pgweb
```

## Configuration

| Variable            | Default                      | Description                                        |
| ------------------- | ---------------------------- | -------------------------------------------------- |
| `PGWEB_PORT`        | `8081`                       | Web UI port                                        |
| `PGWEB_READ_ONLY`   | `false`                      | `true` lets pgweb read but not change the database |
| `POSTGRES_USER`     | `phlo`                       | Database user                                      |
| `POSTGRES_PASSWORD` | made by `phlo services init` | Database password                                  |
| `POSTGRES_DB`       | `phlo`                       | Database name                                      |

## Allow only reading

pgweb signs in as the project's main database user, so whoever opens it can change and delete Phlo's own records. To allow only reading, set this in `phlo.yaml`:

```yaml
env:
  PGWEB_READ_ONLY: "true"
```

Then run `phlo services init --force` and `phlo services start --service pgweb`. pgweb now signs in as `pgweb_reader`, a PostgreSQL role that may read every table and change none. The page still shows everything in the database to whoever can open it, so [turn on sign-in](../../docs/guides/secure-the-stack.md) if others can reach it.

Regulated mode keeps pgweb off, also when it can only read, because it goes around Phlo's permissions.

## Auto-Configuration

This package is **fully auto-configured**:

| Feature                  | How It Works                                            |
| ------------------------ | ------------------------------------------------------- |
| **Database Connection**  | Auto-connects to Phlo's PostgreSQL using `DATABASE_URL` |
| **Service Dependencies** | Depends on `postgres` service                           |

## Usage

```bash
phlo services start --service pgweb
```

## Dependencies

- postgres

## Endpoints

- **Web UI**: `http://localhost:8081`
