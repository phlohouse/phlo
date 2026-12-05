### Changed
- phlo: plugins no longer import each other or core telemetry helpers; they reach one another through declared capabilities (`quality_backend`, `coordination_lock`, `operation_control_store`, `orchestrator_launcher`), enforced by import-linter
