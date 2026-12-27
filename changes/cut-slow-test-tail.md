### Changed

- Cached per-request dataset projection lookups in `GET /api/v1/data-products` so listing large product collections resolves each unique member dataset once instead of once per product.
- Cut slow-tail bottlenecks across tooling, Trino, DuckLake, Dagster, and API tests (~180 s of summed test time saved without weakening assertions).
