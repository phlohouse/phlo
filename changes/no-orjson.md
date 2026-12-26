### Changed
- phlo, phlo-observe-plugin: require phlo-observe 0.3, and run the phlo-observer
  0.3.0 image

### Security
- phlo: no longer install orjson, which has advisories without a fix.
  phlo-observe-core 0.4.1 reads and writes JSON with Python's own module, so new
  projects no longer hold orjson below 3.12. An existing project can delete
  `constraint-dependencies = ["orjson<3.12"]` from its `pyproject.toml` once it
  has updated
