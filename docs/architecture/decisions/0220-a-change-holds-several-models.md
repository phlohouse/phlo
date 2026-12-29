# ADR 0220: A change can hold several models

## Status

Accepted (2026-12-28).

- Decision owner: Phlo project maintainers
- Applies to `phlo.changes`, `phlo.tries`, `phlo change`, `phlo try run`, `/api/v1/changes`, and Observatory's Changes page and suggested models.
- Extends [ADR 0147](0147-change-a-model-from-a-page.md).

## Context

A change held one model. Someone who asked for suggestions got three models at once, and had to try, review and put live each one by itself. A new model that read another new one could not be tried at all until the first was live. Whatever was built from both was built twice.

A try also ended at the first thing that was wrong. Someone who had two good models and one bad one had to start again.

## Decision

1. **A change holds up to 20 models.** Each file in it names the model it belongs to. There is still one digest, one review and one record of what went live.
2. **Its models are tried together, on one copy.** The copy builds each model once, with everything that depends on any of them, in the order that they need each other. A model that fails does not stop the ones that do not read it.
3. **It goes live once.** All files are written or none, and each table is built once.
4. **It is undone whole, or one model at a time.** Undoing one model writes back that model's files and builds what depends on it. The others stay live.
5. **What is left out is kept.** A model that someone takes out, or a suggestion that nobody ticked, stays in the change with its text. It is not in the digest, so it is not tried, reviewed or put live. It can be put back, start a change of its own after the change is live, or be deleted.
6. **Phlo offers a fix only where it can be sure of the kind of mistake.** When a model names a column that none of its tables has, and one of them has a column with a similar name, the try records that name. The page shows the corrected line, and nothing changes until someone takes it.
7. **The steps are recorded.** What went live names each step, the time it took, and the time that each table took.

## Consequences

- Models that belong together are reviewed and undone together.
- A change can be larger to review. The page therefore shows one model at a time, and says for each what the try found.
- An approval covers all models of the change. Adding or leaving out a model needs a new approval, as any edit does.
- A new model that another model reads by now cannot be undone first. Phlo names what reads it, and writes nothing.

## Alternatives considered

- **Keep one model for each change, and link the changes.** Rejected: linked changes still have to go live in the right order, and a try of one would need the others.
- **Drop the suggestions that nobody ticked.** Rejected: that is how people lost them.
- **Correct a wrong column without asking.** Rejected: the most similar name can still be the wrong column.
