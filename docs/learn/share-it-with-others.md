# Share it with others

Until now you were the only one who used the numbers. That changes quickly. Finance wants a file each morning, marketing wants the revenue on its own dashboard, and a colleague who knows SQL asks for "just access to the tables".

From that moment you can break other people's work. In this chapter you give each of them what they need, and you make sure that a change of yours does not surprise them.

![Your own tables feed one shared table, daily_sales, whose five columns are promised. From it, finance gets a file each morning. A dashboard asks for the revenue, by its one definition.](../images/shop-shared.svg)

Do the steps on your own computer. Chapter 5 shows how to put the result on the server.

## 1. Make a table for them

The easy answer is to let everyone read `gold.fct_sales`. Do not do that. It is made for you: it has a row for every item, a customer version that needs explaining, and returned orders that you must remember to leave out. Two people will add it up in two ways. And you can never rename a column again, because you do not know who uses it.

So make one table that is meant for others. It answers a question they really have, and it needs no explanation. Create `transforms/gold/daily_sales.sql`:

```sql
-- @key sold_on, city, category
-- @owner Finance
select
    s.ordered_on as sold_on,
    c.city,
    p.category,
    count(distinct s.order_id) as orders,
    sum(s.amount) as revenue
from gold.fct_sales as s
join gold.dim_customers as c on c.version_id = s.customer_version_id
join gold.dim_products as p on p.product_id = s.product_id
where not s.returned
group by s.ordered_on, c.city, p.category
```

Build it and look:

```bash
uv run phlo materialize daily_sales
uv run phlo duckdb query "select * from gold.daily_sales order by 1, 2, 3 limit 3"
```

```text
sold_on     city     category  orders  revenue
2025-03-03  Bristol  Kitchen   1       28.50
2025-03-03  Bristol  Paper     2       11.00
2025-03-03  Bristol  Tea       3       28.00
```

One row is one day, one city and one category. Behind it you can still change everything, as long as this table stays the same. It works like the front of a shop: customers see the window, and you can move the shelves in the back.

## 2. Promise its columns

Others now depend on five columns. Write them down, so that Phlo can hold you to it. Start with who uses them. Create `contracts/gold.daily_sales.toml`:

```toml
# Used by finance (a file each morning). Ask them before you change this.
```

Phlo can fill in the rest, because it knows the table:

```bash
uv run phlo transform contract daily_sales
```

It adds to `contracts/gold.daily_sales.toml`:

```toml
[model."gold.daily_sales".contract]
enforced = true

[model."gold.daily_sales".columns]
sold_on = { type = "date" }
city = { type = "varchar" }
category = { type = "varchar" }
orders = { type = "bigint" }
revenue = { type = "decimal" }
```

A promise like this is called a **contract**. Phlo reads every file in `contracts/`, so each promise can have a file of its own. The comment above it matters as much as the rest. When you want to change something in a year, it says whom to ask.

Now break the promise on purpose. In `daily_sales.sql`, change `c.city,` to `c.city as town,`, and change `city` to `town` in the first line. Then build it:

```bash
uv run phlo materialize daily_sales
```

```text
Did not materialize daily_sales
  daily_sales: PhloConfigError (PHLO-005): Nothing was built, because the transform workspace has errors: gold.daily_sales: contract column `city` is missing
```

Nothing was built. The table is still there as it was, and finance notices nothing. The same happens when a type changes, for example when `revenue` becomes text.

Change both words back, and build once more to see that all is well.

You may still *add* a column at any time. That breaks nobody.

## 3. Send finance a file every morning

Finance works in a spreadsheet. They do not want a new tool, they want a file in the same place every day. An *export* writes a table to a file and delivers it. Put this at the end of `phlo.yaml`:

```yaml
exports:
  destinations:
    finance_folder:
      to: file:///tmp/finance
      layout: latest
  tables:
    daily_sales_file:
      table: gold.daily_sales
      to: finance_folder
```

The first part says where `finance_folder` is. Here it is a folder on your own computer, so that you can try it. `layout: latest` replaces the file each time, so finance can always open the same one. Without it, every run gets a folder of its own.

The second part says which table goes there. `daily_sales_file` is a name that you choose.

Write the file and look at it:

```bash
uv run phlo materialize daily_sales_file
head -3 /tmp/finance/daily_sales_file/daily_sales.csv
```

```text
sold_on,city,category,orders,revenue
2025-03-03,Bristol,Kitchen,1,28.50
2025-03-03,Bristol,Paper,2,11.00
```

In Observatory, open **Tables** and choose **Exported files**. The file has a page of its own, which says where it went, when, and which table it is made from.

Four things happen here that a script with a `COPY` command would not do for you:

- **It waits.** The export runs at the time from chapter 3, like everything else, and after the table it needs. If a check on that table fails, there is no file with wrong numbers. Finance keeps yesterday's.
- **It is all or nothing.** Phlo first writes the file completely, and only then puts it in place. Nobody can open half a file.
- **It leaves a record.** Next to the file is a `manifest.json` with the run that made it, its size and its checksum. If someone asks which numbers they had on Tuesday, `.phlo/exports` still has every version.
- **It tells you when it fails.** It is an asset like all others, so the alerts from chapter 3 cover it.

A real finance team will not look in a folder on your computer. Change `to:` to the place where they do look, such as an SFTP server, cloud storage or a database. A database gets a table in place of a file. [Export and send files](../guides/export-files.md) has the settings for each, and shows how to write an export in Python when one table is not enough.

## 4. Let a dashboard ask for the revenue

The marketing dashboard is a program. It does not want a file, it wants to ask a question and get today's answer.

You could give it a query to copy. Then the definition of revenue lives in two places, and one day they differ. Instead, let it ask for the *metric* that you defined in chapter 2. Observatory brought an API with it, so make sure that is running (`uv run phlo services start`) and try:

```bash
curl "http://localhost:4000/api/v1/semantic/query?env=sandbox" \
  -H "Content-Type: application/json" \
  -d '{"metrics": ["revenue"], "dimensions": ["city"], "order_by": ["-revenue"], "limit": 3}'
```

The answer has the rows, and also the SQL that was used:

```json
"rows": [
  {"city": "Leeds", "revenue": "3008.00"},
  {"city": "Bristol", "revenue": "2949.50"},
  {"city": "York", "revenue": "2862.50"}
]
```

Your numbers are a little different. In chapter 3 you also made and loaded the orders of your own yesterday, and those are not the same as ours.

`sandbox` is the name that Phlo gives to a project with one environment. The numbers are text, so that no program rounds them on the way. If the rule for revenue changes, you change `semantic/shop.yml`, and the dashboard is right without anyone touching it.

The API has no sign-in on a puddle and listens only on the machine itself. That is fine for a dashboard on the same server. Do not open the port to others. The end of this chapter says what to do then.

## 5. Give a colleague the tables

Your colleague with SQL can read the tables directly, with DuckDB. This prints what they need to type:

```bash
uv run phlo connect duckdb
```

If they would rather use Power BI, Tableau, Metabase or DBeaver, `uv run phlo connect` lists them all, and `uv run phlo connect metabase` prints the steps for one.

Know what you give away. A puddle is a folder, and someone who can read that folder can read *every* table in it. So this is for a colleague who may see everything, on the same machine. For anyone else, use the file or the API, or put the tables where they can be opened from another computer, as in [chapter 7](open-it-from-anywhere.md).

## 6. Think about what you do not share

`daily_sales` has no names, no email addresses and no customer numbers. That was easy, because you chose the columns yourself. It is the best reason to make a separate table for others: what is not in it cannot leak.

Two things to check before you share any table:

- **Can a row still be about one person?** More than a third of the rows in `daily_sales` are about a single order. Somebody who knows that Ann was the only one in Glasgow to buy paper on Monday now knows what she paid. For finance that is fine, since they send the bills. For a public dashboard you would show weeks instead of days.
- **Does a column have to be hidden from some people?** You can say so once, in a file in `access/tables/`. [Limit who sees what](../reference/access-policies.md) shows how. The export above respects it. An export that you write in Python does so only when it asks for its columns with `context.select`. [Export and send files](../guides/export-files.md#why-use-contextselect) explains the difference.

[Privacy and access](../concepts/privacy-and-access.md) goes deeper into both.

## 7. Change it without breaking anyone

After a month, finance says that `category` confuses people, because they have their own categories. They want it to be called `product_group`. You could rename it tonight. Then the spreadsheet is broken tomorrow, and so is everything built on it that nobody told you about.

Do it in three steps, with time between them:

1. **Add the new name and keep the old one.** Put `p.category as product_group,` below `p.category,`, and see what changes before it does:

    ```bash
    uv run phlo try run daily_sales
    ```

    ```text
      Table              Rows before   Rows after   Added   Removed   Changed
      gold.daily_sales           250          250       0         0         0

      gold.daily_sales: new column product_group
    ```

    A new column, and no number that differs. Add it to the contract as well, and put it live. The file for finance has every column of the table, so it gets this one too.

2. **Tell everyone, with a date.** "From 1 May the column `category` is gone. Please use `product_group`, it is already there." The comment in the contract says who everyone is.

3. **Remove the old one on that date,** from the contract and the query, in one commit. If you forget the contract, Phlo refuses to build.

This is called *expand and contract*. It is slower than a rename and nobody has a bad morning. It also works for a change of meaning. If `revenue` should leave out tax from now on, do not change the number under the same name. Add `revenue_without_tax`.

You do not have to keep this change. The finished example in the repository has the five columns from step 2.

## When you need more than this

| You want to | You need |
| --- | --- |
| Let people sign in, each with their own rights | A pond or a lake. See [Secure the stack](../guides/secure-the-stack.md) |
| Connect a chart tool that runs on another machine, or Looker | A lake, which has a SQL server for them. See [Connect tools](../guides/connect-tools.md) |
| Let somebody approve the new numbers before others see them | A lake. See [Write, audit, publish](../concepts/write-audit-publish.md) |

`phlo migrate stack` moves this project there, with its tables. The models, the contract, the export and the metrics come along unchanged.

## What you have built

You started with an empty folder. You now have a lakehouse that loads two sources every morning, repairs what it can and tells you about the rest, remembers where customers lived, agrees with the payments to the penny, survives the loss of a machine, and gives three kinds of users what they need without exposing the rest.

A larger company has more tables and more people. The work is the same: load it whole, check it, give things one meaning, run it without you, and keep your promises.

## Where to go next

- Replace the shop with a source of your own: [an API](../guides/connect-your-first-api.md), [a database](../guides/ingest-data.md) or [files](../guides/load-files.md)
- Look up an idea from the course in the [concepts](../concepts/data-engineering-lifecycle.md)
- [Data products and ownership](../concepts/data-products-and-ownership.md) for what changes when many teams share tables
- [Define metrics](../guides/define-metrics.md) for averages, ratios and other metrics that build on each other

**Next, if you like:** [Open it from anywhere](open-it-from-anywhere.md). In this extra chapter you move the tables to Cloudflare R2 and MotherDuck, and query them in a web browser.
