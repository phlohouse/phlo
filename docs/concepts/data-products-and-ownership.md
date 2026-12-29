# Data products and ownership

In a small team everyone knows which table is which, and who to ask. With ten teams nobody does. The usual cure is to treat a table that others use as a product. It has an owner, a description and a promise.

![The sales team offers the table orders. The offer names who looks after it, how fresh it is, which columns are kept and who may use it. Finance, marketing and a client rely on it.](../images/a-data-product.svg)

## A table or a product

Most tables are steps on the way to something else, and nobody outside your team should use them. A few are meant for others. For those, a person who has never met you should be able to find out:

- what it is, and what one row means
- who looks after it
- how fresh and how complete it is
- which columns will stay
- whether they may use it, and how.

## An example from the shop

Finance asks the shop in the [course](../learn/index.md) for the sales. There are two tables it could give them:

| | `gold.fct_sales` | `gold.daily_sales` |
| --- | --- | --- |
| One row is | One item in an order | One day, one city, one category |
| You need to know | To leave out returned orders, and what `customer_version_id` is | Nothing |
| Two people who add it up | May get two numbers | Get the same number |
| The shop may change it | At any time | Only after asking finance |

The second is the product. It has an owner, five columns that are promised, and a line that says who uses it. When somebody at the shop renames `city` to `town`, Phlo keeps the promise for them:

```text
Nothing was built, because the transform
workspace has errors: gold.daily_sales:
contract column `city` is missing
```

The table stays as it was, and finance does not notice. `fct_sales` can still change every week. One table is held still so that the others can move.

[Share it with others](../learn/share-it-with-others.md) builds this table, its contract and the file that finance gets.

## Who should own it

The team that knows the data best. The sales team knows what a cancelled order is, and a central data team has to ask. So let the sales team own `orders`, and let a central team look after the tools that everyone uses. This idea is the heart of what is called *data mesh*.

An owner is not the same as a domain. The domain says what a table is about, such as the shop, and the owner says whom to ask. In the course, `daily_sales` is about the shop, and finance looks after it. One team can own tables in several domains.

It only works when the owners have time for it. If nobody can be named, the table is not ready to be offered.

## How Phlo does it

Write the promise next to the code:

```python
import phlo
from phlo.contracts import Consumer, SLA


@phlo.contract(
    table="dlt_orders",
    owner="sales-data",
    consumers=[Consumer(name="finance", usage="monthly report")],
    sla=SLA(freshness_hours=24),
)
@phlo.publish(table="dlt_orders", audience=["finance"], owner="sales-data")
def orders_product():
    """Orders from the web shop, one row per order."""
```

Observatory shows the owner on the table's page, next to whether the table is up to date and whether its checks pass:

![A table's page in Observatory: its last load worked and all 4 checks pass. It is in the domain Shop, and Finance looks after it. Below are its columns and its checks.](../images/observatory-table.png)

You can also [name the owner there](../guides/govern-a-data-product.md#name-an-owner-in-observatory), without opening the code, and [say which domain the table is in](../guides/govern-a-data-product.md#say-which-domain-a-table-is-in).

This finds products without an owner:

```bash
uv run phlo governance check
```

[Govern a data product](../guides/govern-a-data-product.md) goes through the steps, and [Governance and data products](governance-and-data-products.md) explains the states that a data product goes through. If a product is more than one table, you can [group them](../guides/govern-a-data-product.md#group-tables-into-a-data-product) in Observatory.

## Keep it small

Start with the three tables that most people ask you about. Name an owner, write one sentence about what a row is, and set a freshness you can keep. That takes an hour, and it answers most of the questions you get.

## Related

- [Schema changes and contracts](schema-changes-and-contracts.md)
- [Freshness and service levels](freshness-and-service-levels.md)
- [Metrics and the semantic layer](metrics-and-the-semantic-layer.md)
