### Changed
- phlo, phlo-pandera: the contract refresh before each `phlo materialize` discovers the project's native quality schemas once per refresh, not once per table, and the discovery no longer walks a dbt project's `target`, `logs` and `dbt_packages` folders. In a medium lakehouse a 50-model dbt group run went from 21.6 to 19.5 seconds.
