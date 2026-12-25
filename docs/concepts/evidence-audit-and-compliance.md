# Evidence, audit, and compliance

Sooner or later somebody asks what happened to the data. Phlo keeps three kinds of record that answer different questions.

| Question | Record | Where to look |
| --- | --- | --- |
| What did this run do? | Run records | `phlo logs --run`, or the run's page in Observatory |
| Who changed something, and when? | The audit log | `phlo audit query --since 7d` |
| Can you prove that to someone outside? | An evidence pack | `phlo compliance export-evidence` |

## Run records

For every run, Phlo stores which data it read and wrote, which checks ran, their results, and the version of the code. On your own machine they are in a file. On a server they belong in PostgreSQL, so that they are not lost.

## The audit log

Commands that change the project or its services are written to `.phlo/audit/operations.jsonl`, with who ran them and whether they worked. This is an ordinary text file, so someone who can write to the project can also change it.

For a log that shows changes, [turn on the API's audit](../reference/auth-and-access.md#record-who-did-what). It writes to PostgreSQL. Each record is signed, and refers to the one before it. If someone changes or removes a record, Phlo can tell.

![Three lines of an audit log. Each has a code, and each names the code of the line before it.](../images/records-you-can-prove.svg)

## Evidence packs

An evidence pack is one ZIP file with the audit log, the approvals people signed, and a description of the system. It is signed with a key that you keep. Anyone who has that key can check that the file was not changed.

[Collect and verify evidence](../guides/collect-evidence.md) shows how to make one.

## Regulated mode

Some organisations must follow rules about electronic records. For them, `phlo.yaml` has a stricter mode:

```yaml
regulated: true
```

Phlo then insists on settings that are otherwise optional, such as signing the audit log. `uv run phlo doctor --security` lists what is still missing. This helps you meet such rules, but it does not make your organisation compliant by itself.

## Related

- [Collect and verify evidence](../guides/collect-evidence.md)
- [Sign-in and permissions](../reference/auth-and-access.md)
- [How long run records are supported](../reference/packages.md#durable-run-report-support-boundary)
