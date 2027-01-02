# Privacy and access

Your tables may hold names, addresses, salaries or medical results. The law, and the people themselves, expect you to keep only what you need, show it to as few people as possible, and delete it in time. It is much easier to build that in than to add it later.

![An email address and a phone number arrive. On the way in the email is hashed and the phone number is dropped. When someone reads, the email is hidden. After 90 days the row is deleted.](../images/protect-personal-data.svg)

## Three moments to protect data

**On the way in.** The safest data is data you do not have. If you do not need a phone number, do not store it. If you only need to know that two orders are from the same person, store a code made from the email address, and not the address.

**When someone reads.** People need different things. A support team may see names. An analyst needs only the city.

**When it is old.** Decide how long you need it, and delete it after that. Old data costs money, and it can leak.

## An example from the shop

The database of the shop in the [course](../learn/index.md) knows each customer's email address. The lakehouse does not need it, so the load turns it into a code. This is Ada in both places. The code is 64 characters long, and only its start is shown:

```text
the shop's database
name   Ada
email  ada@example.com

raw.customers
name   Ada
email  4116fec221ee9db9ecde3cf0bccaa3...
```

The same address always gives the same code. So you can still see that two rows belong to one person, and if the lakehouse's files leak, her address is not in them.

Then the shop shares a table with other teams, `gold.daily_sales`. It has no names: only day, city, category, number of orders and revenue. Is that anonymous? Count the rows that are about a single order:

```sql
select count(*) filter (where orders = 1) as one_order, count(*) as all_rows
from gold.daily_sales
```

```text
one_order  all_rows
93         250
```

Somebody who knows that Ivo was the only one in Glasgow to buy paper that day now knows what he paid. Leaving out the name was not enough. For people outside the company, the shop could show weeks and not days, or leave out rows about only a few orders.

## How phlo does it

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

When someone reads, in a file such as `access/tables/customers.yaml`:

```yaml
access_policies:
  - table: raw.customers
    roles: [analyst]
    column_masks:
      email: "'***'"
    row_filter: "country = 'GB'"
```

Or mark the personal columns once, and let one rule hide that data everywhere:

```sql
ALTER TABLE raw.customers ALTER COLUMN name SET LABEL personal;
ALTER LABEL personal HIDE EXCEPT ROLE admin;
```

The label follows the column into every table that your models make from it, even if the column gets a different name there. See [Hide everything with a label](../reference/access-policies.md#hide-everything-with-a-label).

phlo can also [suggest which columns to hide](../reference/access-policies.md#find-personal-data). It goes by their names and some of their values, and you decide.

The rules apply to people and their roles, so people have to sign in. See [Limit who sees which data](../guides/secure-the-stack.md#limit-who-sees-which-data).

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
- [Governance and data products](governance-and-data-products.md)
- [Evidence, audit, and compliance](evidence-audit-and-compliance.md) to show afterwards what happened
