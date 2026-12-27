# Release notes for the next release

Write the release note for a pull request as a new file in this folder, named
after the change (for example `changes/opt-in-data-retention.md`). Do not edit
`CHANGELOG.md`: parallel pull requests that all append to the same lines
conflict and drop out of the merge queue, while separate files never do.

A note uses Keep a Changelog sections, each a `### Section` heading followed by
`- ` entries. Continuation lines are indented by two spaces.

```markdown
### Added
- phlo: add opt-in data retention through a declared table-store capability
```

Start an entry with the package it is about, or with `ci`, `tests`, `docs` or
`development` when it is about how phlo itself is made. The Upgrades page and
`phlo upgrade plan` show the entries to people before they upgrade. They leave out
those four, and packages that a project does not have.

Sections: Added, Changed, Deprecated, Removed, Fixed, Security.

The ReleaseX release PR folds every note into `CHANGELOG.md` under the new
release and deletes the files (`scripts/release_changes_transformer.py`). The
quality lane checks the notes with `--check`.
