# Pages of Observatory

What each page of Observatory is for, in the order of the menu. **Search or do**, at the top, finds a page, a table, a saved query or a notebook, and opens [other tools](#open-a-tool). To open Observatory for the first time, see [Set up Observatory](../guides/set-up-observatory-locally.md).

Your role decides what you can do on a page. [The roles to start with](auth-and-access.md#the-roles-to-start-with) lists them. Some pages are there only when something installed can fill them. When you miss one, look for it on [Tools](../guides/add-a-tool.md).

## Home

What [needs someone](../guides/keep-track-of-a-problem.md) now: loads that failed, checks that fail, late tables and what people reported. Each problem is there once, with who is on it. Below it are things to do when you have a minute, such as making a first backup, and what will run in the next hour. **Write a query** opens Query, and **Add data** opens Sources.

**Running now** has what is running, how far it is and about how long is left.

**The last 24 hours**, at the top of the list, opens the rest:

- **Your metrics**: graphs of your [metrics](../guides/define-metrics.md), by day and split up. phlo picks some for you. With **Choose graphs**, you can [choose your own](../guides/define-metrics.md#choose-the-graphs-on-home) for everyone. phlo counts them once after a load and keeps the answer until the next one.
- **What was loaded**: the newest loads, with their rows and checks. A load with less than half the rows of the smallest earlier one, or one and a half times the largest, comes first.
- **Latest runs**, and how full the lakehouse's computer is. A wide screen shows these beside a problem too.

When memory or a disk runs short, that is a line under what needs someone.

[Monitor and debug](../guides/monitor-and-debug.md#7-look-in-the-browser) says how to go from a problem to its cause.

**Agent requests**, below Home in the menu, has what agents want to change. [Approve or reject it](../guides/let-agents-ask.md), undo it later, and choose what an agent may do without you.

## Data

| Page | What you do there |
| --- | --- |
| **Tables** | Find a table under its [domain](../guides/govern-a-data-product.md#say-which-domain-a-table-is-in), look at its rows, columns, checks and history, [say what it is](../guides/ask-flo.md#descriptions-without-a-model), [name its owner](../guides/govern-a-data-product.md#name-an-owner-in-observatory), [set when it is late](../concepts/freshness-and-service-levels.md#how-phlo-does-it), see [who can see it](access-policies.md), and [report a problem](../guides/keep-track-of-a-problem.md#report-a-problem) with it. [More](../guides/set-up-observatory-locally.md#find-a-table) |
| **Sources** | See where the data of each domain comes from. Add a source, [turn a CSV file into a table](../guides/set-up-observatory-locally.md#turn-a-file-into-a-table) when an installed package can load one, as phlo-dlt does, or [load Excel workbooks](../guides/load-excel-workbooks.md) |
| **Data products** | [Group tables](../guides/govern-a-data-product.md#group-tables-into-a-data-product) that belong together, with an owner and a purpose |
| **Reports** | Read, write and share [reports](../guides/write-reports.md). It is there once you add Reports |
| **Metrics** | Pick a number such as revenue, and what to split it by. [Make a metric](../guides/define-metrics.md#make-a-metric-in-observatory) there, or [in a file](../guides/define-metrics.md) |
| **Map** | See what a table is built from and what is built from it |
| **Connect** | Get the steps for Power BI, Tableau, DBeaver and [other tools](../guides/connect-tools.md) |
| **Catalogue** | Search what is known about every table, and write descriptions, owners and terms. It is there once you [add phlo-catalog](../guides/fill-a-data-catalogue.md) |

## Build

| Page | What you do there |
| --- | --- |
| **Query** | Ask questions in SQL, and [change tables](../guides/change-tables-with-sql.md), roles and settings. It is there when the project has a query engine that people can read with |
| **Notebooks** | Use SQL and Python side by side. It is there once you [add notebooks](../guides/use-notebooks.md) |
| **Models** | [Change a SQL model](../guides/change-a-model.md), try it on a private copy and put it live. It is there when a package such as phlo-transform or dbt keeps models in the project |
| **Changes** | See changes to models that are not live yet. Review one, or undo one that went live. Descriptions and metrics that you change in Observatory are here too, also in a project without models |
| **Terminal** | Type commands on the lakehouse's computer. It is off until you [turn it on](../guides/monitor-and-debug.md#open-a-terminal-in-the-browser) |

On **Query**:

- `DESCRIBE raw.orders`, `SHOW TABLES`, `SHOW SCHEMAS`, `SHOW COLUMNS FROM raw.orders` and `EXPLAIN SELECT ...` work on every engine, for the tables that you may see.
- The page shows the first 1,000 rows of an answer. **Download all rows** gets the rest too, up to 100,000 rows, 2 MB and two minutes.
- A saved query keeps the SQL as you typed it. The **...** menu renames it, saves a copy or deletes it.
- **Your queries** are the saved ones that only you see. Not even an administrator sees them in Observatory. **Workspace queries** are for everyone, and whoever may write in the project can change them. The **...** menu shares a query of yours, and you can take it back. Without sign-in everyone is the same user, so there is one list.
- **What was asked before** has the queries that finished. You see your own SQL there, and only who ran the others.
- A reload keeps your SQL in that browser tab, until you close the tab. The rows are not kept, so run it again.

**Branches** is there when your catalogue keeps branches, as Nessie does on a lake. On it you make a [branch](../guides/manage-catalog-branches-and-migrations.md) of all tables, compare it and merge it.

**Staging** opens from Branches, once you set up a second environment. It [brings tested code to production](staging-promotions.md), for teams that keep two copies of a project.

## Runs

| Page | What you do there |
| --- | --- |
| **All runs** | See each run, why it failed and its log. Failed runs are grouped by cause, and a load of many days is one line |
| **Checked first** | See the runs that are [checked before they go live](../concepts/write-audit-publish.md), and approve or reject one that waits. It is there when `wap.enabled` is on |
| **Jobs and schedules** | See what starts by itself and when, and which domain it is for. [Give a job a name](../guides/ask-flo.md#name-a-job) and say what it does. Start a job now, for a day that you choose, pause its schedule, or [turn it off](../concepts/assets-partitions-and-schedules.md#turn-an-asset-off). **Timeline** shows which jobs ran, or failed, at the same time |
| **Logs** | Read what every run and service printed, with the unusual lines first |

A number beside **Runs** in the menu says how many runs are going.

A load of many days has a page of its own. It shows each day, how many are done, about how long is left and why days failed. **Stop the load** stops all of it, and what is loaded stays. A stopped load shows the command that loads the rest.

**Run report** shows the [evidence](../guides/collect-evidence.md) that phlo kept about one run. Open it from the page of the run.

## Lakehouse

These pages are mostly for administrators.

| Page | What you do there |
| --- | --- |
| **Services** | See whether each program runs and how much memory it uses, and [stop, start or restart one](../guides/monitor-and-debug.md#start-stop-or-restart-a-service-from-the-browser) |
| **System health** | See how much memory, processor and disk the [lakehouse's computer](../guides/monitor-and-debug.md#see-whether-the-computer-runs-short) has left, and what uses it |
| **Tools** | [Add or remove a tool](../guides/add-a-tool.md) such as Superset |
| **Upgrades** | [Move to a newer phlo](../guides/upgrade-phlo.md), or to [another stack](../guides/move-between-stacks.md), and go back |
| **Backups** | [Make a backup](../guides/back-up-and-restore.md), check it, put it back, or make one every day |
| **Storage** | See what takes up space, and [tidy tables](../guides/maintain-a-table.md). On DuckLake you can also [keep the catalogue in MotherDuck](../guides/run-a-puddle-or-pond.md#keep-the-catalogue-in-motherduck) |
| **People and access** | [Give people roles](auth-and-access.md#change-who-may-do-what), make roles, and make tokens for programs. Pick a person to see what they can do |
| **Personal data** | See which columns [look like personal data](access-policies.md#find-personal-data) and are open to everyone. Hide each one, or say that it is not personal data |
| **Passwords and keys** | See how old each password is and what reads it, and [change it](../guides/manage-secrets.md). It says how to keep them in a vault when a package for one is installed, such as phlo-openbao |
| **Audit log** | See who changed what, and save the list as a CSV file. It is empty until you [turn it on](auth-and-access.md#record-who-did-what) |
| **Settings** | Change the settings that people change most. See [Configuration](configuration.md#change-a-setting) |

**What people asked** opens from Settings, under **Flo, the AI helper**. It has every question to the language model, who asked it and what the model was shown.

## Open pages beside each other

Look at a failed run next to its table, or keep a map open while you write a query. You can open as many pages as fit on your screen.

| To | Do this |
| --- | --- |
| Open a link beside this page | Hold `Alt` (`⌥` on a Mac) and click it. Hold `Shift` too to open it below |
| Open any page beside this one | Press `\`, or choose the button with two columns next to the search box, and pick the page |
| Choose where a page opens | Drag a link, or the bar at the top of a page, to an edge of another page |
| Give a page more room | Drag the line between two pages. Double-click it to make both the same size |
| Show one page alone, and go back | Choose **Show it alone** on its bar, or press `G` and then `F` |
| Go to another open page | Click it, or press `G` and then its number, counted from the left |
| Close a page | Choose **Close** on its bar, or press `G` and then `X` |

- The menu, the search box and Flo act on the page you used last. That page has a darker bar.
- Query, Notebooks, Terminal, Settings and Table files can each be open only once, so your work stays in one place. If one is already open, a link to it takes you there.
- If a page has changes that you have not saved, phlo asks before you close it.
- If the window gets too small, you see one page at a time, with the others as tabs above it. On a phone, pages do not open beside each other.
- Your pages are still there when you reload the browser tab. If you change the environment, only one page stays open.

## What you started

Start something that takes a while, and a bar at the bottom of every page says how far it is: a table that is updated, older days that are loaded, a job, a backup, a service that restarts, a tool, an upgrade or a move. You can go to other pages meanwhile. When it is over, the bar says how it ended until you close it. When nothing goes on, there is no bar.

| To | Do this |
| --- | --- |
| See its steps and its log | Press the arrow at the end of the bar |
| See all of it | Choose **Open its page**. The page has every step with its time, the state of each service, the log, and the other times that this was done |
| Stop it | Choose **Stop**. The question says what stays as it is. Some things cannot be stopped halfway, and then there is no button |
| Do it once more after it failed | Choose **Try again**. The bar says why it failed |
| Pick one, when several go on | Choose it in the bar |

- The bar has what people start. What a schedule starts is on **Home** and under **Runs**.
- You see what others started while it goes on, and only your own results.
- Backups, services, tools and upgrades are there for administrators only.
- An upgrade, a move and going back to a backup open their own page, because everything stops for them. The page says so when it cannot see the lakehouse for a moment, and then goes on by itself.
- phlo says how long a step mostly takes once it has done the same before.

## On every page

- **Ask Flo**, or `Ctrl+J` (`⌘J` on a Mac), opens a chat that can look things up in your lakehouse. It shows once you [choose a model](../guides/ask-flo.md). It stays open when you refresh the page. The arrows beside the button give it [the whole page](../guides/ask-flo.md#give-the-chat-the-whole-page).
- `Ctrl+K` (`⌘K` on a Mac) goes to a table, a page or an action.
- Your name, at the bottom of the menu, has your role. If you have several, [work in one of them](auth-and-access.md#work-in-one-role) there.
- **Drag the line** beside the menu, Flo, a list or a side panel to give it more or less room, or the line above the terminal. Double-click it for the usual size. With the keyboard, go to the line with `Tab`, move it with the arrow keys or all the way with `Home` and `End`, and press `Enter` for the usual size. Each page keeps its own sizes, in your browser.
- The menu at the top changes the [environment](../guides/set-up-observatory-locally.md#show-more-than-one-environment), if your project has more than one.

## Open a tool

Below the pages, the menu lists the tools of your lakehouse that have a web page of their own, such as ClickStack, Superset or Dagster. Click one to open it in a new tab. You can also find them in **Search or do**, under names such as **Open ClickStack**.

- Some tools also open beside the page that you are on. To do this, point at the tool and choose the button on the right, or hold Alt (Option on a Mac) while you click. ClickStack, Grafana, MinIO and Superset do not allow this, so they open only in a tab.
- A tool that is stopped or not working has a mark. Click it to see why, and to start it again.
- A tool may ask you to sign in. Under **Services**, or beside your page, Observatory says what to do first and links to the password that phlo made.
- On a puddle you can [open them by name](../guides/run-a-puddle-or-pond.md#open-it-by-name). If you opened Observatory by name, its links use the names too.
- Most tools work only on the computer that runs the lakehouse. If you use another computer, the menu tells you this. [Open it to other machines](../guides/secure-the-stack.md#open-it-to-other-machines) says how to change that.
