### Fixed
- phlo-trino: an `access_policies` entry for one `catalog` hides nothing in another, and a user whom one entry about roles spares by name no longer gets its masks because of a second entry
- phlo: `phlo services restart` also restarts the services that `phlo services start --native` runs beside containers, and starts no container in their place
- phlo-api: `SHOW MASKS` says what is wrong with invalid `access_policies`
- phlo: `phlo services start --native` starts a lake: what a container needs, such as PostgreSQL for Nessie, runs in a container too
- phlo-api: a data frame column that mixes decimals and whole numbers is saved with its whole numbers as they are
