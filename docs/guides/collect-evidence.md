# Collect and verify evidence

Sometimes you have to show what happened to your data: which runs loaded it, who changed what, and that nobody altered the records afterwards. Phlo records this as it works. This guide shows where the records are and how to hand them to an auditor as one signed file.

## 1. Keep run records in a database

Phlo records each run, with what it read, wrote and checked. On your own machine these records are in `.phlo/run-evidence.sqlite`, and you can skip this step.

On a server, keep them in PostgreSQL, so that they are not lost with a container. The bundled database will do. Set its address:

```bash
uv run phlo secrets set PHLO_RUN_EVIDENCE_DB_URL
```

Type it as `postgresql://<user>:<password>@<host>:<port>/<database>`, then run `uv run phlo services start`. When `PHLO_ENVIRONMENT` is `production` or `staging`, Phlo does not start without it.

## 2. See who did what

Phlo writes down every command that changes the project or its services, with who ran it and whether it worked:

```bash
uv run phlo audit query --since 1h
uv run phlo audit tail --limit 20
```

The first command shows the last hour, the second the last 20 records. Add `--operation` with a name to see only one kind. The records are in `.phlo/audit/operations.jsonl`.

A load is not in this log. It has a run record of its own, which `uv run phlo logs --run <run-id>` shows.

To also record who ran which SQL query, turn on the [Trino query audit log](../reference/trino-settings.md#trino-query-audit-log). Then read it with `uv run phlo audit queries --user <name> --since 7d`.

## 3. Make one signed file

The file is signed with a key, so that anyone who has the key can tell whether it was changed. Choose a long random key and keep it somewhere safe outside the project:

```bash
export PHLO_EVIDENCE_HMAC_KEY=<key-material>
```

Then create the file. Put your own name or id after `--created-by`:

```bash
uv run phlo compliance export-evidence --output evidence.zip --created-by <operator-id>
```

`evidence.zip` holds the audit records, the approvals people signed, and a description of the system. If a file with that name exists, it is replaced. Use `--description` to say what the file is for.

The approvals are in the project's PostgreSQL. If phlo can't read them, the command stops. For a project where nobody signs approvals, add `--without-signatures`.

## 4. Check the file

Whoever receives it can check it, with the same key set:

```bash
uv run phlo compliance verify-evidence evidence.zip
```

The command fails if anything in the file was changed, or if the key is a different one.

## Related

- [Evidence, audit, and compliance](../concepts/evidence-audit-and-compliance.md)
- [Run in production](run-in-production.md#which-versions-are-supported)
- [Sign-in and permissions](../reference/auth-and-access.md)
