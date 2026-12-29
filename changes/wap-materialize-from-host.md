### Fixed
- phlo-dagster: `phlo run <asset>` with `wap.enabled` failed from the host in a fresh project ("WAP query engine and catalogue have different backend endpoints"): the host reaches Nessie on its published port while Trino reaches it inside the stack. The host CLI now runs the launch in the Dagster container, as `phlo run` without WAP already does, and passes on who ran it
- phlo-dagster: a WAP launch inside the stack addressed Dagster on its published port (`DAGSTER_PORT`) instead of the port it listens on (3000)
