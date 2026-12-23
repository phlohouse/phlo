# Privacy and access

Your tables may hold names, addresses, salaries or medical results. The law, and the people themselves, expect you to keep only what you need, show it to as few people as possible, and delete it in time. It is much easier to build that in than to add it later.

![An email address and a phone number arrive. On the way in the email is hashed and the phone number is dropped. When someone reads, the email is hidden. After 90 days the row is deleted.](../images/protect-personal-data.svg)

## Three moments to protect data

**On the way in.** The safest data is data you do not have. If you do not need a phone number, do not store it. If you only need to know that two orders are from the same person, store a code made from the email address, and not the address.

**When someone reads.** People need different things. A support team may see names. An analyst needs only the city.

**When it is old.** Decide how long you need it, and delete it after that. Old data costs money, and it can leak.

## How Phlo does it

On the way in, on the asset:

```python
@phlo.ingest.dlt(
    table_name="customers",
    unique_key="customer_id",
    group="shop",
    validation_schema=CustomerSchema,
    pii={"email": "hash", "phone": "drop"},
    retention={"column": "last_order_at", "keep": "90d", "snapshots": "30d"},
)
def customers(partition_date: str): ...
```

`hash` needs a secret key. `phlo services init` makes one. On a puddle, [set it yourself](../guides/control-how-rows-are-written.md#hide-personal-data-before-it-is-stored).

When someone reads, in `phlo.yaml`:

```yaml
access_policies:
  - table: raw.customers
    users: [analyst]
    column_masks:
      email: "'***'"
    row_filter: "country = 'GB'"
```

The rules apply to users, so people have to sign in. Without passwords, anyone can use another name. See [Limit who sees which data](../guides/secure-the-stack.md#limit-who-sees-which-data).

All of this is optional. A new project has none of it, so decide before you load real data about people.

## Some words

| Word | Means |
| --- | --- |
| Personal data, PII | Anything that points to a person, also in combination, such as a postcode with a date of birth |
| Pseudonymous | Names are replaced by codes, and someone has the key. It is still personal data. |
| Anonymous | Nobody can find out who it was. That is harder than it looks. |
| Least privilege | Everyone gets access to what they need, and nothing else |

## Deleted is not always gone

When you delete a row, it leaves the table. It can still be in older versions of the table, in backups, in exports you have sent, and in the raw files. `snapshots` in the example removes the old versions after 30 days. For backups, set how long you keep them. For exports, ask the person who received them.

## Related

- [Retain data](../guides/retain-data.md)
- [Control how rows are written](../guides/control-how-rows-are-written.md#hide-personal-data-before-it-is-stored)
- [Governance and datasets](governance-and-datasets.md)
- [Evidence, audit, and compliance](evidence-audit-and-compliance.md) to show afterwards what happened
