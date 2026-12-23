### Fixed

- phlo-transform refuses a `[model.<name>]` section in phlo.toml that names no model. Before, it ignored the section, so a contract or an incremental setting under a misspelt name did nothing
