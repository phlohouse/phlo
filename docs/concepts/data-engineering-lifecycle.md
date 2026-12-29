# The data engineering lifecycle

Data starts in places that were not built to answer your questions: a shop's database, a payment service, a spreadsheet. Data engineering brings it together in tables that people can rely on. It takes the same few steps each time, and those steps are called the lifecycle.

![Data goes from a shop database, a payment API and files through four steps: ingest, store, transform and serve. Checking, running on time and watching apply to all four.](../images/data-engineering-lifecycle.svg)

## The four steps

| Step | The question it answers | Read more |
| --- | --- | --- |
| Ingest | How does the data get here, today and every day after? | [Full and incremental loads](full-and-incremental-loads.md) |
| Store | How is it kept, so that it is safe and quick to read? | [Files and table formats](files-and-table-formats.md) |
| Transform | How does it become something people understand? | [Bronze, silver and gold](bronze-silver-and-gold.md) |
| Serve | How do people and programs get it? | [Ways to serve data](ways-to-serve-data.md) |

The step before all of these is the source. You usually do not control it. It can be slow, change its columns or go down, and most of the work in the first step is being ready for that.

## An example from the shop

The [course](../learn/index.md) takes one small shop through all four steps:

| Step | What happens there |
| --- | --- |
| Source | A database with orders, and a file with payments each day |
| Ingest | Five loads copy what is new every morning at 06:00 |
| Store | Five raw tables, with every address a customer has had |
| Transform | Two clean tables, then one with a row for each item sold |
| Serve | A file for finance, and a dashboard that asks for the revenue |

One question goes through all of it: how much does the shop earn in each city? Today you could answer that with one query. The steps keep the answer right next month, when a customer has moved, an order came in late and a file was sent twice. All three happen in the course.

## What applies to every step

Three jobs are not steps of their own, because each step needs them:

- **Check.** Is the data right? See [Data quality](data-quality.md).
- **Run on time.** Do things happen in the right order, without somebody pressing a button? See [Orchestration](orchestration.md).
- **Watch.** When something breaks, do you find out before the people who use the data do? See [Observability](observability.md).

Security belongs to every step too: who may see what, and how long you keep it. See [Privacy and access](privacy-and-access.md).

## How Phlo does it

You could connect a tool for each step yourself. The hard part is what lies between them: starting them in the right order, giving them the same passwords, and finding out which one failed.

Phlo does that part. You write what you want in Python and SQL, and Phlo runs a well-known tool for each step. Phlo has three stacks, which are ready-made sets of these tools. The diagram shows the tools in the biggest one, a [lake](../guides/choose-your-stack.md#pick-a-stack). You can [replace each of them](plugins-and-capabilities.md).

## Where to start

Do not build all of it at once. Pick one question that somebody asks every week. Load the one table it needs, write one query, and put it on a schedule. Add the next table when somebody needs it.

[Try Phlo in ten minutes](../getting-started/first-pipeline.md) does the first of these, and [the course](../learn/index.md) follows one small project through every step.

## Further reading

The word lifecycle for these steps comes from *Fundamentals of Data Engineering* by Joe Reis and Matt Housley. It explains each step without depending on a particular tool.
