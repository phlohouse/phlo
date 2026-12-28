# ADR 0190: People can ask a language model of their choice

## Status

Accepted (2026-12-25). Amended on the same day: the chat has a hosted model of its own, and there is no second model for SQL (point 2). Amended by [ADR 0202](0202-phlo-sets-a-model-up-once-you-choose-one.md): phlo sets a model up once someone chooses one. Amended by [ADR 0214](0214-an-owner-is-named-where-it-shows.md): `descriptions/` also says who owns a table.

- Decision owner: Phlo project maintainers
- Applies to `assistant` in `phlo.yaml`, the `model_provider` capability, `descriptions/`, and Ask phlo in Observatory.
- Builds on [ADR 0147](0147-change-a-model-from-a-page.md), which made changes to models, and [ADR 0150](0150-settings-describe-themselves.md).

## Context

Observatory knows the tables, their SQL, their metrics and why a run failed. People still had to know SQL to ask it something, and to write each description by hand. Outside a dbt project there was no place for a description at all.

Language models can write both. They also read what they are given, are often wrong, and cost money or a strong computer. Some teams may not send even table names to another company. Others already pay for one.

## Decision

1. **It is off, and phlo picks no model.** A project turns it on and says who answers. Phlo installs no model and has no default one.
2. **A model on your own computer and a hosted one are equal.** `model_provider` is a capability. Phlo brings three: any server that speaks OpenAI's chat completions, OpenAI, and Anthropic. A package can add more. That holds for SQL and drafts. The chat takes only a hosted one, which can be of another provider, and a project without one has no chat. Each provider has its own key.
3. **The model gets names, types, descriptions and SQL.** Rows, errors and logs each have a setting of their own, off by default, because they can hold personal data. Settings say so beside the switch.
4. **It has the rights of the person who asks.** It looks things up through the API's own routes, with that person's identity and role. A table that they may not see does not exist for it.
5. **Nothing that it writes takes effect by itself.** A query waits for Run. A description waits to be accepted. A model, a metric and a fix become a change, with the same try, review and undo as one written by hand.
6. **SQL is checked before anyone sees it.** The engine explains it without running it. If the engine refuses, the model gets the reason and the real column names, up to three times. If it still does not work, the page says so.
7. **Descriptions live in the project's files.** dbt's stay in dbt's YAML. For every other table there is `descriptions/<table>.yml`, which works without a model too. They win over what the table's own code says.
8. **Every question is recorded.** An administrator sees who asked, which model answered and the exact text that went out, for as long as `keep_days` says.
9. **The limit counts tokens, not money.** Prices differ for each model and change. A limit in money would be wrong without anyone noticing.
10. **The key is a project secret.** The API reads it, and so does a run or a command that needs the model for [texts in SQL](0194-a-model-reads-texts-in-sql.md). It is not in `phlo.yaml`, not on a page and not in an error.

## Consequences

- A question is work that goes on in the background, and pages ask how far it is. A small model can take minutes, longer than a request may.
- Questions, answers and the record are in a file of the API's state, `.phlo/state/assistant`. Several copies of the API need that folder in common.
- A right name and a wrong meaning can pass the check. The page shows the SQL with a sentence on what it counts, and leaves the judgement to a person.
- Small models join tables that they do not need. Phlo therefore names one table that has everything, when there is one, and lists how tables belong together.
- In a container, `localhost` in the address means the computer that runs the containers. On Linux, a server there has to listen to more than its own computer.
- A small model tuned for DuckDB writes SQL better than larger general ones, and drafts well. In the chat it answered four of six questions without looking anything up. So one small model on your own computer does everything except the chat.
- With a model of your own beside a hosted chat, names, descriptions and SQL do go to that company, but only from people who use the chat.
- Tried live with a 4-billion-parameter model on a computer without a graphics card. OpenAI and Anthropic were tried against stand-ins that speak their protocols, not against the real services.

## Alternatives considered

- **Bring a model with phlo.** Rejected: it is gigabytes, needs its own updates, and a good choice this month is not one next year.
- **Use a library that speaks to every provider.** Rejected: two protocols cover nearly all servers, and such a library brings many packages that see the key.
- **A local model for the chat too.** Rejected: one that chats well enough has to be loaded beside the one for SQL, about 10 GB together, and is still weak at it.
- **Let the model run queries by itself.** Rejected: a query costs, and its rows would go to the model.
- **Keep descriptions in a database.** Rejected: they would not be in Git, not be reviewed, and be gone after a move.
- **Describe tables in comments of the engine.** Not enough: DuckLake, Iceberg and Trino keep them in different ways, and a rebuilt table can lose them.
