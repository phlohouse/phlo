# Course: build a lakehouse for a shop

You build one project from an empty folder to something a company could use every day. It loads the data of an online shop, turns it into tables that answer questions, runs by itself every morning, and tells you when something is wrong.

Each chapter takes 20 to 40 minutes. You run every step yourself, and you see here what should come back. You need to read a little Python and SQL. You do not need to know anything about data engineering, because each idea is explained where you need it.

![The shop's database and the payment company's files are loaded into raw tables. They become the silver tables orders and order_items, and then the gold tables fct_sales, dim_customers and dim_products, which answer questions about revenue.](../images/online-shop.svg)

This is a course: you read it in order, and the data is made for you. If you already have a project and want to do one job in it, use the [how-to guides](../guides/index.md).

## The shop

The shop sells teapots, tea and notebooks to twelve customers. Its data is in two places, as it is in most companies:

- **The shop's own database** has its customers, products, orders, and the items in each order. It holds only how things are *now*. When a customer moves, the old address is gone.
- **A payment company** sends one CSV file for each day.

The owner wants to know what the shop earns, per day, per product category and per city. That sounds like one query. On the way you meet the things that make it a job: orders that are sent back days later, customers who move, files that do not arrive, and numbers that do not agree.

The shop is not real. A small Python script, `shop.py`, takes its place. It comes with the project you create in chapter 1. You tell it which days to make up, and it writes the orders and payments of those days. The same dates always give the same orders, so your numbers will match the ones on these pages.

## The chapters

| Chapter | At the end you have |
| --- | --- |
| 1. [Load the shop's data](load-the-shop.md) | Five tables with a week of orders, checked, without duplicates and without readable email addresses |
| 2. [Turn it into answers](turn-it-into-answers.md) | Clean tables, a star schema that remembers where customers lived, and one definition of revenue |
| 3. [Run it every day](run-it-every-day.md) | A project that loads and rebuilds itself each morning, with a web page to watch it |
| 4. [When the data goes wrong](when-the-data-goes-wrong.md) | Five real failures found, understood and repaired |
| 5. [Put it on a server](put-it-on-a-server.md) | The same project on a machine that is always on, with backups and a safe way to change it |
| 6. [Share it with others](share-it-with-others.md) | A table others can rely on, a file for finance each morning, and one number for every dashboard |
| 7. [Open it from anywhere](open-it-from-anywhere.md) (extra) | The same tables in Cloudflare R2 and MotherDuck, to query in a web browser |

Do them in order. Each one continues with the project from the one before. The course is complete after chapter 6. Chapter 7 is for when others need the tables on their own computers.

The finished project is in [`examples/online-shop`](../../examples/online-shop/), in case you want to compare.

## What you need

- [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python and phlo for you.
- About 2 GB of free disk space.
- For chapter 7 only, an account at [Cloudflare](https://www.cloudflare.com) and one at [MotherDuck](https://motherduck.com). Both have a free plan that is large enough. Cloudflare asks for a payment card.

You do not need Docker. The project uses a *puddle*, the smallest of phlo's three [stacks](../guides/choose-your-stack.md#pick-a-stack), which runs on your own machine without any services. Your code stays the same when you move it to a larger one later.

Start with [Load the shop's data](load-the-shop.md).
