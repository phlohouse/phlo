### Added
- phlo-otel: a run is one trace, with its steps, stages, loads, models and checks inside it, each as long as it really took. Before, each step was a trace of its own and every part of it lasted no time
- phlo-otel: a log line for each run and step that ended, with its rows and seconds, or its error

### Changed
- phlo: what phlo does for itself (finding services and plugins, reading settings, each part of a load) is logged at debug, so ClickStack and other log stores show what runs did and what went wrong
- phlo: a sign-in is logged once, and not for every request. Refused requests are still logged each time
- phlo-otel: the text of a log line has the line's own fields in it, such as the table and the error
- phlo-otel: the `lineage.edges` span is gone, since it was a moment without a length. The lineage metrics stay
- phlo-api: one span for each request, without three more for its parts

### Fixed
- phlo-dbos: runs started with `phlo materialize` in a project without containers now reach ClickStack. They sent nothing
- phlo: each process of a project without containers has its own name in logs and traces. All were called `phlo`
- phlo: a load without a quality schema in the `schemas` folder no longer gives a `schema_contract_refresh_failed` warning
- phlo-otel: loads, models and publishes are counted once in the metrics, and not once more when they begin
- phlo-clickstack: services wait until ClickStack takes in data, and not only until its page opens
- phlo-clickstack: signing in to ClickStack opens it. It sent the browser to `http://localhost:8080`, where nothing answers
- phlo-clickstack: accounts, dashboards and saved searches made in ClickStack are kept when its container is made again. The first start with this version asks for an account once more
