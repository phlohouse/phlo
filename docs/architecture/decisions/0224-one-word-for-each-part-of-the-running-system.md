# ADR 0224: One word for each part of the running system

## Status

Accepted (2026-12-29).

- Decision owner: phlo project maintainers
- Applies to the commands, the API's messages, Observatory, the packages' descriptions and every page of the docs.
- Finishes what [ADR 0223](0223-one-folder-for-each-domain.md) started for domains and pipelines.

## Context

Several words meant the same thing, and some meant several things. What a person adds to phlo was a plugin, a provider, an extension, a service or a package, sometimes on one page. New data was published, promoted, merged or made live. The copy that a checked run writes to was a branch, a candidate, a staging ref or a private copy. "The lake" was both the running system and one of three stacks.

`phlo plugin` did two jobs: finding and installing packages, which everyone does, and writing a new one, which few people do.

## Decision

1. **Lakehouse** is the whole running system. **Lake** is only the stack, and **project** only the folder.
2. A person adds a **tool**. A **service** is a program that keeps running. A **package** is what gets installed. **Plugin** is for people who write one.
3. Data and code are **put live**. **Publish** is offering a table to others, and **merge** is for branches. "Write-audit-publish" stays, because it is the method's name everywhere.
4. phlo makes a **private copy**, a person makes a **branch**, and **staging** is the second copy of a project.
5. **Catalogue** in sentences, `catalog` in code and commands.
6. **phlo** and **phlo-transform** are always lowercase.
7. The commands follow:

   | Before | Now |
   | --- | --- |
   | `phlo plugin list`, `search`, `inspect`, `install`, `update` | `phlo packages list`, `search`, `inspect`, `install`, `update` |
   | `phlo wap approve --candidate`, `phlo wap reject --candidate` | `--copy` |
   | `phlo wap settle --published`, `--not-published` | `--live`, `--not-live` |

`phlo plugin create` and `phlo plugin check` stay. The [glossary](../../concepts/glossary.md) is the list for people who use phlo, and the [domain vocabulary](../../contributing/domain-vocabulary.md) for people who change it. `scripts/check_vocabulary.py` finds the old words that a program can recognise.

## Consequences

- Old commands and options have no alias.
- Names in code stay: the setting `capabilities`, the classes in the plugin API, the entry points `phlo.plugins.*`, and fields such as `published` and `candidate` in JSON. A program reads those, and changing them would help nobody read a page.
- Older decision records keep their words, apart from the lowercase name.

## Alternatives considered

- **Keep `phlo plugin` for everything.** People who only install something would keep meeting a word that is about writing code.
- **Call the private copy a branch everywhere.** DuckLake has private copies for `phlo try` and no branches, and a person who reads "branch" expects to have made it.
