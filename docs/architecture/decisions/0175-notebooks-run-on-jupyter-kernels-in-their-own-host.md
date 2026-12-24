# ADR 0175: Notebooks are Jupyter files, and their kernels run in a container of their own

## Status

Accepted (back-filled 2026-12-24). Amended by [ADR 0158](0158-change-data-and-access-with-sql.md): SQL cells can also change tables.

- Original decision: November 2026
- Evidence: [#1292](https://github.com/phlohouse/phlo/pull/1292) (merged 2026-11-20)
- Decision owner: Phlo project maintainers

## Context

A notebook runs any Python that its author writes. If that happens inside `phlo-api`, the code can read the passwords and tokens of the API. People also want to open their notebooks in other tools.

## Decision

1. **A notebook is an `.ipynb` file** in the folder `notebooks/` of the project. It can be opened in Jupyter and kept in Git.
2. **Jupyter kernels run the cells**, and Observatory draws the page.
3. **The kernels run in a separate container**, `phlo-notebook-kernels`. It holds no passwords of the lake. Each kernel has its own Unix user, and cannot read the files of another.
4. **A SQL cell goes through the API**, on the same read-only path as the Query page. The rows are handed to Python, up to `PHLO_NOTEBOOK_MAX_ROWS`, which is 10,000 by default.
5. **Results are stored under `.phlo/`** and not in the notebook, so that data does not end up in Git.
6. **Packages are installed from wheels only**, because building one would run its code during the install.
7. **It is an option**, added with `phlo services add notebooks`.

## Consequences

- A notebook can read the lake but not change it.
- Python in a notebook sees at most the rows that the API sends, unless the project opens the network of the kernels ([ADR 0075](0075-notebook-kernel-network-choice.md)).
- There is one more container to run.

## Alternatives considered

- **Kernels inside the API.** The first version in #1292, changed during review because the code of a notebook could reach the secrets of the API.

## Related

- [ADR 0088](0088-read-only-query-per-engine.md), [ADR 0095](0095-notebook-cells-pick-query-engine.md) and [Use notebooks](../../guides/use-notebooks.md)
