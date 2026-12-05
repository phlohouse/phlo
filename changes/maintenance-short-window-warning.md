### Fixed
- phlo-iceberg: snapshot expiry and orphan-file cleanup (`phlo operations maintenance plan`,
  the API and the table helpers) honour an explicit window shorter than 7 days with a warning
  instead of refusing it. A non-positive window, or one shorter than a `minimum_retention_hours`
  the caller set, is still refused
