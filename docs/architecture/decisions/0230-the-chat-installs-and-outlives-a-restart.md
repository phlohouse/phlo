# ADR 0230: The chat offers to install, and outlives a restart

## Status

Accepted (2026-12-31).

- Decision owner: phlo project maintainers
- Applies to the chat with Flo, `/assistant/asks`, `/action-requests/{id}/decide`, the host jobs `packages.add` and `packages.add.look`, and `phlo packages install`.
- Builds on [ADR 0203](0203-the-chat-offers-and-a-person-does.md) and [ADR 0204](0204-agents-ask-and-people-approve.md).

## Context

The chat told people to run `phlo packages install reports` themselves, although it could offer everything else. Nothing among its actions brought in a Python package, and nothing told it which tools a project can add.

An install also makes the API start again, and the chat runs in the API. An answer that restarted phlo ended with an error, the steps after the restart were not done, and the person had to ask for the rest. Nobody could be sure that asking again would not do the same thing twice.

## Decision

1. **An install is an offer like any other.** The chat names a tool or packages. phlo looks up what that changes before it makes the offer, so what does not exist or does not fit is never offered.
2. **The card shows what the person cannot know:** the new packages, those that change version, and what starts again. It is worked out on a copy of the project's lock.
3. **Only names and versions.** A package comes from the project's own index. Addresses, files and options are refused. Its code runs with all that the project may do, so installing one follows the rule for commands: only from the lakehouse's own computer.
4. **An answer that a restart cut off is a state of its own, `cut_off`,** and not a failure. The API writes it down while it stops. The page waits for phlo and asks for the answer to go on.
5. **One cut answer has one follow-up.** Its id comes from the id of the first, so two pages that are open on the chat cannot start two.
6. **What was approved is done once.** The host job says how a step ended that the API did not see the end of. The steps that are left go on under the same approval, and only for the person who gave it. The model hears what is done, and phlo refuses the same steps again in that answer.
7. **When phlo does not know how a step ended, a person decides.**
8. **It does not go on for ever.** After four restarts in a row, or 15 minutes, there is a button instead.

## Consequences

- A page can send a question again without asking it twice, because it chooses the id of the question.
- When the API is killed and cannot write anything down, the page finds out after 45 seconds, when the answer shows no more sign of life.
- Where a project's code lies beside its packages, such as in a workspace, the lock cannot be worked out on a copy. The card then says that there may be more.

## Alternatives considered

- **Do not restart the API while the chat works.** The packages would not be there for the next step, which is the reason to install them.
- **Run the chat outside the API.** It would need its own rights, its own sign-in and one more process, for a break of a few seconds.
- **Ask the person again after each restart.** They said yes to all of the steps already.
