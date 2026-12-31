### Fixed
- phlo: a data product finds the quality checks of its tables whether the project names the table, such as `raw.orders`, or the asset that writes it, such as `orders`. It said "no quality checks yet" for a table named one way whose runs were recorded the other way, so it could not be published
- phlo: the tests that dbt and phlo-transform run with a model count when you publish its table. They were left out of the record of the run
- phlo: `@phlo.contract`, `@phlo.publish` and `@phlo.access` are read together when one names the table and another its asset
- phlo: `phlo products` and `phlo governance check` know which loads write which tables, and who owns them
- phlo: `@phlo.observe` watches the age and the rows of a table that you name by its asset
- phlo-observatory: a data product says "Published" once all its tables are, and how many are so far. It always said "Draft"
- phlo-observatory: a declared data product is listed under its domain when the project names it by its asset
