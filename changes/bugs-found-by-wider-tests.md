### Fixed
- phlo: a sign-in token with letters outside ASCII is refused instead of ending in a server error, and no message repeats a token
- phlo: `PHLO_AUTH_STATIC_USERS` that is not valid JSON, or names a user without a subject, is refused; before, phlo.yaml's users or the token itself took its place
- phlo: a run whose catalogue does not answer while it is published waits and is tried again, on Nessie and on DuckLake; before, it was held as if someone else had published
- phlo-openmetadata: check results reach OpenMetadata; the address that phlo used no longer exists there, and phlo skipped them without a word. Lineage and checks name tables as OpenMetadata does
- phlo-openmetadata: the health check gives up after its timeout
- phlo-hasura: `phlo hasura relationships --json` and `permissions --json` work, and `order_identity_id` gives the relationship `order_identity`
- phlo-hasura: foreign keys of two tables whose constraints share a name are no longer mixed up, and a key to a table in another schema gets its relationship
- phlo-alerting: values in an email are escaped, its server's certificate is checked, and the address of a Slack webhook is not written to the log
- phlo-polaris: a principal for which Polaris returns no credentials is an error instead of being saved without them
- phlo-nessie: a rebase that Nessie could not answer is tried again instead of counting as a conflict, and the table scan quotes names
- phlo-postgrest: the database password is no longer visible in the list of processes, and settings may contain `#` inside quotes
- phlo-lineage: quotes in a name no longer break the Graphviz export

### Removed
- phlo-openmetadata: `LineageExtractor`, `QualityCheckPublisher`, `QualityCheckMapper` and client methods that nothing in phlo used
- phlo-hasura: metadata diff and merge helpers, permission export and `RoleHierarchy`, which nothing used and which gave weaker roles the rights of stronger ones
