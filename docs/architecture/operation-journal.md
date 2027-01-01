# Operation journal

Guarded maintenance operations (`phlo operations maintenance`, `/api/v1/continuity/plan` and `/api/v1/continuity/apply`) record their execution lifecycle in a durable operation journal.

## Lifecycle

[`OperationJournal`](../../src/phlo/operations/journal.py) owns the execution lifecycle. Memory, file, and PostgreSQL adapters apply its transition rules under an atomic expected-state write.

| Command | Required state | New state |
| --- | --- | --- |
| `claim` | No record and no conflicting active claim | `claimed` |
| `submit` | `claimed`, with an unexpired lease | `submitted` |
| `reject` | `claimed` | `failed` |
| `complete` | `submitted` | Explicit `succeeded` or `failed` |
| `unknown` | `submitted` | `unknown` |
| `reconcile` | `unknown`, or `submitted` after a crash | Explicit `succeeded` or `failed` |

Terminal records have no outgoing transitions. Their result evidence cannot be replaced or erased. Completion requires an explicit outcome, not the truthiness of an `accepted` field. Conflicting result state or acceptance fields are rejected.

Claims fence the same canonical action and target. Snapshot-expiry action aliases share that fence; unrelated actions do not become a global target lock. A claim has a five-minute pre-submission lease by default. A new operation can replace an expired claim atomically, retaining the old operation's failed expiry receipt. The old owner cannot submit after expiry. Neither `submitted` nor `unknown` expires automatically.

`replay` returns a terminal receipt only when subject, action, target, and plan token match. An absent record returns `None`. Active work, unknown outcomes, expired claims, missing terminal evidence, and changed bindings raise journal errors. Completed plans replay after plan expiry, but still require their confirmation token. Expiry continues to prevent a new execution.


Unclassified exceptions after submission record `unknown` with the available evidence. They retain the target fence until explicit reconciliation.

Lakehouse backup and restore do not use this journal; they hold a per-project lock instead. See [Backup and restore](../reference/backup-and-restore.md).

These rules are also written as a TLA+ spec, [`OperationJournal.tla`](formal/OperationJournal.tla). `make check-specs` tries every order of two operations on one target, including crashes, and CI runs it. It checks the rules, not the Python, so change the spec when you change the lifecycle.
