### Changed

- docs: the reference pages are rewritten in plain words, sorted by subject, and have a front page. New pages cover load options, access policies, Trino limits and how to change generated files. The Python API page has 14 options that were missing, and the configuration page has every key of `phlo.yaml`.
- docs: the pages about templates, capabilities and Observatory extensions are now part of the project files and plugin API pages.
- api: every endpoint has a description that says what it does, also in the OpenAPI schema.
- docs: the description of about 230 settings says in plain words what the setting does.

### Fixed

- init: the example in a new `phlo.yaml` names the `default` authorization backend. It named `opa`, which no package supplies.
