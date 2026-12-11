### Changed
- security: the merge-queue and daily dependency scans report an existing advisory that has no fixed version yet as a notice (`unfixed`) instead of failing; it blocks again as soon as a fix is published, as unfixed container findings already do (ADR 0063)
