# ADR 0235: phlo acts on problems by itself when the project says so

## Status

Accepted (2026-12-31). Amends [ADR 0228](0228-issues-go-to-the-teams-tracker.md) and [ADR 0229](0229-what-is-found-stays-with-the-problem.md): until now, a person started every look and every issue.

- Decision owner: phlo project maintainers
- Applies to problems, Flo and issue trackers, on every stack.

## Context

phlo records each problem, Flo can look into it, and a package can make an issue about it. Looking into a problem and making an issue both waited for a person to open the page. When a problem starts at night, nobody is there to press the button. Since [ADR 0233](0233-phlo-keeps-its-own-timetable.md) phlo has a place for work that it does by itself.

## Decision

1. **There are three settings, each off by default:** `upkeep.look_into`, `upkeep.make_issues` and `upkeep.close_issues`. The Upkeep page and `phlo upkeep` list them after the jobs that have a time.
2. **The API does this work, right after it checks what is wrong.** The helper keeps the timetable, but only the API knows the problems. The API first records each step in the database, so that several API processes never do the same step twice.
3. **Only new problems count.** A problem whose waiting time was over before it was turned on stays with people.
4. **Flo has an identity of its own,** `phlo:flo`. The API makes a token for it when it starts, and nothing outside that process knows it. Flo has the rights of a developer and never those of an administrator. In regulated mode the token does not work.
5. **On such a look Flo sees no rows and does not search the web,** whatever the settings say. Nobody chose to show anything for that question.
6. **Everyone who may change the project can see and use what Flo finds and offers.** To accept an offer, a person still needs the rights for that change.
7. **Flo looks once, also when a look fails.** Each look costs tokens. There is a daily limit, and the monthly limit also applies.
8. **An issue that nobody reads first has no error text** and nothing from a report. It names tables, checks and times.
9. **phlo closes only issues that it made by itself.** Trackers get `close` for this. For such an issue, phlo now also stores the tracker and the place, not only the address.
10. **phlo tries again after a refusal, but never when it is unsure.** A tracker that gave no answer may have made the issue, and a second one is worse than none.

## Consequences

- A tracker from another package needs `close`.
- People who open a problem in the morning already find what Flo found, and the issue.
- phlo does not notice when someone closes such an issue by hand before the problem is over. The problem stays open in phlo, and no second issue is made.

## Alternatives considered

- **Do this work in the helper.** The helper would need the API's problems, the assistant and the trackers, and a way to sign in.
- **Look with the rights of the person who turned it on.** That person can leave or lose rights, and the look would stop without a word.
- **Let Flo write the text of the issue.** The text would be easier to read, but nobody would check it before others read it.
