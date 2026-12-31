# ADR 0236: Observatory's shared parts are also an npm package

## Status

Accepted (2026-12-31). Builds on [ADR 0182](0182-observatory-pages-share-their-parts.md) and [ADR 0171](0171-agpl-with-a-contributor-agreement.md).

- Decision owner: phlo project maintainers

## Context

Other apps should be able to look and work like Observatory. Its pages are already made of shared parts, but a few of those parts imported phlo's own code. The sidebar mixed the menu's look with things only phlo has, such as environments and Flo.

## Decision

1. **The parts in `components/ui`, the theme and the app frame are published as `@phlohouse/ui`.** This includes the sidebar and the bars of a phone.
2. **They stay in Observatory's folder, and Observatory uses the same files.** `shared-ui/` holds only what the package adds: its list of exports, its manifest and a demo.
3. **A shared part does not import phlo's API or the router.** An app passes in its own pages and says how to draw a link. CI builds the package, installs it in the demo outside Observatory, and builds the demo.
4. **The package has its own version,** and its own workflow publishes it. A phlo release does not. Each version is a release on GitHub with a tag such as `ui-v0.1.1`. It is never marked as the latest release, which is how phlo's own tools find phlo. npm is a choice in the same workflow, and is off.
5. **The package is AGPL-3.0-or-later,** like every other package of phlo. It keeps the notices of the MIT code in it. Those who cannot follow the AGPL can ask for a commercial licence.

## Consequences

- A change to a part changes Observatory at once, and other apps when they take a new version.
- Renaming a part, or changing what it takes, breaks other apps. It needs a new minor version while the package is below 1.0.
- phlo's own colours, such as those of the table layers, are in the package too. Other apps can ignore them.
- An app that uses the package has to follow the AGPL, unless it belongs to phlo's owner or has a commercial licence.

## Alternatives considered

- **A repository of its own.** Each change to Observatory's look would need a release there first.
- **A package beside Observatory in this repository.** Observatory's image is built from its own folder alone, so it would have to get the package from npm, with the same extra release.
- **A shadcn registry, which copies the code into each app.** Later fixes would not reach the copies.
