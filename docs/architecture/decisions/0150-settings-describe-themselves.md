# ADR 0150: Settings describe themselves, and a second sign-in step is a choice

## Status

Accepted (2026-12-23).

- Decision owner: Phlo project maintainers
- Applies to the `settings` block of `service.yaml`, `phlo settings`, Observatory's Settings page, and `api.second_factor` in `phlo.yaml`.

## Context

`phlo.yaml` has more than a hundred keys, and packages add more with environment variables. Someone who wants fewer runs at once has to find the name, the file and the services to restart. A wrong value can stop a service.

Observatory's old Settings page had other settings, kept in the database. Saving them never worked: the API did not know the names of some that the page always sent, and the generated rules did not let an administrator save.

Giving someone a role, merging a branch and going back to an older table needed a second sign-in step. Phlo's own sign-in has none, so on most lakehouses nobody could do these things.

## Decision

1. **A setting is on the page because a manifest says so.** The `settings` block has the key, a plain title, the answers to choose from and the default. Phlo's own settings are listed in one place in the core. No page knows a service by name.
2. **`phlo.yaml` stays the only place for how the lakehouse runs.** The page and the command write the file, and keep its comments. A setting that goes back to its default leaves the file.
3. **What restarts is worked out, not listed.** Phlo compares the stack before and after. Only a service that reads `phlo.yaml` itself is named in the block.
4. **A change that does not work is undone.** If a service does not start, the files and the services go back to how they were.
5. **The page shows both kinds of settings together.** Those in the database apply at once, without a restart. People do not have to know the difference.
6. **A second sign-in step is a setting, and is off.** `api.second_factor` turns it on. Regulated mode always asks.

## Consequences

- The page uses the helper of [ADR 0146](0146-a-helper-on-the-host.md). Only administrators can change settings.
- Without the second step, someone who gets hold of an administrator's session can give access to others. Teams that have a sign-in service with codes should turn it on.
- Settings that need more than one answer, such as sending alerts to an address, keep their own page.
- A key that no block describes can only be changed in the file.

## Alternatives considered

- **Show every key of `phlo.yaml`.** Rejected: most of them mean nothing without the documentation next to them.
- **Keep these settings in the database too.** Rejected: the file is in Git, and services read it before the database is up.
- **Turn the second step on when the sign-in service supports it.** Rejected: whether to ask is the team's choice, and Phlo cannot tell for certain.
