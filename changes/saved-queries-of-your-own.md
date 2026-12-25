### Added
- phlo-observatory: save a query for yourself, or for everyone in the workspace. **Your queries** and
  **Workspace queries** are listed below the tables. The **...** menu shares a query of yours, and takes
  it back.
- phlo-api: `/api/v1/queries/saved` keeps a `scope` (`user` or `workspace`) and an `owner` with each
  query, and says whether you can share.

### Changed
- phlo-api: a query that you save is yours alone unless you share it. Whoever may run queries may save
  their own. Those of the workspace still take the right to write. Queries that were saved before stay
  with everyone, and so do all queries in a lakehouse without sign-in.
