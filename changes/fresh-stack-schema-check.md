### Fixed
- phlo: `phlo services start` in a fresh development project no longer stops with "the metadata database schema needs a migration": the check runs against the API's mounted sources, and a check that cannot run says why instead of asking for a migration
