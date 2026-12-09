# phlo-api reference

phlo-api serves every route under `/api/v1`, except the public `/health`
liveness check. The [generated HTTP API reference](../../../docs/reference/http-api.md)
lists every endpoint, and its replacement tables map each route removed in
`0.20.0` (the unversioned `/api/config`, `/api/plugins`, `/api/loki` and other
families, and `/api/observatory`) to its `/api/v1` successor.
