# Change a model from Observatory

A model is a SQL query that phlo keeps as a table. In Observatory you can change one, see what the change does to your tables, and put it live. You need no terminal and no editor. One button undoes it.

A change can hold several models. phlo then tries them together and puts them live together.

This works for models written for dbt and for phlo-transform. The files stay yours: Observatory writes the same files that you edit by hand.

## Before you start

- A project whose models have run at least once.
- Observatory open (`phlo services start`). A [puddle](run-a-puddle-or-pond.md#add-observatory-to-a-puddle) can have it too.
- The helper on the computer that runs phlo. It starts with the services. `phlo helper status` says whether it runs, and `phlo helper start` starts it.

## 1. Change the SQL

1. Open **Models** and pick one. Beside its SQL you see what it is built from and what is built from it.
2. Edit the SQL. The marks beside the lines show what you changed. Nothing is live yet.

If a file can only be changed in your own editor, the page says why.

## 2. Try it

Choose **Try it**. phlo builds the changed model, and every model that depends on it, on a private copy of your tables. The live tables stay as they are.

Then you see each table with its rows before and after, and how many were added, removed or changed. Pick a table to see the rows themselves.

If a model fails, the page says why. Sometimes the SQL names a column that does not exist, but there is a column with a similar name. Then the page shows the corrected line. Choose **Use this fix** to accept it. phlo then tries the change again.

[Try a model change](try-a-model-change.md) explains how phlo knows which row is which, and what a try leaves out.

## 3. Add more models, or leave one out

This step is optional. Use it when models belong together, for example when a new model reads another new one.

- **To add a model**, choose **Add a model** in the change. You can change an existing model, write a new one as a query, or pick one that phlo [suggests](ask-flo.md#suggestions-wait-for-you). A change holds up to 20 models.
- **To leave a model out**, open it and choose **Leave it out**. It moves to **Left out**, with its SQL. phlo does not try it or put it live.
- **To put it back**, open it under **Left out** and choose **Put it in**.

If one model fails, you can also choose **Put 2 live without it** (the number depends on your change). phlo leaves out the model that fails.

## 4. Ask for a review

This step is optional, unless you [require it](#require-a-review).

Choose **Ask for a review**. The change is then under **Changes**, where others can read it, try it, write a comment, approve it or send it back. If the SQL changes after an approval, it needs a new one.

## 5. Put it live

Choose **Put it live**. With several models, the button says how many, such as **Put 3 live**. The page first shows what will go live. For each table, you see how many rows it has now and how many it will have. Choose the button again to continue, or **Not yet** to go back. Then phlo:

1. checks that no file changed since you started,
2. checks that the project still loads with the change in it,
3. writes the files,
4. builds the changed models and the models that depend on them. It builds each one only once.

The page then shows how long each step took and what you can do next. For example, you can query the new table, describe its columns or add a check.

The models that you left out are still there. For each one, you can choose **Start a change with it** to continue working on it, or **Delete it**.

Exports to other systems are not sent. They follow at their next run.

**If the build fails**, the files stay written and the page shows the error. Undo the change, or write a new one.

**Undo it** writes back what the files said before and builds the tables again. It refuses when one of the files changed again since then, because that newer work would be lost.

With several models, choose **Undo all 3** to undo everything. To undo only one model, choose **Undo** beside its table. The other models stay live.

## Make a table from a query

You can also start from a question:

1. Write the query on the **Query** page and run it. In a notebook, use a SQL cell.
2. Choose **Make it a table** and give it a name.
3. You get a change with a new model in it. Try it and put it live as above.

Undoing it removes the model's file. The table itself stays until you delete it.

Only queries on the project's own query engine can become a table.

## Do the same in a terminal

```bash
uv run phlo change list
uv run phlo change show orders_clean-1
uv run phlo try run --change orders_clean-1
uv run phlo change live orders_clean-1
uv run phlo change undo orders_clean-1
uv run phlo change undo orders_clean-1 --model daily_revenue
```

The last command undoes one model of the change and leaves the others live.

`--no-build` writes the files and leaves the tables for the next run. An assistant that is [connected through MCP](connect-tools.md) can write a change, try it and ask for a review. It cannot approve one or put it live.

## Require a review

Add this to `phlo.yaml`:

```yaml
changes:
  review: required   # someone else has to approve a change first
  commit: true       # commit the files to git when they go live
```

Both are off by default. `review: required` needs [sign-in](secure-the-stack.md), because without it phlo cannot tell one person from another, and anyone can approve. The review rule also applies to [publishing a table](govern-a-data-product.md#when-someone-else-has-to-approve).

With `commit: true`, phlo commits only the files of the change, on the branch that is checked out. It does not push.

## Who may do what

In local development you may do all of it. If you [decide yourself who may do what](secure-the-stack.md#decide-who-may-do-what), people need these permissions:

| To | A person needs |
| --- | --- |
| Write and discuss a change | `object.write` |
| Try a change | `asset.execute` |
| See the rows a try changed | `table.query` |
| Approve a change, put it live or undo it | `asset.manage` |
| Publish a table or a data product | `asset.manage` |

A try runs the changed SQL with the rights of your pipelines, so it can read every table and every file they can. Of the [roles that phlo sets up](../reference/auth-and-access.md#the-roles-to-start-with), administrators and developers may try a change. An analyst can write one and ask for a review, and a developer tries it.

## Where changes are kept

A change that is not live is in `.phlo/state/changes`, not in your models' folder. What went live is in `.phlo/changes`. `phlo backup` keeps both. Your model files belong in git, as before.

[ADR 0147](../architecture/decisions/0147-change-a-model-from-a-page.md) and [ADR 0220](../architecture/decisions/0220-a-change-holds-several-models.md) explain the design.
