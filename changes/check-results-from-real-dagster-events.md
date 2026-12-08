### Fixed
- phlo-dagster: the incident sensor now opens an incident for a failed asset check; it read the check result from the wrong place on real Dagster events and never saw a failure
- phlo-dagster: run evidence now reads each Dagster event's type, so real runs record their start, steps, checks and success instead of only unknown events, and check stages carry their asset and pass or fail result
