### Fixed
- phlo: `phlo services start` moves roles and their rules to `access/` in a
  project without containers. After an update from an older Phlo, Observatory
  let nobody in
- phlo: say what to run when Observatory lets nobody in because
  `phlo services upgrade` has not moved the roles yet
- phlo: stop telling a project without containers to run `phlo services init`
  when a command needs generated files
