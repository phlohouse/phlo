# Slowly changing dimensions

A customer moves house. A product moves to another category. The record in the source now has a new value, and the old one is gone. Do you want last year's sales to follow the change, or to stay where they were?

![Ada moves from Leeds to York on 1 March. Overwriting leaves one row, with York. Keeping versions leaves two rows: Leeds until 1 March 2025 and York from then on.](../images/slowly-changing-dimensions.svg)

## The two choices that matter

**Overwrite (type 1).** Keep only the newest value. This is right for corrections, such as a name that was spelt wrong, and when nobody asks about the past.

**Keep each version (type 2).** Add a row for each change, with the dates between which it was true. Then a sale in January finds the city Ada lived in then. This is right when reports about the past must not change.

There are more types, with numbers up to 7. Most of them are mixtures of these two.

Decide for each column, not for the whole table. You may want the history of a customer's city, but only the newest phone number.

## How Phlo does it

**Overwrite** is what happens if you do nothing. A row with the same `unique_key` replaces the old one.

**Keep each version, from the source.** If the source sends numbered versions, [`merge_strategy="history"`](../guides/control-how-rows-are-written.md#preserve-immutable-versions) keeps each once, and refuses one whose content has changed. It needs Iceberg.

**Keep each version, by comparing.** If the source sends only the newest value, compare it with what you had. dbt calls this a snapshot. Create `workflows/transforms/dbt/snapshots/customers_history.yml`:

```yaml
snapshots:
  - name: customers_history
    relation: source('raw', 'customers')
    config:
      unique_key: customer_id
      strategy: check
      check_cols: [city]
```

Each time it runs, dbt closes the old row and adds a new one when `city` has changed. It writes the dates in `dbt_valid_from` and `dbt_valid_to`, and the newest row has nothing in `dbt_valid_to`.

To find the city at the time of each sale:

```sql
select s.item_id, s.amount, c.city
from {{ ref('fct_sales') }} as s
left join {{ ref('customers_history') }} as c
  on c.customer_id = s.customer_id
 and s.ordered_at >= c.dbt_valid_from
 and (s.ordered_at < c.dbt_valid_to or c.dbt_valid_to is null)
```

## Two things to know

- **A snapshot sees only what is there when it runs.** If a customer moves twice in one day and you run it at night, you see one move. A [change feed](full-and-incremental-loads.md#change-feed-cdc) sees both.
- **It starts today.** You cannot get back changes from before the first run. Sales from before it find no city in the query above, which is why it says `left join`. If you think you will need the history, start keeping it now.

A table's [older versions](files-and-table-formats.md) are not a replacement for this. They are removed in clean-up, and you cannot join sales to them by date.

## Further reading

*The Data Warehouse Toolkit* by Ralph Kimball and Margy Ross describes all the types, with examples from many businesses.

## Related

- [Star schemas](star-schemas.md)
- [Adopt an existing history table](../guides/adopt-history-table.md)
