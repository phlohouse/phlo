### Fixed
- phlo: views published by a WAP run (dbt or phlo-transform `materialized='view'`) no longer break once the run's Trino catalog is dropped. After the merge, promotion points each published view at the target's catalog, and the run's report lists them in `views_rebound`.
