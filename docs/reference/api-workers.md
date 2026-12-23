# Run several copies of the API

One copy of the Phlo API is enough for most projects. Then you need nothing on this page.

If you need more than one process or copy, they must agree on who is doing what. They do that through a shared PostgreSQL database. Without it, run one copy, with `WEB_CONCURRENCY=1`.

## Set it up

1. **Stop changes, and finish what is running.** Records of unfinished work do not move to the new database. An action whose result nobody knows must be settled first, or it could run twice.

2. **Set these two for the API**, the same on every copy:

    ```text
    PHLO_API_OPERATION_CONTROLS_DB_URL=postgresql://<user>:<password>@postgres:5432/<database>
    PHLO_API_OPERATION_CONTROLS_NAMESPACE=my-project
    ```

    It can be a database that the project already has. Use a different namespace for each project that shares it. The address holds a password, so keep it with the [secrets](../guides/manage-secrets.md).

3. **Let the API make its tables** the first time it starts. They are called `phlo_api_*`. After that you can take the right to create tables away again.

4. **Connect directly, or through a pooler in session mode.** Transaction mode breaks the locks.

If the database cannot be reached, the API refuses to make changes. It does not go back to local files.

## What still needs one copy

The database does not share files. These work only with one copy of the API, because they keep something in its memory or in local files:

- the Query page, which keeps running queries in memory
- proposed checks, and opening pull requests for them
- [promoting code from staging](staging-promotions.md)

Creating workflows works with several copies only if they all use the same project folder on a shared disk.

Do not run maintenance from the command line and through the API on the same table at the same time.

## What to expect

| Subject | Behaviour |
| --- | --- |
| The same request sent twice | The second gets the first one's answer, for 24 hours |
| An action whose result is unknown | Blocks a new try until someone records what happened |
| Too many requests | `429`. At most 4,096 pairs of person and action are counted at once; one that is idle for 60 seconds makes room. |
| The audit log | Each copy writes its own files, and waits for the disk before it answers. Collect the files of every copy. |
| The change worked but could not be logged | `mutation_succeeded_audit_failed`. Phlo does not run it again. |
| Windows without WSL | Creating workflows from Observatory is not possible, and answers `501` |

Back the database up with your other PostgreSQL databases. Do not delete rows of unfinished actions to get rid of a conflict: they are what stops the action from running twice.

## Check what is ready

`/health` says only that the API is running. To see which features work, and what to fix, ask:

```bash
curl 'http://localhost:4000/api/v1/readiness?env=dev'
```

Each check has a state, a message, and what to do about it:

| State | Meaning |
| --- | --- |
| `configured` | It is set up, but Phlo did not try it |
| `ready` | Phlo tried it, and it works |
| `degraded` | Part of it works |
| `unavailable` | It does not work |
| `disabled` | You turned it off |

An answer of `200` means that the checks ran, not that they passed. Asking changes nothing.
