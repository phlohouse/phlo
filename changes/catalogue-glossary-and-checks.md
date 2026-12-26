### Added
- phlo-catalog-plugin: people add glossary terms on the Catalogue page of
  Observatory and give them to tables. Before, only the API could.
- docs: "Fill a data catalogue" says what a catalogue is and what you use it
  for, with pictures of Phlo Catalog

### Fixed
- phlo-transform, phlo-catalog-plugin: a run no longer lists the models that
  another model reads a second time in Phlo Catalog, under their bare names
- phlo-transform, phlo-dbt, phlo-catalog-plugin: the results of a model's tests
  show in Phlo Catalog, also when a failed test stops the build
- phlo-catalog-plugin: **Tools** in Observatory opens the Catalogue page. It
  opened `localhost:8085`, which has no page
- phlo-observatory: removing an owner in the catalogue updates the page. The
  owner was removed, but stayed on the page until it was loaded again
