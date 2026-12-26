### Fixed
- phlo-dbos: `phlo materialize` with the default SQLite run database ends about
  0.9 seconds sooner, and a resumed launch notices finished work sooner. Both
  waited out DBOS's one-second polls
