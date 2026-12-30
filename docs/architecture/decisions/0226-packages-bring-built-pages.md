# ADR 0226: Packages bring built pages

## Status

Accepted (2026-12-30).

- Decision owner: phlo project maintainers
- Applies to pages of Observatory that only one package can fill, and to how they are built, tested and shipped.
- Builds on [ADR 0225](0225-one-page-for-each-capability.md).

## Context

A page that only one package could ever fill has to come from that package. The pages for Excel workbooks belong to phlo-stencil, but were in Observatory, with their menu rules, their addresses and their calls to the API.

Until now a package could bring one plain JavaScript file with no build. That is enough for a button. It is not enough for an editor that uses Observatory's dialogs, tables, permissions and warnings about unsaved changes. Copying those parts into each package would make every page a little different, and two copies of React on one page do not work.

## Decision

1. A package keeps the source and the tests of its pages in `observatory_ui`. `npm run extensions` builds them into one file in the package's Python code. That file is committed, so an install needs no Node, and CI fails when it is out of date.
2. The built file has no copy of React, the router or Observatory's parts. It asks for them by name, and Observatory gives them while the page runs. `src/lib/extension-kit.ts` lists the parts. Removing one breaks installed packages, so they say the oldest Observatory they work with.
3. A package brings no styles. Observatory's style sheet has the classes its pages use, from a list that the build writes.
4. A package lists the API addresses that its pages ask. Observatory passes on only those, as the person who is signed in, and the API checks that person's permissions as before.
5. A page can add a tab to another page, through a slot. A kind of source can name the page where someone goes on with it.
6. The API for workbooks stays in phlo-api. It answers for the capability `workbook_reader`, which any package can provide, and phlo-api has no way for a package to add a route.

## Consequences

- Without phlo-stencil there is no Excel tab, no page and no code for them in Observatory.
- A package outside this repository can still bring plain JavaScript. It cannot use the build, or a class that Observatory does not already have.
- Changing a part of Observatory can break a page of a package. The type check, the tests and the browser test cover those pages too.

## Alternatives considered

- **Build each package with its own tools.** Every package would need its own lock file, style sheet and copy of the parts.
- **A style sheet for each package.** Two sheets made by Tailwind override each other, depending on which loads last.
- **Let pages ask any address.** The API would still check permissions, but nobody could see from a manifest what a package's code does.
- **Let packages add routes to the API.** Those routes would need the same sign-in rules, audit and generated reference as phlo-api's own. Nothing needs that yet.
