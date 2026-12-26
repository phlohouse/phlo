# Backups and recovery

Disks break, people delete the wrong table, and code writes nonsense for a week before anyone sees it. What you can do about it then depends on what you did before.

![A backup is made at 02:00. The disk fails at 14:30, so 12.5 hours of data are lost. The stack works again at 16:00, after 1.5 hours of waiting.](../images/backup-and-recovery.svg)

## Two numbers to agree on

- **How much may you lose?** With one backup a night, up to a day. This is called the RPO, *recovery point objective*.
- **How long may it take?** From the failure until people can work again. This is the RTO, *recovery time objective*.

Ask the people who use the data. "Nothing" and "at once" are possible answers, and expensive ones.

## Which tool for which mistake

| What happened | What helps |
| --- | --- |
| A load failed | Run it again. See [Retries without duplicates](retries-without-duplicates.md). |
| A model was wrong | Correct it and build the table again from the raw rows |
| Someone deleted rows today | An older [version of the table](files-and-table-formats.md) |
| Someone deleted a whole table | [That one table](../guides/back-up-and-restore.md#bring-back-one-table) from a backup, or point in time recovery |
| The disk or the machine is gone | A backup on **another** machine |

Versions of a table are not a backup. They are on the same disk as the table.

Data you can fetch again needs less care than data you cannot. But check that you really can: many sources keep only the last 90 days.

## An example from the shop

If the shop in the [course](../learn/index.md) loses its lakehouse, what is really gone? Go through the tables:

| Table | Can you get it back without a backup? |
| --- | --- |
| Silver and gold | Yes. They are built again from the raw tables. |
| `raw.payments` | As long as the payment company keeps its files |
| `raw.orders` | Yes, from the shop's database |
| `raw.customers` | **No** |

The last one is a surprise. The shop's database has 12 customers, and you could load them again. But it says only where each customer lives *now*. That Ada lived in Leeds until 11 March is written down in one place, and that is the lakehouse.

If you load the customers again from the source, everything seems fine. But 442.00 of revenue has moved from Leeds to York, and nobody can say why.

Make this list for your own tables. The ones that say "no" decide how often you need a backup.

## How Phlo does it

A backup holds everything that belongs together: the tables, the databases, the settings and the secrets.

```bash
uv run phlo backup create --reason "before the upgrade"
uv run phlo backup schedule enable
```

The first makes one now. The second makes one every night at 02:00. Both work on a puddle, a pond and a lake.

To send each backup to a bucket somewhere else, add `backup.remote` to `phlo.yaml`. To be able to go back to any minute between two backups, turn on point in time recovery with `phlo backup pitr enable`. [Back up and restore](../guides/back-up-and-restore.md) explains both.

If your tables are in your own cloud bucket, a Phlo backup does not contain their files. Turn on versioning in the bucket.

## A backup you have not tried is a hope

Restore one, into a copy of the project, and look at the data. You find out three things: whether it works, how long it takes, and which password nobody wrote down. Put it in the calendar, twice a year.

## Related

- [Recover a failed run](../guides/recover-a-failed-run.md)
- [Run in production](../guides/run-in-production.md)
- [What happens after a crash](../reference/crash-recovery.md)
