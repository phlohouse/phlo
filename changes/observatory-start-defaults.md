### Fixed

- With the Observatory enabled, `phlo services start` named only the onboarding services (Observatory, Dagster, Nessie) to Compose, which then started just those and what they depend on. A default service that none of them depends on, such as Superset, was rendered but never started, though a start without the Observatory starts it. The start now also names every rendered service without a Compose profile, so both starts bring up the same services.
