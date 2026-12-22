### Added
- phlo: `phlo migrate stack <name>` moves a project between the puddle, pond and lake stacks in one command, whichever orchestrator it runs on. It checks the SQL, copies every table and compares it, carries over which days are loaded, creates the views and starts the new stack. A failed move puts the project back, and `--undo` returns until the new stack has loaded something
- phlo-dbt, phlo-transform: create a project's views without running its tables

### Changed
- phlo: the SQL portability check separates SQL that another engine reads differently from SQL that depends on the types of its columns, and points out divisions that lose their fraction on the other engine
