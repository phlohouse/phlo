# ADR 0225: One page for each capability

## Status

Accepted (2026-12-30).

- Decision owner: phlo project maintainers
- Applies to the pages of Observatory that need an optional package, and to the branches of tables.
- Amends [ADR 0042](0042-observatory-extension-manifests-and-native-ui-plugins.md).

## Context

Observatory had a **Branches** page in every project. On a puddle or a pond, where nothing keeps branches, it was an empty page that nobody could use.

The page and the API behind it also knew only Nessie. Another catalogue with branches could not use them, whatever phlo's capabilities said about it. If each such package brought a page of its own, every one would have to build the same page, and people would learn a new one for each product.

A package could already bring a page. But only at `/extensions/<name>`, only under **Data**, and only administrators got it.

The Branches page also held the runs that are checked first. Those are part of phlo itself and work without branches too.

## Decision

1. Observatory has one page for a capability that more than one package can provide. The page is there when the project's selected provider has the capability. Without one there is no page, no menu entry, no address and no shortcut for it.
2. The API says which of these pages a project has, who fills each and what that provider can do. `phlo_api/capability_pages.py` is the only place that decides it.
3. A provider lists its actions. The page has no button for an action that the provider lacks, and the API refuses it.
4. A catalogue keeps branches when its provider has `table_branches()`, as `phlo.capabilities.table_branches` describes it. All that phlo-api knew about Nessie's branches is in `phlo-nessie` now.
5. A package can add to such a page in named places, called slots. So a product shows what only it has, without a page of its own.
6. A page that only one package could ever fill comes from that package. It chooses its address and its area in the menu. Observatory's own pages win over an address that both have. Everyone who is signed in gets these pages, because a page's code holds no data, and what it shows it asks from the API as that person.
7. **Branches**, **Staging**, **Checked first**, **Query**, **Notebooks**, **Reports**, **Models** and **Changes** are pages for a capability. Checked first is under **Runs**, and is there when `wap.enabled` is on.
8. Notebooks is there when something runs its cells. A SQL cell runs there too, so a query engine alone does not bring the page.
9. Changes is there with Models, and also once somebody changed a description or a metric. phlo keeps those as changes in every project, and a link to one has to open.
10. The settings that switched Query, Notebooks, Reports and Models off are gone. What is installed decides, and a second switch would let the two disagree.

A project has one catalogue, so it has one provider of branches, and the page has no choice between two.

## Consequences

- Another catalogue with branches gets the whole page by implementing one interface, and brings no code for a browser.
- What the interface lacks, the page cannot show for any provider. A slot covers what only one product has.
- Settings and answers of the API still say `nessie_ref` and `hash`. These names stay until the API itself changes.
- Nobody can hide Query, Notebooks, Reports or Models while something fills them. Permissions still decide who may use them.
- [ADR 0226](0226-packages-bring-built-pages.md) moves the pages for Excel workbooks into their package.

## Alternatives considered

- **Hide the page when nothing keeps branches.** Every optional page would need such a check, and Observatory would still know each package.
- **Each package brings its own Branches page.** This was built first. A second provider would have to build the whole page again, or copy it.
- **Show the page in a frame.** It would load a second copy of everything and could not share the menu, the dialogs or the search.
