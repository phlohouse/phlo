### Security
- phlo-dlt, phlo-pandera, phlo-files, phlo-testing, phlo-trino: require dlt 1.34
  and version 0.341 of the Trino driver, which no longer use orjson. The orjson
  releases that phlo can use, up to 3.13.0, have no fix for PYSEC-2026-4403,
  PYSEC-2026-4405 and PYSEC-2026-4406; dlt now uses meteorjson, a fork with the
  fixes
- phlo-superset: leave orjson out of the Trino driver that Superset gets, which
  reads JSON with Python's own module instead
