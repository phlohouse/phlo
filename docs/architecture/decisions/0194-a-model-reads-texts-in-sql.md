# ADR 0194: A language model reads texts in SQL

## Status

Accepted (2026-12-25)

- Decision owner: Phlo project maintainers
- Applies to `ai_classify`, `ai_filter`, `ai_extract` and `ai_complete` on the Query page, in notebooks, in `phlo query`, and in dbt and Phlo Transform models.
- Builds on [ADR 0190](0190-people-can-ask-a-model-of-their-choice.md), which let a project choose a model.

## Context

Tables hold texts that SQL cannot sort: reviews, tickets, notes. Snowflake, BigQuery and Databricks have functions that ask a model about each row. The engines that phlo runs on have them in part and each in its own way: Trino has some with its own settings and keys, and DuckDB has an extension from others. The same query would need other names, a second place for the key, and would pay again for every rerun.

A model is slow and can cost money. A table of a million rows often has far fewer different texts, and most of them were there yesterday.

## Decision

1. **Phlo does it, not the engine.** It takes the calls out of the SQL, asks the project's model, and gives the engine ordinary SQL with the answers in it. The functions are the same on every engine, and engines need no key, extension or way out to the network.
2. **Each different text is asked about once.** Phlo keeps the answers in `.phlo/state/assistant`, under a digest of the text, the question and the model. A rerun asks only about what is new. The texts are not kept there.
3. **The answers are in the statement**, as rows in a `WITH`, and not in a table. Nothing is left behind, two runs cannot get in each other's way, and nobody needs the right to write.
4. **Phlo reads the texts as the person who asks**, on the same read-only path as the query. Access rules hold. A hidden column stays hidden from the model.
5. **Plain conditions come first.** The model only reads texts of rows that the other conditions leave. Where phlo cannot tell which rows a call sees, it refuses the query and says how to write it.
6. **Rows go to a hosted model only when the project says so**, with `assistant.send_texts`. `assistant.most_texts` limits one statement, and the monthly limit counts them too. Both are checked before the model is asked.
7. **A model gets its answers when it is built.** Phlo reads the texts after the tables that it reads are built. For Phlo Transform it plans first, and runs the engine in a copy of the workspace with the answers in it. For dbt it puts them in after dbt has rendered a model and before dbt runs it, over dbt's own connection. Private copies and branches are therefore read where they are.
8. **What uses a function has to be saved.** A view would have no answer for rows that come later, so phlo refuses to build one.
9. **An answer that is missing is `NULL`, with a warning, and is asked for again next time.** When the model's server is gone, the statement fails. It never goes on with half of the answers.

## Consequences

- All answers have to fit in one statement. That is about 30,000 short ones, tried on DuckDB, Trino and ClickHouse with 21,000. Larger tables are built a day at a time.
- Only phlo knows the functions. `dbt run` by itself, or another tool on the same engine, gets an error that they do not exist.
- phlo-dbt replaces one method of dbt, `Compiler.compile_node`, and only for projects whose SQL has one of the functions. A test builds with the real dbt, so that a new version that changes it is noticed.
- A Phlo Transform run with these models plans before it runs, and can take several runs of the engine. Its report is put together from theirs.
- The containers of the orchestrators get the model's key, which only the API had before.
- Changing the model, a question or the groups asks about every text again.
- Small models miss things. They were best with yes and no as words, and with "none" for a thing that is not there. True, false and null gave far worse answers.

## Alternatives considered

- **Functions of the engine, or an extension.** Rejected: other names, results and keys on each, and nothing that remembers the answers.
- **A function in the engine that calls phlo.** Rejected: DuckDB could do it inside phlo's own process, Trino and ClickHouse would need a plugin or a way to phlo's API, and each row would be a call.
- **A step in Python between two models.** It works today, but takes three files for one column, and does nothing for a query.
- **Keep the answers in a table of the lakehouse.** Rejected: a query on the Query page would need the right to write, runs at the same time would meet in it, and it would need an owner, access rules and cleaning.
- **Ask about several texts at once.** Rejected for now: small models mix them up, and one bad answer would lose them all.
