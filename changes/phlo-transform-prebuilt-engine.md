### Changed
- phlo-transform: the Dagster and API images copy the pinned engine from its published image (`ghcr.io/phlohouse/phlo-transform-engine`, by commit and digest) instead of compiling Rust, so a transform lakehouse's first start no longer spends 15 to 20 minutes building the engine; `PHLO_TRANSFORM_REF` still compiles another commit
