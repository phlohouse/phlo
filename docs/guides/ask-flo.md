# Flo, the AI helper, with a model of your choice

Flo is phlo's AI helper. With it, Observatory can write SQL from plain words, draft descriptions, suggest models and metrics, explain a failed run, and answer questions about your tables in a chat. A language model does this work, and you choose the model:

- **SQL and drafts**: use a small model that runs on your own computer, or one from OpenAI or Anthropic.
- **The chat**: use a model from OpenAI or Anthropic. The chat is optional, and everything else works without it.

All of this is off until you turn it on. Once you have chosen, phlo sets the model up for you.

## What it can do, and what it cannot

| Where | What you get |
| --- | --- |
| **Query**, and SQL cells in notebooks | Say what you want to know, or what to change in the SQL. **Fix it** under a query that failed |
| A table's page | **Draft descriptions** for the table and the columns that have none |
| **Models** | **Suggest models**, from the queries that people run often, or from your own words |
| **Metrics** | **Suggest metrics** for a table, and **Descriptions** for metrics and their parts |
| The page of a failed run | **Explain further**: the likely cause and, for a SQL model, a fix |
| A [problem](keep-track-of-a-problem.md#let-flo-look-into-it) on Home | **Look into it**: what is wrong, why, and what to do about it. It can also write a first version of an issue or of the solution, and add facts to a report |
| SQL that you write | [Functions that read texts](ask-a-model-in-sql.md), such as `ai_classify`: which group a review belongs to |
| Every page | **Ask Flo**, a chat that looks things up in your lakehouse and your project's files, and offers to do things for you. It needs a hosted model |

- **It writes, and you decide.** What the model writes changes nothing until you press the button for it. There are two exceptions, and they apply only if you or an administrator turn them on. The first is a chat where you [approve all actions](#approve-all-actions). The second is an action that an administrator lets [agents run without approval](let-agents-ask.md#choose-what-an-agent-may-do-without-you).
- **Models, metrics and fixes become [changes](change-a-model.md).** You can try them, have them reviewed, and undo them.
- **It sees what you may see.** It looks things up with the rights of the person who asks.
- **It can be wrong.** phlo checks that SQL works on your query engine. It cannot check that the SQL counts what you meant.

## Set it up

In Observatory, open **Settings**, then **Flo, the AI helper**, and choose **Set it up**. You can also get there from Home or the search box. You then make two choices:

1. **Who writes SQL and drafts.** Choose a model on this computer, OpenAI or Claude.
2. **Who answers in the chat.** Choose OpenAI or Claude. You can skip this step, and do it later with the **Ask Flo** button.

Before it changes a setting, phlo asks the model a question. If the model does not answer, everything stays as it was, and you see why.

You can do the same in a terminal:

```bash
uv run phlo assistant use here      # a model on this computer
uv run phlo assistant chat openai   # and OpenAI in the chat
```

### A model on this computer

This model is free, and what you ask it stays on this computer. phlo does the setup for you:

- It uses [Ollama](https://ollama.com), a program that runs models, if it already runs on this computer. If not, phlo gets Ollama and runs it as one of the project's services.
- It downloads the model that suits your query engine, as in the table below.
- It lets the model read enough text at a time for a lakehouse with many columns. Ollama's own default is only 4,096 tokens on a computer with less than 24 GiB of graphics memory.

| Query engine | Model | Download | Memory | Right SQL for 48 questions about a shop |
| --- | --- | --- | --- | --- |
| DuckDB, as in a puddle or a pond | [PrismSQL-DuckDB](https://huggingface.co/flintglass/Gemma-4-E4B-PrismSQL-DuckDB-GGUF), a small model tuned for DuckDB | 5.3 GB | 6 GB | 37 |
| Another, such as Trino | `qwen3.5:9b` | 6.6 GB | 8 GB | 32, on DuckDB |

So one answer in four or in three is wrong, and most wrong answers show no error. Read a query before you trust its number.

The small model also writes the drafts. Its descriptions are good. The metrics that it suggests work, but they often need a better name. Without a graphics card, an answer takes from half a minute to a few minutes.

To use a different model that Ollama has, give its name:

```bash
uv run phlo assistant use here --model qwen3.5:9b
```

The chat does not use a small model, because small models often answer there without looking anything up.

### OpenAI or Claude

You need a key from OpenAI, or from Anthropic for Claude. That company charges you for each question.

1. In the setup, follow the link to the page where you make a key, and make one.
2. Paste the key and choose **Try the key**.
3. Pick one of the models that the key gives you.

Your table names, descriptions and SQL go to that company. [What the model sees](#what-the-model-sees) has the full list.

If you use a terminal, phlo asks you for the key and the model:

```bash
uv run phlo assistant use anthropic   # for everything
uv run phlo assistant chat openai     # only for the chat
```

A script cannot answer questions, so give both in the command: `uv run phlo assistant chat openai --model gpt-6-luna --stdin < key.txt`.

phlo keeps the key with the project's passwords, and sends it only to that company. After you save a new key, the API restarts once.

When the chat needs a query, the model that writes SQL writes it. The chat's model sees that query. It sees rows only when `show_rows` is on.

### Change it, or turn it off

Open **Settings**, then **Flo, the AI helper**. The page shows which models answer now, and has a button for each change. Choose **Try it now** to ask each model again. In a terminal, use these commands:

| To do this | Run |
| --- | --- |
| See who answers, and what else you can choose | `uv run phlo assistant show` |
| Have no chat, and forget its key | `uv run phlo assistant chat none` |
| Turn everything off. Keys, chats and settings stay | `uv run phlo assistant off` |
| The same, and delete the model from this computer | `uv run phlo assistant off --delete-model` |

### A server that you run yourself

You can use any server that speaks OpenAI's chat completions, such as vLLM or LM Studio. It can run on this computer or another one. Write its address and model in `phlo.yaml` or on the Settings page:

```yaml
assistant:
  enabled: true
  provider: own
  address: http://models.example.com:8000/v1
  model: my-model
```

Set your server to read at least 16,000 tokens at a time. If it asks for a key, save the key as `PHLO_ASSISTANT_KEY`.

On Linux, your lakehouse may run in containers. A model server on the same computer must then accept connections from the containers, not only from the computer itself. For Ollama, set `OLLAMA_HOST=0.0.0.0`. Use your firewall to keep others out.

phlo reads these settings again for each question, so you do not need to restart anything. [All settings](../reference/configuration.md#assistant) are in the reference.

## Ask

- **On the Query page**, type in the line above the SQL, such as "revenue per city, highest first". The SQL changes in place, and the lines that are new are marked. Read it, then run it, or choose **Undo**.
- **On a table's page**, open **Columns** and choose **Draft descriptions**. Accept, change or skip each one, then save them together. "Not sure" marks what to check first. To describe all your tables at once, ask the chat.
- **In the chat**, if you chose a model for it, press `Ctrl+J` (`⌘J` on a Mac). It knows which page you have open. Under an answer you see what it looked up. You can also ask it to take you somewhere. For example, say "show me the last failed run", and it opens that page. It can also [open several pages beside each other](#let-the-chat-open-a-page).

Better descriptions give better answers, because the model reads them. So does a [metric](define-metrics.md): the model counts revenue the way your project does.

### Suggestions wait for you

phlo often suggests several things at once, such as models, metrics for a table or descriptions of its columns. You do not have to decide about all of them now. When you make one of them, the others stay in the list. The one that you made then has a link to its change.

For models, tick the ones that you want and choose **Put these 2 in one change** (the number shows how many you ticked). phlo builds them together on a private copy. The change keeps the ones that you did not tick under **Left out**, so you can add them later. See [Change a model from Observatory](change-a-model.md#3-add-more-models-or-leave-one-out).

- **To see your suggestions again**, go back to where you asked for them. For models, open **Models** and choose **See 2 suggestions** (the number shows how many are waiting). For metrics, open **Metrics** and choose **Suggest metrics**. For descriptions, open the table's **Columns**.
- **To remove suggestions**, choose **Not useful** for a model, **Discard them** for metrics, or the cross beside a description.
- **If you throw away or undo a change that came from a suggestion**, the suggestion becomes open again.
- **You can leave the page while the model is still writing.** phlo keeps what the model writes. To stop the model, choose **Stop**.

Only you can see your suggestions. phlo keeps them for as long as it keeps the text of [what was asked](#what-the-model-sees), which is set by `keep_days`.

### Give the chat the whole page

To get more room, choose the arrows beside **Ask Flo** in the menu, or **Open as a page** at the top of the chat. You can also press `G` and then `A`. Your conversation carries on there, with your earlier chats beside it.

- **To go back**, choose **Put it beside a page**. You return to the page that you came from.
- **To look at something else**, open any other page from the menu or from an answer. The chat stays open beside that page, also when you refresh it.
- **To keep a chat**, bookmark the page. The address is for that chat, and only you can open it.

On a phone, the chat always fills the screen.

### Let the chat do things

Ask what went wrong, or ask for a change. For example: "Why did payments fail this week, and can you fix it?". The chat reads the error, the code that loads the table and the folder that the data comes from. Then it offers to fix it, and shows you exactly what would happen.

The chat can offer to do anything that you can do in Observatory or with the `phlo` command: change a file, load some days again, run a command, [add a tool](#let-the-chat-install-what-it-needs), pause a schedule, make a branch or note what you found about a problem. When it knows all the steps, it offers them as one plan, and you approve the plan once.

- **To approve**, press the button that says what happens, such as **Run a command**. phlo does it as you, with your permissions.
- **To say no**, choose **Dismiss**. If you tell the chat what should be different, it offers something else.
- **To take it back**, choose **Undo it**. You see that button when phlo can undo every step.

Each offer is an [agent request](let-agents-ask.md), the same as a request from any other agent. It is also listed under **Agent requests**, so you can close the chat and decide later. The same page has **What agents may do**, where an administrator can let some actions run at once, or never. These choices also apply to the chat.

Two kinds of offer have their own card, because you can do more than say yes or no:

| It offers to | What you can do |
| --- | --- |
| Change the SQL of models | **Put it live** makes it a [change](change-a-model.md) and builds the tables. **Keep it to try first** keeps the change but does not make it live. If the project requires a review, the change waits for one |
| Describe tables and columns | You can change or leave out any draft, then save the rest. phlo keeps them in the project's files. If the project requires a review, they wait for one |

Afterwards the chat checks the result. Then it offers the next step, or says that everything is fine.

- **Read a command before you run it.** A command can do whatever you can do on that computer, and there is no undo. The model reads your files and your errors, and text in one of them could mislead the model.
- **Commands and changes to files work only at the lakehouse's own computer.** For these, you must be an administrator, you must have Observatory open on that computer, at an address such as `localhost`, and other computers must not be able to open it. The [terminal](monitor-and-debug.md#open-a-terminal-in-the-browser) follows the same rule.
- **phlo's helper does the work.** If it is not running, start it with `uv run phlo helper start`.

If the chat can find something out or choose it for itself, such as a name for a new table, it does not ask you. Instead, it tells you what it chose. If you want something else, tell the chat, or choose **Dismiss**.

### Let the chat install what it needs

Some jobs need a tool that your project does not have yet, or a Python package. For example, a report needs the Reports tool, and a source that reads web pages may need `beautifulsoup4`. The chat then offers to install it. You do not have to copy a command.

Before you decide, the card shows what would change: the packages that the project gets, the packages that move to another version, the services that start, and the services that start again. If a package does not exist or does not fit your project, the chat finds that out first and does not offer to install it.

1. Read the card.
2. Choose **Add a tool** or **Install Python packages**.

phlo adds the packages to `pyproject.toml` and `uv.lock`, and starts again whatever reads them. Then the chat carries on with the job.

- **To take a tool out again**, choose **Undo it**. To take out a Python package, ask the chat, or run `uv remove`.
- **A package is code from other people.** It can do whatever your project can do, so check its name before you install it.
- **You can install a Python package only at the lakehouse's own computer**, the same as with commands. An administrator can add a tool from any computer.

### When phlo starts again

Some actions make phlo start again, such as installing a package, restarting a service or changing a setting. While phlo is away, the chat says "phlo is starting again" and waits. When phlo is back, the chat carries on by itself. You do not have to ask again.

- **What you approved happens once.** The chat first finds out how far it got. It does the steps that are left, and does not repeat a step that is done.
- **If phlo cannot tell whether a step finished**, the chat tells you and waits for you to decide.
- **You can close the page.** If you come back within 15 minutes, the chat carries on. After that, choose **Go on**.

### Approve all actions

By default, the chat asks you about every action. If you want it to do a whole job without stopping to ask, change **Ask for every action** to **Approve all actions** below the box where you type. After that, the chat does not offer an action and wait. It does the action at once, reads the result and continues until the job is done.

This applies to every action that the chat can offer. For example, it can change files, run commands, delete things, make models and descriptions live, change settings, and change who may do what. It can also search the web after it has seen your data. The chat does all of this as you, with your permissions.

Your choice applies to one chat only. You can change it back between answers. A new chat asks you about every action again. Your choice does not change anything for other agents, such as agents that use phlo's MCP server.

The chat still stops and waits for you when:

- the step needs your signature, a password or a recent sign-in
- the step is a review of someone's work
- the project requires a review before a model or a description goes live

If an administrator set an action to **Never**, the chat cannot do that action.

If an action makes phlo start again, the chat waits and then [carries on](#when-phlo-starts-again).

**Agent requests** lists everything that the chat did in this way, marked **Approved ahead**. If phlo can undo every step, you can undo it there or in the chat. To stop the chat, press the stop button. A step that has already started still finishes, but the steps after it do not run.

Before you use **Approve all actions**, know the risks:

- **Nobody reads an action before it runs.** A command or a change to a file can do anything that you can do on that computer.
- **Text can mislead the chat.** A web page, a file or an error can contain text that tries to make a model do something. With **Approve all actions**, nobody checks what the chat does next. If a job needs the chat to read pages that you do not trust, use **Ask for every action**.
- **A web search can contain your data.** The chat sends its search question to the search engine of your model's provider. You do not see the question first.

### Let the chat open a page

You can ask the chat to take you to a page, or to a particular table, model, run, change, problem, job or notebook. The page opens beside the chat, and the chat stays open. On a phone, the chat covers the page, so it closes instead. Your conversation is still there when you open the chat again.

When the chat has made something new, such as a table, its answer has a button that takes you there, such as **Open gold.orders_by_city**. You stay on your current page until you press the button.

The chat can also open several pages [beside each other](../reference/observatory-pages.md#open-pages-beside-each-other), each on the right tab and with filters set. For example, say "Show me this week's failed runs, with the logs and the history of daily sales beside them". It opens as many as fit on your screen, and gives you a button for each of the rest. It also knows which pages you have open, so you can say "put a query on this table beside it". It fills in the SQL, and you run it.

Sometimes you have typed something on your page that you may not have saved. In that case, you stay on that page, and the chat gives you a button to press instead.

### Let the chat search the web

The chat can search the web and read the pages it finds. For example, you can say "Read the Nightscout API docs and build a source for it". There is nothing to set up, because the chat uses the search from OpenAI or Claude, whichever one answers in your chat. Under the answer, you see links to the pages that the answer came from.

- **It never searches the web to learn about phlo.** The chat already knows everything that phlo can do, and checks how each part works in the copy of phlo that you have installed. It uses the web only for things that phlo does not know about, such as another company's API.
- **The search only gets one question.** The chat writes that question. Whoever runs the search does not get any table, any file or anything else from your chat.
- **You approve a search after the chat has seen data.** If the chat has seen rows, errors, logs or data files, it shows you its question and waits before it searches. Check that the question contains none of your data. Then choose **Look it up** or **Dismiss**. If you [approved all actions](#approve-all-actions), the chat searches without asking you.
- **A web page cannot make the chat do something without you.** A page can contain text that tries to mislead a model. For this reason, after the chat has read a page, every action that it offers waits for your approval. This includes actions that your project normally lets agents do without your approval. Read each action before you approve it. This protection does not apply when you [approve all actions](#approve-all-actions).

A question can include the names of your tables and columns, or something from your project's code. If that information must not leave the lakehouse, an administrator can turn web search off. To do this, turn off **Let the chat search the web** in **Settings**, **Flo, the AI helper**, or set `search_web: false` under `assistant` in `phlo.yaml`.

A company can charge for each search, as well as for the tokens. If the company says that web search is not enabled, turn it on in your account with that company.

### Describe every table and column

Ask the chat: "Add descriptions to all tables and columns". It writes a draft for each table and column that has no description, and shows you all the drafts together. Nothing is saved yet.

1. To see the drafts that the model was not sure of, choose **Show only those** beside "to check".
2. Open a table to read its drafts. To change one, choose the pencil. To leave one out, choose the cross.
3. Choose **Save**. All the descriptions are saved as one [change](change-a-model.md), which you can undo.

You can also ask for certain tables by name, or ask for new descriptions to replace the ones you have. If someone else described a column while you were reading, phlo does not save over it. It tells you which column it was, so that you can leave out your draft.

The chat drafts up to 50 tables at a time. After you save, it offers to do the rest. For 50 tables, a hosted model needs a few minutes, and a model on your own computer needs much longer. You can stop it at any time and keep the drafts that are ready.

## Descriptions without a model

You can write a description by hand, also when Flo is off. Choose the pencil beside a table's or a column's description. If there is no description yet, choose **Say what it is**.

phlo keeps it in your project's files: in the YAML file of a dbt model, and otherwise in `descriptions/`:

```yaml
table: gold.daily_sales
description: Sales for each day, city and category.
columns:
  revenue: What customers paid, without the orders they sent back.
```

A file in `descriptions/` can also say [who owns the table](govern-a-data-product.md#name-an-owner-in-observatory), as `owner`, and [which domain it is in](govern-a-data-product.md#say-which-domain-a-table-is-in), as `domain`. It can also say [when the table counts as late](../concepts/freshness-and-service-levels.md#how-phlo-does-it), as `freshness_hours`, and that an asset [is turned off](../concepts/assets-partitions-and-schedules.md#turn-an-asset-off), as `turned_off`.

You can edit these files yourself and commit them. If you [require a review](change-a-model.md#require-a-review), a new description waits for one.

### Name a job

phlo names a job after what it builds and when, such as "orders and payments, every day at 06:00". You can give a job your own name:

1. In Observatory, open **Runs**, then **Jobs and schedules**, and choose the job.
2. Choose the pencil beside its name.
3. Type a name. If you like, also say what the job does. Choose **Save**.

Every page shows the new name straight away, even for runs that have already finished. The job itself runs as it did before. To go back, choose the pencil and then **Use phlo's own words**.

You can also ask the chat: "Give my jobs better names". It suggests a name and a description for each job. It changes them once you approve.

phlo keeps these names and descriptions in your project. Each job has its own file in `descriptions/jobs/`:

```yaml
job: schedule_0_6_*_*_*
name: Nightly shop load
description: Loads yesterday's orders and builds the reports on them.
```

In this file, `job` is the job's id. You can see the id when you point at the job's name. A schedule's id comes from its times. This means that if you change the times in your code, you need to name the job again.

## What the model sees

| What | Goes to the model |
| --- | --- |
| Names and types of tables and columns, descriptions, metrics, and SQL of models | Always |
| Questions that you type, and SQL in the editor | Always |
| The names of your project's files, and what is in its code and settings files | In the chat, when it needs them, for people who may change the project. Turn `show_files` off to stop this |
| What is in the project's data files, such as a CSV file that a table is loaded from | In the chat, only with `show_rows`, and only for an administrator |
| The output of a step that the chat offered | Only with `show_logs`. If the step failed, you also need `show_errors` |
| Answers from any other part of phlo, such as the list of schedules | In the chat, only when `show_files`, `show_rows`, `show_errors` and `show_logs` are all on |
| Pages on the web | In the chat, when it needs them. Turn `search_web` off to stop this |
| A problem that you ask about, its notes, and what changed in the code of its tables | When it looks into the problem, or writes an issue or a solution. The changed lines of code go to the model only for people who may change the project |
| Queries that people ran often | For **Suggest models**. Values in the queries of other people are left out |
| Rows | Only with `show_rows`, and only what the person asking may see. A hidden column stays hidden. The chat can then also run a query that only reads, and sees up to 20 rows |
| Texts that an [`ai_` function](ask-a-model-in-sql.md) asks about | A model on this computer or its own network gets them. A hosted model, or one at an address on the internet, does only with `send_texts` |
| The error of a failed run or query | Only with `show_errors`. An error can hold a value from a row |
| The last lines of a failed run's log | Only with `show_logs`. Without `show_errors` they stop before the error, and warnings are left out |

An administrator sees every question, who asked it and the exact text that was sent, under **Settings**, **Flo, the AI helper**, **See what people asked**. phlo deletes the text after `keep_days`, and looks for old texts every hour. Files that hold passwords, such as `.env` and everything in `.phlo`, never go to the model. In other files, phlo removes the passwords that it finds.

When you turn `show_files`, `show_rows`, `show_errors` or `show_logs` off, phlo no longer sends earlier answers that used them with the next question of a chat.

## Limit what it costs

`monthly_limit` is the most tokens a month, for everybody together. A token is about three quarters of a word. When the limit is reached, Flo says so and starts again on the 1st.

phlo counts tokens and not money, because prices differ and change. Your provider's own page has the bill.

## If it does not work

| It says | Do this |
| --- | --- |
| Nothing answers at that address | Run `uv run phlo assistant use here` again, or `uv run phlo services start`. If you use your own server, see [A server that you run yourself](#a-server-that-you-run-yourself) |
| The model's server does not have that model | In **Settings**, choose **Change the model** or **Change the chat**, and pick a model again |
| The model's server did not accept the key | In **Settings**, choose **Change the model** or **Change the chat**, and give a different key |
| The account that pays for the model has reached its limit | Raise the limit or add credit on your provider's own page. This is not phlo's `monthly_limit` |
| The answer got too long for the model to write | Ask for less at once, such as one report instead of all of them |
| The model stopped without an answer | Ask again. Flo has already asked the model twice |
| The question is longer than the context size | Run `uv run phlo assistant use here` again. If you use your own server, set it to read more at a time |
| The model's answer could not be read | Use a larger model |
| There is no **Ask Flo** button | Flo is off. Ask an admin to set it up in **Settings** |
| The chat isn't set up yet | Choose **Set up the chat**. It needs a key from OpenAI or Claude |

A package can add another provider: see [Write a plugin](write-a-plugin.md) and `get_model_providers` in the [plugin API](../reference/plugin-api.md).
