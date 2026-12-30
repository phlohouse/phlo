# ADR 0228: Issues go to the team's own tracker

## Status

Accepted (2026-12-30).

- Decision owner: phlo project maintainers
- Applies to the capability `issue_tracker`, `phlo-github`, `phlo-jira`, `/api/v1/issue-trackers`, `/api/v1/issues`, `/api/v1/problems/{problem_id}/issue`, and Observatory's problems and tables.
- Follows [ADR 0227](0227-problems-instead-of-incidents.md), which left room for a link from a problem to an issue.

## Context

A problem in phlo is over when the data is right again. Some work lasts longer than that: a source has to change, or a model has to be written anew. People also ask for things that nobody has made yet, such as a column or a report. phlo had no place for either, and the page Incidents looked like one.

A team plans its work somewhere already. A second list in phlo would have no plan, no priorities and nobody who looks at it.

## Decision

1. **phlo keeps no requests.** Somebody who asks for something new makes an issue in the team's tracker and gets a link to it. It is not a problem, so it is not on Home.
2. **A problem links to its issue.** Whoever opens the problem sees that there is one. Neither closes the other, because they end at different times.
3. **A tracker is a capability.** A package gives an `IssueTracker`: what is missing before it works, where issues can go, and how to make one. Observatory shows the buttons only when such a package is installed. A project can have several trackers.
4. **The person reads the issue before it is made.** phlo writes a draft from what it knows and never puts rows of data in it. The dialog says what the text gives away and who can read it.
5. **An agent always needs a person's yes for an issue,** because others can read it at once.
6. **One token makes the issues.** It is a secret of the project. phlo reads the settings and the token each time, so a change counts without a restart where phlo runs without containers.

## Consequences

- `phlo-github` and `phlo-jira` need nothing that runs, so they work on every stack.
- The issue comes from the token's account, not from the person who asked.
- phlo does not know what happens to an issue afterwards.
- While a tracker answers, the problem is held, so that two people do not make two issues at once.

## Alternatives considered

- **A list of requests in phlo.** People would have to look in one more place, and phlo would grow into a planning tool.
- **Only a link that opens the tracker's own form.** It needs no token, but the problem would not know its issue, and the API could not make one.
- **Sign each person in to the tracker.** The issue would carry their name. Every project would first have to register an application with GitHub or Atlassian.
- **Close the issue when the problem is over.** A load that works again does not mean that the work is done.
