### Changed

- Converted `phlo_testing` and `phlo_testing.fixtures` to lazy imports (`1.25 s` → `0.21 s` import time per pytest worker).
- Cut pytest collection overhead across tooling, runtime, and live test modules (full-suite collection reduced from `12.85 s` to `~8.6 s` locally).
