# Keep track of a problem

When a table is wrong, several people can each lose a morning on the same question. In Observatory, each problem has one place that shows who is looking at it, what they found and when it ended.

You need [Observatory](set-up-observatory-locally.md). It works on every stack.

## See what needs someone

**Home** lists every problem that someone has to deal with, under **Needs someone**:

| What it is | When it is over |
| --- | --- |
| A load that failed. If many tables fail for the same reason, that is one problem | When all of its tables have loaded |
| A check that fails but does not stop the load, so people see the wrong rows | When the check passes |
| A table that is [late](../concepts/freshness-and-service-levels.md) | When it has loaded |
| Something that a person [reported](#report-a-problem) | When a person says that it is solved |

phlo finds and closes the first three kinds by itself. Choose a problem to see what is known about it: the rows that fail, the latest loads, or what changed in the table's code in the week before.

## Take it

Under **Who's on it**, choose **I'll take it**. Your name then shows next to the problem on Home, so that nobody else starts work on it.

- To give it to somebody else, choose **Hand over**. They see it behind the bell at the top of the menu.
- To stop working on it, choose **Let go**.
- If the person who has it is away, choose **Take over**.

Write what you find under **Notes**. If the same thing goes wrong again, the new problem shows the notes from last time.

## Stop a mistake from travelling further

Tables that are built from a wrong table become wrong too. Choose **Pause what's built from it** to pause the schedules that build them. phlo shows you which schedules these are before you confirm.

The schedules start again by themselves when the problem is over. To start them earlier, choose **Start now**. A schedule that was already paused stays paused, and so does one that somebody pauses by hand in the meantime. If two problems need the same schedule paused, it stays paused until both are over.

## Check it again

After you correct the rows or change the check, choose **Check it again**. phlo then runs the check without loading any data. If it passes, the problem is over.

This works for checks written in SQL. Other checks run again with the next load.

## Report a problem

phlo cannot see everything. If a number looks wrong to you:

1. Open the table and choose **Report a problem**. If your project is [connected to GitHub or Jira](make-issues.md), the button is called **Report or ask**.
2. Say what is wrong. You can add what you saw, and what you expected instead.
3. Choose **Report it**.

Anyone who can read a table can do this. The report appears on Home. A line at the top of the table also says that somebody reported a problem with it, so that other people know. The people who look after the table see it behind the bell. If you [send alerts](send-alerts.md), phlo also sends an alert.

To close a report, open it and choose **It's solved**. Say what the problem was. The person who reported it gets your answer. If it was not solved after all, choose **It's not solved**.

If your project uses [regulated mode](../reference/auth-and-access.md#regulated-mode), you must say what the problem was, and you must sign.

## Hand it on as an issue

If the work takes longer, make an issue of it in GitHub or Jira with **Create issue**. The problem then links to the issue. A request for a new column or table goes there too. See [Make issues from phlo](make-issues.md).

## Find what went wrong before

Open a table and choose **History**. It lists the problems that the table has had, how long each one lasted and who solved it.

## From a program or an agent

You can also do all of this through the API. `GET /api/v1/problems` lists the problems that need someone. For the other requests, see the [API reference](../reference/http-api.md). An agent that uses [phlo's MCP server](let-agents-ask.md) reads problems with `list_problems` and `get_problem`. It can also ask to take a problem or to add a note.

## Related

- [Monitor and debug](monitor-and-debug.md) to find the cause
- [Recover a failed run](recover-a-failed-run.md) to repair the table
- [Send alerts](send-alerts.md)
- [Make issues from phlo](make-issues.md)
