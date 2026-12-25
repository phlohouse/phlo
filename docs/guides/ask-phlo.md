# Ask phlo, with a model of your choice

Observatory can write SQL from plain words, draft descriptions, answer questions about your tables, suggest models and metrics, and explain a failed run. A language model does this. You choose which one: a model that runs on your own computer, or one from OpenAI or Anthropic.

It is off until you turn it on. Phlo installs no model and picks none for you.

## What it can do, and what it cannot

| Where | What you get |
| --- | --- |
| **Query**, and SQL cells in notebooks | Say what you want to know, or what to change in the SQL. **Fix it** under a query that failed |
| A table's page | **Draft descriptions** for the table and the columns that have none |
| **Models** | **Suggest models**, from the queries that people run often, or from your own words |
| **Metrics** | **Suggest metrics** for a table, and **Descriptions** for metrics and their parts |
| The page of a failed run | **Explain further**: the likely cause and, for a SQL model, a fix |
| Every page | **Ask phlo**, a chat that can look things up in your lakehouse |

- **It writes, and you decide.** Nothing that the model writes runs or is saved until you choose so. You can change it first.
- **Models, metrics and fixes become [changes](change-a-model.md).** You can try them, have them reviewed, and undo them.
- **It sees what you may see.** It looks things up with the rights of the person who asks.
- **It can be wrong.** Phlo checks that SQL works on your query engine. It cannot check that the SQL counts what you meant.

## 1. Choose a model

### On your own computer

Any server that speaks OpenAI's chat completions works, such as [Ollama](https://ollama.com), vLLM or LM Studio. Nothing leaves your computer.

With Ollama:

```bash
ollama pull qwen3.5:9b
```

This one needs about 8 GB of free memory. It is good at descriptions, short queries and simple questions, and makes more mistakes with long ones: of 48 questions about a shop, its SQL gave the right answer to about two in three. Without a graphics card an answer can take a few minutes. On a small computer take `qwen3.5:4b`, which is faster and wrong more often. A larger model does better.

If your query engine is DuckDB, as in a puddle or a pond, two small models do better together: `qwen3.5:4b` answers in the chat and drafts descriptions, and a model tuned for DuckDB writes the SQL.

```bash
ollama pull qwen3.5:4b
ollama pull hf.co/flintglass/Gemma-4-E4B-PrismSQL-DuckDB-GGUF:Q4_K_M
```

Together they take about 9 GB of disk and 10 GB of memory. The second one got 37 of the same 48 questions right, and is much faster than `qwen3.5:9b`. That still leaves about one in four wrong, most of them without an error, so read the query before you trust its number. Do not use it for the chat: it often answers without looking anything up.

If the lakehouse runs in containers on Linux, Ollama must also listen to them, not only to its own computer. Start it with `OLLAMA_HOST=0.0.0.0`, and let your firewall keep others out. Docker Desktop and Colima on a Mac need nothing extra.

### From OpenAI or Anthropic

You need a key from the provider, and it charges you for each question. Your table names, descriptions and SQL go to that company: [What the model sees](#what-the-model-sees) has the full list.

Save the key as a project secret. It does not go in `phlo.yaml`:

```bash
uv run phlo secrets set PHLO_ASSISTANT_KEY
```

You can also save it on the **Passwords and keys** page. A server of your own that asks for a key uses the same secret.

## 2. Turn it on

Open **Settings** in Observatory and choose **Ask phlo and drafts**. Turn on **Let people ask and draft**, choose who answers, type the address and the model's name, and save. Phlo then asks the model one short question and shows whether it answered, and how fast. **Try it now** asks again.

The same in a terminal:

```bash
uv run phlo settings set assistant.enabled=true assistant.model=qwen3.5:9b \
  assistant.address=http://localhost:11434/v1
```

Or in `phlo.yaml`:

```yaml
assistant:
  enabled: true
  provider: own
  address: http://localhost:11434/v1
  model: qwen3.5:9b
```

For a hosted model, `provider` is `openai` or `anthropic`, and there is no `address`:

```yaml
assistant:
  enabled: true
  provider: anthropic
  model: claude-haiku-5-5
```

Phlo reads these settings again for each question, so nothing has to restart. After you save a new key, the API restarts once.

Some models are made only for SQL. Name one in `sql_model`, and it writes the queries while `model` does the rest. Both are on the same server.

```yaml
assistant:
  enabled: true
  provider: own
  address: http://localhost:11434/v1
  model: qwen3.5:4b
  sql_model: hf.co/flintglass/Gemma-4-E4B-PrismSQL-DuckDB-GGUF:Q4_K_M
```

[All settings](../reference/configuration.md#assistant) are in the reference.

## 3. Ask

- **On the Query page**, type in the line above the SQL, such as "revenue per city, highest first". The SQL changes in place, and the lines that are new are marked. Read it, then run it, or choose **Undo**.
- **On a table's page**, open **Columns** and choose **Draft descriptions**. Accept, change or skip each one, then save them together. "Not sure" marks what to check first.
- **In the chat**, press `Ctrl+J` (`⌘J` on a Mac). It knows which page you have open. Under an answer you see what it looked up.

Better descriptions give better answers, because the model reads them. So does a [metric](define-metrics.md): the model counts revenue the way your project does.

## Descriptions without a model

You can write a description by hand, also when Ask phlo is off. Choose the pencil beside a table's or a column's description.

Phlo keeps it in your project's files: in the YAML file of a dbt model, and otherwise in `descriptions/`:

```yaml
table: gold.daily_sales
description: Sales for each day, city and category.
columns:
  revenue: What customers paid, without the orders they sent back.
```

You can edit these files yourself and commit them. If you [require a review](change-a-model.md#require-a-review), a new description waits for one.

## What the model sees

| What | Goes to the model |
| --- | --- |
| Names and types of tables and columns, descriptions, metrics, and SQL of models | Always |
| Questions that you type, and SQL in the editor | Always |
| Queries that people ran often | For **Suggest models**. Values in the queries of other people are left out |
| Rows | Only with `show_rows`, and only what the person asking may see. A hidden column stays hidden |
| The error of a failed run or query | Only with `show_errors`. An error can hold a value from a row |
| The last lines of a failed run's log | Only with `show_logs` |

An administrator sees every question, who asked it and the exact text that was sent, under **Settings**, **Ask phlo and drafts**, **See what people asked**. Phlo deletes the text after `keep_days`.

## Limit what it costs

`monthly_limit` is the most tokens a month, for everybody together. A token is about three quarters of a word. When the limit is reached, Ask phlo says so and starts again on the 1st.

Phlo counts tokens and not money, because prices differ and change. Your provider's own page has the bill.

## If it does not work

| It says | Do this |
| --- | --- |
| Nothing answers at that address | Check that the server runs. In containers on Linux, see [On your own computer](#on-your-own-computer) |
| The model's server does not have that model | Check the name with `ollama list`, or at your provider |
| The model's server did not accept the key | Save `PHLO_ASSISTANT_KEY` again |
| The model's answer could not be read | Use a larger model |
| The chat never looks anything up | Use a model that can call tools. Models made only for SQL cannot |

A package can add another provider: see [Write a plugin](write-a-plugin.md) and `get_model_providers` in the [plugin API](../reference/plugin-api.md).
