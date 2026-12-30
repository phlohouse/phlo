# ADR 0229: What is found out stays with the problem

## Status

Accepted (2026-12-30).

- Decision owner: phlo project maintainers
- Applies to `/api/v1/problems/{problem_id}/finding`, `/api/v1/problems/changes`, the question kinds `look_into`, `write_issue`, `write_solution` and `add_to_report` of `/api/v1/assistant/asks`, and Observatory's problems.
- Follows [ADR 0227](0227-problems-instead-of-incidents.md).

## Context

Ask phlo could explain a failed run, and only to the person who asked. The next person who opened the same problem asked again. It had no help for checks, late tables and reports, where nothing failed and the cause is often a change in the code.

## Decision

1. **A problem keeps the last thing that was found out about it.** Everybody who can open the problem sees it, with what it rests on. Another look replaces it. What should last goes into a note, which a person chooses to keep.
2. **Each fact names a place that was looked at.** The model gives numbers, and phlo turns them into links. A number that phlo did not give out has no link.
3. **What rests on rows is only for the person who asked,** because access rules can hide those rows from others.
4. **Offers are only for the person who asked.** They run with that person's permissions, as in the chat. Nothing happens before that person presses a button.
5. **It works with one model.** Where the chat has a model, that model looks things up. Otherwise, the model that writes SQL reads what phlo already knows about the problem, and can offer different SQL.
6. **Agents and people use the same route.** An agent that somebody else runs leaves its answer in the same place, and Observatory says who found it.
7. **Another look starts fresh.** The model does not see its last answer, unless a person answered a question in it. A model repeats what it reads of its own words.

## Consequences

- Texts for an issue, a report or a solution are drafts in a form. A person sends them.
- The lines of a change go to a model only for people who may change the project.
- A problem that is over keeps what was found, so that it helps when the same goes wrong again.

## Alternatives considered

- **Look into each problem as soon as it starts.** It would cost tokens for problems that nobody asks about, and someone's permissions would have to stand in.
- **Write what was found as a note right away.** The notes are for what people know. An answer that is wrong would stay among them.
