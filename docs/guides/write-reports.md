# Write a report

A report is a page of text, charts and tables that updates after your tables load. You write it once, in Markdown and SQL, and choose who can open it. The people who read it need no access to the tables, and no knowledge of SQL.

Use a report to tell people something. To let them explore data themselves, use a [dashboard tool](expose-data.md) instead. To answer a question for yourself, use a [notebook](use-notebooks.md).

## 1. Add reports to your project

In a project that already runs [Observatory](set-up-observatory-locally.md):

```bash
uv run phlo services add reports
```

Observatory now has **Reports**, under **Data**.

## 2. Write one

The quickest way is to start from a query:

1. Open **Query** and run a query on a table of yours.
2. Choose **Make a report** below the answer. The new report holds your query and a table of its rows. Beside the text is a preview of the page.
3. Change the text. For example, add a chart:

   ````markdown
   ```report
   title: Sales by day
   queries:
     days: |
       SELECT sold_on, sum(revenue) AS revenue
       FROM marts.daily_sales
       GROUP BY 1 ORDER BY 1
     total: SELECT sum(revenue) AS revenue FROM marts.daily_sales
   charts:
     daily: {query: days, type: line, x: sold_on, y: revenue}
   ```

   # We sold for {{ value:total.revenue | ,.0f }}

   {{ chart:daily }}

   {{ table:days }}
   ````

4. Choose **Preview** to see your changes, or press Ctrl+Enter (⌘+Enter on a Mac).
5. Choose **Save**.

The first build takes a few seconds. After that, phlo builds the report again about a minute after one of its tables loads.

**How to write one**, at the top of the editor, lists everything you can put in a report. You can also ask [Flo, the AI helper](ask-flo.md) or [another agent](let-agents-ask.md) to write it.

## 3. Share it

Only you and administrators can open a new report. To let others in, open it and choose **Share**:

| Setting | What it does |
| --- | --- |
| **Who it is for** | People, by name or email address, and roles. They can read the report. Choose **Can change it** for someone who should also edit the text. |
| **When it is updated** | Each time its tables load, or at a time that you choose |
| **Where it goes** | phlo also sends a copy of each build to the places you pick. Add places under [`exports.destinations`](export-files.md#5-describe-the-destinations) in `phlo.yaml`. |
| **Make a PDF of each build too** | The PDF is sent with the page |

Readers see what the person who saved the report last can see. If you let somebody change your report, that can be them. If a [rule](../reference/access-policies.md) hides a column from you, the report cannot show it to them. If you can see a column that they cannot, they will see it in your report. So check the page before you share it.

Anyone who can open a report can choose **PDF** to download it. **Details** shows its earlier builds.

## Keep reports in Git

A report is two files in your project:

- `domains/<domain>/reports/<name>.md` is the text.
- `domains/<domain>/reports/<name>.yml` says who it is for. A report that you never shared has none.

```yaml
readers: {users: [ana@example.com], roles: [sales]}
editors: {users: [bo@example.com]}
cron: "0 7 * * 1"
deliver_to: [client]
pdf: true
```

You can write both by hand. phlo then does not know whose access to use, so it builds the report as a person with no role: hidden columns stay hidden, and tables with limited access cannot be read. Open the report in Observatory and choose **Edit**, then **Save**, so that phlo builds it with your access. Only its author and administrators can do this.

Each report is also an asset, called `report_<name>`. To build one from a terminal, run `uv run phlo run report_<name>`.

## Who can do what

If you [decide yourself who may do what](secure-the-stack.md#decide-who-may-do-what), people need these permissions:

| To | A person needs |
| --- | --- |
| Open a report that was shared with them | To be signed in |
| Write reports | `object.write`, and `table.query` on the tables |
| Build one now | `asset.execute`, for a report that they can change |
| Set when one is built, or where it goes | `run.manage` |

## If something is wrong

| You see | Do this |
| --- | --- |
| **Its file has a mistake** in the list | Open the report. It says what is wrong. The last good build stays until you fix the file. |
| **The last build failed** | Follow the link to see why. Often, a column has been renamed. |
| **Its file was changed outside Observatory** | If you are its author or an administrator, choose **Edit**, read the text, and save it. |
| "PDF output needs Chrome, Chromium or Edge" | On a puddle, or a pond without containers, phlo prints with a browser on that computer. Install one of these. |

To hide the page from everybody, turn off **Reports** in **Settings**.
