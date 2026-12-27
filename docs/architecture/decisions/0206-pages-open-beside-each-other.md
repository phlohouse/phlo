# ADR 0206: Pages open beside each other, and the chat can arrange them

## Status

Accepted (2026-12-27).

- Decision owner: Phlo project maintainers
- Applies to every page of Observatory, and to the tool `open_page` of Ask phlo.
- Builds on [ADR 0025](0025-observatory-responsive-layout.md), and changes point 10 of [ADR 0203](0203-the-chat-offers-and-a-person-does.md): the chat may now open several pages, at a tab and with filters.

## Context

Observatory showed one page at a time. Finding out why a load failed takes the run, its log, the table and what the table is made from, so people went back and forth or used several browser tabs. On a large screen most of the room stayed empty. The chat could take someone to a page, but in place of the one that they asked about.

## Decision

1. **The room decides how many there are.** There is no fixed number. A page needs at least 400 by 260 pixels, and a new one goes beside the page that someone works in, or into the largest one when that page is already small. When there is no room, a link opens in a new browser tab and the chat shows a button.
2. **The browser's address is about one page, the main one.** Each other page has its own router, with a history that only it knows. So one page alone works as it always did: its address, its links, the Back button and what the server draws.
3. **The menu, search and Ask phlo follow the page that someone works in.** A page that is clicked or reached with the keyboard is that page.
4. **A page fits its own width, not that of the window.** Breakpoints of pages are container queries. The shell around them still follows the window.
5. **Work that is not saved is safe.** Query, Notebooks, Terminal, Settings and Table files keep work of their own, or share one thing, so each is open once and a link goes to where it is. Closing any page asks the same questions as leaving it.
6. **All pages show the same environment.** Two environments beside each other would look alike, and someone would change the wrong one. Changing it closes the other pages, after asking about what is not saved.
7. **A small window shows one page, with tabs for the others.** On a phone nothing opens beside something else.
8. **What is open lasts as long as the browser tab.** It is kept in that tab for each person and environment, and not on the server.
9. **The chat arranges pages, and does nothing on them.** It names pages from the fixed list, with tabs and filters from a fixed list for each. Phlo checks them, and tells the chat which pages are open. SQL that it puts on Query does not run.

## Consequences

- Each open page asks the API for its own data. Pages that cannot be seen wait.
- A new page must use `@…/page:` breakpoints. One that uses those of the window looks wrong beside another page.
- Code that needs the browser's address must ask for the main router, because `useRouter` gives the router of the pane.
- A page that keeps work which is not saved belongs in the list of pages that are only open once.

## Alternatives considered

- **A fixed limit, such as four:** too many for a laptop and too few for a large screen.
- **An iframe for each page:** the whole app loads again in each, and focus, shortcuts and dialogs do not cross the border.
- **All pages in the address:** long addresses that break when a page's own filters change, and a Back button that nobody can predict. An address that someone shares is about one page.
