# ADR 0231: Every command prints in one look

## Status

Accepted (2026-12-31).

- Decision owner: phlo project maintainers
- Applies to what every `phlo` command prints for a person, those of packages included. The output of `--json` is not part of it.

## Context

Every command wrote its own lines, with its own symbols, colours and tables. `phlo services add observatory` printed 24 lines, among them process ids, file modes and a line for each package. What a person wants to know was somewhere in between: did it work, where is it now, and what comes next. New commands copied whichever style they found first.

## Decision

1. **A command that takes a while shows its steps, and then takes them away.** At the end it shows the result, a few facts with labels and the next commands. A step that fails stays, with its reason.
2. **Without a terminal nothing is redrawn.** In a log, a pipe or CI each step is one line, written when it ends.
3. **How a command did its work is a detail.** Process ids, file modes and the output of other tools are shown with `--verbose`, or when the step fails.
4. **One module writes all of it.** `phlo.cli.show` alone chooses symbols, colours and columns. A command says what is a result, a fact, a step or a table.
5. **A rule of the linter makes sure of this.** `click.echo`, `click.secho`, `click.style` and rich's console are not allowed in commands. New commands get the look because there is no other way to print.
6. **The look goes through a container.** On a lake, a command may do its work in a container. The one that the person typed passes the size and kind of its terminal on, so the output is the same.

## Consequences

- Text for people can change in any release. Programs read `--json`.
- A symbol becomes a word where the output cannot show it, such as `ok` in place of a tick.
- Packages from elsewhere can print what they like. The [plugin API](../../reference/plugin-api.md#commands) shows how to use the same look.

## Alternatives considered

- **One line for each command.** It is the shortest, and leaves people to look up where the thing they added is.
- **Keep the steps on the screen.** After a successful command they say nothing that anyone needs, and they push away what does.
- **A style guide without a check.** Each command follows it on the day that it is written.
