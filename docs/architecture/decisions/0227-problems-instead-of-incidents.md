# ADR 0227: Problems instead of incidents

## Status

Accepted (2026-12-30).

- Decision owner: phlo project maintainers
- Applies to `/api/v1/problems`, the tables `phlo.problem*`, Observatory's Home, the page of a table and the page of a run, and phlo-mcp.
- Changes [ADR 0215](0215-a-limit-is-set-where-it-shows.md): there are no incident policies any more, so the limits of a table come from its file, its code and the settings.

## Context

Observatory had a page called Incidents. A failure that phlo found was not on it until somebody opened an incident for it by hand, with a kind, a severity and the affected tables. So a list of failures on Home and a list of incidents under Runs said different things about the same morning. A person who only wanted to say that a number looked wrong could not, because only developers and operators could open one.

Incidents also had an acknowledgement, follow-ups, kept queries, an email for quality staff and a signature to close one. Those come from tools that a whole company shares. A small team did not fill them in, and phlo could not know them.

## Decision

1. **A problem is what is wrong, not a form about it.** phlo keeps one for each reason why loads fail, for each check that fails without stopping its load, and for each late table. A person can report one about a table. There is no kind or severity to choose.
2. **phlo looks every minute, and when a page asks.** It writes down what began, what goes on and what is over, so that an answer does not depend on who had a page open. While the orchestrator is away, what is known stays as it was.
3. **What phlo found, only phlo closes.** It is over when the tables have loaded or the check passes. A report has no such sign, so a person closes it.
4. **Who is on it, notes and pausing sit on the problem itself,** wherever it shows: on Home, on the page of the reason, on the failed run and on the table. When the same thing goes wrong again, that is a new problem, and it shows the notes of the last time.
5. **Whoever can read a table can help with its problems.** Pausing schedules needs the permission to run things, as it does elsewhere.
6. **phlo starts again only what it paused.** A schedule waits for every problem that holds it. One that somebody starts or stops by hand is theirs from then on.
7. **Signing is for regulated projects.** There, closing a report needs what it was and a signature.
8. **Choosing how a changed column goes into a branch** belongs to the merge, not to an incident. The choices are on the branch.

## Consequences

- Home is the one place that lists what needs someone. The Incidents pages, their API and the queries kept with them are gone.
- The history of a table has the problems it had, how long each took and who solved it.
- phlo-api does some work each minute. It reads the results of a check again only once its table has run since, so a lakehouse with hundreds of tables costs what was loaded in the meantime.
- The four settings about opening incidents and telling owners are gone. `alerts:` says who hears of a report, as it does for everything else.
- The incidents that a lakehouse had are not moved. Their tables are dropped.

## Alternatives considered

- **Open an incident for each failure by itself.** That fills a second list with what Home already shows, and somebody still has to close each one.
- **Leave it to an issue tracker.** A tracker does not know when a load works again, and a small team may not have one. A link from a problem to an issue there can be added beside this.
- **Keep who is on it only in memory.** It would be lost with each restart, and so would the notes for the next time.
