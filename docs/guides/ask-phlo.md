# Ask phlo, with a model of your choice

Observatory can write SQL from plain words, draft descriptions, suggest models and metrics, explain a failed run, and answer questions about your tables in a chat. A language model does this, and you choose which:

- **SQL and drafts**: a small model that runs on your own computer, or one from OpenAI or Anthropic.
- **The chat**: only a model from OpenAI or Anthropic. It is optional, and everything else works without it.

It is off until you turn it on. Phlo installs no model and picks none for you.

## What it can do, and what it cannot

| Where | What you get |
| --- | --- |
| **Query**, and SQL cells in notebooks | Say what you want to know, or what to change in the SQL. **Fix it** under a query that failed |
| A table's page | **Draft descriptions** for the table and the columns that have none |
| **Models** | **Suggest models**, from the queries that people run often, or from your own words |
| **Metrics** | **Suggest metrics** for a table, and **Descriptions** for metrics and their parts |
| The page of a failed run | **Explain further**: the likely cause and, for a SQL model, a fix |
| SQL that you write | [Functions that read texts](ask-a-model-in-sql.md), such as `ai_classify`: which group a review belongs to |
| Every page | **Ask phlo**, a chat that can look things up in your lakehouse. It needs a hosted model |

- **It writes, and you decide.** Nothing that the model writes runs or is saved until you choose so. You can change it first.
- **Models, metrics and fixes become [changes](change-a-model.md).** You can try them, have them reviewed, and undo them.
- **It sees what you may see.** It looks things up with the rights of the person who asks.
- **It can be wrong.** Phlo checks that SQL works on your query engine. It cannot check that the SQL counts what you meant.

## 1. Choose a model

### On your own computer

Any server that speaks OpenAI's chat completions works, such as [Ollama](https://ollama.com), vLLM or LM Studio. Nothing leaves your computer, unless you also choose a company's model for the chat.

Which model depends on your query engine:

| Query engine | Model | Memory | Right SQL for 48 questions about a shop |
| --- | --- | --- | --- |
| DuckDB, as in a puddle or a pond | [PrismSQL-DuckDB](https://huggingface.co/flintglass/Gemma-4-E4B-PrismSQL-DuckDB-GGUF), a small model tuned for DuckDB | 6 GB | 37 |
| Another, such as Trino | `qwen3.5:9b` | 8 GB | 32, on DuckDB |

With Ollama and DuckDB:

```bash
ollama pull hf.co/flintglass/Gemma-4-E4B-PrismSQL-DuckDB-GGUF:Q4_K_M
```

About one answer in four is wrong, most of them without an error, so read a query before you trust its number. The small model also writes the drafts. Its descriptions are good. The metrics that it suggests work, but often need a better name. Without a graphics card an answer takes from half a minute to a few minutes.

Ollama often reads only about 4,000 tokens at a time, which is too little for a lakehouse with many columns. Start it with `OLLAMA_CONTEXT_LENGTH=16000`, or set the context length in its app.

If the lakehouse runs in containers on Linux, Ollama must also listen to them, not only to its own computer. Start it with `OLLAMA_HOST=0.0.0.0`, and let your firewall keep others out. Docker Desktop and Colima on a Mac need nothing extra.

### From OpenAI or Anthropic

You need a key from the provider, and it charges you for each question. Your table names, descriptions and SQL go to that company: [What the model sees](#what-the-model-sees) has the full list.

A key is a project secret. It does not go in `phlo.yaml`. Which one you save depends on what the company's model does:

| The company's model does | Save its key as |
| --- | --- |
| Everything, or only SQL and drafts | `PHLO_ASSISTANT_KEY` |
| Only the chat, beside a model of your own | `PHLO_ASSISTANT_CHAT_KEY` |

```bash
uv run phlo secrets set PHLO_ASSISTANT_CHAT_KEY
```

You can also save it on the **Passwords and keys** page. Phlo sends each key only to the provider that it is for. If a server of your own asks for a key, that is `PHLO_ASSISTANT_KEY`.

## 2. Turn it on

Open **Settings** in Observatory and choose **Ask phlo and drafts**. Turn on **Let people ask and draft**, choose who writes SQL and drafts, type the address and the model's name, and save. For a chat, also choose who answers there. Phlo then asks each model one short question and shows whether it answered. **Try it now** asks again.

The same in a terminal, for a model of your own and no chat:

```bash
uv run phlo settings set assistant.enabled=true \
  assistant.address=http://localhost:11434/v1 \
  assistant.model=hf.co/flintglass/Gemma-4-E4B-PrismSQL-DuckDB-GGUF:Q4_K_M
```

Or in `phlo.yaml`, here with a chat too:

```yaml
assistant:
  enabled: true
  provider: own
  address: http://localhost:11434/v1
  model: hf.co/flintglass/Gemma-4-E4B-PrismSQL-DuckDB-GGUF:Q4_K_M
  chat_provider: anthropic
  chat_model: claude-haiku-5-5
```

When the chat needs a query, your own model writes it. The chat's model sees that query, but never its result.

To have one company's model do everything, name it as `provider`. There is no `address` then:

```yaml
assistant:
  enabled: true
  provider: anthropic
  model: claude-haiku-5-5
```

Phlo reads these settings again for each question, so nothing has to restart. After you save a new key, the API restarts once.

[All settings](../reference/configuration.md#assistant) are in the reference.

## 3. Ask

- **On the Query page**, type in the line above the SQL, such as "revenue per city, highest first". The SQL changes in place, and the lines that are new are marked. Read it, then run it, or choose **Undo**.
- **On a table's page**, open **Columns** and choose **Draft descriptions**. Accept, change or skip each one, then save them together. "Not sure" marks what to check first.
- **In the chat**, if you chose a model for it, press `Ctrl+J` (`⌘J` on a Mac). It knows which page you have open. Under an answer you see what it looked up.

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
| Texts that an [`ai_` function](ask-a-model-in-sql.md) asks about | A model on this computer or its own network gets them. A hosted model, or one at an address on the internet, does only with `send_texts` |
| The error of a failed run or query | Only with `show_errors`. An error can hold a value from a row |
| The last lines of a failed run's log | Only with `show_logs`. Without `show_errors` they stop before the error, and warnings are left out |

An administrator sees every question, who asked it and the exact text that was sent, under **Settings**, **Ask phlo and drafts**, **See what people asked**. Phlo deletes the text after `keep_days`, and looks for old texts every hour. When you turn `show_rows`, `show_errors` or `show_logs` off, answers that used them are no longer sent with the next question of a chat.

## Limit what it costs

`monthly_limit` is the most tokens a month, for everybody together. A token is about three quarters of a word. When the limit is reached, Ask phlo says so and starts again on the 1st.

Phlo counts tokens and not money, because prices differ and change. Your provider's own page has the bill.

## If it does not work

| It says | Do this |
| --- | --- |
| Nothing answers at that address | Check that the server runs. In containers on Linux, see [On your own computer](#on-your-own-computer) |
| The model's server does not have that model | Check the name with `ollama list`, or at your provider |
| The model's server did not accept the key | Save its key again: `PHLO_ASSISTANT_KEY`, or `PHLO_ASSISTANT_CHAT_KEY` for the chat |
| The question is longer than the context size | Raise Ollama's `OLLAMA_CONTEXT_LENGTH`, as in [On your own computer](#on-your-own-computer) |
| The model's answer could not be read | Use a larger model |
| There is no **Ask phlo** button | The chat needs a hosted model. Choose who answers in the chat, in **Settings** |

A package can add another provider: see [Write a plugin](write-a-plugin.md) and `get_model_providers` in the [plugin API](../reference/plugin-api.md).
