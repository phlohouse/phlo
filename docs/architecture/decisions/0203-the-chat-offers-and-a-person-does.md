# ADR 0203: The chat offers what to do, and a person does it

## Status

Accepted (2026-12-27).

- Decision owner: phlo project maintainers
- Applies to the chat of Ask phlo, `/project-files` and `/assistant/asks/{id}/offers` in phlo-api, `phlo approved`, and `assistant.show_files`.
- Builds on [ADR 0190](0190-people-can-ask-a-model-of-their-choice.md), and changes two of its points: the chat may run a query that only reads when the project shows it rows, and what it writes can now be more than SQL and descriptions.

## Context

The chat could look up tables, runs and errors. It could not see the code that loads a table, or the folder that the data comes from, and it could do nothing. Asked what went wrong in a week of failed loads, it guessed at renamed columns. The answer was in the project: the files for those days had never been made, and a command in the same folder makes them.

A model that reads files and changes things is a risk of another kind. A text in a file, an error or a row can tell it what to do. Whatever it can do by itself, such a text can do too.

## Decision

1. **The model does nothing. It offers.** An offer is kept with the answer. The page shows all of it: every changed line, or the whole command. It happens when the person who asked presses the button.
2. **What was kept is what happens.** The request names an offer, and never says what is in it. So nobody can approve one thing and get another, and a second click does nothing.
3. **An offer has no rights of its own.** Each asks for what the same step needs on its own page, when someone presses the button. The model only gets the tools for what this person may do, and hears why it lacks the others.
4. **Commands and files other than models: only at the lakehouse's own computer.** They are as strong as the terminal, so the same rule holds. A model's SQL goes through a change instead, with its try, review and undo, from anywhere.
5. **A file that breaks the project goes back.** phlo loads the project in a new process after each change. If it loaded before and does not now, the old text returns and the model hears why. phlo refuses to write over a file that someone changed since the model read it.
6. **Code goes to the model, data does not.** `show_files` is on by default, because the SQL of models went out already and the chat is of little use without the rest. It covers code and settings files. What is in a data file falls under `show_rows`, which is off, and needs an administrator. Names that suggest a password, folders that start with a dot, and links are not there at all.
7. **The chat goes on by itself after a step.** It hears how the step went, checks the result and offers the next one. Every step still waits for its own button.
8. **Descriptions are the one offer that a person edits.** They are words for people, not code, and there can be hundreds. So each table is folded, those that the model was not sure of can be shown alone, and the request carries the texts that the person changed or left out. It can only name drafts of that offer, and none is saved over what someone wrote since.
9. **It chooses, and says what it chose.** A person sees every step before it happens, so a question about a name or a folder only costs them time. The chat asks when it cannot find something out and a wrong choice would give them something that they did not want. It knows which environment is open.
10. **The chat may open a page, and nothing on it.** It names a page from a fixed list, and phlo checks that the thing is there for this person. It opens by itself only when they asked for that, and never over something that they typed. Otherwise there is a button.
11. **The web is read apart from the chat.** The provider's own search does it, so phlo visits no page and needs no key of a search engine. A provider says that it can with the capability `WebReader`. Whoever reads the pages is a request of its own that holds one question. It has no conversation, no table and no tool of phlo, so a page has nothing there to steal or to use.
12. **Data closes the way out.** The question is the only thing that goes out. Once the chat has seen rows, errors, logs or data files, also in an earlier answer that it still remembers, a person reads each question and presses a button. After it read a page, its offers wait for a person, whatever `agents.actions` allows. A person who approves all actions of a chat lifts both for that chat (ADR 0204, point 10). Both are rules in phlo and not requests to the model. `search_web` turns all of it off.
13. **It knows phlo from the start.** Every action and command that phlo has stands in its instructions by name, so it has no search for them. What one of them takes, and how a name in Python such as `phlo.ingest.dlt` works, it reads from the phlo that is installed. phlo refuses a question to the web that names phlo: a page can describe another version, or be wrong.

## Consequences

- The person is the check, so the page must show all of an offer. It folds no code away and cuts no line short.
- A command has no undo and no preview. The guide says to read it first.
- What a step printed is a log. It goes to the model only with `show_logs`, and an error only with `show_errors`.
- Every step is a job of the host helper, with a record of who asked for it. Without the helper, the chat can only offer changes to models.
- A model has more rounds of looking, 16 instead of 8, so a hard question costs more. The monthly limit still holds.
- A question about the web can name tables and columns or quote code. The guide says so.
- The list of actions and commands adds about 3,500 tokens to each question. Both providers keep the start of a chat and charge less for it the next time.

## Alternatives considered

- **Let the model act, and ask only for what is dangerous.** Rejected: a shell command cannot be sorted into safe and dangerous reliably.
- **Only a fixed list of repairs.** Rejected: the repair for the failure that started this was a command of that project, which no list has.
- **Give the terminal to the model.** Rejected: nobody sees the whole of what it would do before it happens.
- **Commit each change to Git first.** Not required: many projects have no Git. Where `changes.commit` is on, a change to a file is committed as well.
- **Give the chat's model the search as one of its own tools.** Rejected: a page would then sit beside the rows and the tools, and the next search could carry a row out without anybody seeing it.
- **Fetch pages from phlo.** Rejected: phlo's server can reach addresses inside the network that a page must not send it to, and it would still need a search engine.
