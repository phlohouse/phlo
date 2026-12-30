### Added
- phlo-alerting: `phlo alerts places` lists where alerts can go and what each place needs, and
  `phlo alerts on --place NAME` asks for it. PagerDuty is now a place to pick in Observatory too.
- phlo: a package's alert destination can say what people fill in (`AlertPlaceToPick`). It is then
  in Observatory's Settings beside email, Slack and the others.
- phlo: a table store names the services that can keep its catalogue (`catalogue_services`).
  `phlo storage use` and the Storage page offer those, and nothing when there are none.

### Changed
- phlo-observatory: making a table from a CSV file is there only when an installed package loads
  such files, as phlo-dlt does. Without one, the buttons and the page are gone.
- phlo-observatory: Passwords and keys mentions a vault only when a package for one is installed, and
  names the vaults that it works with. Tools says how to find such a package.

### Removed
- phlo-dagster, phlo-lineage, phlo-loki, phlo-pandera, phlo-trino: the Observatory extensions, and
  the `observatory` extra. Their menu entries led to pages that do not exist or that Observatory
  has itself.
