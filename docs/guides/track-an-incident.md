# Keep track of a problem

When a table is wrong, several people can lose a morning on the same question. An *incident* is one page in Observatory where the problem is written down, with who looks at it and what they found.

You need [Observatory](set-up-observatory-locally.md). It works on every stack.

## Take a failure that phlo found

1. On **Home**, pick the problem.
2. Under **Who's on it**, choose **I'll take it**.

phlo opens an incident with the tables that the problem stopped and the run that failed. Others now see your name there, so they do not start on it too. The bell at the top of the menu shows what happens to it, under **For you**.

## Write one down yourself

For what phlo cannot see, such as a number that finance says is wrong:

1. Open **Runs**, then **Incidents**, and choose **New incident**.
2. Give it a title, a kind such as **Wrong data**, and how soon someone has to look at it.
3. Under **Tables it affects**, choose the tables from the list.
4. Say what is wrong: what you saw, and where. Then choose **Create incident**.

Two boxes do something more:

- One tells the people who look after quality, by email. For that, set `PHLO_ALERT_EMAIL_SMTP_HOST` to your mail server and `PHLO_ALERT_QA_EMAIL_RECIPIENTS` to their addresses. [All settings](../reference/settings.md) lists both. Without them, or if you may not send alerts, phlo still makes the incident. Its page then says why nobody was told, and has **Try again**.
- The other pauses the schedules of the gold tables that are built from these, so the mistake does not travel further. The page of the incident names the schedules, or says that there was nothing to pause. They start again when the incident is resolved, or when you choose **Start the schedules again** on its page. A schedule that was already paused, or that somebody paused by hand since, stays paused. So does one that another open incident still needs paused.

## Work on it

Open the incident for its own page:

| Tab | What it holds |
| --- | --- |
| **What is known** | The check that failed, its rows, the columns before and now, and the queries that you keep with it |
| **Runs** | The runs of its tables |
| **What was done** | Everything that happened, in order |
| **Left to do** | What has to be done after it, by whom and when |

Choose **Acknowledge** when you start. The state changes to **Being looked at**. Choose **Follow** to see what happens to an incident that is not yours. It is then in the list behind the bell, at the top of the menu, under **Watching**. Write what you find under **Say something about it**.

## Close it

Choose **Resolve…**, say how it was solved, and choose **Sign and resolve**. The incident is kept with your name, under **Resolved**. If the problem comes back, you can open it again.

If your project [asks for a second sign-in step](../reference/auth-and-access.md#ask-for-a-second-sign-in-step), you need it to close an incident.

## Related

- [Monitor and debug](monitor-and-debug.md) to find the cause
- [Recover a failed run](recover-a-failed-run.md) to repair the table
- [Send alerts](send-alerts.md)
