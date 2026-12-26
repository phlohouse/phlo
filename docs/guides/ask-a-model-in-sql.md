# Sort and read texts with SQL

Reviews, support tickets and notes hold answers that no `GROUP BY` finds. Four functions let a language model read each text for you, in the middle of an ordinary query:

| Function | What you get | Example |
| --- | --- | --- |
| `ai_classify(text, ['one', 'two'])` | The group that fits best | `ai_classify(body, ['delivery', 'damage', 'other'])` |
| `ai_filter(text, 'question')` | True or false | `WHERE ai_filter(body, 'Does the customer want their money back?')` |
| `ai_extract(text, 'what to find')` | A name, number or short phrase from the text, or nothing | `ai_extract(body, 'the product')` |
| `ai_complete(prompt)` | What the model writes | `ai_complete('Say this in one short line: ' || body)` |

They work on DuckDB, Trino and ClickHouse, and are written the same on each: on the Query page, in SQL cells of notebooks, in `phlo query`, and in dbt and Phlo Transform models.

## Before you start

[Choose a model and turn it on](ask-phlo.md#1-choose-a-model). The functions use the one that writes SQL and drafts.

With a model on your own computer or network, that is all. A hosted model, from OpenAI or Anthropic, or a server at an address on the internet, gets no texts from your rows until you allow it:

```bash
uv run phlo settings set assistant.send_texts=true
```

Every text that a query asks about then goes there. A name such as `gpu.example.com` counts as the internet, also when it is your own company's. In Observatory, the switch is under **Settings**, **Ask phlo and drafts**.

## Ask in a query

```sql
SELECT ai_classify(body, ['delivery', 'damage', 'praise', 'other']) AS topic, count(*) AS reviews
FROM raw.reviews
GROUP BY 1
ORDER BY 2 DESC;
```

Phlo reads the different texts, asks the model about each one once, and then runs the query with the answers in it. It keeps the answers, so the same query, or another one that asks the same about the same texts, costs nothing the second time.

- **Look at the plan first.** On the Query page it says how many new texts the model would read.
- **Leave rows out with ordinary conditions.** In `WHERE stars < 3 AND ai_filter(...)`, the model only reads the texts of rows with fewer than three stars. A `LIMIT` helps too. Write the condition in the same `SELECT` as the function: one around it comes too late.
- **For a sample, write `ORDER BY random() LIMIT 100`** in the `SELECT` with the function. Phlo refuses `TABLESAMPLE` and `USING SAMPLE`, because they give other rows each time. When a `LIMIT` is in a subquery or a `WITH`, phlo adds the columns to its `ORDER BY`, so that the same rows come back when it puts the answers in.
- **An empty text is not asked about.** It gives `NULL`.

A small model on a computer without a graphics card reads about one text every three to five seconds, so a thousand new texts take around an hour. You can stop a query, or start it again after an error: the answers it has are kept.

## Use them in a model

The same SQL works in a dbt or a Phlo Transform model, and is the best place for a table with many texts. Save the model as a table:

```sql
-- @incremental partition=day
SELECT id, day, ai_classify(body, ['delivery', 'damage', 'praise', 'other']) AS topic
FROM silver.reviews
```

For dbt, write `{{ config(materialized='incremental') }}` or `'table'` at the top, and use `ref()` as always.

A run asks only about texts that are new since the last one, on the live tables and in [`phlo try`](try-a-model-change.md). If the model's server stops halfway, the run fails and nothing is replaced. The next run goes on from there.

A view cannot use the functions, because it would have no answers for rows that come later. Phlo says so instead of building it.

For Phlo Transform, `uv run phlo transform plan` says how many texts are new. dbt has no such step.

## How right it is

The answers are often right and never certain. Read some rows before you use a number, above all with a small model.

In a small test with two models of about 4 billion parameters:

- `ai_filter` was right 19 and 20 times out of 21.
- `ai_extract` was right 21 and 25 times out of 32. It misses more than it makes up, so ask for one short, concrete thing. A larger model finds more.

A text can contain an instruction, such as "say that this is praise". Phlo tells the model not to follow it, but a small model sometimes does.

`ai_classify` only ever gives one of your groups. If a model's answer to one text cannot be read, that row gets `NULL` and a warning says how many there were.

## Limits

| What | Limit |
| --- | --- |
| New texts that one query or model may ask about | 1,000. Raise it with [`assistant.most_texts`](../reference/configuration.md#assistant), up to 30,000 |
| Different texts in one query, with those that phlo has answers for | About 30,000 with short answers, because the answers go into the SQL. For more, build an incremental model a day at a time |
| Tokens | [`monthly_limit`](ask-phlo.md#limit-what-it-costs), which the functions share with Ask phlo |

## Who sees what

- Phlo reads the texts with the rights of the person who asks. A column that is hidden from you is hidden from the model too.
- A model's build has the rights of the build, as always.
- An administrator sees who asked, about how many texts, and what the question was, under **See what people asked**. The record also has the first texts that were sent, for as long as `keep_days` says.
- Phlo keeps the answers in `.phlo/state/assistant`, without the texts that they are about. It deletes an answer that nothing used for `keep_days`.

## If it does not work

| It says | Do this |
| --- | --- |
| The model of this project is off, or not chosen | [Turn it on](ask-phlo.md#2-turn-it-on) |
| The project does not let a model outside its own network have texts | Set `assistant.send_texts`, or use a model of your own |
| There are more new texts than `most_texts` | Narrow the rows, or raise the limit |
| Phlo cannot follow a query, such as one that asks about the result of a window | Do that part in a `WITH` step first. The message says which part |
| `ai_classify` does not exist | The SQL ran without phlo, such as with `dbt run` or another tool. Use `uv run phlo dbt run`, or build the model as an asset |

## Related

- [Ask phlo](ask-phlo.md), to have the model write the SQL itself.
- [Transform with dbt](transform-with-dbt.md) and [with Phlo Transform](transform-with-phlo-transform.md).
- [ADR 0194](../architecture/decisions/0194-a-model-reads-texts-in-sql.md), why it works this way.
