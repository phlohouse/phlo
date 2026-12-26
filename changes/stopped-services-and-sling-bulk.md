### Fixed
- phlo-alerting: stopping a service that is already unhealthy sends no alert, neither that it is unhealthy again nor that it recovered; it counts as recovered once it runs healthy
- phlo-sling: `phlo sling run` uses the `use_bulk` setting of a connection in phlo.yaml
