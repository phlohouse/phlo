## [Unreleased]

## [phlo 0.22.0 + 59 packages] - 2027-01-01

### Added
- phlo: move a project from a phlo on GitHub to the releases ([#2057](https://github.com/phlohouse/phlo/issues/2057))
- phlo: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-api: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-catalog-plugin: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-clickstack: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-grafana: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-hasura: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-loki: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-observatory: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-observe-plugin: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-openmetadata: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-pgweb: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-polaris: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-postgrest: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-prometheus: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-rustfs: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-seaweedfs: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))
- phlo-traefik: multi-lakehouse port allocation, proxy-only Traefik mode, and shared host names ([#2074](https://github.com/phlohouse/phlo/issues/2074))

### Fixed
- phlo: close the gaps in moving a project to the releases ([#2058](https://github.com/phlohouse/phlo/issues/2058))
- phlo: run release acceptance compose from the project directory ([#2063](https://github.com/phlohouse/phlo/issues/2063))
- phlo: start write-audit-publish launches of one asset one at a time ([#2066](https://github.com/phlohouse/phlo/issues/2066))
- phlo: launch a watched change again when its batch was overtaken ([#2069](https://github.com/phlohouse/phlo/issues/2069))
- phlo: keep files that a load or an old version still needs during cleanup ([#2071](https://github.com/phlohouse/phlo/issues/2071))
- phlo: allow ephemeral host port 0 in start preflight ([#2076](https://github.com/phlohouse/phlo/issues/2076))
- phlo-airflow: start write-audit-publish launches of one asset one at a time ([#2066](https://github.com/phlohouse/phlo/issues/2066))
- phlo-airflow: launch a watched change again when its batch was overtaken ([#2069](https://github.com/phlohouse/phlo/issues/2069))
- phlo-dagster: start write-audit-publish launches of one asset one at a time ([#2066](https://github.com/phlohouse/phlo/issues/2066))
- phlo-iceberg: keep files that a load or an old version still needs during cleanup ([#2071](https://github.com/phlohouse/phlo/issues/2071))
- phlo-nessie: keep files that a load or an old version still needs during cleanup ([#2071](https://github.com/phlohouse/phlo/issues/2071))

### Contributors
Thanks to our contributors for this release:
- @iamgp (55 commits)

---
Full Changelog: https://github.com/phlohouse/phlo/compare/v0.21.0...v0.22.0

### Release notes

#### Added
- ci: check the TLA+ specs of the operation journal and of write-audit-publish on
  every pull request; `make check-specs` runs them locally
- phlo: `phlo upgrade plan --released` moves a project without containers from a phlo on GitHub to the released versions
- tests: a TLA+ model of the cleanup of old Iceberg files, which shows that no file goes that a branch, a recent version or an unfinished load needs
- phlo: add `ports` configuration (`offset`, `auto`, `proxy_only`, `shared_names`) and `phlo services init` flags (`--port-offset`, `--auto-ports`, `--proxy-only`, `--shared-names`) to run multiple lakehouses side-by-side without host port collisions
- phlo-traefik: add Traefik routing labels across remaining HTTP web UI and API services (`grafana`, `prometheus`, `loki`, `pgweb`, `hasura`, `postgrest`, `polaris`, `rustfs`, `seaweedfs`, `clickstack`, `openmetadata`, `catalog`, `phlo-observer`)
- tests: a TLA+ model of the write-audit-publish launch queue, which shows that runs of one asset never overlap and that no launch waits forever

#### Changed
- development: enforce the test `tempfile`, tautological assertion, and global
  time-patch bans with ast-grep rules
- development: reject checks for a tool by its name, Dagster test contexts and
  SQLite connections that stay open, and YAML read without phlo's own reader
- traefik: declare the `ingress` role, which sign-in and `phlo services ports`
  look for in place of the service's name
- clickhouse: say itself how dbt connects to it, in place of phlo-dbt
- dbt: `DbtRuntimeConfig(engine_type="clickhouse")` made by hand needs an
  `engine_output`; `resolve_dbt_runtime_config()` fills it in
- transform: `phlo transform translate --from` lists `dbt`, the one value it
  takes
- development: move what was still useful in seven unused agent skills into `AGENTS.md`, the contribution guide, the verification matrix and the release procedure, and delete the skills and the old benchmark results that only they used
- development: move `CONTRIBUTING.md`, `SECURITY.md` and `renovate.json` into `.github/`,
  the release procedure and the contributor agreement into `docs/contributing/`, and the
  spelling settings into `pyproject.toml`

#### Removed
- development: remove the dev container, which started from a Python version that phlo does
  not support, and the SQL lint check of a root `dbt/` folder that no longer exists

#### Fixed
- phlo-airflow: a watched change or schedule whose write-audit-publish launch is overtaken, or whose task dies, while it prepares is launched again. The change used to count as handled although nothing ran
- dbt: refuse a query engine that no installed package describes to dbt, in
  place of writing it a profile with Trino's fields
- docs: bring both TLA+ specs, and the operation journal's table of commands, back
  in line with the code
- tests: two schedule tests close the Dagster instance that they open, which failed other tests on Python 3.13.
- phlo: `phlo upgrade plan --released` also takes out a package source that has a table of its own in `pyproject.toml`, and its token is refused when the plan was made without `--released`
- phlo: `phlo upgrade plan` no longer says that everything is the newest when the project takes phlo from GitHub and does not look at releases
- phlo: the phlo program says why when it installs another version of phlo than its own in a project
- phlo-iceberg: a cleanup or retention window shorter than seven days no longer deletes the files of a load that is still running, which left the table unreadable once the load committed. Files that no version of the table used are now kept for seven days
- phlo-iceberg: going back to an earlier version whose files are gone is refused. It used to make the table unreadable
- phlo-iceberg: going back to an earlier version and deleting old files of the same table wait for each other
- phlo-nessie: a branch that is published and deleted while a cleanup looks at all branches no longer makes the cleanup fail
- tests: the nightly leak check knows that AnyIO keeps idle worker threads for a while.
- phlo: detect duplicate host ports across stopped services in the same project during `phlo services start` preflight
- phlo: propagate custom `OBSERVATORY_PORT`, `PHLO_API_PORT`, `PHLO_OBSERVER_PORT`, and Traefik/shared-name hostnames into `PHLO_API_CORS_ORIGINS` and `OBSERVE_HTTP_ENDPOINT`
- phlo-postgrest: derive `PGRST_OPENAPI_SERVER_PROXY_URI` from `POSTGREST_PORT`
- phlo-openmetadata: a custom `OPENMETADATA_PORT` no longer makes the server listen on a port that nothing leads to
- tests: the proxy sign-in test stops the clock, so it no longer fails on a slow machine.
- ci: the commit check refuses every coding tool as author or co-author, where it only knew one.
- ci: the release Observatory upgrade acceptance reads the project's encrypted secrets when it checks the retained database and metadata schema
- ci: a release asks PyPI again when it doesn't answer in time, instead of stopping.
- phlo: allow services configured with host port `0` to start together instead of rejecting them as duplicate host ports
- phlo: two write-audit-publish launches of one asset that become ready at the same moment no longer both start, which left the second run held for a person (`target_hash_drift`). This goes for Dagster, Airflow and DBOS
- phlo: a launch whose computer slept while it was being prepared runs nothing if another launch of its assets started meanwhile

## [phlo 0.21.0 + 59 packages] - 2027-01-01

### Added
- phlo: deliver export sets to named destinations ([#1505](https://github.com/phlohouse/phlo/issues/1505))
- phlo: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo: phlo connect recipes for Cloud Storage and Azure buckets ([#1511](https://github.com/phlohouse/phlo/issues/1511))
- phlo: let packages extend service images instead of naming them in core Dockerfiles ([#1532](https://github.com/phlohouse/phlo/issues/1532))
- phlo: add services init --secure and warn on open access where hardening is expected ([#1548](https://github.com/phlohouse/phlo/issues/1548))
- phlo: let access_policies limit users to allow-listed tables ([#1550](https://github.com/phlohouse/phlo/issues/1550))
- phlo: let phlo.yaml declare query users that are not services ([#1549](https://github.com/phlohouse/phlo/issues/1549))
- phlo: record who published a run and what ran on its commit ([#1573](https://github.com/phlohouse/phlo/issues/1573))
- phlo: let people sign in to Trino through the identity provider ([#1575](https://github.com/phlohouse/phlo/issues/1575))
- phlo: full refresh, daily partitions and engine-reported adapters ([#1579](https://github.com/phlohouse/phlo/issues/1579))
- phlo: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo: Snowflake as a query engine and phlo-transform target ([#1580](https://github.com/phlohouse/phlo/issues/1580))
- phlo: write-audit-publish and approve= on Airflow ([#1581](https://github.com/phlohouse/phlo/issues/1581))
- phlo: run the Observatory on Airflow through an orchestrator read model ([#1585](https://github.com/phlohouse/phlo/issues/1585))
- phlo: make phlo-transform part of the blessed core ([#1584](https://github.com/phlohouse/phlo/issues/1584))
- phlo: launch a WAP run for an asset selection ([#1591](https://github.com/phlohouse/phlo/issues/1591))
- phlo: keep cron and watch running with WAP enabled ([#1592](https://github.com/phlohouse/phlo/issues/1592))
- phlo: let phlo materialize wait for a WAP run to be published ([#1593](https://github.com/phlohouse/phlo/issues/1593))
- phlo: keep cron and watch running with WAP and wait for publication ([#1594](https://github.com/phlohouse/phlo/issues/1594))
- phlo: add phlo monitor, a live terminal view of the lakehouse ([#1609](https://github.com/phlohouse/phlo/issues/1609))
- phlo: connect to an Airbyte you run instead of bundling one ([#1607](https://github.com/phlohouse/phlo/issues/1607))
- phlo: keep the lake's data in an S3-compatible bucket ([#1618](https://github.com/phlohouse/phlo/issues/1618))
- phlo: run agent review and maintenance in GitHub Actions with opencode ([#1616](https://github.com/phlohouse/phlo/issues/1616))
- phlo: add DUCKLAKE_METADATA_SCHEMA for Postgres catalogues ([#1626](https://github.com/phlohouse/phlo/issues/1626))
- phlo: squash dbt build snapshots and label writes with their logical date ([#1627](https://github.com/phlohouse/phlo/issues/1627))
- phlo: change_tracking policy for full-refetch sources ([#1628](https://github.com/phlohouse/phlo/issues/1628))
- phlo: overview first, one key scheme, readings a second old ([#1629](https://github.com/phlohouse/phlo/issues/1629))
- phlo: warehouses as Sling, dlt and export connections ([#1631](https://github.com/phlohouse/phlo/issues/1631))
- phlo: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo: adopt existing dbt projects and check SQL portability across engines ([#1630](https://github.com/phlohouse/phlo/issues/1630))
- phlo: confirm destructive commands, JSON errors on stderr, global options anywhere ([#1634](https://github.com/phlohouse/phlo/issues/1634))
- phlo: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo: support Python 3.14 and keep projects off 3.15 until its wheels exist ([#1646](https://github.com/phlohouse/phlo/issues/1646))
- phlo: run RustFS 1.1.0 and upgrade it in place within a major version ([#1655](https://github.com/phlohouse/phlo/issues/1655))
- phlo: try a model change on a private copy of the lake ([#1656](https://github.com/phlohouse/phlo/issues/1656))
- phlo: add SeaweedFS as an object store, with or without Docker ([#1654](https://github.com/phlohouse/phlo/issues/1654))
- phlo: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo: move a project between stacks with one command ([#1663](https://github.com/phlohouse/phlo/issues/1663))
- phlo: run lakehouse stacks, the Observatory and Write-Audit-Publish on DBOS ([#1667](https://github.com/phlohouse/phlo/issues/1667))
- phlo: name the stacks puddle, pond and lake, and add pond ([#1670](https://github.com/phlohouse/phlo/issues/1670))
- phlo: try a model change on a puddle and a pond ([#1672](https://github.com/phlohouse/phlo/issues/1672))
- phlo: add Observatory to a puddle without Docker ([#1678](https://github.com/phlohouse/phlo/issues/1678))
- phlo: new menu, Home, runs grouped by cause and full-width logs ([#1682](https://github.com/phlohouse/phlo/issues/1682))
- phlo: query tables and metrics from agents, and keep rejected rows ([#1683](https://github.com/phlohouse/phlo/issues/1683))
- phlo: find tables by team, a page that says how a table is doing, and a map ([#1691](https://github.com/phlohouse/phlo/issues/1691))
- phlo: put a version of the project live with phlo deploy ([#1692](https://github.com/phlohouse/phlo/issues/1692))
- phlo: cover the whole lakehouse and need no token without sign-in ([#1694](https://github.com/phlohouse/phlo/issues/1694))
- phlo: turn a file into a table, with checks, a schedule and an undo ([#1695](https://github.com/phlohouse/phlo/issues/1695))
- phlo: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo: rebuild SQL models on a schedule, and teach Phlo with one real project ([#1704](https://github.com/phlohouse/phlo/issues/1704))
- phlo: teach phlo from a ready-made shop, and schedule exports ([#1705](https://github.com/phlohouse/phlo/issues/1705))
- phlo: ask, keep, and change models from the page ([#1706](https://github.com/phlohouse/phlo/issues/1706))
- phlo: back up, go back, and upgrade from the page ([#1712](https://github.com/phlohouse/phlo/issues/1712))
- phlo: show a list beside its details, and far more on each page ([#1716](https://github.com/phlohouse/phlo/issues/1716))
- phlo: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo: move to another stack from a page, and show admin pages as list and details ([#1718](https://github.com/phlohouse/phlo/issues/1718))
- phlo: bring the other pages to the denser layout ([#1722](https://github.com/phlohouse/phlo/issues/1722))
- phlo: passwords and keys, and people and access ([#1723](https://github.com/phlohouse/phlo/issues/1723))
- phlo: change the lakehouse's settings from a page ([#1725](https://github.com/phlohouse/phlo/issues/1725))
- phlo: show what takes up space, and tidy tables ([#1730](https://github.com/phlohouse/phlo/issues/1730))
- phlo: run models after the loads that write their tables ([#1729](https://github.com/phlohouse/phlo/issues/1729))
- phlo: a terminal on the lakehouse's computer ([#1731](https://github.com/phlohouse/phlo/issues/1731))
- phlo: let the roles other than admin do their work ([#1732](https://github.com/phlohouse/phlo/issues/1732))
- phlo: let a project choose its time zone ([#1734](https://github.com/phlohouse/phlo/issues/1734))
- phlo: do the steps that people had to do by hand ([#1742](https://github.com/phlohouse/phlo/issues/1742))
- phlo: offer write-audit-publish in phlo init ([#1746](https://github.com/phlohouse/phlo/issues/1746))
- phlo: connect BI and SQL tools to a puddle or pond ([#1747](https://github.com/phlohouse/phlo/issues/1747))
- phlo: split phlo.yaml and phlo.toml over several files ([#1743](https://github.com/phlohouse/phlo/issues/1743))
- phlo: change data and access with SQL, and work in one role ([#1749](https://github.com/phlohouse/phlo/issues/1749))
- phlo: hide data by role, and save data frames and settings with SQL ([#1757](https://github.com/phlohouse/phlo/issues/1757))
- phlo: run the commands that pages show ([#1767](https://github.com/phlohouse/phlo/issues/1767))
- phlo: fill Home with the last day's metrics, loads and runs ([#1768](https://github.com/phlohouse/phlo/issues/1768))
- phlo: turn on terminals and show passwords at the lakehouse's own computer ([#1770](https://github.com/phlohouse/phlo/issues/1770))
- phlo: show when the lakehouse's computer runs short ([#1769](https://github.com/phlohouse/phlo/issues/1769))
- phlo: show on Home how full the lakehouse's computer is ([#1773](https://github.com/phlohouse/phlo/issues/1773))
- phlo: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo: Ask phlo, with model providers of your choice ([#1775](https://github.com/phlohouse/phlo/issues/1775))
- phlo: let a small local model do all but the chat, which gets a hosted one ([#1787](https://github.com/phlohouse/phlo/issues/1787))
- phlo: suggest columns that look like personal data ([#1790](https://github.com/phlohouse/phlo/issues/1790))
- phlo: bring back a table after a DROP ([#1791](https://github.com/phlohouse/phlo/issues/1791))
- phlo: tell when a load has far more or fewer rows than usual ([#1789](https://github.com/phlohouse/phlo/issues/1789))
- phlo: have the project's model read texts in SQL ([#1792](https://github.com/phlohouse/phlo/issues/1792))
- phlo: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo: show failed loads in notifications ([#1819](https://github.com/phlohouse/phlo/issues/1819))
- phlo: bring back one table from a backup ([#1824](https://github.com/phlohouse/phlo/issues/1824))
- phlo: stop and start one service from the Services page ([#1823](https://github.com/phlohouse/phlo/issues/1823))
- phlo: list and add the tools that are only a package ([#1837](https://github.com/phlohouse/phlo/issues/1837))
- phlo: move a lake's files to a bucket and back with one command ([#1840](https://github.com/phlohouse/phlo/issues/1840))
- phlo: keep a lake's catalogue in MotherDuck ([#1844](https://github.com/phlohouse/phlo/issues/1844))
- phlo: publish chosen tables to the project's own PostgreSQL on every stack ([#1854](https://github.com/phlohouse/phlo/issues/1854))
- phlo: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo: show what is new in phlo before an upgrade ([#1861](https://github.com/phlohouse/phlo/issues/1861))
- phlo: set up a language model from Observatory or one command ([#1863](https://github.com/phlohouse/phlo/issues/1863))
- phlo: let Ask phlo read the project and offer to fix what is wrong ([#1865](https://github.com/phlohouse/phlo/issues/1865))
- phlo: let Ask phlo describe every table and column at once ([#1877](https://github.com/phlohouse/phlo/issues/1877))
- phlo: let agents ask for everything a person can do ([#1876](https://github.com/phlohouse/phlo/issues/1876))
- phlo: let the chat ask for everything an agent can ([#1881](https://github.com/phlohouse/phlo/issues/1881))
- phlo: check for a newer phlo when the Upgrades page opens ([#1885](https://github.com/phlohouse/phlo/issues/1885))
- phlo: let people resize the menu, Ask phlo and every panel ([#1886](https://github.com/phlohouse/phlo/issues/1886))
- phlo: let Ask phlo open pages, choose for itself and answer once ([#1887](https://github.com/phlohouse/phlo/issues/1887))
- phlo: work on a puddle and a pond, through phlo's API ([#1890](https://github.com/phlohouse/phlo/issues/1890))
- phlo: let Ask phlo search the web and read pages ([#1891](https://github.com/phlohouse/phlo/issues/1891))
- phlo: give Ask phlo a page of its own ([#1897](https://github.com/phlohouse/phlo/issues/1897))
- phlo: let Ask phlo know what phlo can do from the start ([#1895](https://github.com/phlohouse/phlo/issues/1895))
- phlo: approve all actions of an Ask phlo chat ([#1900](https://github.com/phlohouse/phlo/issues/1900))
- phlo: open pages beside each other ([#1902](https://github.com/phlohouse/phlo/issues/1902))
- phlo: show a load of many days as one job ([#1903](https://github.com/phlohouse/phlo/issues/1903))
- phlo: show alerts in Observatory itself, without a restart ([#1909](https://github.com/phlohouse/phlo/issues/1909))
- phlo: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo: open Observatory and the tools of a puddle by name ([#1914](https://github.com/phlohouse/phlo/issues/1914))
- phlo: share a puddle's Observatory through Tailscale, with a role per name ([#1908](https://github.com/phlohouse/phlo/issues/1908))
- phlo: run a puddle on Fly.io, on a machine that sleeps between loads ([#1915](https://github.com/phlohouse/phlo/issues/1915))
- phlo: share a puddle on Fly.io through Tailscale ([#1916](https://github.com/phlohouse/phlo/issues/1916))
- phlo: name a table's owner where the page shows it ([#1923](https://github.com/phlohouse/phlo/issues/1923))
- phlo: set limits, descriptions, metrics and owners where they are missing ([#1927](https://github.com/phlohouse/phlo/issues/1927))
- phlo: support pgweb and let it only read ([#1933](https://github.com/phlohouse/phlo/issues/1933))
- phlo: give jobs names that people know, and let Ask phlo change them ([#1934](https://github.com/phlohouse/phlo/issues/1934))
- phlo: turn assets and jobs off and on ([#1935](https://github.com/phlohouse/phlo/issues/1935))
- phlo: add reports that rebuild after their tables load ([#1941](https://github.com/phlohouse/phlo/issues/1941))
- phlo: load Excel workbooks that share a layout into typed tables ([#1947](https://github.com/phlohouse/phlo/issues/1947))
- phlo: let one change hold several models ([#1949](https://github.com/phlohouse/phlo/issues/1949))
- phlo: follow what people start in a bar on every page ([#1951](https://github.com/phlohouse/phlo/issues/1951))
- phlo: load the workbooks that fit and point at the exact wrong cell ([#1953](https://github.com/phlohouse/phlo/issues/1953))
- phlo: name what an Excel form holds on the sheet itself ([#1954](https://github.com/phlohouse/phlo/issues/1954))
- phlo: show which domain each table belongs to ([#1957](https://github.com/phlohouse/phlo/issues/1957))
- phlo: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo: make a puddle what phlo init creates by default ([#1963](https://github.com/phlohouse/phlo/issues/1963))
- phlo: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo: show problems where they are, instead of incidents ([#1984](https://github.com/phlohouse/phlo/issues/1984))
- phlo: make GitHub and Jira issues from problems and requests ([#1987](https://github.com/phlohouse/phlo/issues/1987))
- phlo: let Ask phlo look into a problem and help write about it ([#1989](https://github.com/phlohouse/phlo/issues/1989))
- phlo: name Observatory's assistant Flo ([#1994](https://github.com/phlohouse/phlo/issues/1994))
- phlo: leave dbt out of a puddle or pond that does not use it ([#2004](https://github.com/phlohouse/phlo/issues/2004))
- phlo: set reports in Observatory's Geist ([#2013](https://github.com/phlohouse/phlo/issues/2013))
- phlo: read several days of a backfill at once ([#2012](https://github.com/phlohouse/phlo/issues/2012))
- phlo: let Flo install what it needs, and go on after a restart ([#2015](https://github.com/phlohouse/phlo/issues/2015))
- phlo: try phlo as one file, with a small launcher ([#2005](https://github.com/phlohouse/phlo/issues/2005))
- phlo: choose the graphs on Home ([#2017](https://github.com/phlohouse/phlo/issues/2017))
- phlo: let the theme follow the system ([#2021](https://github.com/phlohouse/phlo/issues/2021))
- phlo: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo: publish a whole data product in one step ([#2027](https://github.com/phlohouse/phlo/issues/2027))
- phlo: give phlo a timetable for its own jobs, with backups and a daily look for updates ([#2032](https://github.com/phlohouse/phlo/issues/2032))
- phlo: tidy tables and delete old data on phlo's own timetable ([#2034](https://github.com/phlohouse/phlo/issues/2034))
- phlo: let Flo look into problems and phlo make and close issues by itself ([#2035](https://github.com/phlohouse/phlo/issues/2035))
- phlo: publish the shared parts as an npm package ([#2036](https://github.com/phlohouse/phlo/issues/2036))
- phlo: release the shared UI package on GitHub ([#2039](https://github.com/phlohouse/phlo/issues/2039))
- phlo: a phlo that uv installed runs the project's own phlo ([#2050](https://github.com/phlohouse/phlo/issues/2050))
- phlo: publish the phlo program with each release ([#2048](https://github.com/phlohouse/phlo/issues/2048))
- phlo-airbyte: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-airbyte: connect to an Airbyte you run instead of bundling one ([#1607](https://github.com/phlohouse/phlo/issues/1607))
- phlo-airbyte: change_tracking policy for full-refetch sources ([#1628](https://github.com/phlohouse/phlo/issues/1628))
- phlo-airbyte: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-airbyte: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-airbyte: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-airbyte: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-airbyte: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-airbyte: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-airflow: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo-airflow: write-audit-publish and approve= on Airflow ([#1581](https://github.com/phlohouse/phlo/issues/1581))
- phlo-airflow: run the Observatory on Airflow through an orchestrator read model ([#1585](https://github.com/phlohouse/phlo/issues/1585))
- phlo-airflow: keep cron and watch running with WAP and wait for publication ([#1594](https://github.com/phlohouse/phlo/issues/1594))
- phlo-airflow: squash dbt build snapshots and label writes with their logical date ([#1627](https://github.com/phlohouse/phlo/issues/1627))
- phlo-airflow: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-airflow: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-airflow: try a model change on a private copy of the lake ([#1656](https://github.com/phlohouse/phlo/issues/1656))
- phlo-airflow: add SeaweedFS as an object store, with or without Docker ([#1654](https://github.com/phlohouse/phlo/issues/1654))
- phlo-airflow: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-airflow: move a project between stacks with one command ([#1663](https://github.com/phlohouse/phlo/issues/1663))
- phlo-airflow: run lakehouse stacks, the Observatory and Write-Audit-Publish on DBOS ([#1667](https://github.com/phlohouse/phlo/issues/1667))
- phlo-airflow: name the stacks puddle, pond and lake, and add pond ([#1670](https://github.com/phlohouse/phlo/issues/1670))
- phlo-airflow: try a model change on a puddle and a pond ([#1672](https://github.com/phlohouse/phlo/issues/1672))
- phlo-airflow: put a version of the project live with phlo deploy ([#1692](https://github.com/phlohouse/phlo/issues/1692))
- phlo-airflow: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-airflow: rebuild SQL models on a schedule, and teach Phlo with one real project ([#1704](https://github.com/phlohouse/phlo/issues/1704))
- phlo-airflow: let a project choose its time zone ([#1734](https://github.com/phlohouse/phlo/issues/1734))
- phlo-airflow: do the steps that people had to do by hand ([#1742](https://github.com/phlohouse/phlo/issues/1742))
- phlo-airflow: have the project's model read texts in SQL ([#1792](https://github.com/phlohouse/phlo/issues/1792))
- phlo-airflow: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-airflow: show a load of many days as one job ([#1903](https://github.com/phlohouse/phlo/issues/1903))
- phlo-airflow: show alerts in Observatory itself, without a restart ([#1909](https://github.com/phlohouse/phlo/issues/1909))
- phlo-airflow: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-airflow: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-airflow: give jobs names that people know, and let Ask phlo change them ([#1934](https://github.com/phlohouse/phlo/issues/1934))
- phlo-airflow: turn assets and jobs off and on ([#1935](https://github.com/phlohouse/phlo/issues/1935))
- phlo-airflow: add reports that rebuild after their tables load ([#1941](https://github.com/phlohouse/phlo/issues/1941))
- phlo-airflow: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-airflow: make a puddle what phlo init creates by default ([#1963](https://github.com/phlohouse/phlo/issues/1963))
- phlo-airflow: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-airflow: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-airflow: give phlo a timetable for its own jobs, with backups and a daily look for updates ([#2032](https://github.com/phlohouse/phlo/issues/2032))
- phlo-airflow: tidy tables and delete old data on phlo's own timetable ([#2034](https://github.com/phlohouse/phlo/issues/2034))
- phlo-alerting: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-alerting: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-alerting: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-alerting: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-alerting: split phlo.yaml and phlo.toml over several files ([#1743](https://github.com/phlohouse/phlo/issues/1743))
- phlo-alerting: show when the lakehouse's computer runs short ([#1769](https://github.com/phlohouse/phlo/issues/1769))
- phlo-alerting: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-alerting: show alerts in Observatory itself, without a restart ([#1909](https://github.com/phlohouse/phlo/issues/1909))
- phlo-alerting: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-alerting: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-alerting: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo-alerting: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-alloy: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-alloy: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-alloy: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-alloy: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-alloy: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-alloy: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-api: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-api: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-api: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-api: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-api: let packages extend service images instead of naming them in core Dockerfiles ([#1532](https://github.com/phlohouse/phlo/issues/1532))
- phlo-api: let access_policies limit users to allow-listed tables ([#1550](https://github.com/phlohouse/phlo/issues/1550))
- phlo-api: record who published a run and what ran on its commit ([#1573](https://github.com/phlohouse/phlo/issues/1573))
- phlo-api: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo-api: Snowflake as a query engine and phlo-transform target ([#1580](https://github.com/phlohouse/phlo/issues/1580))
- phlo-api: write-audit-publish and approve= on Airflow ([#1581](https://github.com/phlohouse/phlo/issues/1581))
- phlo-api: run the Observatory on Airflow through an orchestrator read model ([#1585](https://github.com/phlohouse/phlo/issues/1585))
- phlo-api: make phlo-transform part of the blessed core ([#1584](https://github.com/phlohouse/phlo/issues/1584))
- phlo-api: add phlo monitor, a live terminal view of the lakehouse ([#1609](https://github.com/phlohouse/phlo/issues/1609))
- phlo-api: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-api: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-api: support Python 3.14 and keep projects off 3.15 until its wheels exist ([#1646](https://github.com/phlohouse/phlo/issues/1646))
- phlo-api: try a model change on a private copy of the lake ([#1656](https://github.com/phlohouse/phlo/issues/1656))
- phlo-api: add SeaweedFS as an object store, with or without Docker ([#1654](https://github.com/phlohouse/phlo/issues/1654))
- phlo-api: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-api: run lakehouse stacks, the Observatory and Write-Audit-Publish on DBOS ([#1667](https://github.com/phlohouse/phlo/issues/1667))
- phlo-api: add Observatory to a puddle without Docker ([#1678](https://github.com/phlohouse/phlo/issues/1678))
- phlo-api: new menu, Home, runs grouped by cause and full-width logs ([#1682](https://github.com/phlohouse/phlo/issues/1682))
- phlo-api: query tables and metrics from agents, and keep rejected rows ([#1683](https://github.com/phlohouse/phlo/issues/1683))
- phlo-api: find tables by team, a page that says how a table is doing, and a map ([#1691](https://github.com/phlohouse/phlo/issues/1691))
- phlo-api: cover the whole lakehouse and need no token without sign-in ([#1694](https://github.com/phlohouse/phlo/issues/1694))
- phlo-api: turn a file into a table, with checks, a schedule and an undo ([#1695](https://github.com/phlohouse/phlo/issues/1695))
- phlo-api: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-api: ask, keep, and change models from the page ([#1706](https://github.com/phlohouse/phlo/issues/1706))
- phlo-api: back up, go back, and upgrade from the page ([#1712](https://github.com/phlohouse/phlo/issues/1712))
- phlo-api: show a list beside its details, and far more on each page ([#1716](https://github.com/phlohouse/phlo/issues/1716))
- phlo-api: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-api: bring the other pages to the denser layout ([#1722](https://github.com/phlohouse/phlo/issues/1722))
- phlo-api: passwords and keys, and people and access ([#1723](https://github.com/phlohouse/phlo/issues/1723))
- phlo-api: change the lakehouse's settings from a page ([#1725](https://github.com/phlohouse/phlo/issues/1725))
- phlo-api: run models after the loads that write their tables ([#1729](https://github.com/phlohouse/phlo/issues/1729))
- phlo-api: a terminal on the lakehouse's computer ([#1731](https://github.com/phlohouse/phlo/issues/1731))
- phlo-api: let the roles other than admin do their work ([#1732](https://github.com/phlohouse/phlo/issues/1732))
- phlo-api: let a project choose its time zone ([#1734](https://github.com/phlohouse/phlo/issues/1734))
- phlo-api: connect BI and SQL tools to a puddle or pond ([#1747](https://github.com/phlohouse/phlo/issues/1747))
- phlo-api: split phlo.yaml and phlo.toml over several files ([#1743](https://github.com/phlohouse/phlo/issues/1743))
- phlo-api: change data and access with SQL, and work in one role ([#1749](https://github.com/phlohouse/phlo/issues/1749))
- phlo-api: hide data by role, and save data frames and settings with SQL ([#1757](https://github.com/phlohouse/phlo/issues/1757))
- phlo-api: run the commands that pages show ([#1767](https://github.com/phlohouse/phlo/issues/1767))
- phlo-api: fill Home with the last day's metrics, loads and runs ([#1768](https://github.com/phlohouse/phlo/issues/1768))
- phlo-api: turn on terminals and show passwords at the lakehouse's own computer ([#1770](https://github.com/phlohouse/phlo/issues/1770))
- phlo-api: show when the lakehouse's computer runs short ([#1769](https://github.com/phlohouse/phlo/issues/1769))
- phlo-api: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-api: Ask phlo, with model providers of your choice ([#1775](https://github.com/phlohouse/phlo/issues/1775))
- phlo-api: let a small local model do all but the chat, which gets a hosted one ([#1787](https://github.com/phlohouse/phlo/issues/1787))
- phlo-api: suggest columns that look like personal data ([#1790](https://github.com/phlohouse/phlo/issues/1790))
- phlo-api: bring back a table after a DROP ([#1791](https://github.com/phlohouse/phlo/issues/1791))
- phlo-api: tell when a load has far more or fewer rows than usual ([#1789](https://github.com/phlohouse/phlo/issues/1789))
- phlo-api: have the project's model read texts in SQL ([#1792](https://github.com/phlohouse/phlo/issues/1792))
- phlo-api: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-api: show failed loads in notifications ([#1819](https://github.com/phlohouse/phlo/issues/1819))
- phlo-api: stop and start one service from the Services page ([#1823](https://github.com/phlohouse/phlo/issues/1823))
- phlo-api: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-api: let Ask phlo read the project and offer to fix what is wrong ([#1865](https://github.com/phlohouse/phlo/issues/1865))
- phlo-api: let Ask phlo describe every table and column at once ([#1877](https://github.com/phlohouse/phlo/issues/1877))
- phlo-api: let agents ask for everything a person can do ([#1876](https://github.com/phlohouse/phlo/issues/1876))
- phlo-api: let the chat ask for everything an agent can ([#1881](https://github.com/phlohouse/phlo/issues/1881))
- phlo-api: let Ask phlo open pages, choose for itself and answer once ([#1887](https://github.com/phlohouse/phlo/issues/1887))
- phlo-api: work on a puddle and a pond, through phlo's API ([#1890](https://github.com/phlohouse/phlo/issues/1890))
- phlo-api: let Ask phlo search the web and read pages ([#1891](https://github.com/phlohouse/phlo/issues/1891))
- phlo-api: let Ask phlo know what phlo can do from the start ([#1895](https://github.com/phlohouse/phlo/issues/1895))
- phlo-api: approve all actions of an Ask phlo chat ([#1900](https://github.com/phlohouse/phlo/issues/1900))
- phlo-api: open pages beside each other ([#1902](https://github.com/phlohouse/phlo/issues/1902))
- phlo-api: show a load of many days as one job ([#1903](https://github.com/phlohouse/phlo/issues/1903))
- phlo-api: show alerts in Observatory itself, without a restart ([#1909](https://github.com/phlohouse/phlo/issues/1909))
- phlo-api: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-api: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-api: open Observatory and the tools of a puddle by name ([#1914](https://github.com/phlohouse/phlo/issues/1914))
- phlo-api: share a puddle's Observatory through Tailscale, with a role per name ([#1908](https://github.com/phlohouse/phlo/issues/1908))
- phlo-api: name a table's owner where the page shows it ([#1923](https://github.com/phlohouse/phlo/issues/1923))
- phlo-api: set limits, descriptions, metrics and owners where they are missing ([#1927](https://github.com/phlohouse/phlo/issues/1927))
- phlo-api: give jobs names that people know, and let Ask phlo change them ([#1934](https://github.com/phlohouse/phlo/issues/1934))
- phlo-api: turn assets and jobs off and on ([#1935](https://github.com/phlohouse/phlo/issues/1935))
- phlo-api: add reports that rebuild after their tables load ([#1941](https://github.com/phlohouse/phlo/issues/1941))
- phlo-api: load Excel workbooks that share a layout into typed tables ([#1947](https://github.com/phlohouse/phlo/issues/1947))
- phlo-api: let one change hold several models ([#1949](https://github.com/phlohouse/phlo/issues/1949))
- phlo-api: follow what people start in a bar on every page ([#1951](https://github.com/phlohouse/phlo/issues/1951))
- phlo-api: load the workbooks that fit and point at the exact wrong cell ([#1953](https://github.com/phlohouse/phlo/issues/1953))
- phlo-api: name what an Excel form holds on the sheet itself ([#1954](https://github.com/phlohouse/phlo/issues/1954))
- phlo-api: show which domain each table belongs to ([#1957](https://github.com/phlohouse/phlo/issues/1957))
- phlo-api: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-api: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-api: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo-api: show problems where they are, instead of incidents ([#1984](https://github.com/phlohouse/phlo/issues/1984))
- phlo-api: make GitHub and Jira issues from problems and requests ([#1987](https://github.com/phlohouse/phlo/issues/1987))
- phlo-api: let Ask phlo look into a problem and help write about it ([#1989](https://github.com/phlohouse/phlo/issues/1989))
- phlo-api: name Observatory's assistant Flo ([#1994](https://github.com/phlohouse/phlo/issues/1994))
- phlo-api: let Flo install what it needs, and go on after a restart ([#2015](https://github.com/phlohouse/phlo/issues/2015))
- phlo-api: choose the graphs on Home ([#2017](https://github.com/phlohouse/phlo/issues/2017))
- phlo-api: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-api: publish a whole data product in one step ([#2027](https://github.com/phlohouse/phlo/issues/2027))
- phlo-api: give phlo a timetable for its own jobs, with backups and a daily look for updates ([#2032](https://github.com/phlohouse/phlo/issues/2032))
- phlo-api: tidy tables and delete old data on phlo's own timetable ([#2034](https://github.com/phlohouse/phlo/issues/2034))
- phlo-api: let Flo look into problems and phlo make and close issues by itself ([#2035](https://github.com/phlohouse/phlo/issues/2035))
- phlo-azure: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-azure: phlo connect recipes for Cloud Storage and Azure buckets ([#1511](https://github.com/phlohouse/phlo/issues/1511))
- phlo-azure: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-azure: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-azure: make a puddle what phlo init creates by default ([#1963](https://github.com/phlohouse/phlo/issues/1963))
- phlo-azure: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-bigquery: warehouses as Sling, dlt and export connections ([#1631](https://github.com/phlohouse/phlo/issues/1631))
- phlo-bigquery: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-bigquery: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-catalog-plugin: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-catalog-plugin: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-catalog-plugin: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-catalog-plugin: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-catalog-plugin: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-catalog-plugin: run models after the loads that write their tables ([#1729](https://github.com/phlohouse/phlo/issues/1729))
- phlo-catalog-plugin: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-catalog-plugin: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-catalog-plugin: name a table's owner where the page shows it ([#1923](https://github.com/phlohouse/phlo/issues/1923))
- phlo-catalog-plugin: set limits, descriptions, metrics and owners where they are missing ([#1927](https://github.com/phlohouse/phlo/issues/1927))
- phlo-catalog-plugin: show which domain each table belongs to ([#1957](https://github.com/phlohouse/phlo/issues/1957))
- phlo-catalog-plugin: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-catalog-plugin: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-catalog-plugin: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo-catalog-plugin: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-clickhouse: deliver export sets to named destinations ([#1505](https://github.com/phlohouse/phlo/issues/1505))
- phlo-clickhouse: full refresh, daily partitions and engine-reported adapters ([#1579](https://github.com/phlohouse/phlo/issues/1579))
- phlo-clickhouse: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-clickhouse: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-clickhouse: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-clickhouse: try a model change on a puddle and a pond ([#1672](https://github.com/phlohouse/phlo/issues/1672))
- phlo-clickhouse: add Observatory to a puddle without Docker ([#1678](https://github.com/phlohouse/phlo/issues/1678))
- phlo-clickhouse: query tables and metrics from agents, and keep rejected rows ([#1683](https://github.com/phlohouse/phlo/issues/1683))
- phlo-clickhouse: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-clickhouse: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-clickhouse: do the steps that people had to do by hand ([#1742](https://github.com/phlohouse/phlo/issues/1742))
- phlo-clickhouse: bring back a table after a DROP ([#1791](https://github.com/phlohouse/phlo/issues/1791))
- phlo-clickhouse: have the project's model read texts in SQL ([#1792](https://github.com/phlohouse/phlo/issues/1792))
- phlo-clickhouse: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-clickhouse: bring back one table from a backup ([#1824](https://github.com/phlohouse/phlo/issues/1824))
- phlo-clickhouse: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-clickhouse: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-clickhouse: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-clickhouse: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-clickstack: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-clickstack: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-clickstack: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-clickstack: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-clickstack: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-clickstack: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-clickstack: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-clickstack: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-clickstack: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-clickstack: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-core-plugins: deliver export sets to named destinations ([#1505](https://github.com/phlohouse/phlo/issues/1505))
- phlo-core-plugins: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-core-plugins: set up a language model from Observatory or one command ([#1863](https://github.com/phlohouse/phlo/issues/1863))
- phlo-core-plugins: share a puddle's Observatory through Tailscale, with a role per name ([#1908](https://github.com/phlohouse/phlo/issues/1908))
- phlo-core-plugins: run a puddle on Fly.io, on a machine that sleeps between loads ([#1915](https://github.com/phlohouse/phlo/issues/1915))
- phlo-core-plugins: share a puddle on Fly.io through Tailscale ([#1916](https://github.com/phlohouse/phlo/issues/1916))
- phlo-core-plugins: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-core-plugins: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-core-plugins: name Observatory's assistant Flo ([#1994](https://github.com/phlohouse/phlo/issues/1994))
- phlo-core-plugins: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-dagster: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-dagster: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-dagster: let packages extend service images instead of naming them in core Dockerfiles ([#1532](https://github.com/phlohouse/phlo/issues/1532))
- phlo-dagster: record who published a run and what ran on its commit ([#1573](https://github.com/phlohouse/phlo/issues/1573))
- phlo-dagster: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo-dagster: write-audit-publish and approve= on Airflow ([#1581](https://github.com/phlohouse/phlo/issues/1581))
- phlo-dagster: run the Observatory on Airflow through an orchestrator read model ([#1585](https://github.com/phlohouse/phlo/issues/1585))
- phlo-dagster: make phlo-transform part of the blessed core ([#1584](https://github.com/phlohouse/phlo/issues/1584))
- phlo-dagster: launch a WAP run for an asset selection ([#1591](https://github.com/phlohouse/phlo/issues/1591))
- phlo-dagster: keep cron and watch running with WAP enabled ([#1592](https://github.com/phlohouse/phlo/issues/1592))
- phlo-dagster: let phlo materialize wait for a WAP run to be published ([#1593](https://github.com/phlohouse/phlo/issues/1593))
- phlo-dagster: keep cron and watch running with WAP and wait for publication ([#1594](https://github.com/phlohouse/phlo/issues/1594))
- phlo-dagster: add phlo monitor, a live terminal view of the lakehouse ([#1609](https://github.com/phlohouse/phlo/issues/1609))
- phlo-dagster: squash dbt build snapshots and label writes with their logical date ([#1627](https://github.com/phlohouse/phlo/issues/1627))
- phlo-dagster: overview first, one key scheme, readings a second old ([#1629](https://github.com/phlohouse/phlo/issues/1629))
- phlo-dagster: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-dagster: confirm destructive commands, JSON errors on stderr, global options anywhere ([#1634](https://github.com/phlohouse/phlo/issues/1634))
- phlo-dagster: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-dagster: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-dagster: try a model change on a private copy of the lake ([#1656](https://github.com/phlohouse/phlo/issues/1656))
- phlo-dagster: add SeaweedFS as an object store, with or without Docker ([#1654](https://github.com/phlohouse/phlo/issues/1654))
- phlo-dagster: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-dagster: move a project between stacks with one command ([#1663](https://github.com/phlohouse/phlo/issues/1663))
- phlo-dagster: name the stacks puddle, pond and lake, and add pond ([#1670](https://github.com/phlohouse/phlo/issues/1670))
- phlo-dagster: try a model change on a puddle and a pond ([#1672](https://github.com/phlohouse/phlo/issues/1672))
- phlo-dagster: put a version of the project live with phlo deploy ([#1692](https://github.com/phlohouse/phlo/issues/1692))
- phlo-dagster: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-dagster: ask, keep, and change models from the page ([#1706](https://github.com/phlohouse/phlo/issues/1706))
- phlo-dagster: show a list beside its details, and far more on each page ([#1716](https://github.com/phlohouse/phlo/issues/1716))
- phlo-dagster: change the lakehouse's settings from a page ([#1725](https://github.com/phlohouse/phlo/issues/1725))
- phlo-dagster: let a project choose its time zone ([#1734](https://github.com/phlohouse/phlo/issues/1734))
- phlo-dagster: do the steps that people had to do by hand ([#1742](https://github.com/phlohouse/phlo/issues/1742))
- phlo-dagster: Ask phlo, with model providers of your choice ([#1775](https://github.com/phlohouse/phlo/issues/1775))
- phlo-dagster: tell when a load has far more or fewer rows than usual ([#1789](https://github.com/phlohouse/phlo/issues/1789))
- phlo-dagster: have the project's model read texts in SQL ([#1792](https://github.com/phlohouse/phlo/issues/1792))
- phlo-dagster: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-dagster: let the chat ask for everything an agent can ([#1881](https://github.com/phlohouse/phlo/issues/1881))
- phlo-dagster: show a load of many days as one job ([#1903](https://github.com/phlohouse/phlo/issues/1903))
- phlo-dagster: show alerts in Observatory itself, without a restart ([#1909](https://github.com/phlohouse/phlo/issues/1909))
- phlo-dagster: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-dagster: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-dagster: set limits, descriptions, metrics and owners where they are missing ([#1927](https://github.com/phlohouse/phlo/issues/1927))
- phlo-dagster: give jobs names that people know, and let Ask phlo change them ([#1934](https://github.com/phlohouse/phlo/issues/1934))
- phlo-dagster: turn assets and jobs off and on ([#1935](https://github.com/phlohouse/phlo/issues/1935))
- phlo-dagster: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-dagster: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-dagster: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo-dagster: show problems where they are, instead of incidents ([#1984](https://github.com/phlohouse/phlo/issues/1984))
- phlo-dagster: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-dagster: give phlo a timetable for its own jobs, with backups and a daily look for updates ([#2032](https://github.com/phlohouse/phlo/issues/2032))
- phlo-dagster: tidy tables and delete old data on phlo's own timetable ([#2034](https://github.com/phlohouse/phlo/issues/2034))
- phlo-databricks: warehouses as Sling, dlt and export connections ([#1631](https://github.com/phlohouse/phlo/issues/1631))
- phlo-databricks: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-databricks: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-dbos: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-dbos: run lakehouse stacks, the Observatory and Write-Audit-Publish on DBOS ([#1667](https://github.com/phlohouse/phlo/issues/1667))
- phlo-dbos: name the stacks puddle, pond and lake, and add pond ([#1670](https://github.com/phlohouse/phlo/issues/1670))
- phlo-dbos: try a model change on a puddle and a pond ([#1672](https://github.com/phlohouse/phlo/issues/1672))
- phlo-dbos: add Observatory to a puddle without Docker ([#1678](https://github.com/phlohouse/phlo/issues/1678))
- phlo-dbos: query tables and metrics from agents, and keep rejected rows ([#1683](https://github.com/phlohouse/phlo/issues/1683))
- phlo-dbos: put a version of the project live with phlo deploy ([#1692](https://github.com/phlohouse/phlo/issues/1692))
- phlo-dbos: cover the whole lakehouse and need no token without sign-in ([#1694](https://github.com/phlohouse/phlo/issues/1694))
- phlo-dbos: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-dbos: ask, keep, and change models from the page ([#1706](https://github.com/phlohouse/phlo/issues/1706))
- phlo-dbos: change the lakehouse's settings from a page ([#1725](https://github.com/phlohouse/phlo/issues/1725))
- phlo-dbos: run models after the loads that write their tables ([#1729](https://github.com/phlohouse/phlo/issues/1729))
- phlo-dbos: let a project choose its time zone ([#1734](https://github.com/phlohouse/phlo/issues/1734))
- phlo-dbos: do the steps that people had to do by hand ([#1742](https://github.com/phlohouse/phlo/issues/1742))
- phlo-dbos: change data and access with SQL, and work in one role ([#1749](https://github.com/phlohouse/phlo/issues/1749))
- phlo-dbos: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-dbos: have the project's model read texts in SQL ([#1792](https://github.com/phlohouse/phlo/issues/1792))
- phlo-dbos: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-dbos: publish chosen tables to the project's own PostgreSQL on every stack ([#1854](https://github.com/phlohouse/phlo/issues/1854))
- phlo-dbos: work on a puddle and a pond, through phlo's API ([#1890](https://github.com/phlohouse/phlo/issues/1890))
- phlo-dbos: let Ask phlo search the web and read pages ([#1891](https://github.com/phlohouse/phlo/issues/1891))
- phlo-dbos: show a load of many days as one job ([#1903](https://github.com/phlohouse/phlo/issues/1903))
- phlo-dbos: show alerts in Observatory itself, without a restart ([#1909](https://github.com/phlohouse/phlo/issues/1909))
- phlo-dbos: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-dbos: run a puddle on Fly.io, on a machine that sleeps between loads ([#1915](https://github.com/phlohouse/phlo/issues/1915))
- phlo-dbos: set limits, descriptions, metrics and owners where they are missing ([#1927](https://github.com/phlohouse/phlo/issues/1927))
- phlo-dbos: give jobs names that people know, and let Ask phlo change them ([#1934](https://github.com/phlohouse/phlo/issues/1934))
- phlo-dbos: turn assets and jobs off and on ([#1935](https://github.com/phlohouse/phlo/issues/1935))
- phlo-dbos: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-dbos: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-dbos: show problems where they are, instead of incidents ([#1984](https://github.com/phlohouse/phlo/issues/1984))
- phlo-dbos: read several days of a backfill at once ([#2012](https://github.com/phlohouse/phlo/issues/2012))
- phlo-dbos: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-dbos: give phlo a timetable for its own jobs, with backups and a daily look for updates ([#2032](https://github.com/phlohouse/phlo/issues/2032))
- phlo-dbos: tidy tables and delete old data on phlo's own timetable ([#2034](https://github.com/phlohouse/phlo/issues/2034))
- phlo-dbt: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo-dbt: make phlo-transform part of the blessed core ([#1584](https://github.com/phlohouse/phlo/issues/1584))
- phlo-dbt: add DUCKLAKE_METADATA_SCHEMA for Postgres catalogues ([#1626](https://github.com/phlohouse/phlo/issues/1626))
- phlo-dbt: squash dbt build snapshots and label writes with their logical date ([#1627](https://github.com/phlohouse/phlo/issues/1627))
- phlo-dbt: adopt existing dbt projects and check SQL portability across engines ([#1630](https://github.com/phlohouse/phlo/issues/1630))
- phlo-dbt: confirm destructive commands, JSON errors on stderr, global options anywhere ([#1634](https://github.com/phlohouse/phlo/issues/1634))
- phlo-dbt: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-dbt: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-dbt: try a model change on a private copy of the lake ([#1656](https://github.com/phlohouse/phlo/issues/1656))
- phlo-dbt: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-dbt: move a project between stacks with one command ([#1663](https://github.com/phlohouse/phlo/issues/1663))
- phlo-dbt: find tables by team, a page that says how a table is doing, and a map ([#1691](https://github.com/phlohouse/phlo/issues/1691))
- phlo-dbt: put a version of the project live with phlo deploy ([#1692](https://github.com/phlohouse/phlo/issues/1692))
- phlo-dbt: rebuild SQL models on a schedule, and teach Phlo with one real project ([#1704](https://github.com/phlohouse/phlo/issues/1704))
- phlo-dbt: ask, keep, and change models from the page ([#1706](https://github.com/phlohouse/phlo/issues/1706))
- phlo-dbt: run models after the loads that write their tables ([#1729](https://github.com/phlohouse/phlo/issues/1729))
- phlo-dbt: do the steps that people had to do by hand ([#1742](https://github.com/phlohouse/phlo/issues/1742))
- phlo-dbt: change data and access with SQL, and work in one role ([#1749](https://github.com/phlohouse/phlo/issues/1749))
- phlo-dbt: Ask phlo, with model providers of your choice ([#1775](https://github.com/phlohouse/phlo/issues/1775))
- phlo-dbt: bring back a table after a DROP ([#1791](https://github.com/phlohouse/phlo/issues/1791))
- phlo-dbt: have the project's model read texts in SQL ([#1792](https://github.com/phlohouse/phlo/issues/1792))
- phlo-dbt: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-dbt: let Ask phlo describe every table and column at once ([#1877](https://github.com/phlohouse/phlo/issues/1877))
- phlo-dbt: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-dbt: show which domain each table belongs to ([#1957](https://github.com/phlohouse/phlo/issues/1957))
- phlo-dbt: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-dbt: make a puddle what phlo init creates by default ([#1963](https://github.com/phlohouse/phlo/issues/1963))
- phlo-dbt: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-dbt: show problems where they are, instead of incidents ([#1984](https://github.com/phlohouse/phlo/issues/1984))
- phlo-dbt: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-delta: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-delta: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-delta: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-delta: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-delta: query tables and metrics from agents, and keep rejected rows ([#1683](https://github.com/phlohouse/phlo/issues/1683))
- phlo-delta: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-delta: bring back one table from a backup ([#1824](https://github.com/phlohouse/phlo/issues/1824))
- phlo-delta: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-delta: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-delta: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-dlt: change_tracking policy for full-refetch sources ([#1628](https://github.com/phlohouse/phlo/issues/1628))
- phlo-dlt: adopt existing dbt projects and check SQL portability across engines ([#1630](https://github.com/phlohouse/phlo/issues/1630))
- phlo-dlt: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-dlt: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-dlt: add Observatory to a puddle without Docker ([#1678](https://github.com/phlohouse/phlo/issues/1678))
- phlo-dlt: query tables and metrics from agents, and keep rejected rows ([#1683](https://github.com/phlohouse/phlo/issues/1683))
- phlo-dlt: turn a file into a table, with checks, a schedule and an undo ([#1695](https://github.com/phlohouse/phlo/issues/1695))
- phlo-dlt: do the steps that people had to do by hand ([#1742](https://github.com/phlohouse/phlo/issues/1742))
- phlo-dlt: change data and access with SQL, and work in one role ([#1749](https://github.com/phlohouse/phlo/issues/1749))
- phlo-dlt: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-dlt: let Ask phlo know what phlo can do from the start ([#1895](https://github.com/phlohouse/phlo/issues/1895))
- phlo-dlt: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-dlt: load Excel workbooks that share a layout into typed tables ([#1947](https://github.com/phlohouse/phlo/issues/1947))
- phlo-dlt: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-dlt: make a puddle what phlo init creates by default ([#1963](https://github.com/phlohouse/phlo/issues/1963))
- phlo-dlt: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-dlt: read several days of a backfill at once ([#2012](https://github.com/phlohouse/phlo/issues/2012))
- phlo-dlt: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-duckdb: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-duckdb: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-duckdb: let access_policies limit users to allow-listed tables ([#1550](https://github.com/phlohouse/phlo/issues/1550))
- phlo-duckdb: keep the lake's data in an S3-compatible bucket ([#1618](https://github.com/phlohouse/phlo/issues/1618))
- phlo-duckdb: add DUCKLAKE_METADATA_SCHEMA for Postgres catalogues ([#1626](https://github.com/phlohouse/phlo/issues/1626))
- phlo-duckdb: adopt existing dbt projects and check SQL portability across engines ([#1630](https://github.com/phlohouse/phlo/issues/1630))
- phlo-duckdb: confirm destructive commands, JSON errors on stderr, global options anywhere ([#1634](https://github.com/phlohouse/phlo/issues/1634))
- phlo-duckdb: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-duckdb: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-duckdb: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-duckdb: try a model change on a private copy of the lake ([#1656](https://github.com/phlohouse/phlo/issues/1656))
- phlo-duckdb: name the stacks puddle, pond and lake, and add pond ([#1670](https://github.com/phlohouse/phlo/issues/1670))
- phlo-duckdb: try a model change on a puddle and a pond ([#1672](https://github.com/phlohouse/phlo/issues/1672))
- phlo-duckdb: query tables and metrics from agents, and keep rejected rows ([#1683](https://github.com/phlohouse/phlo/issues/1683))
- phlo-duckdb: find tables by team, a page that says how a table is doing, and a map ([#1691](https://github.com/phlohouse/phlo/issues/1691))
- phlo-duckdb: turn a file into a table, with checks, a schedule and an undo ([#1695](https://github.com/phlohouse/phlo/issues/1695))
- phlo-duckdb: do the steps that people had to do by hand ([#1742](https://github.com/phlohouse/phlo/issues/1742))
- phlo-duckdb: connect BI and SQL tools to a puddle or pond ([#1747](https://github.com/phlohouse/phlo/issues/1747))
- phlo-duckdb: split phlo.yaml and phlo.toml over several files ([#1743](https://github.com/phlohouse/phlo/issues/1743))
- phlo-duckdb: change data and access with SQL, and work in one role ([#1749](https://github.com/phlohouse/phlo/issues/1749))
- phlo-duckdb: hide data by role, and save data frames and settings with SQL ([#1757](https://github.com/phlohouse/phlo/issues/1757))
- phlo-duckdb: keep a lake's catalogue in MotherDuck ([#1844](https://github.com/phlohouse/phlo/issues/1844))
- phlo-duckdb: work on a puddle and a pond, through phlo's API ([#1890](https://github.com/phlohouse/phlo/issues/1890))
- phlo-duckdb: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-duckdb: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-duckdb: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-ducklake: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-ducklake: make phlo-transform part of the blessed core ([#1584](https://github.com/phlohouse/phlo/issues/1584))
- phlo-ducklake: keep the lake's data in an S3-compatible bucket ([#1618](https://github.com/phlohouse/phlo/issues/1618))
- phlo-ducklake: add DUCKLAKE_METADATA_SCHEMA for Postgres catalogues ([#1626](https://github.com/phlohouse/phlo/issues/1626))
- phlo-ducklake: squash dbt build snapshots and label writes with their logical date ([#1627](https://github.com/phlohouse/phlo/issues/1627))
- phlo-ducklake: change_tracking policy for full-refetch sources ([#1628](https://github.com/phlohouse/phlo/issues/1628))
- phlo-ducklake: adopt existing dbt projects and check SQL portability across engines ([#1630](https://github.com/phlohouse/phlo/issues/1630))
- phlo-ducklake: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-ducklake: try a model change on a private copy of the lake ([#1656](https://github.com/phlohouse/phlo/issues/1656))
- phlo-ducklake: add SeaweedFS as an object store, with or without Docker ([#1654](https://github.com/phlohouse/phlo/issues/1654))
- phlo-ducklake: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-ducklake: name the stacks puddle, pond and lake, and add pond ([#1670](https://github.com/phlohouse/phlo/issues/1670))
- phlo-ducklake: add Observatory to a puddle without Docker ([#1678](https://github.com/phlohouse/phlo/issues/1678))
- phlo-ducklake: turn a file into a table, with checks, a schedule and an undo ([#1695](https://github.com/phlohouse/phlo/issues/1695))
- phlo-ducklake: show what takes up space, and tidy tables ([#1730](https://github.com/phlohouse/phlo/issues/1730))
- phlo-ducklake: a terminal on the lakehouse's computer ([#1731](https://github.com/phlohouse/phlo/issues/1731))
- phlo-ducklake: do the steps that people had to do by hand ([#1742](https://github.com/phlohouse/phlo/issues/1742))
- phlo-ducklake: connect BI and SQL tools to a puddle or pond ([#1747](https://github.com/phlohouse/phlo/issues/1747))
- phlo-ducklake: split phlo.yaml and phlo.toml over several files ([#1743](https://github.com/phlohouse/phlo/issues/1743))
- phlo-ducklake: change data and access with SQL, and work in one role ([#1749](https://github.com/phlohouse/phlo/issues/1749))
- phlo-ducklake: bring back a table after a DROP ([#1791](https://github.com/phlohouse/phlo/issues/1791))
- phlo-ducklake: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-ducklake: bring back one table from a backup ([#1824](https://github.com/phlohouse/phlo/issues/1824))
- phlo-ducklake: move a lake's files to a bucket and back with one command ([#1840](https://github.com/phlohouse/phlo/issues/1840))
- phlo-ducklake: keep a lake's catalogue in MotherDuck ([#1844](https://github.com/phlohouse/phlo/issues/1844))
- phlo-ducklake: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-ducklake: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-ducklake: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo-files: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-files: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-files: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-files: load Excel workbooks that share a layout into typed tables ([#1947](https://github.com/phlohouse/phlo/issues/1947))
- phlo-files: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-files: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-fivetran: change_tracking policy for full-refetch sources ([#1628](https://github.com/phlohouse/phlo/issues/1628))
- phlo-fivetran: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-fivetran: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-fivetran: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-fivetran: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-fivetran: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-fivetran: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-gcs: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-gcs: phlo connect recipes for Cloud Storage and Azure buckets ([#1511](https://github.com/phlohouse/phlo/issues/1511))
- phlo-gcs: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-gcs: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-gcs: make a puddle what phlo init creates by default ([#1963](https://github.com/phlohouse/phlo/issues/1963))
- phlo-gcs: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-github: make GitHub and Jira issues from problems and requests ([#1987](https://github.com/phlohouse/phlo/issues/1987))
- phlo-github: let Flo look into problems and phlo make and close issues by itself ([#2035](https://github.com/phlohouse/phlo/issues/2035))
- phlo-grafana: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-grafana: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-grafana: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-grafana: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-grafana: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-grafana: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-grafana: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-hasura: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-hasura: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-hasura: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-hasura: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-hasura: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-hasura: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-hasura: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-hasura: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-hasura: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-iceberg: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-iceberg: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-iceberg: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-iceberg: run the Observatory on Airflow through an orchestrator read model ([#1585](https://github.com/phlohouse/phlo/issues/1585))
- phlo-iceberg: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-iceberg: try a model change on a private copy of the lake ([#1656](https://github.com/phlohouse/phlo/issues/1656))
- phlo-iceberg: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-iceberg: name the stacks puddle, pond and lake, and add pond ([#1670](https://github.com/phlohouse/phlo/issues/1670))
- phlo-iceberg: turn a file into a table, with checks, a schedule and an undo ([#1695](https://github.com/phlohouse/phlo/issues/1695))
- phlo-iceberg: show what takes up space, and tidy tables ([#1730](https://github.com/phlohouse/phlo/issues/1730))
- phlo-iceberg: a terminal on the lakehouse's computer ([#1731](https://github.com/phlohouse/phlo/issues/1731))
- phlo-iceberg: bring back a table after a DROP ([#1791](https://github.com/phlohouse/phlo/issues/1791))
- phlo-iceberg: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-iceberg: bring back one table from a backup ([#1824](https://github.com/phlohouse/phlo/issues/1824))
- phlo-iceberg: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-iceberg: load Excel workbooks that share a layout into typed tables ([#1947](https://github.com/phlohouse/phlo/issues/1947))
- phlo-iceberg: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-iceberg: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-jira: make GitHub and Jira issues from problems and requests ([#1987](https://github.com/phlohouse/phlo/issues/1987))
- phlo-jira: let Flo look into problems and phlo make and close issues by itself ([#2035](https://github.com/phlohouse/phlo/issues/2035))
- phlo-kafka: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-kafka: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-kafka: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-kafka: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-kafka: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-kafka: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-kafka: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-lineage: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-lineage: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-lineage: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-lineage: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-lineage: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-lineage: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-lineage: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-lineage: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-lineage: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo-lineage: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-loki: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-loki: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-loki: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-loki: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-loki: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-loki: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-loki: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo-mcp: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-mcp: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-mcp: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-mcp: query tables and metrics from agents, and keep rejected rows ([#1683](https://github.com/phlohouse/phlo/issues/1683))
- phlo-mcp: cover the whole lakehouse and need no token without sign-in ([#1694](https://github.com/phlohouse/phlo/issues/1694))
- phlo-mcp: ask, keep, and change models from the page ([#1706](https://github.com/phlohouse/phlo/issues/1706))
- phlo-mcp: change data and access with SQL, and work in one role ([#1749](https://github.com/phlohouse/phlo/issues/1749))
- phlo-mcp: bring back a table after a DROP ([#1791](https://github.com/phlohouse/phlo/issues/1791))
- phlo-mcp: have the project's model read texts in SQL ([#1792](https://github.com/phlohouse/phlo/issues/1792))
- phlo-mcp: let agents ask for everything a person can do ([#1876](https://github.com/phlohouse/phlo/issues/1876))
- phlo-mcp: show which domain each table belongs to ([#1957](https://github.com/phlohouse/phlo/issues/1957))
- phlo-mcp: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-mcp: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-mcp: show problems where they are, instead of incidents ([#1984](https://github.com/phlohouse/phlo/issues/1984))
- phlo-mcp: let Ask phlo look into a problem and help write about it ([#1989](https://github.com/phlohouse/phlo/issues/1989))
- phlo-mcp: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-minio: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-minio: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-minio: add services init --secure and warn on open access where hardening is expected ([#1548](https://github.com/phlohouse/phlo/issues/1548))
- phlo-minio: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-minio: add SeaweedFS as an object store, with or without Docker ([#1654](https://github.com/phlohouse/phlo/issues/1654))
- phlo-minio: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-minio: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-minio: bring back one table from a backup ([#1824](https://github.com/phlohouse/phlo/issues/1824))
- phlo-minio: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-minio: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-minio: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-minio: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-monitor: add phlo monitor, a live terminal view of the lakehouse ([#1609](https://github.com/phlohouse/phlo/issues/1609))
- phlo-monitor: overview first, one key scheme, readings a second old ([#1629](https://github.com/phlohouse/phlo/issues/1629))
- phlo-monitor: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-monitor: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-monitor: let the roles other than admin do their work ([#1732](https://github.com/phlohouse/phlo/issues/1732))
- phlo-monitor: give jobs names that people know, and let Ask phlo change them ([#1934](https://github.com/phlohouse/phlo/issues/1934))
- phlo-monitor: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-monitor: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-nessie: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-nessie: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-nessie: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-nessie: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-nessie: phlo connect recipes for Cloud Storage and Azure buckets ([#1511](https://github.com/phlohouse/phlo/issues/1511))
- phlo-nessie: add services init --secure and warn on open access where hardening is expected ([#1548](https://github.com/phlohouse/phlo/issues/1548))
- phlo-nessie: record who published a run and what ran on its commit ([#1573](https://github.com/phlohouse/phlo/issues/1573))
- phlo-nessie: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-nessie: confirm destructive commands, JSON errors on stderr, global options anywhere ([#1634](https://github.com/phlohouse/phlo/issues/1634))
- phlo-nessie: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-nessie: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-nessie: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-nessie: support Python 3.14 and keep projects off 3.15 until its wheels exist ([#1646](https://github.com/phlohouse/phlo/issues/1646))
- phlo-nessie: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-nessie: run lakehouse stacks, the Observatory and Write-Audit-Publish on DBOS ([#1667](https://github.com/phlohouse/phlo/issues/1667))
- phlo-nessie: new menu, Home, runs grouped by cause and full-width logs ([#1682](https://github.com/phlohouse/phlo/issues/1682))
- phlo-nessie: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-nessie: bring back a table after a DROP ([#1791](https://github.com/phlohouse/phlo/issues/1791))
- phlo-nessie: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-nessie: bring back one table from a backup ([#1824](https://github.com/phlohouse/phlo/issues/1824))
- phlo-nessie: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-nessie: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-nessie: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-nessie: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo-nessie: make GitHub and Jira issues from problems and requests ([#1987](https://github.com/phlohouse/phlo/issues/1987))
- phlo-nessie: let Ask phlo look into a problem and help write about it ([#1989](https://github.com/phlohouse/phlo/issues/1989))
- phlo-nessie: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-oauth2-proxy: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-oauth2-proxy: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-oauth2-proxy: stop and start one service from the Services page ([#1823](https://github.com/phlohouse/phlo/issues/1823))
- phlo-oauth2-proxy: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-oauth2-proxy: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-observatory: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-observatory: let access_policies limit users to allow-listed tables ([#1550](https://github.com/phlohouse/phlo/issues/1550))
- phlo-observatory: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo-observatory: run the Observatory on Airflow through an orchestrator read model ([#1585](https://github.com/phlohouse/phlo/issues/1585))
- phlo-observatory: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-observatory: run lakehouse stacks, the Observatory and Write-Audit-Publish on DBOS ([#1667](https://github.com/phlohouse/phlo/issues/1667))
- phlo-observatory: name the stacks puddle, pond and lake, and add pond ([#1670](https://github.com/phlohouse/phlo/issues/1670))
- phlo-observatory: add Observatory to a puddle without Docker ([#1678](https://github.com/phlohouse/phlo/issues/1678))
- phlo-observatory: new menu, Home, runs grouped by cause and full-width logs ([#1682](https://github.com/phlohouse/phlo/issues/1682))
- phlo-observatory: find tables by team, a page that says how a table is doing, and a map ([#1691](https://github.com/phlohouse/phlo/issues/1691))
- phlo-observatory: turn a file into a table, with checks, a schedule and an undo ([#1695](https://github.com/phlohouse/phlo/issues/1695))
- phlo-observatory: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-observatory: ask, keep, and change models from the page ([#1706](https://github.com/phlohouse/phlo/issues/1706))
- phlo-observatory: back up, go back, and upgrade from the page ([#1712](https://github.com/phlohouse/phlo/issues/1712))
- phlo-observatory: show a list beside its details, and far more on each page ([#1716](https://github.com/phlohouse/phlo/issues/1716))
- phlo-observatory: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-observatory: move to another stack from a page, and show admin pages as list and details ([#1718](https://github.com/phlohouse/phlo/issues/1718))
- phlo-observatory: bring the other pages to the denser layout ([#1722](https://github.com/phlohouse/phlo/issues/1722))
- phlo-observatory: passwords and keys, and people and access ([#1723](https://github.com/phlohouse/phlo/issues/1723))
- phlo-observatory: change the lakehouse's settings from a page ([#1725](https://github.com/phlohouse/phlo/issues/1725))
- phlo-observatory: show what takes up space, and tidy tables ([#1730](https://github.com/phlohouse/phlo/issues/1730))
- phlo-observatory: a terminal on the lakehouse's computer ([#1731](https://github.com/phlohouse/phlo/issues/1731))
- phlo-observatory: let the roles other than admin do their work ([#1732](https://github.com/phlohouse/phlo/issues/1732))
- phlo-observatory: let a project choose its time zone ([#1734](https://github.com/phlohouse/phlo/issues/1734))
- phlo-observatory: do the steps that people had to do by hand ([#1742](https://github.com/phlohouse/phlo/issues/1742))
- phlo-observatory: connect BI and SQL tools to a puddle or pond ([#1747](https://github.com/phlohouse/phlo/issues/1747))
- phlo-observatory: split phlo.yaml and phlo.toml over several files ([#1743](https://github.com/phlohouse/phlo/issues/1743))
- phlo-observatory: change data and access with SQL, and work in one role ([#1749](https://github.com/phlohouse/phlo/issues/1749))
- phlo-observatory: hide data by role, and save data frames and settings with SQL ([#1757](https://github.com/phlohouse/phlo/issues/1757))
- phlo-observatory: run the commands that pages show ([#1767](https://github.com/phlohouse/phlo/issues/1767))
- phlo-observatory: fill Home with the last day's metrics, loads and runs ([#1768](https://github.com/phlohouse/phlo/issues/1768))
- phlo-observatory: turn on terminals and show passwords at the lakehouse's own computer ([#1770](https://github.com/phlohouse/phlo/issues/1770))
- phlo-observatory: show when the lakehouse's computer runs short ([#1769](https://github.com/phlohouse/phlo/issues/1769))
- phlo-observatory: show on Home how full the lakehouse's computer is ([#1773](https://github.com/phlohouse/phlo/issues/1773))
- phlo-observatory: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-observatory: Ask phlo, with model providers of your choice ([#1775](https://github.com/phlohouse/phlo/issues/1775))
- phlo-observatory: let a small local model do all but the chat, which gets a hosted one ([#1787](https://github.com/phlohouse/phlo/issues/1787))
- phlo-observatory: suggest columns that look like personal data ([#1790](https://github.com/phlohouse/phlo/issues/1790))
- phlo-observatory: bring back a table after a DROP ([#1791](https://github.com/phlohouse/phlo/issues/1791))
- phlo-observatory: tell when a load has far more or fewer rows than usual ([#1789](https://github.com/phlohouse/phlo/issues/1789))
- phlo-observatory: have the project's model read texts in SQL ([#1792](https://github.com/phlohouse/phlo/issues/1792))
- phlo-observatory: show failed loads in notifications ([#1819](https://github.com/phlohouse/phlo/issues/1819))
- phlo-observatory: bring back one table from a backup ([#1824](https://github.com/phlohouse/phlo/issues/1824))
- phlo-observatory: stop and start one service from the Services page ([#1823](https://github.com/phlohouse/phlo/issues/1823))
- phlo-observatory: list and add the tools that are only a package ([#1837](https://github.com/phlohouse/phlo/issues/1837))
- phlo-observatory: move a lake's files to a bucket and back with one command ([#1840](https://github.com/phlohouse/phlo/issues/1840))
- phlo-observatory: keep a lake's catalogue in MotherDuck ([#1844](https://github.com/phlohouse/phlo/issues/1844))
- phlo-observatory: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-observatory: show what is new in phlo before an upgrade ([#1861](https://github.com/phlohouse/phlo/issues/1861))
- phlo-observatory: set up a language model from Observatory or one command ([#1863](https://github.com/phlohouse/phlo/issues/1863))
- phlo-observatory: let Ask phlo read the project and offer to fix what is wrong ([#1865](https://github.com/phlohouse/phlo/issues/1865))
- phlo-observatory: let Ask phlo describe every table and column at once ([#1877](https://github.com/phlohouse/phlo/issues/1877))
- phlo-observatory: let agents ask for everything a person can do ([#1876](https://github.com/phlohouse/phlo/issues/1876))
- phlo-observatory: let the chat ask for everything an agent can ([#1881](https://github.com/phlohouse/phlo/issues/1881))
- phlo-observatory: check for a newer phlo when the Upgrades page opens ([#1885](https://github.com/phlohouse/phlo/issues/1885))
- phlo-observatory: let people resize the menu, Ask phlo and every panel ([#1886](https://github.com/phlohouse/phlo/issues/1886))
- phlo-observatory: let Ask phlo open pages, choose for itself and answer once ([#1887](https://github.com/phlohouse/phlo/issues/1887))
- phlo-observatory: let Ask phlo search the web and read pages ([#1891](https://github.com/phlohouse/phlo/issues/1891))
- phlo-observatory: give Ask phlo a page of its own ([#1897](https://github.com/phlohouse/phlo/issues/1897))
- phlo-observatory: approve all actions of an Ask phlo chat ([#1900](https://github.com/phlohouse/phlo/issues/1900))
- phlo-observatory: open pages beside each other ([#1902](https://github.com/phlohouse/phlo/issues/1902))
- phlo-observatory: show a load of many days as one job ([#1903](https://github.com/phlohouse/phlo/issues/1903))
- phlo-observatory: show alerts in Observatory itself, without a restart ([#1909](https://github.com/phlohouse/phlo/issues/1909))
- phlo-observatory: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-observatory: open Observatory and the tools of a puddle by name ([#1914](https://github.com/phlohouse/phlo/issues/1914))
- phlo-observatory: share a puddle's Observatory through Tailscale, with a role per name ([#1908](https://github.com/phlohouse/phlo/issues/1908))
- phlo-observatory: share a puddle on Fly.io through Tailscale ([#1916](https://github.com/phlohouse/phlo/issues/1916))
- phlo-observatory: name a table's owner where the page shows it ([#1923](https://github.com/phlohouse/phlo/issues/1923))
- phlo-observatory: set limits, descriptions, metrics and owners where they are missing ([#1927](https://github.com/phlohouse/phlo/issues/1927))
- phlo-observatory: give jobs names that people know, and let Ask phlo change them ([#1934](https://github.com/phlohouse/phlo/issues/1934))
- phlo-observatory: turn assets and jobs off and on ([#1935](https://github.com/phlohouse/phlo/issues/1935))
- phlo-observatory: add reports that rebuild after their tables load ([#1941](https://github.com/phlohouse/phlo/issues/1941))
- phlo-observatory: load Excel workbooks that share a layout into typed tables ([#1947](https://github.com/phlohouse/phlo/issues/1947))
- phlo-observatory: let one change hold several models ([#1949](https://github.com/phlohouse/phlo/issues/1949))
- phlo-observatory: follow what people start in a bar on every page ([#1951](https://github.com/phlohouse/phlo/issues/1951))
- phlo-observatory: load the workbooks that fit and point at the exact wrong cell ([#1953](https://github.com/phlohouse/phlo/issues/1953))
- phlo-observatory: name what an Excel form holds on the sheet itself ([#1954](https://github.com/phlohouse/phlo/issues/1954))
- phlo-observatory: show which domain each table belongs to ([#1957](https://github.com/phlohouse/phlo/issues/1957))
- phlo-observatory: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-observatory: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-observatory: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo-observatory: show problems where they are, instead of incidents ([#1984](https://github.com/phlohouse/phlo/issues/1984))
- phlo-observatory: make GitHub and Jira issues from problems and requests ([#1987](https://github.com/phlohouse/phlo/issues/1987))
- phlo-observatory: let Ask phlo look into a problem and help write about it ([#1989](https://github.com/phlohouse/phlo/issues/1989))
- phlo-observatory: name Observatory's assistant Flo ([#1994](https://github.com/phlohouse/phlo/issues/1994))
- phlo-observatory: let Flo install what it needs, and go on after a restart ([#2015](https://github.com/phlohouse/phlo/issues/2015))
- phlo-observatory: choose the graphs on Home ([#2017](https://github.com/phlohouse/phlo/issues/2017))
- phlo-observatory: let the theme follow the system ([#2021](https://github.com/phlohouse/phlo/issues/2021))
- phlo-observatory: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-observatory: publish a whole data product in one step ([#2027](https://github.com/phlohouse/phlo/issues/2027))
- phlo-observatory: give phlo a timetable for its own jobs, with backups and a daily look for updates ([#2032](https://github.com/phlohouse/phlo/issues/2032))
- phlo-observatory: tidy tables and delete old data on phlo's own timetable ([#2034](https://github.com/phlohouse/phlo/issues/2034))
- phlo-observatory: let Flo look into problems and phlo make and close issues by itself ([#2035](https://github.com/phlohouse/phlo/issues/2035))
- phlo-observatory: publish the shared parts as an npm package ([#2036](https://github.com/phlohouse/phlo/issues/2036))
- phlo-observatory: try the shared UI package in an app of its own ([#2038](https://github.com/phlohouse/phlo/issues/2038))
- phlo-observatory: release the shared UI package on GitHub ([#2039](https://github.com/phlohouse/phlo/issues/2039))
- phlo-observatory-example: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-observatory-example: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-observatory-example: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo-observe-plugin: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-observe-plugin: try a model change on a private copy of the lake ([#1656](https://github.com/phlohouse/phlo/issues/1656))
- phlo-observe-plugin: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-observe-plugin: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-observe-plugin: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-observe-plugin: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-observe-plugin: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-openbao: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-openbao: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-openmetadata: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-openmetadata: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-openmetadata: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-openmetadata: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-openmetadata: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-openmetadata: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-openmetadata: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-openmetadata: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-openmetadata: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-openmetadata: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-openmetadata: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-otel: run phlo on Apache Airflow as a second orchestrator ([#1578](https://github.com/phlohouse/phlo/issues/1578))
- phlo-otel: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-otel: try a model change on a private copy of the lake ([#1656](https://github.com/phlohouse/phlo/issues/1656))
- phlo-otel: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-otel: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-otel: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-pandera: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-pandera: confirm destructive commands, JSON errors on stderr, global options anywhere ([#1634](https://github.com/phlohouse/phlo/issues/1634))
- phlo-pandera: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-pandera: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-pandera: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-pandera: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-pandera: let a project choose its time zone ([#1734](https://github.com/phlohouse/phlo/issues/1734))
- phlo-pandera: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-pandera: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-pandera: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-pandera: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-pandera: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo-pandera: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-pgweb: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-pgweb: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-pgweb: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-pgweb: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-pgweb: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-pgweb: support pgweb and let it only read ([#1933](https://github.com/phlohouse/phlo/issues/1933))
- phlo-pgweb: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-polaris: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-polaris: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-polaris: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-polaris: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-polaris: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-polaris: bring back one table from a backup ([#1824](https://github.com/phlohouse/phlo/issues/1824))
- phlo-polaris: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-polaris: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-polaris: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-postgres: deliver export sets to named destinations ([#1505](https://github.com/phlohouse/phlo/issues/1505))
- phlo-postgres: add services init --secure and warn on open access where hardening is expected ([#1548](https://github.com/phlohouse/phlo/issues/1548))
- phlo-postgres: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-postgres: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-postgres: add Observatory to a puddle without Docker ([#1678](https://github.com/phlohouse/phlo/issues/1678))
- phlo-postgres: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-postgres: do the steps that people had to do by hand ([#1742](https://github.com/phlohouse/phlo/issues/1742))
- phlo-postgres: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-postgres: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-postgres: bring back one table from a backup ([#1824](https://github.com/phlohouse/phlo/issues/1824))
- phlo-postgres: publish chosen tables to the project's own PostgreSQL on every stack ([#1854](https://github.com/phlohouse/phlo/issues/1854))
- phlo-postgres: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-postgres: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-postgres: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-postgrest: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-postgrest: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-postgrest: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-postgrest: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-postgrest: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-postgrest: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-postgrest: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-postgrest: publish chosen tables to the project's own PostgreSQL on every stack ([#1854](https://github.com/phlohouse/phlo/issues/1854))
- phlo-postgrest: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-postgrest: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-postgrest: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-postgrest: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-prometheus: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-prometheus: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-prometheus: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-prometheus: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-prometheus: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-prometheus: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-prometheus: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-reports: add reports that rebuild after their tables load ([#1941](https://github.com/phlohouse/phlo/issues/1941))
- phlo-reports: load Excel workbooks that share a layout into typed tables ([#1947](https://github.com/phlohouse/phlo/issues/1947))
- phlo-reports: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-reports: set reports in Observatory's Geist ([#2013](https://github.com/phlohouse/phlo/issues/2013))
- phlo-rustfs: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-rustfs: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-rustfs: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-rustfs: run RustFS 1.1.0 and upgrade it in place within a major version ([#1655](https://github.com/phlohouse/phlo/issues/1655))
- phlo-rustfs: add SeaweedFS as an object store, with or without Docker ([#1654](https://github.com/phlohouse/phlo/issues/1654))
- phlo-rustfs: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-rustfs: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-rustfs: bring back one table from a backup ([#1824](https://github.com/phlohouse/phlo/issues/1824))
- phlo-rustfs: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-rustfs: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-rustfs: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-s3: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-s3: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-s3: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-s3: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-s3: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-s3: make a puddle what phlo init creates by default ([#1963](https://github.com/phlohouse/phlo/issues/1963))
- phlo-s3: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-seaweedfs: add SeaweedFS as an object store, with or without Docker ([#1654](https://github.com/phlohouse/phlo/issues/1654))
- phlo-seaweedfs: name the stacks puddle, pond and lake, and add pond ([#1670](https://github.com/phlohouse/phlo/issues/1670))
- phlo-seaweedfs: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-seaweedfs: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-seaweedfs: bring back one table from a backup ([#1824](https://github.com/phlohouse/phlo/issues/1824))
- phlo-seaweedfs: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-seaweedfs: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-seaweedfs: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-sling: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-sling: change_tracking policy for full-refetch sources ([#1628](https://github.com/phlohouse/phlo/issues/1628))
- phlo-sling: warehouses as Sling, dlt and export connections ([#1631](https://github.com/phlohouse/phlo/issues/1631))
- phlo-sling: one name per concept across the CLI ([#1633](https://github.com/phlohouse/phlo/issues/1633))
- phlo-sling: every command takes --json, with stdout-only answers ([#1635](https://github.com/phlohouse/phlo/issues/1635))
- phlo-sling: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-sling: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-sling: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-sling: run models after the loads that write their tables ([#1729](https://github.com/phlohouse/phlo/issues/1729))
- phlo-sling: do the steps that people had to do by hand ([#1742](https://github.com/phlohouse/phlo/issues/1742))
- phlo-sling: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-sling: let Ask phlo know what phlo can do from the start ([#1895](https://github.com/phlohouse/phlo/issues/1895))
- phlo-sling: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-sling: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-sling: make a puddle what phlo init creates by default ([#1963](https://github.com/phlohouse/phlo/issues/1963))
- phlo-sling: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-sling: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-snowflake: Snowflake as a query engine and phlo-transform target ([#1580](https://github.com/phlohouse/phlo/issues/1580))
- phlo-snowflake: warehouses as Sling, dlt and export connections ([#1631](https://github.com/phlohouse/phlo/issues/1631))
- phlo-snowflake: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-snowflake: try a model change on a puddle and a pond ([#1672](https://github.com/phlohouse/phlo/issues/1672))
- phlo-snowflake: add Observatory to a puddle without Docker ([#1678](https://github.com/phlohouse/phlo/issues/1678))
- phlo-snowflake: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-stencil: load Excel workbooks that share a layout into typed tables ([#1947](https://github.com/phlohouse/phlo/issues/1947))
- phlo-stencil: load the workbooks that fit and point at the exact wrong cell ([#1953](https://github.com/phlohouse/phlo/issues/1953))
- phlo-stencil: name what an Excel form holds on the sheet itself ([#1954](https://github.com/phlohouse/phlo/issues/1954))
- phlo-stencil: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-stencil: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-stencil: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo-superset: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-superset: support Python 3.14 and keep projects off 3.15 until its wheels exist ([#1646](https://github.com/phlohouse/phlo/issues/1646))
- phlo-superset: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-superset: show a list beside its details, and far more on each page ([#1716](https://github.com/phlohouse/phlo/issues/1716))
- phlo-superset: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-superset: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-superset: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-superset: work on a puddle and a pond, through phlo's API ([#1890](https://github.com/phlohouse/phlo/issues/1890))
- phlo-superset: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-superset: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-superset: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-testing: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-testing: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-testing: warehouses as Sling, dlt and export connections ([#1631](https://github.com/phlohouse/phlo/issues/1631))
- phlo-testing: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-testing: support Python 3.14 and keep projects off 3.15 until its wheels exist ([#1646](https://github.com/phlohouse/phlo/issues/1646))
- phlo-testing: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-testing: name the stacks puddle, pond and lake, and add pond ([#1670](https://github.com/phlohouse/phlo/issues/1670))
- phlo-testing: add Observatory to a puddle without Docker ([#1678](https://github.com/phlohouse/phlo/issues/1678))
- phlo-testing: let a project choose its time zone ([#1734](https://github.com/phlohouse/phlo/issues/1734))
- phlo-testing: tell when a load has far more or fewer rows than usual ([#1789](https://github.com/phlohouse/phlo/issues/1789))
- phlo-testing: run a puddle on Fly.io, on a machine that sleeps between loads ([#1915](https://github.com/phlohouse/phlo/issues/1915))
- phlo-testing: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-testing: make a puddle what phlo init creates by default ([#1963](https://github.com/phlohouse/phlo/issues/1963))
- phlo-testing: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-traefik: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-traefik: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-traefik: add and remove tools from a page ([#1717](https://github.com/phlohouse/phlo/issues/1717))
- phlo-traefik: run a tool in a container beside a puddle's processes ([#1771](https://github.com/phlohouse/phlo/issues/1771))
- phlo-traefik: stop and start one service from the Services page ([#1823](https://github.com/phlohouse/phlo/issues/1823))
- phlo-traefik: say what each tool will show, and bring the tools it needs ([#1857](https://github.com/phlohouse/phlo/issues/1857))
- phlo-traefik: open Observatory and the tools of a puddle by name ([#1914](https://github.com/phlohouse/phlo/issues/1914))
- phlo-traefik: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-transform: let packages extend service images instead of naming them in core Dockerfiles ([#1532](https://github.com/phlohouse/phlo/issues/1532))
- phlo-transform: full refresh, daily partitions and engine-reported adapters ([#1579](https://github.com/phlohouse/phlo/issues/1579))
- phlo-transform: make phlo-transform part of the blessed core ([#1584](https://github.com/phlohouse/phlo/issues/1584))
- phlo-transform: structured --json results for the remaining commands ([#1636](https://github.com/phlohouse/phlo/issues/1636))
- phlo-transform: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-transform: move a project between stacks with one command ([#1663](https://github.com/phlohouse/phlo/issues/1663))
- phlo-transform: name the stacks puddle, pond and lake, and add pond ([#1670](https://github.com/phlohouse/phlo/issues/1670))
- phlo-transform: try a model change on a puddle and a pond ([#1672](https://github.com/phlohouse/phlo/issues/1672))
- phlo-transform: add Observatory to a puddle without Docker ([#1678](https://github.com/phlohouse/phlo/issues/1678))
- phlo-transform: put a version of the project live with phlo deploy ([#1692](https://github.com/phlohouse/phlo/issues/1692))
- phlo-transform: cover the whole lakehouse and need no token without sign-in ([#1694](https://github.com/phlohouse/phlo/issues/1694))
- phlo-transform: rebuild SQL models on a schedule, and teach Phlo with one real project ([#1704](https://github.com/phlohouse/phlo/issues/1704))
- phlo-transform: ask, keep, and change models from the page ([#1706](https://github.com/phlohouse/phlo/issues/1706))
- phlo-transform: show a list beside its details, and far more on each page ([#1716](https://github.com/phlohouse/phlo/issues/1716))
- phlo-transform: run models after the loads that write their tables ([#1729](https://github.com/phlohouse/phlo/issues/1729))
- phlo-transform: let a project choose its time zone ([#1734](https://github.com/phlohouse/phlo/issues/1734))
- phlo-transform: do the steps that people had to do by hand ([#1742](https://github.com/phlohouse/phlo/issues/1742))
- phlo-transform: split phlo.yaml and phlo.toml over several files ([#1743](https://github.com/phlohouse/phlo/issues/1743))
- phlo-transform: change data and access with SQL, and work in one role ([#1749](https://github.com/phlohouse/phlo/issues/1749))
- phlo-transform: fill Home with the last day's metrics, loads and runs ([#1768](https://github.com/phlohouse/phlo/issues/1768))
- phlo-transform: Ask phlo, with model providers of your choice ([#1775](https://github.com/phlohouse/phlo/issues/1775))
- phlo-transform: have the project's model read texts in SQL ([#1792](https://github.com/phlohouse/phlo/issues/1792))
- phlo-transform: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-transform: let Ask phlo describe every table and column at once ([#1877](https://github.com/phlohouse/phlo/issues/1877))
- phlo-transform: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-transform: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-transform: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-transform: show problems where they are, instead of incidents ([#1984](https://github.com/phlohouse/phlo/issues/1984))
- phlo-transform: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))
- phlo-trino: keep tables in a bucket outside the stack (phlo-s3) ([#1507](https://github.com/phlohouse/phlo/issues/1507))
- phlo-trino: add phlo connect for BI tools, SQL clients and engines ([#1508](https://github.com/phlohouse/phlo/issues/1508))
- phlo-trino: keep tables in a Google Cloud Storage bucket ([#1509](https://github.com/phlohouse/phlo/issues/1509))
- phlo-trino: keep tables in an Azure storage container (phlo-azure) ([#1510](https://github.com/phlohouse/phlo/issues/1510))
- phlo-trino: add services init --secure and warn on open access where hardening is expected ([#1548](https://github.com/phlohouse/phlo/issues/1548))
- phlo-trino: let access_policies limit users to allow-listed tables ([#1550](https://github.com/phlohouse/phlo/issues/1550))
- phlo-trino: let people sign in to Trino through the identity provider ([#1575](https://github.com/phlohouse/phlo/issues/1575))
- phlo-trino: tighten agent guardrails and bring them up to date with main ([#1638](https://github.com/phlohouse/phlo/issues/1638))
- phlo-trino: support Python 3.14 and keep projects off 3.15 until its wheels exist ([#1646](https://github.com/phlohouse/phlo/issues/1646))
- phlo-trino: try a model change on a private copy of the lake ([#1656](https://github.com/phlohouse/phlo/issues/1656))
- phlo-trino: run phlo without Docker on DBOS, fix guides, metrics and stack changes, and run fewer CI jobs ([#1662](https://github.com/phlohouse/phlo/issues/1662))
- phlo-trino: try a model change on a puddle and a pond ([#1672](https://github.com/phlohouse/phlo/issues/1672))
- phlo-trino: find tables by team, a page that says how a table is doing, and a map ([#1691](https://github.com/phlohouse/phlo/issues/1691))
- phlo-trino: restart services and turn on alerts from the page, with a helper on the host ([#1701](https://github.com/phlohouse/phlo/issues/1701))
- phlo-trino: change the lakehouse's settings from a page ([#1725](https://github.com/phlohouse/phlo/issues/1725))
- phlo-trino: split phlo.yaml and phlo.toml over several files ([#1743](https://github.com/phlohouse/phlo/issues/1743))
- phlo-trino: change data and access with SQL, and work in one role ([#1749](https://github.com/phlohouse/phlo/issues/1749))
- phlo-trino: hide data by role, and save data frames and settings with SQL ([#1757](https://github.com/phlohouse/phlo/issues/1757))
- phlo-trino: full refreshes, contracts and tables on every stack, and the last fixes of the bug hunt ([#1810](https://github.com/phlohouse/phlo/issues/1810))
- phlo-trino: work on a puddle and a pond, through phlo's API ([#1890](https://github.com/phlohouse/phlo/issues/1890))
- phlo-trino: open the web page of any tool from Observatory ([#1906](https://github.com/phlohouse/phlo/issues/1906))
- phlo-trino: show runs in ClickStack instead of phlo's housekeeping ([#1907](https://github.com/phlohouse/phlo/issues/1907))
- phlo-trino: give each domain one folder, and each thing one word ([#1962](https://github.com/phlohouse/phlo/issues/1962))
- phlo-trino: use one word for each part of the running system ([#1964](https://github.com/phlohouse/phlo/issues/1964))
- phlo-trino: Observatory pages come from what is installed ([#1973](https://github.com/phlohouse/phlo/issues/1973))
- phlo-trino: print every command in one look ([#2024](https://github.com/phlohouse/phlo/issues/2024))

### Changed
- phlo: parse unchanged environment and dotenv inputs once ([#1495](https://github.com/phlohouse/phlo/issues/1495))
- phlo: probe starting services every second ([#1496](https://github.com/phlohouse/phlo/issues/1496))
- phlo: load only hook plugins when the first event is routed ([#1498](https://github.com/phlohouse/phlo/issues/1498))
- phlo: look up the upload source once per availability page ([#1500](https://github.com/phlohouse/phlo/issues/1500))
- phlo: drop events below the level before processing them ([#1502](https://github.com/phlohouse/phlo/issues/1502))
- phlo: ship compiled bytecode in the API and Dagster images ([#1503](https://github.com/phlohouse/phlo/issues/1503))
- phlo: fork step workers from a warm server and run one-step runs in-process ([#1512](https://github.com/phlohouse/phlo/issues/1512))
- phlo: reuse one event-log database connection per process ([#1513](https://github.com/phlohouse/phlo/issues/1513))
- phlo: install dev-mode extra packages in one uv call ([#1514](https://github.com/phlohouse/phlo/issues/1514))
- phlo: fix the start hook's dbt profile and drop its wait, empty deps and restart ([#1516](https://github.com/phlohouse/phlo/issues/1516))
- phlo: discover native schemas once per refresh, skipping dbt output ([#1517](https://github.com/phlohouse/phlo/issues/1517))
- phlo: keep Dagster out of the host CLI ([#1518](https://github.com/phlohouse/phlo/issues/1518))
- phlo: pause garbage collection while a materialize loads definitions ([#1519](https://github.com/phlohouse/phlo/issues/1519))
- phlo: check for the asset event tags table once per process ([#1520](https://github.com/phlohouse/phlo/issues/1520))
- phlo: pause garbage collection in step workers until definitions load ([#1521](https://github.com/phlohouse/phlo/issues/1521))
- phlo: start the code server and UI while the catalog and query engine start ([#1522](https://github.com/phlohouse/phlo/issues/1522))
- phlo: run a run's steps on threads over a few warm processes ([#1528](https://github.com/phlohouse/phlo/issues/1528))
- phlo: stage partitioned SQL batches as Arrow tables ([#1530](https://github.com/phlohouse/phlo/issues/1530))
- phlo: one set of shared components on every page ([#1698](https://github.com/phlohouse/phlo/issues/1698))
- phlo: load many tables about twice as fast ([#1699](https://github.com/phlohouse/phlo/issues/1699))
- phlo: stop repeating work on every read and load ([#1703](https://github.com/phlohouse/phlo/issues/1703))
- phlo: use less memory in phlo-api ([#1766](https://github.com/phlohouse/phlo/issues/1766))
- phlo: end a launch without waiting out DBOS's polls ([#1841](https://github.com/phlohouse/phlo/issues/1841))
- phlo: speed up container_security YAML loading and phlo-dlt schema tests ([#1851](https://github.com/phlohouse/phlo/issues/1851))
- phlo: speed up step_threads, quality_algorithms, and iceberg history adoption tests ([#1850](https://github.com/phlohouse/phlo/issues/1850))
- phlo: speed up dbt private_runs, service hardening, and phlo-files fixtures ([#1849](https://github.com/phlohouse/phlo/issues/1849))
- phlo: opt-in CLI caching, scoped DBOS/dagster waits, and domain property suites ([#1859](https://github.com/phlohouse/phlo/issues/1859))
- phlo: cut slow tail across tooling, ducklake, dagster, and api suites ([#1864](https://github.com/phlohouse/phlo/issues/1864))
- phlo: make phlo_testing and collection-heavy test imports lazy ([#1866](https://github.com/phlohouse/phlo/issues/1866))
- phlo: cache v1_metrics list lookups and consolidate asset check workspace ([#1872](https://github.com/phlohouse/phlo/issues/1872))
- phlo: open Observatory pages in a fraction of the time ([#1875](https://github.com/phlohouse/phlo/issues/1875))
- phlo: keep DuckDBs ready for the next queries ([#1882](https://github.com/phlohouse/phlo/issues/1882))
- phlo: speed up local checks, tooling scans, and test harness ([#1972](https://github.com/phlohouse/phlo/issues/1972))
- phlo: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo: stop the services once for an upgrade, and compress on all cores ([#2025](https://github.com/phlohouse/phlo/issues/2025))
- phlo-airbyte: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-alerting: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-api: probe starting services every second ([#1496](https://github.com/phlohouse/phlo/issues/1496))
- phlo-api: look up the upload source once per availability page ([#1500](https://github.com/phlohouse/phlo/issues/1500))
- phlo-api: ship compiled bytecode in the API and Dagster images ([#1503](https://github.com/phlohouse/phlo/issues/1503))
- phlo-api: cut slow tail across tooling, ducklake, dagster, and api suites ([#1864](https://github.com/phlohouse/phlo/issues/1864))
- phlo-api: cache v1_metrics list lookups and consolidate asset check workspace ([#1872](https://github.com/phlohouse/phlo/issues/1872))
- phlo-api: open Observatory pages in a fraction of the time ([#1875](https://github.com/phlohouse/phlo/issues/1875))
- phlo-bigquery: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-catalog-plugin: look up the upload source once per availability page ([#1500](https://github.com/phlohouse/phlo/issues/1500))
- phlo-clickhouse: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-clickstack: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-core-plugins: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-dagster: ship compiled bytecode in the API and Dagster images ([#1503](https://github.com/phlohouse/phlo/issues/1503))
- phlo-dagster: fork step workers from a warm server and run one-step runs in-process ([#1512](https://github.com/phlohouse/phlo/issues/1512))
- phlo-dagster: reuse one event-log database connection per process ([#1513](https://github.com/phlohouse/phlo/issues/1513))
- phlo-dagster: install dev-mode extra packages in one uv call ([#1514](https://github.com/phlohouse/phlo/issues/1514))
- phlo-dagster: keep Dagster out of the host CLI ([#1518](https://github.com/phlohouse/phlo/issues/1518))
- phlo-dagster: pause garbage collection while a materialize loads definitions ([#1519](https://github.com/phlohouse/phlo/issues/1519))
- phlo-dagster: check for the asset event tags table once per process ([#1520](https://github.com/phlohouse/phlo/issues/1520))
- phlo-dagster: pause garbage collection in step workers until definitions load ([#1521](https://github.com/phlohouse/phlo/issues/1521))
- phlo-dagster: start the code server and UI while the catalog and query engine start ([#1522](https://github.com/phlohouse/phlo/issues/1522))
- phlo-dagster: run a run's steps on threads over a few warm processes ([#1528](https://github.com/phlohouse/phlo/issues/1528))
- phlo-dagster: speed up step_threads, quality_algorithms, and iceberg history adoption tests ([#1850](https://github.com/phlohouse/phlo/issues/1850))
- phlo-dagster: opt-in CLI caching, scoped DBOS/dagster waits, and domain property suites ([#1859](https://github.com/phlohouse/phlo/issues/1859))
- phlo-dagster: cut slow tail across tooling, ducklake, dagster, and api suites ([#1864](https://github.com/phlohouse/phlo/issues/1864))
- phlo-dagster: cache v1_metrics list lookups and consolidate asset check workspace ([#1872](https://github.com/phlohouse/phlo/issues/1872))
- phlo-databricks: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-dbos: end a launch without waiting out DBOS's polls ([#1841](https://github.com/phlohouse/phlo/issues/1841))
- phlo-dbos: opt-in CLI caching, scoped DBOS/dagster waits, and domain property suites ([#1859](https://github.com/phlohouse/phlo/issues/1859))
- phlo-dbt: fix the start hook's dbt profile and drop its wait, empty deps and restart ([#1516](https://github.com/phlohouse/phlo/issues/1516))
- phlo-dbt: run a run's steps on threads over a few warm processes ([#1528](https://github.com/phlohouse/phlo/issues/1528))
- phlo-dbt: speed up dbt private_runs, service hardening, and phlo-files fixtures ([#1849](https://github.com/phlohouse/phlo/issues/1849))
- phlo-dbt: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-delta: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-dlt: run a run's steps on threads over a few warm processes ([#1528](https://github.com/phlohouse/phlo/issues/1528))
- phlo-dlt: stage partitioned SQL batches as Arrow tables ([#1530](https://github.com/phlohouse/phlo/issues/1530))
- phlo-dlt: speed up container_security YAML loading and phlo-dlt schema tests ([#1851](https://github.com/phlohouse/phlo/issues/1851))
- phlo-duckdb: stop repeating work on every read and load ([#1703](https://github.com/phlohouse/phlo/issues/1703))
- phlo-duckdb: keep DuckDBs ready for the next queries ([#1882](https://github.com/phlohouse/phlo/issues/1882))
- phlo-duckdb: speed up local checks, tooling scans, and test harness ([#1972](https://github.com/phlohouse/phlo/issues/1972))
- phlo-duckdb: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-ducklake: load many tables about twice as fast ([#1699](https://github.com/phlohouse/phlo/issues/1699))
- phlo-ducklake: stop repeating work on every read and load ([#1703](https://github.com/phlohouse/phlo/issues/1703))
- phlo-ducklake: use less memory in phlo-api ([#1766](https://github.com/phlohouse/phlo/issues/1766))
- phlo-ducklake: cut slow tail across tooling, ducklake, dagster, and api suites ([#1864](https://github.com/phlohouse/phlo/issues/1864))
- phlo-ducklake: open Observatory pages in a fraction of the time ([#1875](https://github.com/phlohouse/phlo/issues/1875))
- phlo-ducklake: keep DuckDBs ready for the next queries ([#1882](https://github.com/phlohouse/phlo/issues/1882))
- phlo-ducklake: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-files: speed up dbt private_runs, service hardening, and phlo-files fixtures ([#1849](https://github.com/phlohouse/phlo/issues/1849))
- phlo-files: make phlo_testing and collection-heavy test imports lazy ([#1866](https://github.com/phlohouse/phlo/issues/1866))
- phlo-files: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-fivetran: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-hasura: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-iceberg: run a run's steps on threads over a few warm processes ([#1528](https://github.com/phlohouse/phlo/issues/1528))
- phlo-iceberg: speed up step_threads, quality_algorithms, and iceberg history adoption tests ([#1850](https://github.com/phlohouse/phlo/issues/1850))
- phlo-iceberg: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-kafka: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-lineage: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-mcp: make phlo_testing and collection-heavy test imports lazy ([#1866](https://github.com/phlohouse/phlo/issues/1866))
- phlo-minio: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-monitor: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-nessie: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-observatory: one set of shared components on every page ([#1698](https://github.com/phlohouse/phlo/issues/1698))
- phlo-observatory: open Observatory pages in a fraction of the time ([#1875](https://github.com/phlohouse/phlo/issues/1875))
- phlo-observatory: speed up local checks, tooling scans, and test harness ([#1972](https://github.com/phlohouse/phlo/issues/1972))
- phlo-openbao: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-openmetadata: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-otel: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-pandera: discover native schemas once per refresh, skipping dbt output ([#1517](https://github.com/phlohouse/phlo/issues/1517))
- phlo-pandera: use less memory in phlo-api ([#1766](https://github.com/phlohouse/phlo/issues/1766))
- phlo-polaris: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-postgres: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-rustfs: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-s3: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-seaweedfs: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-sling: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-snowflake: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-stencil: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-superset: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-testing: make phlo_testing and collection-heavy test imports lazy ([#1866](https://github.com/phlohouse/phlo/issues/1866))
- phlo-traefik: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-transform: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))
- phlo-transform: stop the services once for an upgrade, and compress on all cores ([#2025](https://github.com/phlohouse/phlo/issues/2025))
- phlo-trino: start the code server and UI while the catalog and query engine start ([#1522](https://github.com/phlohouse/phlo/issues/1522))
- phlo-trino: cut slow tail across tooling, ducklake, dagster, and api suites ([#1864](https://github.com/phlohouse/phlo/issues/1864))
- phlo-trino: lazily load workspace package roots and provider plugins ([#1974](https://github.com/phlohouse/phlo/issues/1974))

### Fixed
- phlo: remove the --iceberg-schema option due in 0.21.0 ([#1499](https://github.com/phlohouse/phlo/issues/1499))
- phlo: wait for just-published state instead of failing the release ([#1504](https://github.com/phlohouse/phlo/issues/1504))
- phlo: upgrade acceptance from a release that already binds its environments ([#1506](https://github.com/phlohouse/phlo/issues/1506))
- phlo: give a slow Observatory home page the time left before the start deadline ([#1515](https://github.com/phlohouse/phlo/issues/1515))
- phlo: start every default service when the Observatory is enabled ([#1523](https://github.com/phlohouse/phlo/issues/1523))
- phlo: deliver a step worker's queued run-journal events before it exits ([#1525](https://github.com/phlohouse/phlo/issues/1525))
- phlo: keep pyarrow converting aware datetimes to UTC after pandera loads ([#1531](https://github.com/phlohouse/phlo/issues/1531))
- phlo: make the API's provider extras and notebook models generic ([#1533](https://github.com/phlohouse/phlo/issues/1533))
- phlo: ship Trino's tls files in the phlo-trino wheel ([#1543](https://github.com/phlohouse/phlo/issues/1543))
- phlo: keep project-added targets when regenerating the dbt profile ([#1545](https://github.com/phlohouse/phlo/issues/1545))
- phlo: run CLI commands in the Dagster services as the host user ([#1546](https://github.com/phlohouse/phlo/issues/1546))
- phlo: link the published docs from security hints and errors ([#1544](https://github.com/phlohouse/phlo/issues/1544))
- phlo: warn and keep a copy before regeneration replaces hand edits ([#1547](https://github.com/phlohouse/phlo/issues/1547))
- phlo: apply access_policies when publishing marts out of the lakehouse ([#1554](https://github.com/phlohouse/phlo/issues/1554))
- phlo: keep metrics made in Superset when publishing the semantic layer ([#1553](https://github.com/phlohouse/phlo/issues/1553))
- phlo: ship Airbyte's sibling service definitions in the phlo-airbyte wheel ([#1552](https://github.com/phlohouse/phlo/issues/1552))
- phlo: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo: keep the comments in phlo.yaml when commands change it ([#1556](https://github.com/phlohouse/phlo/issues/1556))
- phlo: let file exports read protected tables with access_policies applied ([#1557](https://github.com/phlohouse/phlo/issues/1557))
- phlo: keep Trino's catalog directory owned by the host user ([#1560](https://github.com/phlohouse/phlo/issues/1560))
- phlo: stop telling TLS projects their Trino files are stale ([#1559](https://github.com/phlohouse/phlo/issues/1559))
- phlo: keep the user's edits to policies.yaml when granting dev rights ([#1561](https://github.com/phlohouse/phlo/issues/1561))
- phlo: keep comments in dbt profiles.yml when phlo writes its target ([#1562](https://github.com/phlohouse/phlo/issues/1562))
- phlo: block only on advisories with a fixed release for the locked version ([#1564](https://github.com/phlohouse/phlo/issues/1564))
- phlo: leave out default services that need a disabled one ([#1565](https://github.com/phlohouse/phlo/issues/1565))
- phlo: keep the Windows case switch on cached environment reads ([#1567](https://github.com/phlohouse/phlo/issues/1567))
- phlo: image 0.17.6 with fixed compress, yamlutils, busybox and OpenSSL ([#1566](https://github.com/phlohouse/phlo/issues/1566))
- phlo: build image 0.17.6 with Go 1.26.12 and x/net v0.64.0 ([#1568](https://github.com/phlohouse/phlo/issues/1568))
- phlo: apply regenerated access rules without a restart ([#1572](https://github.com/phlohouse/phlo/issues/1572))
- phlo: say when a re-init keeps a Compose file that phlo.yaml changes ([#1576](https://github.com/phlohouse/phlo/issues/1576))
- phlo: launch WAP materialization from the host inside the stack ([#1574](https://github.com/phlohouse/phlo/issues/1574))
- phlo: migrate-image keeps the generated secret_env entrypoint ([#1577](https://github.com/phlohouse/phlo/issues/1577))
- phlo: finish crashed WAP publications onto an earlier publication commit ([#1582](https://github.com/phlohouse/phlo/issues/1582))
- phlo: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo: stop volume archives filling the engine's log and disk ([#1597](https://github.com/phlohouse/phlo/issues/1597))
- phlo: let an allow-list hold a user at no access ([#1598](https://github.com/phlohouse/phlo/issues/1598))
- phlo: stop overlapping scheduled and watched runs blocking each other ([#1602](https://github.com/phlohouse/phlo/issues/1602))
- phlo: add load columns to an explicit table_schema and accept empty partitions ([#1604](https://github.com/phlohouse/phlo/issues/1604))
- phlo: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo: let manual materialize and backfill wait for an open run of their assets ([#1606](https://github.com/phlohouse/phlo/issues/1606))
- phlo: run unpartitioned and partitioned assets as one WAP run ([#1603](https://github.com/phlohouse/phlo/issues/1603))
- phlo: keep run steps in the journal when the observer is slow or the run is short ([#1608](https://github.com/phlohouse/phlo/issues/1608))
- phlo: build dbt views in WAP runs and close out failed runs ([#1611](https://github.com/phlohouse/phlo/issues/1611))
- phlo: bump the minor version for breaking changes below 1.0 ([#1612](https://github.com/phlohouse/phlo/issues/1612))
- phlo: point views published by a run at the target catalog ([#1617](https://github.com/phlohouse/phlo/issues/1617))
- phlo: list [#1607](https://github.com/phlohouse/phlo/issues/1607) as a plain feature in the release notes ([#1615](https://github.com/phlohouse/phlo/issues/1615))
- phlo: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo: accept the OpenCode client id as a variable or secret ([#1621](https://github.com/phlohouse/phlo/issues/1621))
- phlo: recover from interrupted, dead and unprepared launches ([#1625](https://github.com/phlohouse/phlo/issues/1625))
- phlo: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo: failing --json results keep the real outcome for remove, test and authz verify ([#1637](https://github.com/phlohouse/phlo/issues/1637))
- phlo: agent review lists files when a pull request diff is too large ([#1639](https://github.com/phlohouse/phlo/issues/1639))
- phlo: green the release PR, nightly Windows lane and release rehearsal ([#1640](https://github.com/phlohouse/phlo/issues/1640))
- phlo: collect agent maintenance changes without naming ignored .artifacts ([#1644](https://github.com/phlohouse/phlo/issues/1644))
- phlo: close CI failure issues on green and unblock the Renovate PRs ([#1643](https://github.com/phlohouse/phlo/issues/1643))
- phlo: let a one-for-one move to the same advisories through the delta gate ([#1645](https://github.com/phlohouse/phlo/issues/1645))
- phlo: update weekly dependency updates ([#1641](https://github.com/phlohouse/phlo/issues/1641))
- phlo: run Trino 484 ([#1648](https://github.com/phlohouse/phlo/issues/1648))
- phlo: run the weekly mutation tests on pytest 9.2 and report a red run ([#1650](https://github.com/phlohouse/phlo/issues/1650))
- phlo: failures and confusing answers found doing everyday work in a fresh project ([#1651](https://github.com/phlohouse/phlo/issues/1651))
- phlo: let one model read another in a new project ([#1661](https://github.com/phlohouse/phlo/issues/1661))
- phlo: fix nine bugs found on a fresh project ([#1671](https://github.com/phlohouse/phlo/issues/1671))
- phlo: tighten service health, error text and pause scope ([#1676](https://github.com/phlohouse/phlo/issues/1676))
- phlo: fail the image build when a locked install fails ([#1680](https://github.com/phlohouse/phlo/issues/1680))
- phlo: alert on late tables, check the project's governance, keep model owners ([#1681](https://github.com/phlohouse/phlo/issues/1681))
- phlo: count failed jobs without tables, keep log line numbers and hours right ([#1685](https://github.com/phlohouse/phlo/issues/1685))
- phlo: mask rejected rows for the same users, and start with an older Observatory image ([#1686](https://github.com/phlohouse/phlo/issues/1686))
- phlo: update sqlparse in the example lakehouses ([#1688](https://github.com/phlohouse/phlo/issues/1688))
- phlo: reach Nessie on Python 3.14, and let the suite pass there ([#1689](https://github.com/phlohouse/phlo/issues/1689))
- phlo: refuse a group, tag or kind that no asset has ([#1696](https://github.com/phlohouse/phlo/issues/1696))
- phlo: keep the host helper inside its own folder of requests ([#1702](https://github.com/phlohouse/phlo/issues/1702))
- phlo: accept data frames under on_schema_change when a table has required columns ([#1708](https://github.com/phlohouse/phlo/issues/1708))
- phlo: refuse phlo-transform settings for a model that does not exist ([#1710](https://github.com/phlohouse/phlo/issues/1710))
- phlo: remove phlo.transform.sql, which never ran its SQL ([#1714](https://github.com/phlohouse/phlo/issues/1714))
- phlo: allow slow first starts, and get a pond through on a Mac ([#1719](https://github.com/phlohouse/phlo/issues/1719))
- phlo: say how to allow a slow start longer ([#1720](https://github.com/phlohouse/phlo/issues/1720))
- phlo: check the Query page's engine where it is shown now ([#1721](https://github.com/phlohouse/phlo/issues/1721))
- phlo: say what is true on Branches and Staging ([#1724](https://github.com/phlohouse/phlo/issues/1724))
- phlo: make yesterday in the course the day that Phlo loads ([#1728](https://github.com/phlohouse/phlo/issues/1728))
- phlo: hold tokens to their scope, and keep what was typed in a terminal ([#1733](https://github.com/phlohouse/phlo/issues/1733))
- phlo: build the web server when installing from GitHub ([#1740](https://github.com/phlohouse/phlo/issues/1740))
- phlo: make the course work from its first command, and run it every night ([#1741](https://github.com/phlohouse/phlo/issues/1741))
- phlo: open the Query page before anything is loaded, and show why it fails ([#1745](https://github.com/phlohouse/phlo/issues/1745))
- phlo: make every Observatory page work in the course shop ([#1748](https://github.com/phlohouse/phlo/issues/1748))
- phlo: apply access rules per catalog, and start and restart a lake natively ([#1760](https://github.com/phlohouse/phlo/issues/1760))
- phlo: keep Observatory open after an update without containers ([#1761](https://github.com/phlohouse/phlo/issues/1761))
- phlo: never lose the stop of a query or a change ([#1762](https://github.com/phlohouse/phlo/issues/1762))
- phlo: show an exported file as a file, not as a table ([#1763](https://github.com/phlohouse/phlo/issues/1763))
- phlo: say when a run was for something no longer in the project ([#1764](https://github.com/phlohouse/phlo/issues/1764))
- phlo: let pages fill the width they have ([#1765](https://github.com/phlohouse/phlo/issues/1765))
- phlo: keep the this-computer check fresh and private output out of job records ([#1772](https://github.com/phlohouse/phlo/issues/1772))
- phlo: draw the processor out of 100% and warn on a new project's Home ([#1774](https://github.com/phlohouse/phlo/issues/1774))
- phlo: open a pond's tables again, and calm the Backups page ([#1777](https://github.com/phlohouse/phlo/issues/1777))
- phlo: tell Ask phlo's model about every metric ([#1779](https://github.com/phlohouse/phlo/issues/1779))
- phlo: give a slow computer longer to start services without containers ([#1782](https://github.com/phlohouse/phlo/issues/1782))
- phlo: name a missing access backend, and run its test on every pull request ([#1786](https://github.com/phlohouse/phlo/issues/1786))
- phlo: check row_count_change after each load ([#1788](https://github.com/phlohouse/phlo/issues/1788))
- phlo: watch freshness_hours of observe, and check the private copy in phlo try ([#1793](https://github.com/phlohouse/phlo/issues/1793))
- phlo: check who asks the same way on every route ([#1794](https://github.com/phlohouse/phlo/issues/1794))
- phlo: keep undelivered alerts, clean errors of secrets and correct the run journal ([#1795](https://github.com/phlohouse/phlo/issues/1795))
- phlo: keep tokens to their scopes, and mend the agent tools and Ask phlo ([#1797](https://github.com/phlohouse/phlo/issues/1797))
- phlo: keep backups restorable, and Iceberg, Nessie and Polaris tables whole ([#1798](https://github.com/phlohouse/phlo/issues/1798))
- phlo: store loaded and exported data as the source sent it ([#1796](https://github.com/phlohouse/phlo/issues/1796))
- phlo: keep secrets, settings and backups safe, and mend plugins and upgrades ([#1800](https://github.com/phlohouse/phlo/issues/1800))
- phlo: run every schedule, stop runs with Ctrl-C and build the right days ([#1801](https://github.com/phlohouse/phlo/issues/1801))
- phlo: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo: keep quiet about stopped services and read the bulk setting in sling run ([#1811](https://github.com/phlohouse/phlo/issues/1811))
- phlo: stop native services with the stack, and end a wait for a Dagster that cannot start ([#1812](https://github.com/phlohouse/phlo/issues/1812))
- phlo: make authz sync work for the documented rule on a lake and a pond ([#1813](https://github.com/phlohouse/phlo/issues/1813))
- phlo: find the project's workflows from any folder ([#1814](https://github.com/phlohouse/phlo/issues/1814))
- phlo: cover Delta tables in MinIO rules, and drop Trino grants that never applied ([#1815](https://github.com/phlohouse/phlo/issues/1815))
- phlo: close the gaps found in runs and scheduling ([#1817](https://github.com/phlohouse/phlo/issues/1817))
- phlo: name people, mark dropped tables, and say in plain words what loads and checks do ([#1816](https://github.com/phlohouse/phlo/issues/1816))
- phlo: settle what was left in metrics, tries, ai functions and moved SQL ([#1818](https://github.com/phlohouse/phlo/issues/1818))
- phlo: give the development container phlo's own dependencies, and steady three checks ([#1820](https://github.com/phlohouse/phlo/issues/1820))
- phlo: bring back a table from ClickHouse beside a puddle ([#1827](https://github.com/phlohouse/phlo/issues/1827))
- phlo: repair what the second check of everyday use, access rules and data safety found ([#1826](https://github.com/phlohouse/phlo/issues/1826))
- phlo: let packages that phlo adds to a project move on with phlo ([#1828](https://github.com/phlohouse/phlo/issues/1828))
- phlo: mend the nightly, mutation and container checks, and drop orjson from dlt, Trino and Superset ([#1831](https://github.com/phlohouse/phlo/issues/1831))
- phlo: move to phlo-observe 0.3 and stop installing orjson ([#1832](https://github.com/phlohouse/phlo/issues/1832))
- phlo: show what the data catalogue is, and correct what it lists ([#1833](https://github.com/phlohouse/phlo/issues/1833))
- phlo: stop runs that start together from deadlocking ([#1835](https://github.com/phlohouse/phlo/issues/1835))
- phlo: speed up phlo init, serialize notebook Decimal totals as numbers, and optimize slow tests ([#1848](https://github.com/phlohouse/phlo/issues/1848))
- phlo: install phlo without running Go ([#1852](https://github.com/phlohouse/phlo/issues/1852))
- phlo: stop the tools that came along when a tool is removed ([#1858](https://github.com/phlohouse/phlo/issues/1858))
- phlo: let the read-only SQL check pass reads only ([#1862](https://github.com/phlohouse/phlo/issues/1862))
- phlo: stop observe-core worker threads in telemetry reset and wire make test-leaks ([#1869](https://github.com/phlohouse/phlo/issues/1869))
- phlo: keep newer edits when a model offer is pressed ([#1871](https://github.com/phlohouse/phlo/issues/1871))
- phlo: follow a changed Docker context and close its unanswered sockets ([#1879](https://github.com/phlohouse/phlo/issues/1879))
- phlo: keep edited changes within their limit and show the first one at once ([#1880](https://github.com/phlohouse/phlo/issues/1880))
- phlo: keep the chat at its newest line while it looks things up ([#1883](https://github.com/phlohouse/phlo/issues/1883))
- phlo: keep the search shortcut in the menu and tell the real limits of a panel ([#1888](https://github.com/phlohouse/phlo/issues/1888))
- phlo: let only a person send Ask phlo's question to the web ([#1892](https://github.com/phlohouse/phlo/issues/1892))
- phlo: set up on a puddle whose API runs already ([#1893](https://github.com/phlohouse/phlo/issues/1893))
- phlo: let a question to the web be sent again after a refusal ([#1894](https://github.com/phlohouse/phlo/issues/1894))
- phlo: leave the keyboard to the page that someone opens from Ask phlo ([#1898](https://github.com/phlohouse/phlo/issues/1898))
- phlo: let approve all actions cover every action of a chat ([#1904](https://github.com/phlohouse/phlo/issues/1904))
- phlo: restart nothing when an unused address is left among the secrets ([#1913](https://github.com/phlohouse/phlo/issues/1913))
- phlo: repair bugs that wider tests found, and score the tests with planted bugs ([#1912](https://github.com/phlohouse/phlo/issues/1912))
- phlo: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo: refuse to stop a profile that does not exist, and compare what commands print whole ([#1918](https://github.com/phlohouse/phlo/issues/1918))
- phlo: say what a machine at Fly.io costs, and other hosting text, in plain words ([#1920](https://github.com/phlohouse/phlo/issues/1920))
- phlo: add stores outside the stack, and compare what adding, removing and starting services prints ([#1921](https://github.com/phlohouse/phlo/issues/1921))
- phlo: let the release pull request be updated again, and report it when that fails ([#1922](https://github.com/phlohouse/phlo/issues/1922))
- phlo: repair the failures that nightly, main and the release rehearsal report ([#1924](https://github.com/phlohouse/phlo/issues/1924))
- phlo: let table details wait their turn, and close what nightly found open ([#1926](https://github.com/phlohouse/phlo/issues/1926))
- phlo: stop phlo and its tests failing by timing on a busy computer ([#1928](https://github.com/phlohouse/phlo/issues/1928))
- phlo: keep the search box's text inside it in a narrow menu ([#1931](https://github.com/phlohouse/phlo/issues/1931))
- phlo: keep a paused schedule from loading days and raising late alerts ([#1932](https://github.com/phlohouse/phlo/issues/1932))
- phlo: do not count tables that are turned off as problems ([#1937](https://github.com/phlohouse/phlo/issues/1937))
- phlo: build image 0.17.7 with the fixed busybox ([#1942](https://github.com/phlohouse/phlo/issues/1942))
- phlo: keep the other suggestions when you make one of them ([#1943](https://github.com/phlohouse/phlo/issues/1943))
- phlo: put an action's technical details behind one small line ([#1944](https://github.com/phlohouse/phlo/issues/1944))
- phlo: update what is built from a table that is loaded by day ([#1952](https://github.com/phlohouse/phlo/issues/1952))
- phlo: let one model's mistake stop only that model and its readers ([#1958](https://github.com/phlohouse/phlo/issues/1958))
- phlo: refuse a ref when observing a table or expiring its history ([#1959](https://github.com/phlohouse/phlo/issues/1959))
- phlo: repair the checks that fail on main ([#1960](https://github.com/phlohouse/phlo/issues/1960))
- phlo: finish the word list in the course and the transform engine ([#1965](https://github.com/phlohouse/phlo/issues/1965))
- phlo: let an upgrade pass files that a container wrote as root ([#1967](https://github.com/phlohouse/phlo/issues/1967))
- phlo: move a project without containers to its domain folders in an upgrade ([#1968](https://github.com/phlohouse/phlo/issues/1968))
- phlo: put access files back when the first start after an upgrade fails ([#1969](https://github.com/phlohouse/phlo/issues/1969))
- phlo: start the schedules again that an incident paused ([#1976](https://github.com/phlohouse/phlo/issues/1976))
- phlo: say why an incident can't be resolved, and offer only starts that work ([#1978](https://github.com/phlohouse/phlo/issues/1978))
- phlo: keep a look into a problem from acting and from sharing rows ([#1991](https://github.com/phlohouse/phlo/issues/1991))
- phlo: load on a puddle without internet once DuckDB's extensions are there ([#2002](https://github.com/phlohouse/phlo/issues/2002))
- phlo: keep dbt when a project that uses it moves off a lake ([#2006](https://github.com/phlohouse/phlo/issues/2006))
- phlo: end a run as cancelled when Ctrl-C also stops its engine ([#2007](https://github.com/phlohouse/phlo/issues/2007))
- phlo: keep up with loads of hundreds of days ([#2011](https://github.com/phlohouse/phlo/issues/2011))
- phlo: keep Flo open after a refresh, and open it full screen from the menu ([#2014](https://github.com/phlohouse/phlo/issues/2014))
- phlo: give Flo room for long answers, and say why when there is none ([#2016](https://github.com/phlohouse/phlo/issues/2016))
- phlo: stop a look into a problem that stays too long ([#2018](https://github.com/phlohouse/phlo/issues/2018))
- phlo: find commits that were merged minutes ago ([#2020](https://github.com/phlohouse/phlo/issues/2020))
- phlo: name what an agent's request needs, and ask for nothing else ([#2022](https://github.com/phlohouse/phlo/issues/2022))
- phlo: show tables in Flo's answers ([#2023](https://github.com/phlohouse/phlo/issues/2023))
- phlo: publish a data product whichever name its tables go by ([#2026](https://github.com/phlohouse/phlo/issues/2026))
- phlo: rebuild the release pull request again, and check HEAD requests like the GET that answers them ([#2028](https://github.com/phlohouse/phlo/issues/2028))
- phlo: read the new CLI output in the lineage live test and release golden path ([#2031](https://github.com/phlohouse/phlo/issues/2031))
- phlo: try again when the upgrade test's folder is still written to ([#2037](https://github.com/phlohouse/phlo/issues/2037))
- phlo: license the shared UI package under the AGPL ([#2043](https://github.com/phlohouse/phlo/issues/2043))
- phlo: count the release pull request's changes from phlo's own tags ([#2044](https://github.com/phlohouse/phlo/issues/2044))
- phlo: let a shell activate the .venv of a project that the phlo program made ([#2047](https://github.com/phlohouse/phlo/issues/2047))
- phlo: wait for assets while another thread loads them, and check the nightly backup through the helper ([#2051](https://github.com/phlohouse/phlo/issues/2051))
- phlo-airbyte: ship Airbyte's sibling service definitions in the phlo-airbyte wheel ([#1552](https://github.com/phlohouse/phlo/issues/1552))
- phlo-airbyte: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-airbyte: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo-airbyte: store loaded and exported data as the source sent it ([#1796](https://github.com/phlohouse/phlo/issues/1796))
- phlo-airflow: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-airflow: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-airflow: stop overlapping scheduled and watched runs blocking each other ([#1602](https://github.com/phlohouse/phlo/issues/1602))
- phlo-airflow: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo-airflow: let manual materialize and backfill wait for an open run of their assets ([#1606](https://github.com/phlohouse/phlo/issues/1606))
- phlo-airflow: run unpartitioned and partitioned assets as one WAP run ([#1603](https://github.com/phlohouse/phlo/issues/1603))
- phlo-airflow: keep run steps in the journal when the observer is slow or the run is short ([#1608](https://github.com/phlohouse/phlo/issues/1608))
- phlo-airflow: build dbt views in WAP runs and close out failed runs ([#1611](https://github.com/phlohouse/phlo/issues/1611))
- phlo-airflow: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo-airflow: recover from interrupted, dead and unprepared launches ([#1625](https://github.com/phlohouse/phlo/issues/1625))
- phlo-airflow: update weekly dependency updates ([#1641](https://github.com/phlohouse/phlo/issues/1641))
- phlo-airflow: failures and confusing answers found doing everyday work in a fresh project ([#1651](https://github.com/phlohouse/phlo/issues/1651))
- phlo-airflow: fix nine bugs found on a fresh project ([#1671](https://github.com/phlohouse/phlo/issues/1671))
- phlo-airflow: fail the image build when a locked install fails ([#1680](https://github.com/phlohouse/phlo/issues/1680))
- phlo-airflow: allow slow first starts, and get a pond through on a Mac ([#1719](https://github.com/phlohouse/phlo/issues/1719))
- phlo-airflow: keep undelivered alerts, clean errors of secrets and correct the run journal ([#1795](https://github.com/phlohouse/phlo/issues/1795))
- phlo-airflow: run every schedule, stop runs with Ctrl-C and build the right days ([#1801](https://github.com/phlohouse/phlo/issues/1801))
- phlo-airflow: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-airflow: close the gaps found in runs and scheduling ([#1817](https://github.com/phlohouse/phlo/issues/1817))
- phlo-airflow: repair what the second check of everyday use, access rules and data safety found ([#1826](https://github.com/phlohouse/phlo/issues/1826))
- phlo-airflow: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-airflow: keep a paused schedule from loading days and raising late alerts ([#1932](https://github.com/phlohouse/phlo/issues/1932))
- phlo-alerting: keep the host helper inside its own folder of requests ([#1702](https://github.com/phlohouse/phlo/issues/1702))
- phlo-alerting: keep undelivered alerts, clean errors of secrets and correct the run journal ([#1795](https://github.com/phlohouse/phlo/issues/1795))
- phlo-alerting: keep quiet about stopped services and read the bulk setting in sling run ([#1811](https://github.com/phlohouse/phlo/issues/1811))
- phlo-alerting: restart nothing when an unused address is left among the secrets ([#1913](https://github.com/phlohouse/phlo/issues/1913))
- phlo-alerting: repair bugs that wider tests found, and score the tests with planted bugs ([#1912](https://github.com/phlohouse/phlo/issues/1912))
- phlo-alerting: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-alerting: refuse to stop a profile that does not exist, and compare what commands print whole ([#1918](https://github.com/phlohouse/phlo/issues/1918))
- phlo-api: make the API's provider extras and notebook models generic ([#1533](https://github.com/phlohouse/phlo/issues/1533))
- phlo-api: image 0.17.6 with fixed compress, yamlutils, busybox and OpenSSL ([#1566](https://github.com/phlohouse/phlo/issues/1566))
- phlo-api: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-api: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-api: recover from interrupted, dead and unprepared launches ([#1625](https://github.com/phlohouse/phlo/issues/1625))
- phlo-api: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo-api: close CI failure issues on green and unblock the Renovate PRs ([#1643](https://github.com/phlohouse/phlo/issues/1643))
- phlo-api: update weekly dependency updates ([#1641](https://github.com/phlohouse/phlo/issues/1641))
- phlo-api: run Trino 484 ([#1648](https://github.com/phlohouse/phlo/issues/1648))
- phlo-api: failures and confusing answers found doing everyday work in a fresh project ([#1651](https://github.com/phlohouse/phlo/issues/1651))
- phlo-api: fix nine bugs found on a fresh project ([#1671](https://github.com/phlohouse/phlo/issues/1671))
- phlo-api: tighten service health, error text and pause scope ([#1676](https://github.com/phlohouse/phlo/issues/1676))
- phlo-api: fail the image build when a locked install fails ([#1680](https://github.com/phlohouse/phlo/issues/1680))
- phlo-api: count failed jobs without tables, keep log line numbers and hours right ([#1685](https://github.com/phlohouse/phlo/issues/1685))
- phlo-api: keep the host helper inside its own folder of requests ([#1702](https://github.com/phlohouse/phlo/issues/1702))
- phlo-api: say what is true on Branches and Staging ([#1724](https://github.com/phlohouse/phlo/issues/1724))
- phlo-api: hold tokens to their scope, and keep what was typed in a terminal ([#1733](https://github.com/phlohouse/phlo/issues/1733))
- phlo-api: open the Query page before anything is loaded, and show why it fails ([#1745](https://github.com/phlohouse/phlo/issues/1745))
- phlo-api: make every Observatory page work in the course shop ([#1748](https://github.com/phlohouse/phlo/issues/1748))
- phlo-api: apply access rules per catalog, and start and restart a lake natively ([#1760](https://github.com/phlohouse/phlo/issues/1760))
- phlo-api: show an exported file as a file, not as a table ([#1763](https://github.com/phlohouse/phlo/issues/1763))
- phlo-api: say when a run was for something no longer in the project ([#1764](https://github.com/phlohouse/phlo/issues/1764))
- phlo-api: keep the this-computer check fresh and private output out of job records ([#1772](https://github.com/phlohouse/phlo/issues/1772))
- phlo-api: tell Ask phlo's model about every metric ([#1779](https://github.com/phlohouse/phlo/issues/1779))
- phlo-api: check who asks the same way on every route ([#1794](https://github.com/phlohouse/phlo/issues/1794))
- phlo-api: keep tokens to their scopes, and mend the agent tools and Ask phlo ([#1797](https://github.com/phlohouse/phlo/issues/1797))
- phlo-api: store loaded and exported data as the source sent it ([#1796](https://github.com/phlohouse/phlo/issues/1796))
- phlo-api: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo-api: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-api: cover Delta tables in MinIO rules, and drop Trino grants that never applied ([#1815](https://github.com/phlohouse/phlo/issues/1815))
- phlo-api: close the gaps found in runs and scheduling ([#1817](https://github.com/phlohouse/phlo/issues/1817))
- phlo-api: name people, mark dropped tables, and say in plain words what loads and checks do ([#1816](https://github.com/phlohouse/phlo/issues/1816))
- phlo-api: settle what was left in metrics, tries, ai functions and moved SQL ([#1818](https://github.com/phlohouse/phlo/issues/1818))
- phlo-api: give the development container phlo's own dependencies, and steady three checks ([#1820](https://github.com/phlohouse/phlo/issues/1820))
- phlo-api: repair what the second check of everyday use, access rules and data safety found ([#1826](https://github.com/phlohouse/phlo/issues/1826))
- phlo-api: speed up phlo init, serialize notebook Decimal totals as numbers, and optimize slow tests ([#1848](https://github.com/phlohouse/phlo/issues/1848))
- phlo-api: keep newer edits when a model offer is pressed ([#1871](https://github.com/phlohouse/phlo/issues/1871))
- phlo-api: follow a changed Docker context and close its unanswered sockets ([#1879](https://github.com/phlohouse/phlo/issues/1879))
- phlo-api: keep edited changes within their limit and show the first one at once ([#1880](https://github.com/phlohouse/phlo/issues/1880))
- phlo-api: let only a person send Ask phlo's question to the web ([#1892](https://github.com/phlohouse/phlo/issues/1892))
- phlo-api: set up on a puddle whose API runs already ([#1893](https://github.com/phlohouse/phlo/issues/1893))
- phlo-api: let a question to the web be sent again after a refusal ([#1894](https://github.com/phlohouse/phlo/issues/1894))
- phlo-api: let approve all actions cover every action of a chat ([#1904](https://github.com/phlohouse/phlo/issues/1904))
- phlo-api: repair bugs that wider tests found, and score the tests with planted bugs ([#1912](https://github.com/phlohouse/phlo/issues/1912))
- phlo-api: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-api: say what a machine at Fly.io costs, and other hosting text, in plain words ([#1920](https://github.com/phlohouse/phlo/issues/1920))
- phlo-api: repair the failures that nightly, main and the release rehearsal report ([#1924](https://github.com/phlohouse/phlo/issues/1924))
- phlo-api: let table details wait their turn, and close what nightly found open ([#1926](https://github.com/phlohouse/phlo/issues/1926))
- phlo-api: stop phlo and its tests failing by timing on a busy computer ([#1928](https://github.com/phlohouse/phlo/issues/1928))
- phlo-api: do not count tables that are turned off as problems ([#1937](https://github.com/phlohouse/phlo/issues/1937))
- phlo-api: build image 0.17.7 with the fixed busybox ([#1942](https://github.com/phlohouse/phlo/issues/1942))
- phlo-api: keep the other suggestions when you make one of them ([#1943](https://github.com/phlohouse/phlo/issues/1943))
- phlo-api: put an action's technical details behind one small line ([#1944](https://github.com/phlohouse/phlo/issues/1944))
- phlo-api: update what is built from a table that is loaded by day ([#1952](https://github.com/phlohouse/phlo/issues/1952))
- phlo-api: start the schedules again that an incident paused ([#1976](https://github.com/phlohouse/phlo/issues/1976))
- phlo-api: say why an incident can't be resolved, and offer only starts that work ([#1978](https://github.com/phlohouse/phlo/issues/1978))
- phlo-api: keep a look into a problem from acting and from sharing rows ([#1991](https://github.com/phlohouse/phlo/issues/1991))
- phlo-api: keep up with loads of hundreds of days ([#2011](https://github.com/phlohouse/phlo/issues/2011))
- phlo-api: give Flo room for long answers, and say why when there is none ([#2016](https://github.com/phlohouse/phlo/issues/2016))
- phlo-api: stop a look into a problem that stays too long ([#2018](https://github.com/phlohouse/phlo/issues/2018))
- phlo-api: name what an agent's request needs, and ask for nothing else ([#2022](https://github.com/phlohouse/phlo/issues/2022))
- phlo-api: publish a data product whichever name its tables go by ([#2026](https://github.com/phlohouse/phlo/issues/2026))
- phlo-api: rebuild the release pull request again, and check HEAD requests like the GET that answers them ([#2028](https://github.com/phlohouse/phlo/issues/2028))
- phlo-catalog-plugin: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-catalog-plugin: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-catalog-plugin: show what the data catalogue is, and correct what it lists ([#1833](https://github.com/phlohouse/phlo/issues/1833))
- phlo-clickhouse: make every Observatory page work in the course shop ([#1748](https://github.com/phlohouse/phlo/issues/1748))
- phlo-clickhouse: store loaded and exported data as the source sent it ([#1796](https://github.com/phlohouse/phlo/issues/1796))
- phlo-clickhouse: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo-clickhouse: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-clickhouse: settle what was left in metrics, tries, ai functions and moved SQL ([#1818](https://github.com/phlohouse/phlo/issues/1818))
- phlo-clickhouse: refuse a ref when observing a table or expiring its history ([#1959](https://github.com/phlohouse/phlo/issues/1959))
- phlo-core-plugins: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-core-plugins: say what a machine at Fly.io costs, and other hosting text, in plain words ([#1920](https://github.com/phlohouse/phlo/issues/1920))
- phlo-core-plugins: repair the failures that nightly, main and the release rehearsal report ([#1924](https://github.com/phlohouse/phlo/issues/1924))
- phlo-core-plugins: stop phlo and its tests failing by timing on a busy computer ([#1928](https://github.com/phlohouse/phlo/issues/1928))
- phlo-dagster: run CLI commands in the Dagster services as the host user ([#1546](https://github.com/phlohouse/phlo/issues/1546))
- phlo-dagster: launch WAP materialization from the host inside the stack ([#1574](https://github.com/phlohouse/phlo/issues/1574))
- phlo-dagster: finish crashed WAP publications onto an earlier publication commit ([#1582](https://github.com/phlohouse/phlo/issues/1582))
- phlo-dagster: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-dagster: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-dagster: stop overlapping scheduled and watched runs blocking each other ([#1602](https://github.com/phlohouse/phlo/issues/1602))
- phlo-dagster: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo-dagster: let manual materialize and backfill wait for an open run of their assets ([#1606](https://github.com/phlohouse/phlo/issues/1606))
- phlo-dagster: run unpartitioned and partitioned assets as one WAP run ([#1603](https://github.com/phlohouse/phlo/issues/1603))
- phlo-dagster: keep run steps in the journal when the observer is slow or the run is short ([#1608](https://github.com/phlohouse/phlo/issues/1608))
- phlo-dagster: build dbt views in WAP runs and close out failed runs ([#1611](https://github.com/phlohouse/phlo/issues/1611))
- phlo-dagster: point views published by a run at the target catalog ([#1617](https://github.com/phlohouse/phlo/issues/1617))
- phlo-dagster: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo-dagster: accept the OpenCode client id as a variable or secret ([#1621](https://github.com/phlohouse/phlo/issues/1621))
- phlo-dagster: recover from interrupted, dead and unprepared launches ([#1625](https://github.com/phlohouse/phlo/issues/1625))
- phlo-dagster: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo-dagster: update weekly dependency updates ([#1641](https://github.com/phlohouse/phlo/issues/1641))
- phlo-dagster: failures and confusing answers found doing everyday work in a fresh project ([#1651](https://github.com/phlohouse/phlo/issues/1651))
- phlo-dagster: fix nine bugs found on a fresh project ([#1671](https://github.com/phlohouse/phlo/issues/1671))
- phlo-dagster: fail the image build when a locked install fails ([#1680](https://github.com/phlohouse/phlo/issues/1680))
- phlo-dagster: alert on late tables, check the project's governance, keep model owners ([#1681](https://github.com/phlohouse/phlo/issues/1681))
- phlo-dagster: count failed jobs without tables, keep log line numbers and hours right ([#1685](https://github.com/phlohouse/phlo/issues/1685))
- phlo-dagster: refuse a group, tag or kind that no asset has ([#1696](https://github.com/phlohouse/phlo/issues/1696))
- phlo-dagster: allow slow first starts, and get a pond through on a Mac ([#1719](https://github.com/phlohouse/phlo/issues/1719))
- phlo-dagster: make every Observatory page work in the course shop ([#1748](https://github.com/phlohouse/phlo/issues/1748))
- phlo-dagster: check row_count_change after each load ([#1788](https://github.com/phlohouse/phlo/issues/1788))
- phlo-dagster: watch freshness_hours of observe, and check the private copy in phlo try ([#1793](https://github.com/phlohouse/phlo/issues/1793))
- phlo-dagster: check who asks the same way on every route ([#1794](https://github.com/phlohouse/phlo/issues/1794))
- phlo-dagster: keep undelivered alerts, clean errors of secrets and correct the run journal ([#1795](https://github.com/phlohouse/phlo/issues/1795))
- phlo-dagster: run every schedule, stop runs with Ctrl-C and build the right days ([#1801](https://github.com/phlohouse/phlo/issues/1801))
- phlo-dagster: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-dagster: stop native services with the stack, and end a wait for a Dagster that cannot start ([#1812](https://github.com/phlohouse/phlo/issues/1812))
- phlo-dagster: find the project's workflows from any folder ([#1814](https://github.com/phlohouse/phlo/issues/1814))
- phlo-dagster: close the gaps found in runs and scheduling ([#1817](https://github.com/phlohouse/phlo/issues/1817))
- phlo-dagster: repair what the second check of everyday use, access rules and data safety found ([#1826](https://github.com/phlohouse/phlo/issues/1826))
- phlo-dagster: speed up phlo init, serialize notebook Decimal totals as numbers, and optimize slow tests ([#1848](https://github.com/phlohouse/phlo/issues/1848))
- phlo-dagster: repair bugs that wider tests found, and score the tests with planted bugs ([#1912](https://github.com/phlohouse/phlo/issues/1912))
- phlo-dagster: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-dagster: stop phlo and its tests failing by timing on a busy computer ([#1928](https://github.com/phlohouse/phlo/issues/1928))
- phlo-dagster: keep a paused schedule from loading days and raising late alerts ([#1932](https://github.com/phlohouse/phlo/issues/1932))
- phlo-dagster: do not count tables that are turned off as problems ([#1937](https://github.com/phlohouse/phlo/issues/1937))
- phlo-dagster: repair the checks that fail on main ([#1960](https://github.com/phlohouse/phlo/issues/1960))
- phlo-dbos: fix nine bugs found on a fresh project ([#1671](https://github.com/phlohouse/phlo/issues/1671))
- phlo-dbos: fail the image build when a locked install fails ([#1680](https://github.com/phlohouse/phlo/issues/1680))
- phlo-dbos: reach Nessie on Python 3.14, and let the suite pass there ([#1689](https://github.com/phlohouse/phlo/issues/1689))
- phlo-dbos: allow slow first starts, and get a pond through on a Mac ([#1719](https://github.com/phlohouse/phlo/issues/1719))
- phlo-dbos: make every Observatory page work in the course shop ([#1748](https://github.com/phlohouse/phlo/issues/1748))
- phlo-dbos: keep undelivered alerts, clean errors of secrets and correct the run journal ([#1795](https://github.com/phlohouse/phlo/issues/1795))
- phlo-dbos: run every schedule, stop runs with Ctrl-C and build the right days ([#1801](https://github.com/phlohouse/phlo/issues/1801))
- phlo-dbos: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-dbos: close the gaps found in runs and scheduling ([#1817](https://github.com/phlohouse/phlo/issues/1817))
- phlo-dbos: name people, mark dropped tables, and say in plain words what loads and checks do ([#1816](https://github.com/phlohouse/phlo/issues/1816))
- phlo-dbos: repair what the second check of everyday use, access rules and data safety found ([#1826](https://github.com/phlohouse/phlo/issues/1826))
- phlo-dbos: stop runs that start together from deadlocking ([#1835](https://github.com/phlohouse/phlo/issues/1835))
- phlo-dbos: set up on a puddle whose API runs already ([#1893](https://github.com/phlohouse/phlo/issues/1893))
- phlo-dbos: repair bugs that wider tests found, and score the tests with planted bugs ([#1912](https://github.com/phlohouse/phlo/issues/1912))
- phlo-dbos: let table details wait their turn, and close what nightly found open ([#1926](https://github.com/phlohouse/phlo/issues/1926))
- phlo-dbos: stop phlo and its tests failing by timing on a busy computer ([#1928](https://github.com/phlohouse/phlo/issues/1928))
- phlo-dbos: repair the checks that fail on main ([#1960](https://github.com/phlohouse/phlo/issues/1960))
- phlo-dbos: end a run as cancelled when Ctrl-C also stops its engine ([#2007](https://github.com/phlohouse/phlo/issues/2007))
- phlo-dbos: look for a stop signal before a failed tool counts as a failure ([#2008](https://github.com/phlohouse/phlo/issues/2008))
- phlo-dbos: keep up with loads of hundreds of days ([#2011](https://github.com/phlohouse/phlo/issues/2011))
- phlo-dbt: remove the --iceberg-schema option due in 0.21.0 ([#1499](https://github.com/phlohouse/phlo/issues/1499))
- phlo-dbt: make the API's provider extras and notebook models generic ([#1533](https://github.com/phlohouse/phlo/issues/1533))
- phlo-dbt: keep project-added targets when regenerating the dbt profile ([#1545](https://github.com/phlohouse/phlo/issues/1545))
- phlo-dbt: run CLI commands in the Dagster services as the host user ([#1546](https://github.com/phlohouse/phlo/issues/1546))
- phlo-dbt: keep the comments in phlo.yaml when commands change it ([#1556](https://github.com/phlohouse/phlo/issues/1556))
- phlo-dbt: keep comments in dbt profiles.yml when phlo writes its target ([#1562](https://github.com/phlohouse/phlo/issues/1562))
- phlo-dbt: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-dbt: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-dbt: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo-dbt: failures and confusing answers found doing everyday work in a fresh project ([#1651](https://github.com/phlohouse/phlo/issues/1651))
- phlo-dbt: allow slow first starts, and get a pond through on a Mac ([#1719](https://github.com/phlohouse/phlo/issues/1719))
- phlo-dbt: make every Observatory page work in the course shop ([#1748](https://github.com/phlohouse/phlo/issues/1748))
- phlo-dbt: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-dbt: settle what was left in metrics, tries, ai functions and moved SQL ([#1818](https://github.com/phlohouse/phlo/issues/1818))
- phlo-dbt: repair what the second check of everyday use, access rules and data safety found ([#1826](https://github.com/phlohouse/phlo/issues/1826))
- phlo-dbt: show what the data catalogue is, and correct what it lists ([#1833](https://github.com/phlohouse/phlo/issues/1833))
- phlo-dbt: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-dbt: refuse to stop a profile that does not exist, and compare what commands print whole ([#1918](https://github.com/phlohouse/phlo/issues/1918))
- phlo-delta: image 0.17.6 with fixed compress, yamlutils, busybox and OpenSSL ([#1566](https://github.com/phlohouse/phlo/issues/1566))
- phlo-delta: keep backups restorable, and Iceberg, Nessie and Polaris tables whole ([#1798](https://github.com/phlohouse/phlo/issues/1798))
- phlo-delta: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo-delta: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-delta: cover Delta tables in MinIO rules, and drop Trino grants that never applied ([#1815](https://github.com/phlohouse/phlo/issues/1815))
- phlo-delta: repair what the second check of everyday use, access rules and data safety found ([#1826](https://github.com/phlohouse/phlo/issues/1826))
- phlo-delta: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-delta: build image 0.17.7 with the fixed busybox ([#1942](https://github.com/phlohouse/phlo/issues/1942))
- phlo-dlt: link the published docs from security hints and errors ([#1544](https://github.com/phlohouse/phlo/issues/1544))
- phlo-dlt: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-dlt: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-dlt: add load columns to an explicit table_schema and accept empty partitions ([#1604](https://github.com/phlohouse/phlo/issues/1604))
- phlo-dlt: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo-dlt: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo-dlt: failures and confusing answers found doing everyday work in a fresh project ([#1651](https://github.com/phlohouse/phlo/issues/1651))
- phlo-dlt: mask rejected rows for the same users, and start with an older Observatory image ([#1686](https://github.com/phlohouse/phlo/issues/1686))
- phlo-dlt: accept data frames under on_schema_change when a table has required columns ([#1708](https://github.com/phlohouse/phlo/issues/1708))
- phlo-dlt: make every Observatory page work in the course shop ([#1748](https://github.com/phlohouse/phlo/issues/1748))
- phlo-dlt: keep tokens to their scopes, and mend the agent tools and Ask phlo ([#1797](https://github.com/phlohouse/phlo/issues/1797))
- phlo-dlt: keep backups restorable, and Iceberg, Nessie and Polaris tables whole ([#1798](https://github.com/phlohouse/phlo/issues/1798))
- phlo-dlt: store loaded and exported data as the source sent it ([#1796](https://github.com/phlohouse/phlo/issues/1796))
- phlo-dlt: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-dlt: close the gaps found in runs and scheduling ([#1817](https://github.com/phlohouse/phlo/issues/1817))
- phlo-dlt: name people, mark dropped tables, and say in plain words what loads and checks do ([#1816](https://github.com/phlohouse/phlo/issues/1816))
- phlo-dlt: give the development container phlo's own dependencies, and steady three checks ([#1820](https://github.com/phlohouse/phlo/issues/1820))
- phlo-dlt: repair what the second check of everyday use, access rules and data safety found ([#1826](https://github.com/phlohouse/phlo/issues/1826))
- phlo-dlt: mend the nightly, mutation and container checks, and drop orjson from dlt, Trino and Superset ([#1831](https://github.com/phlohouse/phlo/issues/1831))
- phlo-dlt: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-dlt: wait for assets while another thread loads them, and check the nightly backup through the helper ([#2051](https://github.com/phlohouse/phlo/issues/2051))
- phlo-duckdb: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-duckdb: open the Query page before anything is loaded, and show why it fails ([#1745](https://github.com/phlohouse/phlo/issues/1745))
- phlo-duckdb: make every Observatory page work in the course shop ([#1748](https://github.com/phlohouse/phlo/issues/1748))
- phlo-duckdb: never lose the stop of a query or a change ([#1762](https://github.com/phlohouse/phlo/issues/1762))
- phlo-duckdb: open a pond's tables again, and calm the Backups page ([#1777](https://github.com/phlohouse/phlo/issues/1777))
- phlo-duckdb: watch freshness_hours of observe, and check the private copy in phlo try ([#1793](https://github.com/phlohouse/phlo/issues/1793))
- phlo-duckdb: check who asks the same way on every route ([#1794](https://github.com/phlohouse/phlo/issues/1794))
- phlo-duckdb: keep tokens to their scopes, and mend the agent tools and Ask phlo ([#1797](https://github.com/phlohouse/phlo/issues/1797))
- phlo-duckdb: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo-duckdb: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-duckdb: repair what the second check of everyday use, access rules and data safety found ([#1826](https://github.com/phlohouse/phlo/issues/1826))
- phlo-ducklake: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-ducklake: hold tokens to their scope, and keep what was typed in a terminal ([#1733](https://github.com/phlohouse/phlo/issues/1733))
- phlo-ducklake: open the Query page before anything is loaded, and show why it fails ([#1745](https://github.com/phlohouse/phlo/issues/1745))
- phlo-ducklake: open a pond's tables again, and calm the Backups page ([#1777](https://github.com/phlohouse/phlo/issues/1777))
- phlo-ducklake: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo-ducklake: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-ducklake: cover Delta tables in MinIO rules, and drop Trino grants that never applied ([#1815](https://github.com/phlohouse/phlo/issues/1815))
- phlo-ducklake: build image 0.17.7 with the fixed busybox ([#1942](https://github.com/phlohouse/phlo/issues/1942))
- phlo-ducklake: repair the checks that fail on main ([#1960](https://github.com/phlohouse/phlo/issues/1960))
- phlo-ducklake: load on a puddle without internet once DuckDB's extensions are there ([#2002](https://github.com/phlohouse/phlo/issues/2002))
- phlo-files: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-files: store loaded and exported data as the source sent it ([#1796](https://github.com/phlohouse/phlo/issues/1796))
- phlo-files: keep secrets, settings and backups safe, and mend plugins and upgrades ([#1800](https://github.com/phlohouse/phlo/issues/1800))
- phlo-files: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-files: mend the nightly, mutation and container checks, and drop orjson from dlt, Trino and Superset ([#1831](https://github.com/phlohouse/phlo/issues/1831))
- phlo-files: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-fivetran: keep secrets, settings and backups safe, and mend plugins and upgrades ([#1800](https://github.com/phlohouse/phlo/issues/1800))
- phlo-grafana: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-grafana: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-hasura: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-hasura: keep secrets, settings and backups safe, and mend plugins and upgrades ([#1800](https://github.com/phlohouse/phlo/issues/1800))
- phlo-hasura: repair bugs that wider tests found, and score the tests with planted bugs ([#1912](https://github.com/phlohouse/phlo/issues/1912))
- phlo-iceberg: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-iceberg: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-iceberg: failures and confusing answers found doing everyday work in a fresh project ([#1651](https://github.com/phlohouse/phlo/issues/1651))
- phlo-iceberg: hold tokens to their scope, and keep what was typed in a terminal ([#1733](https://github.com/phlohouse/phlo/issues/1733))
- phlo-iceberg: keep backups restorable, and Iceberg, Nessie and Polaris tables whole ([#1798](https://github.com/phlohouse/phlo/issues/1798))
- phlo-iceberg: store loaded and exported data as the source sent it ([#1796](https://github.com/phlohouse/phlo/issues/1796))
- phlo-iceberg: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo-iceberg: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-iceberg: cover Delta tables in MinIO rules, and drop Trino grants that never applied ([#1815](https://github.com/phlohouse/phlo/issues/1815))
- phlo-iceberg: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-kafka: keep backups restorable, and Iceberg, Nessie and Polaris tables whole ([#1798](https://github.com/phlohouse/phlo/issues/1798))
- phlo-kafka: store loaded and exported data as the source sent it ([#1796](https://github.com/phlohouse/phlo/issues/1796))
- phlo-kafka: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-kafka: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-lineage: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-lineage: repair bugs that wider tests found, and score the tests with planted bugs ([#1912](https://github.com/phlohouse/phlo/issues/1912))
- phlo-lineage: read the new CLI output in the lineage live test and release golden path ([#2031](https://github.com/phlohouse/phlo/issues/2031))
- phlo-loki: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-mcp: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-mcp: failures and confusing answers found doing everyday work in a fresh project ([#1651](https://github.com/phlohouse/phlo/issues/1651))
- phlo-mcp: name a missing access backend, and run its test on every pull request ([#1786](https://github.com/phlohouse/phlo/issues/1786))
- phlo-mcp: keep tokens to their scopes, and mend the agent tools and Ask phlo ([#1797](https://github.com/phlohouse/phlo/issues/1797))
- phlo-mcp: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-mcp: give the development container phlo's own dependencies, and steady three checks ([#1820](https://github.com/phlohouse/phlo/issues/1820))
- phlo-mcp: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-minio: keep the Windows case switch on cached environment reads ([#1567](https://github.com/phlohouse/phlo/issues/1567))
- phlo-minio: image 0.17.6 with fixed compress, yamlutils, busybox and OpenSSL ([#1566](https://github.com/phlohouse/phlo/issues/1566))
- phlo-minio: build image 0.17.6 with Go 1.26.12 and x/net v0.64.0 ([#1568](https://github.com/phlohouse/phlo/issues/1568))
- phlo-minio: migrate-image keeps the generated secret_env entrypoint ([#1577](https://github.com/phlohouse/phlo/issues/1577))
- phlo-minio: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-minio: update weekly dependency updates ([#1641](https://github.com/phlohouse/phlo/issues/1641))
- phlo-minio: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo-minio: make authz sync work for the documented rule on a lake and a pond ([#1813](https://github.com/phlohouse/phlo/issues/1813))
- phlo-minio: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-minio: build image 0.17.7 with the fixed busybox ([#1942](https://github.com/phlohouse/phlo/issues/1942))
- phlo-monitor: update weekly dependency updates ([#1641](https://github.com/phlohouse/phlo/issues/1641))
- phlo-monitor: fail the image build when a locked install fails ([#1680](https://github.com/phlohouse/phlo/issues/1680))
- phlo-monitor: keep undelivered alerts, clean errors of secrets and correct the run journal ([#1795](https://github.com/phlohouse/phlo/issues/1795))
- phlo-monitor: close the gaps found in runs and scheduling ([#1817](https://github.com/phlohouse/phlo/issues/1817))
- phlo-monitor: install phlo without running Go ([#1852](https://github.com/phlohouse/phlo/issues/1852))
- phlo-monitor: repair the failures that nightly, main and the release rehearsal report ([#1924](https://github.com/phlohouse/phlo/issues/1924))
- phlo-nessie: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-nessie: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-nessie: stop overlapping scheduled and watched runs blocking each other ([#1602](https://github.com/phlohouse/phlo/issues/1602))
- phlo-nessie: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo-nessie: build dbt views in WAP runs and close out failed runs ([#1611](https://github.com/phlohouse/phlo/issues/1611))
- phlo-nessie: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo-nessie: failures and confusing answers found doing everyday work in a fresh project ([#1651](https://github.com/phlohouse/phlo/issues/1651))
- phlo-nessie: reach Nessie on Python 3.14, and let the suite pass there ([#1689](https://github.com/phlohouse/phlo/issues/1689))
- phlo-nessie: allow slow first starts, and get a pond through on a Mac ([#1719](https://github.com/phlohouse/phlo/issues/1719))
- phlo-nessie: keep backups restorable, and Iceberg, Nessie and Polaris tables whole ([#1798](https://github.com/phlohouse/phlo/issues/1798))
- phlo-nessie: keep secrets, settings and backups safe, and mend plugins and upgrades ([#1800](https://github.com/phlohouse/phlo/issues/1800))
- phlo-nessie: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo-nessie: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-nessie: make authz sync work for the documented rule on a lake and a pond ([#1813](https://github.com/phlohouse/phlo/issues/1813))
- phlo-nessie: repair bugs that wider tests found, and score the tests with planted bugs ([#1912](https://github.com/phlohouse/phlo/issues/1912))
- phlo-oauth2-proxy: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-observatory: make the API's provider extras and notebook models generic ([#1533](https://github.com/phlohouse/phlo/issues/1533))
- phlo-observatory: block only on advisories with a fixed release for the locked version ([#1564](https://github.com/phlohouse/phlo/issues/1564))
- phlo-observatory: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-observatory: recover from interrupted, dead and unprepared launches ([#1625](https://github.com/phlohouse/phlo/issues/1625))
- phlo-observatory: update weekly dependency updates ([#1641](https://github.com/phlohouse/phlo/issues/1641))
- phlo-observatory: fix nine bugs found on a fresh project ([#1671](https://github.com/phlohouse/phlo/issues/1671))
- phlo-observatory: tighten service health, error text and pause scope ([#1676](https://github.com/phlohouse/phlo/issues/1676))
- phlo-observatory: count failed jobs without tables, keep log line numbers and hours right ([#1685](https://github.com/phlohouse/phlo/issues/1685))
- phlo-observatory: say what is true on Branches and Staging ([#1724](https://github.com/phlohouse/phlo/issues/1724))
- phlo-observatory: hold tokens to their scope, and keep what was typed in a terminal ([#1733](https://github.com/phlohouse/phlo/issues/1733))
- phlo-observatory: build the web server when installing from GitHub ([#1740](https://github.com/phlohouse/phlo/issues/1740))
- phlo-observatory: make every Observatory page work in the course shop ([#1748](https://github.com/phlohouse/phlo/issues/1748))
- phlo-observatory: show an exported file as a file, not as a table ([#1763](https://github.com/phlohouse/phlo/issues/1763))
- phlo-observatory: say when a run was for something no longer in the project ([#1764](https://github.com/phlohouse/phlo/issues/1764))
- phlo-observatory: let pages fill the width they have ([#1765](https://github.com/phlohouse/phlo/issues/1765))
- phlo-observatory: draw the processor out of 100% and warn on a new project's Home ([#1774](https://github.com/phlohouse/phlo/issues/1774))
- phlo-observatory: open a pond's tables again, and calm the Backups page ([#1777](https://github.com/phlohouse/phlo/issues/1777))
- phlo-observatory: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-observatory: name people, mark dropped tables, and say in plain words what loads and checks do ([#1816](https://github.com/phlohouse/phlo/issues/1816))
- phlo-observatory: repair what the second check of everyday use, access rules and data safety found ([#1826](https://github.com/phlohouse/phlo/issues/1826))
- phlo-observatory: show what the data catalogue is, and correct what it lists ([#1833](https://github.com/phlohouse/phlo/issues/1833))
- phlo-observatory: keep newer edits when a model offer is pressed ([#1871](https://github.com/phlohouse/phlo/issues/1871))
- phlo-observatory: keep the chat at its newest line while it looks things up ([#1883](https://github.com/phlohouse/phlo/issues/1883))
- phlo-observatory: keep the search shortcut in the menu and tell the real limits of a panel ([#1888](https://github.com/phlohouse/phlo/issues/1888))
- phlo-observatory: let a question to the web be sent again after a refusal ([#1894](https://github.com/phlohouse/phlo/issues/1894))
- phlo-observatory: leave the keyboard to the page that someone opens from Ask phlo ([#1898](https://github.com/phlohouse/phlo/issues/1898))
- phlo-observatory: let approve all actions cover every action of a chat ([#1904](https://github.com/phlohouse/phlo/issues/1904))
- phlo-observatory: add stores outside the stack, and compare what adding, removing and starting services prints ([#1921](https://github.com/phlohouse/phlo/issues/1921))
- phlo-observatory: keep the search box's text inside it in a narrow menu ([#1931](https://github.com/phlohouse/phlo/issues/1931))
- phlo-observatory: do not count tables that are turned off as problems ([#1937](https://github.com/phlohouse/phlo/issues/1937))
- phlo-observatory: keep the other suggestions when you make one of them ([#1943](https://github.com/phlohouse/phlo/issues/1943))
- phlo-observatory: put an action's technical details behind one small line ([#1944](https://github.com/phlohouse/phlo/issues/1944))
- phlo-observatory: start the schedules again that an incident paused ([#1976](https://github.com/phlohouse/phlo/issues/1976))
- phlo-observatory: say why an incident can't be resolved, and offer only starts that work ([#1978](https://github.com/phlohouse/phlo/issues/1978))
- phlo-observatory: keep a look into a problem from acting and from sharing rows ([#1991](https://github.com/phlohouse/phlo/issues/1991))
- phlo-observatory: keep up with loads of hundreds of days ([#2011](https://github.com/phlohouse/phlo/issues/2011))
- phlo-observatory: keep Flo open after a refresh, and open it full screen from the menu ([#2014](https://github.com/phlohouse/phlo/issues/2014))
- phlo-observatory: name what an agent's request needs, and ask for nothing else ([#2022](https://github.com/phlohouse/phlo/issues/2022))
- phlo-observatory: show tables in Flo's answers ([#2023](https://github.com/phlohouse/phlo/issues/2023))
- phlo-observatory: publish a data product whichever name its tables go by ([#2026](https://github.com/phlohouse/phlo/issues/2026))
- phlo-observatory: license the shared UI package under the AGPL ([#2043](https://github.com/phlohouse/phlo/issues/2043))
- phlo-observe-plugin: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-observe-plugin: move to phlo-observe 0.3 and stop installing orjson ([#1832](https://github.com/phlohouse/phlo/issues/1832))
- phlo-openbao: keep secrets, settings and backups safe, and mend plugins and upgrades ([#1800](https://github.com/phlohouse/phlo/issues/1800))
- phlo-openmetadata: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo-openmetadata: keep backups restorable, and Iceberg, Nessie and Polaris tables whole ([#1798](https://github.com/phlohouse/phlo/issues/1798))
- phlo-openmetadata: keep secrets, settings and backups safe, and mend plugins and upgrades ([#1800](https://github.com/phlohouse/phlo/issues/1800))
- phlo-openmetadata: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-openmetadata: name people, mark dropped tables, and say in plain words what loads and checks do ([#1816](https://github.com/phlohouse/phlo/issues/1816))
- phlo-openmetadata: mend the nightly, mutation and container checks, and drop orjson from dlt, Trino and Superset ([#1831](https://github.com/phlohouse/phlo/issues/1831))
- phlo-openmetadata: repair bugs that wider tests found, and score the tests with planted bugs ([#1912](https://github.com/phlohouse/phlo/issues/1912))
- phlo-pandera: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-pandera: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-pandera: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo-pandera: run Trino 484 ([#1648](https://github.com/phlohouse/phlo/issues/1648))
- phlo-pandera: failures and confusing answers found doing everyday work in a fresh project ([#1651](https://github.com/phlohouse/phlo/issues/1651))
- phlo-pandera: watch freshness_hours of observe, and check the private copy in phlo try ([#1793](https://github.com/phlohouse/phlo/issues/1793))
- phlo-pandera: keep backups restorable, and Iceberg, Nessie and Polaris tables whole ([#1798](https://github.com/phlohouse/phlo/issues/1798))
- phlo-pandera: keep secrets, settings and backups safe, and mend plugins and upgrades ([#1800](https://github.com/phlohouse/phlo/issues/1800))
- phlo-pandera: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-pandera: repair what the second check of everyday use, access rules and data safety found ([#1826](https://github.com/phlohouse/phlo/issues/1826))
- phlo-pandera: mend the nightly, mutation and container checks, and drop orjson from dlt, Trino and Superset ([#1831](https://github.com/phlohouse/phlo/issues/1831))
- phlo-pandera: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-pgweb: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-polaris: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-polaris: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-polaris: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo-polaris: keep backups restorable, and Iceberg, Nessie and Polaris tables whole ([#1798](https://github.com/phlohouse/phlo/issues/1798))
- phlo-polaris: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo-polaris: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-polaris: repair bugs that wider tests found, and score the tests with planted bugs ([#1912](https://github.com/phlohouse/phlo/issues/1912))
- phlo-postgres: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-postgres: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-postgres: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo-postgres: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-postgres: make authz sync work for the documented rule on a lake and a pond ([#1813](https://github.com/phlohouse/phlo/issues/1813))
- phlo-postgres: publish a data product whichever name its tables go by ([#2026](https://github.com/phlohouse/phlo/issues/2026))
- phlo-postgrest: verify the stack's CA from Polaris, phlo-catalog and Airbyte, and keep Airbyte's tables in public ([#1558](https://github.com/phlohouse/phlo/issues/1558))
- phlo-postgrest: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-postgrest: repair bugs that wider tests found, and score the tests with planted bugs ([#1912](https://github.com/phlohouse/phlo/issues/1912))
- phlo-prometheus: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-rustfs: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo-seaweedfs: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo-sling: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-sling: store loaded and exported data as the source sent it ([#1796](https://github.com/phlohouse/phlo/issues/1796))
- phlo-sling: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-sling: keep quiet about stopped services and read the bulk setting in sling run ([#1811](https://github.com/phlohouse/phlo/issues/1811))
- phlo-superset: keep metrics made in Superset when publishing the semantic layer ([#1553](https://github.com/phlohouse/phlo/issues/1553))
- phlo-superset: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-superset: name people, mark dropped tables, and say in plain words what loads and checks do ([#1816](https://github.com/phlohouse/phlo/issues/1816))
- phlo-superset: mend the nightly, mutation and container checks, and drop orjson from dlt, Trino and Superset ([#1831](https://github.com/phlohouse/phlo/issues/1831))
- phlo-superset: set up on a puddle whose API runs already ([#1893](https://github.com/phlohouse/phlo/issues/1893))
- phlo-testing: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-testing: help, prompts, exit codes and side effects follow CLI guidelines ([#1632](https://github.com/phlohouse/phlo/issues/1632))
- phlo-testing: keep secrets, settings and backups safe, and mend plugins and upgrades ([#1800](https://github.com/phlohouse/phlo/issues/1800))
- phlo-testing: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-testing: mend the nightly, mutation and container checks, and drop orjson from dlt, Trino and Superset ([#1831](https://github.com/phlohouse/phlo/issues/1831))
- phlo-testing: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))
- phlo-testing: repair the failures that nightly, main and the release rehearsal report ([#1924](https://github.com/phlohouse/phlo/issues/1924))
- phlo-transform: make promoted runs reconcile their run evidence complete ([#1586](https://github.com/phlohouse/phlo/issues/1586))
- phlo-transform: update weekly dependency updates ([#1526](https://github.com/phlohouse/phlo/issues/1526))
- phlo-transform: make Write-Audit-Publish correct end to end and test it nightly ([#1620](https://github.com/phlohouse/phlo/issues/1620))
- phlo-transform: failures and confusing answers found doing everyday work in a fresh project ([#1651](https://github.com/phlohouse/phlo/issues/1651))
- phlo-transform: let one model read another in a new project ([#1661](https://github.com/phlohouse/phlo/issues/1661))
- phlo-transform: fix nine bugs found on a fresh project ([#1671](https://github.com/phlohouse/phlo/issues/1671))
- phlo-transform: alert on late tables, check the project's governance, keep model owners ([#1681](https://github.com/phlohouse/phlo/issues/1681))
- phlo-transform: refuse phlo-transform settings for a model that does not exist ([#1710](https://github.com/phlohouse/phlo/issues/1710))
- phlo-transform: remove phlo.transform.sql, which never ran its SQL ([#1714](https://github.com/phlohouse/phlo/issues/1714))
- phlo-transform: make every Observatory page work in the course shop ([#1748](https://github.com/phlohouse/phlo/issues/1748))
- phlo-transform: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-transform: settle what was left in metrics, tries, ai functions and moved SQL ([#1818](https://github.com/phlohouse/phlo/issues/1818))
- phlo-transform: show what the data catalogue is, and correct what it lists ([#1833](https://github.com/phlohouse/phlo/issues/1833))
- phlo-transform: let one model's mistake stop only that model and its readers ([#1958](https://github.com/phlohouse/phlo/issues/1958))
- phlo-transform: repair the checks that fail on main ([#1960](https://github.com/phlohouse/phlo/issues/1960))
- phlo-transform: finish the word list in the course and the transform engine ([#1965](https://github.com/phlohouse/phlo/issues/1965))
- phlo-trino: ship Trino's tls files in the phlo-trino wheel ([#1543](https://github.com/phlohouse/phlo/issues/1543))
- phlo-trino: warn and keep a copy before regeneration replaces hand edits ([#1547](https://github.com/phlohouse/phlo/issues/1547))
- phlo-trino: apply access_policies when publishing marts out of the lakehouse ([#1554](https://github.com/phlohouse/phlo/issues/1554))
- phlo-trino: keep Trino's catalog directory owned by the host user ([#1560](https://github.com/phlohouse/phlo/issues/1560))
- phlo-trino: apply regenerated access rules without a restart ([#1572](https://github.com/phlohouse/phlo/issues/1572))
- phlo-trino: finish crashed WAP publications onto an earlier publication commit ([#1582](https://github.com/phlohouse/phlo/issues/1582))
- phlo-trino: let an allow-list hold a user at no access ([#1598](https://github.com/phlohouse/phlo/issues/1598))
- phlo-trino: give WAP run catalogs the TLS object store endpoint ([#1605](https://github.com/phlohouse/phlo/issues/1605))
- phlo-trino: build dbt views in WAP runs and close out failed runs ([#1611](https://github.com/phlohouse/phlo/issues/1611))
- phlo-trino: point views published by a run at the target catalog ([#1617](https://github.com/phlohouse/phlo/issues/1617))
- phlo-trino: run Trino 484 ([#1648](https://github.com/phlohouse/phlo/issues/1648))
- phlo-trino: allow slow first starts, and get a pond through on a Mac ([#1719](https://github.com/phlohouse/phlo/issues/1719))
- phlo-trino: apply access rules per catalog, and start and restart a lake natively ([#1760](https://github.com/phlohouse/phlo/issues/1760))
- phlo-trino: keep backups restorable, and Iceberg, Nessie and Polaris tables whole ([#1798](https://github.com/phlohouse/phlo/issues/1798))
- phlo-trino: write ClickHouse, DuckLake, Delta and Trino tables as they were sent, and hide what policies hide ([#1802](https://github.com/phlohouse/phlo/issues/1802))
- phlo-trino: mend the rest of what the bug hunt found, and save queries for yourself or the workspace ([#1809](https://github.com/phlohouse/phlo/issues/1809))
- phlo-trino: make authz sync work for the documented rule on a lake and a pond ([#1813](https://github.com/phlohouse/phlo/issues/1813))
- phlo-trino: cover Delta tables in MinIO rules, and drop Trino grants that never applied ([#1815](https://github.com/phlohouse/phlo/issues/1815))
- phlo-trino: mend the nightly, mutation and container checks, and drop orjson from dlt, Trino and Superset ([#1831](https://github.com/phlohouse/phlo/issues/1831))
- phlo-trino: let the read-only SQL check pass reads only ([#1862](https://github.com/phlohouse/phlo/issues/1862))
- phlo-trino: repair bugs found by checking every refusal, and remove code that nothing calls ([#1917](https://github.com/phlohouse/phlo/issues/1917))

### Contributors
Thanks to our contributors for this release:
- @iamgp (2149 commits)

---
Full Changelog: https://github.com/phlohouse/phlo/compare/v0.20.0...v0.21.0

### Release notes

#### Added
- phlo: let a change hold several models. They are tried together on one private copy, put live together with each table built once, and undone together or one at a time with `phlo change undo --model` (ADR 0220)
- phlo: `phlo try run` takes several models, and `--change` tries all of a change without naming a model
- phlo-api: add routes to leave a model out of a change, put it back and delete it, and let a new model join a change that is open
- phlo-observatory: tick several suggested models and put them in one change. The ones that are not ticked are kept with it
- phlo-observatory: show a corrected line when a model names a column that does not exist and a similar one does
- phlo: `access_policies` entries with `tables` limit a user to allow-listed tables (`schema.table` or `schema.*`); every other table, including ones created later, is closed to that user (#1535)
- phlo-trino: enforces table allow-lists on the main server, keeping masks and row filters on the allowed tables
- phlo-observatory: the Access tab lists the allow-listed users who can and cannot read a table
- Added `scripts/refresh_slow_files.py` to refresh `SLOW_FILES` in `scripts/ci_shard.py` directly from JUnit XML CI timing reports.
- Added `scripts/check_slow_tests.py` to flag unmarked tests exceeding the duration budget in JUnit XML reports.
- Documented property/stateful oracle rules, shared-fake contract requirements, leak detection, and shard timing refresh in `docs/contributing/testing-gates.md`.
- Added two Hypothesis `RuleBasedStateMachine` suites exercising real in-process lifecycles against independent models: backup capture/prune/restore (`tests/backup/test_backup_lifecycle_machine.py`) and DBOS launch/run/cancel/load/delete store (`tests/operations/test_dbos_lifecycle_machine.py`).
- docs: 23 decision records for choices that never had one, among them the Iceberg, Nessie and Trino stack, Dagster, write-audit-publish, the decorators, `/api/v1` and the licence. Where no reason was written down at the time, the record says so
- repo: agent review, issue triage, `@phlo-agent` requests and weekly
  maintenance run in GitHub Actions with opencode (`agent-review.yml`,
  `agent-maintenance.yml`); skills in `.agents/skills/`, GitHub writes in
  `scripts/agent_github.py`
- phlo: `phlo query` runs a read-only query on any stack, and lists the tables it can read with `--tables`
- phlo-mcp: tools that list and compute the project's metrics, describe tables and run read-only queries
- phlo-api: one list of every action that a person can do in Observatory or with the phlo command, at `/api/v1/actions`, which a program can search and read
- phlo-api: programs ask for an action, or for several in order, at `/api/v1/action-requests`; a person approves or rejects it, and phlo does it with that person's permissions
- phlo-observatory: Agent requests shows what waits for a person, with what changes, Approve, Reject and Undo, and has what each agent may do without a person
- phlo: `phlo agents list` and `phlo agents set`, and `agents.actions` in `phlo.yaml`, say which actions run at once, wait for a person or never happen
- phlo-mcp: `find_actions`, `describe_action`, `read_with_action`, `do_action`, `do_plan`, `get_request` and `list_requests` cover all of that list
- phlo-mcp: `--read-only` and `PHLO_MCP_READ_ONLY` leave out the tools that ask for changes
- phlo-airflow: run a project's assets, checks and schedules on Apache Airflow 3.4 instead of Dagster (preview). Each asset becomes a DAG with its checks, cron schedule, retries, partitions and lineage; `watch=`, freshness alerts and retention get their own DAGs.
- phlo: `phlo init --orchestrator airflow` starts a project on Airflow (the stack's extra without Dagster, plus `airflow`).
- phlo: `phlo run` and `phlo status` come from the active orchestrator; on Airflow they start and await the selected DAG runs and print a failed run's cause.
- phlo-airflow: `cron` and `watch` keep running with WAP enabled. Each cron becomes a `phlo_wap_cron_<hash>` DAG and each watch DAG starts a WAP batch: the DAG prepares the launch, runs the assets' DAGs in order and records the runs, so each trigger publishes as one commit with `schedule:<name>` or `sensor:<name>` as its author. A repeated trigger never launches twice.
- phlo-airflow: `phlo run --wait` waits until a WAP batch is published and reports the commit hash, or exits non-zero with the reason.
- phlo-airflow: Write-Audit-Publish and `approve=` on Airflow. `phlo run` stages the selection on one staging ref, tasks verify the sealed launch before writing, and the `phlo_platform_wap` DAG publishes a batch once every run succeeded and its blocking checks passed (holding `approve=` assets for `phlo wap approve`); `phlo_platform_wap_cleanup` removes old staging refs.
- phlo, phlo-api, phlo-observatory: `ai_classify`, `ai_filter`, `ai_extract` and `ai_complete` in
  SQL have the project's language model read each text, on the Query page, in notebooks and in
  `phlo query`. phlo asks about each different text once and keeps the answer. A hosted model gets
  texts from rows only with `assistant.send_texts`, and `assistant.most_texts` limits one query
- phlo-dbt, phlo-transform: the same functions work in models that are saved as tables, and a run
  asks only about new texts
- phlo-transform: `phlo transform plan` says how many new texts the model would read
- phlo-dagster, phlo-airflow, phlo-dbos: runs in containers get `PHLO_ASSISTANT_KEY` and can reach a
  model on the computer that runs them
- phlo-observatory, phlo-api: in a chat with Flo, choose **Approve all actions** instead of
  **Ask for every action**. The chat then does what it would offer, sees how it went and goes on. It
  still waits for signatures, passwords and reviews. The choice holds for that chat,
  and a new one asks again.
- phlo-api: `POST /api/v1/assistant/asks` takes `approve_all`, and the decision about an agent request
  takes `ahead`, which marks it as approved before anybody saw it.
- phlo-api: rejecting an agent request that runs ends it after the step that it is at.
- observatory: Flo can have the whole page, with your earlier chats beside it. Choose **Open as a page** in the chat, press `G` and then `A`, or find it in the search box. The same chat goes on beside a page when you leave, and a reload or a bookmark brings it back
- phlo-api, phlo-observatory: Flo can offer everything that a person can do, also as
  a plan of several steps that is approved once. Its offers are agent requests, which also wait
  under **Agent requests** and follow what the project lets agents do.
- phlo-observatory: say no to an offer of the chat with **Dismiss**. With a reason, the chat offers
  something else.
- observatory: you can ask Flo to describe all your tables and columns. It drafts them together and marks the ones to check. Change or leave out any of them, then save the rest as one change
- phlo-observatory: let Flo look into a problem from the problem's own page. It
  says what is wrong and why, links to what that rests on, asks what only a person can
  know, and offers a fix that you can try on a private copy first.
- phlo-observatory: let Flo write a first version of an issue and of a solution,
  and add facts to a report. A report also shows whether someone reported the same
  table already.
- phlo-api: keep what a person, a program or an agent found out about a problem
  (`POST /api/v1/problems/{problem_id}/finding`), and list what changed in a table's
  code in the last week (`GET /api/v1/problems/changes`).
- phlo-api: `GET /api/v1/assistant/suggestions` lists what was suggested to you and what became of
  it, and `POST /api/v1/assistant/asks/{ask_id}/settle` says what you decided.
- observatory: Flo can take you to a page, such as a table, a model or a run, when you ask for that. After it made something, its answer has a button to it. The chat stays open, and a page where you typed something stays open too
- observatory: Flo reads the project's code and the folders that data comes from, so that it finds why a load failed and not only that it did. A new setting, `assistant.show_files`, turns this off
- observatory: the chat offers to change a file or a model, load tables for a range of days, or run a command. The page shows exactly what would happen, nothing happens until you press the button, and the chat then goes on from how it went. Commands and changes to files other than models work only at the lakehouse's own computer
- observatory: with `assistant.show_rows`, the chat can run a query that only reads, and sees up to 20 rows of it
- phlo-api: `/project-files` lists, reads and searches a project's files, for people who may change the project
- observatory: Flo can search the web and read pages, such as the documentation of an API, with OpenAI's or Claude's own search. Its answer links to the pages. Once it has seen rows, errors or logs, you approve each search. The new setting `assistant.search_web` turns this off
- phlo-api: an action request can say `wait`, so that a person decides also where the project lets agents do it
- phlo: a model provider can offer to search the web, with the capability `WebReader`
- observatory: Flo, the AI helper: a chat that looks things up in the lakehouse with the rights of the person who asks. It answers with a hosted model, OpenAI's or Anthropic's, that a project chooses with `assistant.chat_provider` in `phlo.yaml` or in Settings
- observatory: SQL from plain words on the Query page and in notebooks, and "Fix it" for a query that failed. The query engine checks the SQL before it shows, and nothing runs by itself. A small model on your own computer is enough for this and for the drafts, and works without the chat
- observatory: drafts of descriptions, models and metrics, and "Explain further" on a failed run. Models, metrics and fixes become changes that can be tried, reviewed and undone
- observatory: write what a table, a column or a metric is on its page. phlo keeps it in the project's files, also without a language model
- phlo: `descriptions/` says what tables and columns are, for tables that dbt does not make
- phlo: the `model_provider` capability, for packages that add another language model
- phlo-api: a record for administrators of every question to the language model, with the exact text that it was sent
- phlo-azure: Azure Storage (Data Lake Storage Gen2 or Blob Storage) as the project's object store (new package, `phlo[azure]`); `phlo init --object-store abfss://container@account.dfs.core.windows.net/prefix`
- phlo: `abfss://` object store locations; Trino and Nessie read an Azure container with the account's shared key
- phlo: `phlo backup create` checks free space at the target before stopping anything and refuses when the lakehouse does not fit (`--skip-space-check` starts anyway), and removes helper containers and unfinished sets an interrupted backup left behind.
- phlo: `phlo backup list --remote` says which project a backup is of when it is not of this one
- phlo: failed runs of `phlo migrate run` are listed by `phlo migrate status`
- phlo-observatory: a bar at the bottom of every page follows what you start, such as a table update, a load of older days, a backup or an upgrade, and says how it ended. Each upgrade, move, backup, restart and tool change also has a page with its steps, times, services and log
- phlo-observatory: stop a backup or an upgrade that has not changed anything yet, and try a failed change again, from the bar or its page
- phlo-api: `/api/v1/work` lists what people started and how far it is, `/api/v1/host-jobs/{id}/stop` stops a request, and requests to the host say their steps, services and downloads
- phlo: commands that a page runs note named steps with their times, and the last time says how long the next one takes
- phlo: `phlo migrate history save` and `load` carry loaded partitions and run evidence to another stack or orchestrator, so a moved project doesn't show loaded days as missing and load them a second time
- phlo-dagster, phlo-airflow: hand over and accept loaded partitions, at the time they really loaded and without starting a run
- phlo-catalog-plugin: people add glossary terms on the Catalogue page of
  Observatory and give them to tables. Before, only the API could.
- docs: "Fill a data catalogue" says what a catalogue is and what you use it
  for, with pictures of phlo-catalog
- phlo: `phlo storage use motherduck` moves the catalogue of a puddle or a pond
  to MotherDuck with the history of its tables, and `--back` brings it back.
  The files stay in your bucket and DuckDB still works on your machine.
  Observatory's Storage page does the same with **Use MotherDuck**
- phlo: `phlo connect` gives the recipes for a lakehouse whose catalogue is in
  MotherDuck, and `phlo storage show` says that it is there
- development: `make check-quick` runs linting, typing and the tests nearest to a
  change, for a first answer before pushing; for an Observatory change it also finds unused files
- Observatory: choose the graphs on Home yourself. Drag metrics onto it, put them in order, and
  change the title, the days and how each one is split up. Everyone in the project sees the same ones
- phlo: keep the graphs on Observatory's Home in `observatory/home.yml`, which
  `phlo semantic validate` checks
- phlo: `-h` works everywhere `--help` does, and `phlo help [COMMAND...]` prints the same help
- phlo: root help groups commands by job and never cuts a summary short with `...`
- phlo: every command takes `--json`, before or after the command. A command with a structured result prints it; any other returns what it printed as `data.output`, child processes included. Commands that stream or are interactive (`dev`, `monitor`, `mcp serve`) refuse it with `json_not_supported` before running
- phlo: with `--json`, nothing is written to stderr on success (what a command wrote there becomes `warnings`), and a failure is one error line on stderr with an empty stdout
- phlo: `--json` results for `alerts test|list|status`, `tables inspect`, `branch create|delete`, `lineage inspect|impact|status` and `duckdb tables`
- phlo: `--json` now gives its own structured result on about 90 more commands (secrets, services, config, env, test, authz, compliance, contracts, migrate, schema, lineage, branch merge, catalogue, transform, dbt, hasura, fivetran, sling, openmetadata, postgrest, clickhouse, clickstack, duckdb), where it used to return the printed text as `data.output`
- phlo: a command that prints a tool's output and then a result (`services start`, `dbt run`) is read as that result, with the tool's output reported as `warnings`
- phlo-clickhouse: a column that the asset's schema gains is added to its table
- phlo-otel: a run is one trace, with its steps, stages, loads, models and checks inside it, each as long as it really took. Before, each step was a trace of its own and every part of it lasted no time
- phlo-otel: a log line for each run and step that ended, with its rows and seconds, or its error
- phlo: `object_store:` block in `phlo.yaml` keeps tables in a bucket outside the stack and replaces MinIO everywhere; `phlo init --object-store URL --region R`; `phlo doctor` checks the bucket
- phlo-s3: Amazon S3 and S3-compatible services as the project's object store (new package, `phlo[s3]`)
- phlo connect: engine recipes (DuckDB, PyIceberg, Spark, Databricks, Snowflake) for tables in a Google Cloud Storage bucket or an Azure storage container; phlo-gcs and phlo-azure register their stores as connect endpoints
- phlo: `phlo connect` and the Connect page give steps for Power BI, Tableau, Metabase, DBeaver, JDBC and Python on a puddle and a pond, where they read the DuckLake with DuckDB
- phlo: a package can add a way to connect to a tool that phlo already knows, with `ClientRoute`
- phlo: an extra last chapter of the course keeps the shop's tables in Cloudflare R2 and
  MotherDuck, and queries them in a web browser
- phlo: `phlo try discard --all` deletes every try, which a move to MotherDuck needs
- phlo-dbos: run a lake on DBOS. `phlo init <name> --stack lake --orchestrator dbos`
  adds one service, `dbos-worker`, in place of Dagster's; `phlo run` and `phlo status` run in it
- phlo-dbos: Write-Audit-Publish, `approve=` holds and `phlo run --wait`. The process that
  runs the assets publishes them, so the command ends with the data published or says why it is not
- phlo-dbos: the Observatory shows DBOS runs, assets, schedules, partitions and checks, and can
  materialize, backfill, retry, cancel and pause schedules
- phlo-dbos: `phlo migrate history` carries the record of loaded days to and from DBOS
- phlo-api, phlo-observatory: a run that is still queued can be cancelled, on every orchestrator
- phlo-dbos: run a project's assets on this machine without Dagster, a server or Docker.
  `phlo init <name> --stack puddle` starts a DuckLake project whose `phlo run` runs
  assets side by side in its own process, checkpointed so that a killed run carries on with
  `phlo run --resume`. `phlo worker` runs cron schedules, watches, alerts and retention.
- phlo: `phlo doctor`, `phlo logs`, the project README and the next steps of `phlo init` no longer
  ask for services in a project whose orchestrator runs assets on this machine
- phlo-dbos: `phlo backfill --parallel 4` reads four days from the source at once and still writes them one at a time, oldest first
- phlo: a load can say that it reads its source before it writes (`RunSpec.fetches_first`), so that an orchestrator may read several days at once
- phlo-dbt: `phlo dbt adopt` moves an existing dbt project (Snowflake, BigQuery, Databricks, Postgres) into the lakehouse: copies it without credentials or build output, re-points sources and model configs at the lakehouse, ports its SQL to the lakehouse engine and lists what needs a hand rewrite
- phlo-dbt: `phlo dbt portability` checks a dbt project's SQL (or compiled SQL) against the lakehouse engine or any `--to` engines
- phlo: engine-neutral SQL portability check and safe rewrites (`phlo.sql_portability`); query engines may list their function names (`sql_function_names`), and DuckDB does
- phlo-dbt: dbt tests on sources run as checks of the asset that loads the
  source, or of a model that reads it when no single asset does. They did not
  run before.
- phlo: `@phlo.export(deliver_to=[...])` delivers each published set to named destinations in `phlo.yaml` (`exports.destinations`), with credentials from project secrets, chosen by URL through a new `export_destination` capability family (ADR 0119)
- phlo: `phlo exports destinations`, `phlo exports test` and `phlo exports deliver` check, probe and resend deliveries
- phlo-core-plugins: `file://`, S3-compatible `s3://` and `sftp://` export destinations (host key checked, files renamed into place, manifest last)
- phlo-postgres: `postgresql://` export destination that loads CSV and Parquet outputs into tables in one transaction
- phlo-clickhouse: `clickhouse://` export destination that loads CSV and Parquet outputs and swaps tables atomically
- phlo: add `phlo deploy VERSION`, which puts a git tag or commit of the project live. It loads the
  version in a separate copy first, lets running jobs finish while new ones wait, and returns to the
  old version if the new one does not load where it runs. `phlo deploy --back` returns to the version
  before and lists the tables written since, and `phlo deploy --status` shows what is live
- phlo: mark every run with the project's git version. `phlo logs`, `phlo logs --diff`, `phlo why` and
  the run evidence show it
- phlo: add the `CodeDeployOrchestrator` capability, so an orchestrator can hold its runs during a
  deploy without core knowing it. Dagster, DBOS and Airflow have it
- phlo: `phlo compliance export-evidence --without-signatures`, for a project where nobody signs
  approvals.
- docs: guides to watch the lakehouse in a terminal with `phlo monitor`, to use phlo in scripts, and to keep track of a problem as an incident
- docs: a page that says what each page of Observatory is for
- docs: data products in Observatory, a branch from an earlier commit, how much runs at once, and the optional parts that a plugin for tables, queries or runs can have
- docs: a guide to using phlo with coding agents
- phlo: `phlo init` projects get an `AGENTS.md` that points agents at the docs and CLI
- Guides on copying tables from another database, loading from Kafka, seeing what a table is built from, filling a data catalogue and keeping tables in ClickHouse
- Reference pages on SQL models and on the helper functions, and the settings of every service in the list of all settings
- phlo-dbt, phlo-ducklake: a successful dbt build on a DuckLake now expires the half-built snapshots it committed between the lakehouse's state before the build and its state after it (one per statement, so about one per model), and deletes the files only they referenced. Snapshots another writer committed during the build, any snapshot with a commit message, and the build's final state are kept; when two builds overlap, or a build fails, nothing is expired (builds are recorded in a `phlo_build_runs` table in the catalogue database). Failing to take the marker never fails the build. The store declares the new `BuildSnapshotStore` capability, so dbt names no store; `DBT_KEEP_BUILD_SNAPSHOTS=true` keeps every snapshot.
- phlo-ducklake: every table write (create, append, merge, overwrite, delete, rollback, import, retention delete) is committed with the asset, logical partition and run it belongs to (DuckLake `commit_extra_info`, author `phlo`), from the new `phlo.capabilities.write_scope` that the Dagster and Airflow adapters set for each asset run and run group. `list_snapshots` reports them, and the lakehouse's `main.snapshot_for_date(d[, table_name])` macro returns the newest snapshot written for a partition on or before `d`, so time travel (`AT (VERSION => ...)`) follows the logical date of backfilled data.
- phlo-dlt, phlo-sling, phlo-ducklake: `change_tracking` ingestion argument. A merge compares a content hash (`_phlo_row_hash`, every source column except the key, load metadata and `hash_exclude`) and writes only new or changed rows; a run with no changes commits nothing. `soft_delete` marks keys a full refetch no longer returns with `_phlo_deleted_at` (optionally scoped by parent columns), and `current_view` keeps a `<namespace>_current.<table>` view of live rows. Runs report `rows_inserted`, `rows_updated`, `rows_unchanged` and `rows_deleted`. Table stores declare it through `TableStoreSupport.merge_policies` and `ChangeMergeTableStore`; DuckLake supports all of it, and other stores refuse it before the source is read.
- phlo-ducklake: `DUCKLAKE_METADATA_SCHEMA` keeps DuckLake's own `ducklake_*` tables in their own schema of a Postgres (or DuckDB) catalogue, so a hosted Postgres such as Supabase does not serve them over its REST API. The ATTACH phlo runs, the dbt profile it generates and the `phlo connect` DuckDB recipe all pass it, and table history, partition and snapshot reads find the tables there.
- phlo-ducklake: keep the lakehouse's Parquet data in an S3-compatible bucket (AWS S3, Cloudflare R2, MinIO, RustFS, Tigris). `DUCKLAKE_DATA_PATH=s3://...` with `DUCKLAKE_S3_*` settings or the project's `S3_*` secrets; every DuckDB connection (writes, maintenance, the DuckDB engine, `setup_statements`) registers them as a temporary secret scoped to the data path. A project with an S3 `object_store` block keeps the lakehouse's data there by default. A bucket path without credentials is refused; the AWS credential chain is opt-in (`DUCKLAKE_S3_CREDENTIAL_CHAIN`). `phlo connect` recipes create the same secret (#1614)
- phlo-observatory: when you open a new Excel form, phlo marks the values and tables that it recognises. Each name appears on the sheet beside its value. The line above the sheet takes you to the names that you should check. Click a name to change it, or click a heading to rename the column or leave it out.
- phlo-observatory: beside the sheet, each column shows how it is read and its first value. Click a column to find it on the sheet.
- phlo-stencil: when you add a new edition of a form, each name moves to where its label is now.
- phlo-observatory: let a package bring built pages that use Observatory's own parts, add a tab to
  **Sources**, and say which page goes on with a new source.
- `@phlo.export(cron="0 6 * * *")` writes and delivers a set of files on a schedule. An export with the same schedule as the table it reads runs in the same run, after it
- `phlo init --template online-shop` starts the project of the [Learn course](https://phlohouse.com/docs/learn), with a week of a small shop's data in it
- phlo: `exports.tables` in `phlo.yaml` exports a table as CSV or Parquet, or copies it to a database, without Python
- phlo: `@phlo.export` takes `reads`, the tables that the function reads, and `metadata`
- phlo-transform: `phlo transform contract MODEL` writes a contract from the columns that the model has
- phlo-observatory: Notifications show loads that fail, one entry for each reason, with what they hold
  up and a link to what to check. A dot on the bell says that something is unread. An entry goes quiet
  once its tables load again.
- phlo-api: `/api/v1/notifications` lists failed loads of the last 7 days beside what happened to
  incidents. Each item has a `type` (`failed_load` or `incident`), `team` names the caller's teams, and
  `loads_known` is false when the runs could not be read.
- phlo-transform, phlo-dbt: a check that fails shows the first rows that it found, in the terminal, in `phlo why` and in Observatory
- phlo: `phlo backup create --leave-stopped` does not start the services again after the backup, for a change that needs them stopped
- development: add `make fast`, `make check-no-test`, and `make test-lf` targets for fast inner-loop checks
- Added `make test-leaks` to run `scripts/pytest_leaks.py` over the test suite or selected `TEST_PATHS`.
- phlo-observatory: Flo offers to add a tool or install Python packages when a job
  needs them. The card shows what the project gets, and Flo carries on afterwards
- phlo: `phlo packages install` takes several packages and any Python package. `--check`
  shows what would change, and `--restart` starts again what reads the packages
- observatory: the arrows beside **Ask Flo** in the menu open the chat as a whole page
- phlo, phlo-dagster, phlo-dbos, phlo-airflow: `phlo run --full-refresh`
  rebuilds the selected tables from scratch on every orchestrator, says which
  ones, and refuses assets that cannot do it
- phlo: the run tag `phlo/full_refresh_asset` can name several assets, separated
  by commas
- phlo-gcs: Google Cloud Storage as the project's object store (new package, `phlo[gcs]`); `phlo init --object-store gs://bucket/prefix`
- phlo: optional `{{role.key?}}` placeholders in service manifests, `ObjectStoreClients` and `ListableObjectStore` provider protocols, and fsspec filesystems on DuckDB engine attachments, so stores that do not speak S3 plug in without changes to Nessie, Trino, Iceberg, Delta or DuckDB
- phlo, phlo-duckdb, phlo-trino: `access_policies` can name `roles` and `except_roles`, and several of them can limit the same person (ADR 0185)
- phlo, phlo-api: hide columns and rows with SQL, such as `ALTER TABLE sales.customers ALTER COLUMN email SET MASK '***' EXCEPT ROLE finance`, and list what is hidden with `SHOW MASKS`, on the Query page, in notebooks and with `phlo authz sql`
- phlo-api, phlo-duckdb, phlo-trino: SQL in a notebook can save a data frame by its name, as in `CREATE TABLE scratch.scores AS SELECT * FROM scores`
- phlo-api: `SHOW SETTINGS` and `ALTER LAKEHOUSE SET timezone = 'Europe/London'` show and change the settings with SQL
- A Kafka consumer can use several columns as its unique key when the table store merges on them together. phlo-iceberg does. With another store, the consumer now says so before it loads anything.
- phlo: `phlo init` asks whether to turn on write-audit-publish when the
  project's catalogue declares branches, whichever package provides it; it stays
  off unless you say yes, and `--wap` or `--no-wap` answers in a script
- phlo: `phlo services add` and `phlo doctor` say when a project can turn on
  write-audit-publish and has not
- observatory: give a job a name and say what it does, with the pencil beside its name in Jobs and schedules. Every page then calls it that, also for past runs
- phlo: `descriptions/jobs/` keeps what the project's jobs are called and what they do
- phlo-api: `GET /api/v1/jobs` says each job's `name`, and `POST /api/v1/jobs/{job_id}/description` sets it. Agents can ask for the same change
- observatory: Flo sees every job and what starts it, and can suggest names and descriptions for all of them at once
- phlo-kafka: read from a broker outside the stack with `KAFKA_BOOTSTRAP_SERVERS`, over TLS
  and with a name and password (`PLAIN` or `SCRAM`) or a client certificate
- Added Hypothesis state machine tests that drive phlo's own code against a model: DuckLake
  tables under every schema policy, with migrations, rollback and time travel
  (`packages/phlo-ducklake/tests/test_table_history_machine.py`), DBOS launches that are stopped,
  cancelled and resumed (`packages/phlo-dbos/tests/test_launch_machine.py`), and
  Write-Audit-Publish with approvals, other writers and a catalogue whose answers get lost
  (`packages/phlo-dbos/tests/test_wap_machine.py`).
- ci: a nightly lived-in project lane (`scripts/lived_in_project.py`) installs
  phlo and every package from wheels, runs a hardened (`--secure`) stack as the
  host user, edits phlo.yaml, the dbt profile, the access policies and a
  generated file by hand, then re-runs `services init`, `add`, `remove`,
  `init --force` and `upgrade plan`. It fails if anything the user wrote is
  lost, any project path changes owner, a generated secret leaks into
  container configuration or logs, or the hardening is not really on
- phlo-stencil: a new package that loads Excel workbooks with a shared layout, such as forms, into typed tables. Add it with `phlo services add stencil`
- observatory: **Sources → Excel**. Choose a workbook, mark its values on the sheet, and get the tables. A workbook that does not fit shows its wrong cells in red
- phlo-files: a parser can fill typed tables of its own, which always match the files in the folder. `parsers={"*.xlsx": "stencil:lab_report"}` chooses how a parser reads
- phlo: `get_workbook_readers` lets a package read, draw and edit the layouts of workbooks
- phlo-api: `/api/v1/workbooks`
- phlo: an asset can name the tables it reads (`AssetSpec.reads`), and depends on every asset that declares it writes them. It works for any package that loads tables (ADR 0151).
- phlo-dbt: a model runs after the load that writes its source table. `phlo_asset_key` is only needed for a table that no phlo asset declares.
- phlo-transform: a model runs after the load that writes the table it reads. `[phlo_transform.sources]` is only needed for a table that no phlo asset declares.
- phlo-delta, phlo-clickhouse: runs record the state of the table they write, and a dropped table is recognised, as on Iceberg and DuckLake
- phlo-observatory: show a load of many days as one line in Runs, with how many days are done, the day it is on, about how long is left and which days failed
- phlo-observatory: stop a load of many days at once, try again only the days that failed, and copy the command that loads the rest of a stopped one
- phlo-observatory: show what is running now on Home, and how many runs are going beside Runs in the menu
- phlo-api: add `GET /api/v1/run-activity/backfills/{backfill_id}` and `POST /api/v1/run-activity/backfills/{backfill_id}/cancel`
- phlo: tag each run of a backfill with the load that it belongs to, on DBOS, Dagster and Airflow
- phlo-github: new package that makes GitHub issues from problems, and from what people ask for
- phlo-jira: new package that does the same in Jira
- phlo-observatory: "Create issue" on a problem, which then links to the issue. With a tracker connected, the page of a table also lets people ask for something new
- phlo-api: `/api/v1/issue-trackers`, `/api/v1/issues` and `/api/v1/problems/{problem_id}/issue`
- phlo: the capability `issue_tracker`, so that other packages can connect a tracker
- phlo-mcp: tools that explain a failed run, group failures by cause, and read environments, jobs, schedules, loads, checked runs, branches, incidents, table history and access, and SQL models
- phlo-ducklake: `phlo migrate schema` plans and applies changes to DuckLake
  tables, so also on a puddle and a pond. All changes of a plan are one snapshot
- phlo-clickhouse: `phlo migrate schema` works for ClickHouse tables
- phlo: `phlo migrate stack <name>` moves a project between the puddle, pond and lake stacks in one command, whichever orchestrator it runs on. It checks the SQL, copies every table and compares it, carries over which days are loaded, creates the views and starts the new stack. A failed move puts the project back, and `--undo` returns until the new stack has loaded something
- phlo-dbt, phlo-transform: create a project's views without running its tables
- observatory: name a table's owner wherever Observatory shows it: on the table's page, beside the list of tables, on Sources and in Query. Choose a team, type a name or choose yourself. phlo saves it in the project's files, in `descriptions/`. It shows at once, unless your project requires a review: then it waits for one
- phlo: a file in `descriptions/` can say who owns the table, as `owner`. It wins over the owner in the code, and `phlo governance` uses it too
- phlo-dagster: runs published through Write-Audit-Publish land on a Nessie commit that records who triggered them (`commitMeta.authors`: the signed-in user, the host user of `phlo run`, the schedule or sensor) and what ran (`commitMeta.properties`: run ID, job, asset selection, phlo and code version, approver). The target still moves by strict fast-forward, onto a merge commit whose content is exactly the audited source (#1571)
- phlo-nessie: `NessieResource.merge_branch(commit_meta=...)` records authors and properties; `published_source_hash` maps a publication commit back to its source
- phlo-api: signed branch merges record the person who merged, their signature, reviewer and incident on the merge commit
- Added `scripts/pytest_shuffle.py` (`--shuffle-files` / `--shuffle-seed`) to randomize test file execution order while preserving intra-file fixture ordering.
- Wired shuffled file order into the Nightly workspace suite and added a `nightly / process leak check` job running `scripts/pytest_leaks.py` over verified leak-free core and DuckLake suites.
- phlo-observatory: the Backups page makes, checks and restores a backup, sets a daily time, and sends copies to a bucket
- phlo-observatory: the Upgrades page looks for a newer phlo, shows what it would change, upgrades, and goes back
- phlo: `phlo backup status`, `phlo backup remote on|off`, `phlo backup schedule enable --keep-days` and `phlo restore --keep-current`
- phlo: `phlo upgrade status --json` holds the plan, the past upgrades and which of them can be undone
- phlo-api: `/api/v1/host-looks/{kind}` returns what the host last saw (ADR 0148)
- phlo-api, phlo-observatory: save a new check of a table in the project from
  Observatory, without a pull request, unless the project has its changes
  reviewed (`POST /api/v1/assets/{asset_id}/audits/{proposal_id}/save`)
- api: list the days that a run of a job can be for, with `GET /api/v1/jobs/{job_id}/partitions`
- observatory: run a cancelled run again
- observatory: say what to do about a new column in the source: add it to the schema, let the
  table evolve, or leave it out
- phlo-api, phlo-observatory: `DESCRIBE`, `SHOW TABLES`, `SHOW SCHEMAS`, `SHOW COLUMNS` and `EXPLAIN` work on the Query page, for
  the tables that you may see
- phlo-observatory: rename a saved query, or save a copy of it
- phlo-observatory: **Search or do** finds saved queries and notebooks, and says what it could not search
- phlo-observatory: the Query page keeps your SQL when you reload it, in that browser tab only and never the rows
- Observatory: Home shows the last 24 hours when you pick them, or when nothing
  needs anyone: the project's first metrics by day, what was loaded with its rows
  and checks, and the latest runs. A load with far fewer or far more rows than
  usual comes first.
- Observatory: Home suggests turning on alerts, making a first backup and
  describing tables, while a project lacks them. Alerts can be turned on from there.
- phlo-api: `GET /api/v1/semantic/by-day` gives the project's first metrics for each
  of the last 28 days. The answer is kept until a table behind them is loaded again.
- phlo-api: each load of a table says how many of its checks passed and failed, and
  tables can be listed by whether someone described them.
- Observatory: a new Home says what needs someone now, with each problem once, however many tables it stopped.
- Observatory: failed runs are grouped by what broke. Open a cause to see its tables, what it said and what to do, then run one table again, or all of them.
- Observatory: a run's log fills the page, opens at the error, can be searched, and follows the run while it is going.
- Observatory: a Logs page for every run and service together. It shows what is unusual and counts lines that say the same thing.
- Observatory: a Services page.
- phlo-api: `/api/v1/run-activity` and the routes under it, `/api/v1/runs/{run_id}/story` and `/api/v1/runs/{run_id}/lines`.
- Observatory: Home shows the memory, processor and disk of the lakehouse's
  computer, and of the containers' machine where that is another one. When memory
  or a disk runs short, Home lists it with what needs someone.
- phlo: a helper on the host does what Observatory asks for, from a fixed list and only for administrators; `phlo services start` starts it, `phlo helper` shows, starts and stops it, and `helper: false` in `phlo.yaml` keeps it off
- phlo-observatory: the Services page says what each service does, how long it is up and its memory, and restarts one
- phlo-observatory: turn alerts on or off and send a test from the page of a table made from files
- phlo-alerting: `phlo alerts on` sends a test, keeps the address with the project's secrets and applies it in one step; `phlo alerts off` takes it back
- phlo: `expect_within_hours` for a table made from files; its pages and alerts say when no new file came in time
- phlo-api: `/api/v1/host-jobs`, `/api/v1/host-services`, `/api/v1/alerts` and `/api/v1/file-tables/{table}/expectation`
- Observatory: a column of a table shows its smallest, average and largest value, how its values spread, and how it moved over the last days.
- Observatory: a row of a query's answer shows all of its values, the rows that share its most telling value, where its number sits among the others, and how its table is doing.
- phlo: the host helper keeps how each service did, and its memory and processor use, for each half hour of the last day.
- phlo-api: `GET /api/v1/tables` and `/api/v1/tables/about` give the last 24 loads of each table and how many rows each wrote, and `/api/v1/run-activity` the failures of each reason by hour.
- phlo-api: `GET /api/v1/run-activity/logs` gives the newest lines of a service that runs as a process, so Observatory on a puddle shows them.
- phlo-api: `GET /api/v1/run-activity/runs?subject=` gives the runs of exactly one table or job.
- phlo-observatory: the Models page lists every model by team with its SQL, columns, checks and what depends on it. You can change one, try it on a private copy, ask for a review, put it live and undo it
- phlo-observatory: "Make it a table" turns a query, or a SQL cell of a notebook, into a model
- phlo: `phlo change list|show|live|undo`, `phlo try run --change`, and an optional `changes: {review: required, commit: true}` in `phlo.yaml` (ADR 0147)
- phlo-api: `/api/v1/changes`, and a model's file at `/api/v1/transform/models/{model}/source`
- phlo-mcp: tools to list, read, write and try a change to a model, and to ask for a review
- phlo-transform: a query can become a phlo-transform model
- phlo-observatory: a page under Upgrades moves the lakehouse to a smaller or larger stack, shows first what would be different, and goes back
- phlo: `phlo migrate stacks` shows which stack a project is on and what moving to each of the others takes
- phlo-observatory: alerts can show in Observatory itself. "Here in Observatory" is the first choice
  when you turn alerts on, and needs no address. Broken checks, loads of an unusual size, missing
  files, failed backups and services that are down then show behind the bell, beside failed loads.
- phlo-observatory: get a notification of your browser when something new comes in, while Observatory
  is open in a tab. It is off until you tick it.
- phlo-observatory: Settings, Alerts says where alerts go, and lets you add, test or stop a place.
- phlo-alerting: `observatory` is a place for `alerts` in `phlo.yaml`, alone or beside addresses.
  `phlo alerts on --observatory` adds it, and `phlo alerts off` takes `--observatory` or `--address`
  to stop one of the two.
- phlo-api: `/api/v1/notifications` has items of the type `alert`, and `/api/v1/alerts` says whether
  alerts show in Observatory (`observatory`) and whether they go elsewhere (`away`).
- phlo: an `orchestrator_read_model` capability lets the Observatory read and drive any orchestrator; phlo-airflow implements it over Airflow's REST API, so assets, jobs, runs, schedules, partitions, check history, run logs, launch, backfill, retry, cancel and schedule on/off work on Airflow projects
- phlo-api: an `airflow` extra, selected automatically when the stack runs Airflow
- phlo-observatory: turn on terminals, and show a password or the passwords for a
  tool, with a button on the page while only the lakehouse's own computer can open
  Observatory. Elsewhere you still copy the command, and the Terminal page says why
- phlo-observatory: open pages beside each other, as many as the screen has room for. Hold `Alt` and click a link, press `\`, or drag a link to an edge
- phlo-observatory: resize, move and close open pages, show one of them alone, and find them again after a reload
- phlo-api: Flo can open several pages at once, at a tab and with filters, and knows which pages are open
- phlo-observatory: the Passwords and keys page shows what each password is for, how old it is and what reads it, and lets an admin swap, add, remove and encrypt them
- phlo-observatory: an invitation is a link, and the person who gets it joins on a page of its own
- phlo: `phlo secrets list --details` says what each secret is for, when it changed and what reads it
- phlo: `phlo secrets set` and `phlo secrets unset` take `--apply`, which restarts what reads the secret and puts the old value back when a service does not start
- phlo-api: `/api/v1/admin/roles` says who has each role in `roles.yaml`, which sign-in groups have it, and whether you can give roles to people
- phlo-observatory: the Query page lists every table by team with its columns, says what a column holds, and adds a query to a notebook
- phlo-observatory: beside a notebook stand the tables it reads, what Python holds, its schedule with the last runs, and its file
- observatory: drag the line beside the menu, Flo, a list, a side panel or the terminal to give it more or less room. Each page keeps its own sizes in your browser. Double-click a line for the usual size, or use the arrow keys on it
- phlo-observatory: every command that a page shows has a button that runs it on
  the lakehouse's computer and shows what it says, also with terminals off. The
  commands that an answer names next have the button too
- phlo-observatory: start phlo's helper from the page in a project without
  containers
- phlo: add `phlo upgrade packages`, which moves a project without containers to
  the newest packages with a backup first, and puts the old ones back on failure
- phlo: add `phlo storage clear`, which deletes what a removed tool left, or what
  no project on the computer uses
- phlo-observatory: the Settings page has the settings of `phlo.yaml` that people change most, says what restarts before it saves, and can go back
- phlo: `phlo settings list` and `phlo settings set`, which restarts only what needs it and puts the old settings back when a service does not start
- phlo: a package lists what people can choose about its service in a `settings` block of `service.yaml` (ADR 0150)
- phlo-dagster: `PHLO_DAGSTER_MAX_RUNS` sets how many runs go at once
- phlo: `api.second_factor` asks for a second sign-in step before the most careful changes
- phlo-observatory: stop and start a single service from the Services page, which first
  names the other services that need it. It never offers to stop what Observatory itself
  needs. A plugin's service says that Observatory's pages come through it with
  `carries_pages: true`.
- phlo-observatory: the Storage page shows what every table and everything else on the disk takes up, and tidies tables
- phlo: `phlo storage show` says what takes up space, and `phlo storage tidy` joins a table's small files and deletes its old versions
- phlo: a table store can say how large its tables are and join their small files (`TableSizeStore`, ADR 0152)
- phlo-iceberg, phlo-ducklake: say how large their tables are, and join small files
- phlo-observatory: **System health**, under Lakehouse, shows how much memory, processor and disk
  the lakehouse's computer has left, what uses it, and how it was over the last day. Where the
  containers run in a virtual machine, as on a Mac, that machine is shown as well. The menu says
  when little is left
- phlo: projects with `alerts:` get a message when memory or disk runs short, and again when there
  is enough. The new event is `computer_low`
- phlo-api: `GET /api/v1/host-health` gives the same numbers and says whether each is fine, getting
  short or as good as full
- phlo-observatory: the theme switch offers System beside Light and Dark. It
  follows the computer's or phone's own setting, also when that changes while
  Observatory is open, and is what Observatory starts with.
- Observatory: find a table among hundreds by its name, description or columns, by team, or by how it is doing. A misspelled name gets a suggestion.
- Observatory: keep your own lists of tables.
- Observatory: a Map that starts from one table and shows what it is built from, what uses it, and who notices first when it fails.
- Observatory: find a row in a table, and see its rows as a chart.
- Observatory: a value that an access policy hides says "Hidden", so that it does not look empty.
- phlo-api: `/api/v1/tables`, `/api/v1/tables/about`, `/api/v1/tables/map` and `/api/v1/table-lists`. `/api/v1/assets/{id}/preview` takes `find`.
- phlo: an access policy surface says whether Observatory reads through it (`in_observatory`).
- Observatory: turn a CSV file, or a sample, into a table. phlo works out the columns and asks only what it cannot tell. Then add checks, ask a question about the data, and choose when new files are loaded.
- Observatory: when a row is wrong, see that row, then correct the file, load the others, or drop the check.
- Observatory: undo takes a table made from files back and keeps the files.
- Observatory: a page that takes long to load says so.
- phlo-dlt: `merge_strategy="replace"` puts the rows of a load in place of all rows in the table, in one commit.
- phlo-api: `/api/v1/file-tables`.
- phlo: table stores can offer to remove a table (`TableRemovalStore`), and orchestrators to read the project again (`DefinitionsReloader`).
- phlo-observatory: a Terminal page gives administrators a shell on the lakehouse's computer, and can stay below other pages
- phlo: `terminal.enabled` in phlo.yaml lets Observatory open terminals; it is off, and no page can turn it on (ADR 0153)
- phlo-observatory: the Tools page lists the tools a lakehouse can have, shows what adding or removing one changes, and does it
- phlo: `phlo services tools` lists the tools in plain words, with how each one stands
- phlo: `phlo services add` and `phlo services remove` take `--check`, which says what would change and changes nothing
- phlo: a service describes itself as a tool with a `tool` block in its `service.yaml` (ADR 0149)
- phlo-api: `/api/v1/host-looks/{kind}` takes a `name`, to look at one thing
- phlo: keep everything about one topic in one folder, `domains/<name>/`, with `ingest`, `transform`, `checks`, `metrics`, `reports` and `exports` in it. What is in the folder belongs to that domain (ADR 0223)
- phlo: add `phlo migrate domains`, which moves an older project to these folders and names. It shows the changes, and makes them with `--write`. `phlo upgrade apply` does the same for a project older than 0.21, and `phlo upgrade rollback` undoes it
- phlo-observatory: put a heading for each domain in the lists of data products, reports and metrics too
- phlo: `phlo.cli.show`, which gives the commands of your own packages the same look as phlo's. The plugin API reference has an example
- phlo: another catalogue than Nessie can keep the branches of tables, and Observatory then has the same Branches page for it, with what that catalogue can do
- phlo: a package can bring a page to Observatory at an address and in a menu area of its choice, and add to the Branches page
- phlo-observatory: Checked first is a page of its own under Runs, in projects that check runs before they go live
- phlo: open Observatory and the tools of a puddle by name, such as `http://observatory.phlo.localhost`, with no setup; `names: false` in `phlo.yaml` turns it off, and `phlo services ports` lists the names
- phlo-observatory: open the web page of ClickStack, Superset, Dagster and every other tool from the menu and from search, in a new tab or beside a page, with its first step and its password at hand
- phlo: say in a service's `web_page` block where people open it, which `/api/v1/services` then answers with
- phlo-alerting: `phlo alerts places` lists where alerts can go and what each place needs, and
  `phlo alerts on --place NAME` asks for it. PagerDuty is now a place to pick in Observatory too.
- phlo: a package's alert destination can say what people fill in (`AlertPlaceToPick`). It is then
  in Observatory's Settings beside email, Slack and the others.
- phlo: a table store names the services that can keep its catalogue (`catalogue_services`).
  `phlo storage use` and the Storage page offer those, and nothing when there are none.
- phlo-pgweb: `PGWEB_READ_ONLY: "true"` makes pgweb sign in to PostgreSQL as a role that may
  read every table and change none
- phlo: add `phlo connect` and the Observatory Connect page: values, steps and snippets for Power BI, Tableau, Looker, Metabase, DBeaver, JDBC, Python, DuckDB, PyIceberg, Spark, Databricks and Snowflake, from `connect_endpoint` and `connect_client` capabilities
- phlo-trino: add an opt-in read-only `phlo-reader` query identity (`phlo connect --reader on`)
- phlo-nessie: add an opt-in read-only Iceberg REST catalogue for engines outside the stack (`phlo connect --catalog on`)
- phlo-s3: offer the project's bucket to engines outside the stack; Snowflake reaches an AWS bucket through an IAM role
- phlo: add `phlo monitor`, a live terminal view of the lakehouse: services with CPU, memory, network and disk, assets and their freshness, pipelines with their runs and schedules, and the run journal, with events as they happen. Restart a service, materialize an asset, launch a pipeline, pause or resume its schedule, and cancel or retry a run, each after a confirmation that says what will happen. The screen ships for Linux, macOS and Windows in the new phlo-monitor package.
- phlo: install phlo as one program with `curl -fsSL https://phlohouse.com/install | bash`, on Linux
  (x86-64) and Macs with Apple silicon. It needs no Python, uv or Docker. `phlo self update` gets the
  next version, and a single file with everything inside is there for machines without internet
- phlo-transform runs emit `transform.start`/`transform.end` (with built relations) and `lineage.edges` events, like dbt, and contribute `phlo-transform.transform` run evidence
- Packages can name state they keep inside the project with a `phlo.project_state` entry point; `phlo services init` records it as the `phlo.backup.state` label and `phlo backup` keeps it
- The Observatory pipeline wizard offers a phlo-transform model as a transform stage; wizard contributions can supply their own `scaffold`
- phlo-transform: full refresh of any transform asset (the `phlo/full_refresh_asset` run tag, `phlo transform run --full-refresh`) rebuilds the model from scratch instead of being refused
- phlo-transform: `@incremental partition=<column>` models with one date column are daily-partitioned assets whose runs rebuild only that day (`--partition-key`)
- phlo-transform: models build into ClickHouse when it is the project's query engine; ClickHouse now describes its session (`SessionQueryEngine`)
- phlo: `EngineSession.options` carries a dialect's other connection settings by name, so a tool opens any engine without knowing it
- phlo-observatory: Home lists everything that needs someone: loads that failed, checks that fail without stopping a load, late tables and what people reported. Each has a page with who is on it, notes, and what to do
- phlo-observatory: anyone who can read a table can report a problem with it, from the page of the table. Others see there that somebody did
- phlo-observatory: "Check it again" runs a failing check without a load, and "Pause what's built from it" pauses the schedules that build from a wrong table until the problem is over
- phlo-observatory: the history of a table lists the problems it had, how long each took and who solved it
- phlo-api: `/api/v1/problems` lists problems, takes one, adds a note, pauses schedules, and reports and closes one
- phlo-mcp: `list_problems` and `get_problem`
- phlo: the alert `problem_reported`, for when somebody reports a problem with a table
- phlo: `timezone` in `phlo.yaml` is when a day of data starts and whose clock schedules go by, on every orchestrator (ADR 0155). `phlo settings set timezone=Europe/London` and Observatory's Settings page change it
- phlo: publish a table, or a data product with all of its tables, in one step with `phlo products publish`. It shows what each table has and lacks, and publishes none when one lacks something. `--dry-run` only shows it
- phlo-api: add routes that say what a data product still needs and that publish it in one step. Flo and other agents can ask for it, and a person approves
- phlo-observatory: publish a data product from its page
- phlo: `to: postgres` under `exports.tables` copies a table to the project's own PostgreSQL, which PostgREST and Hasura read. It needs no address, password or Trino, so it works on a puddle, a pond and a lake. Hidden columns and rows are left out of the copy
- phlo-postgres: `ledger_schema` for `postgresql://` export destinations keeps phlo's own table of deliveries apart from the exported tables
- phlo: `phlo services boot enable` starts a project's services when the machine starts, without administrator rights (ADR 0183)
- phlo: `phlo backup` and `phlo restore` work on a project without containers, with the same schedule, bucket and checks (ADR 0183)
- phlo-observatory: the Backups page works on a project without containers
- phlo: `PHLO_PII_HASH_KEY` is made by the first load that needs it on a project without containers
- phlo: `phlo services add observatory` gives a puddle its Observatory without Docker. The web server, the
  API, PostgreSQL and the worker run as processes on this machine, and `phlo services` starts, stops and
  shows them. New puddles are set up for it; in an older one, set `infrastructure.container_backend: none`
  in `phlo.yaml` first
- phlo: `infrastructure.container_backend: none` runs a project's services as processes. A package takes
  part through the `dev` section of its service manifest
- phlo-postgres: the `native` extra brings the PostgreSQL server as a Python package
- phlo-observatory: the published package carries the built web server, and the `native` extra brings Node.js
- phlo-api: `PHLO_API_DB_URL` names the database for the API's own records when run evidence is kept elsewhere
- phlo: `phlo host add fly` gives a project without containers a small machine
  at Fly.io that sleeps when nothing runs and wakes for each scheduled load and
  backup. `phlo deploy` then puts versions live there. `phlo host open` opens
  its Observatory on your own computer, and no part of it is on the internet.
  `phlo host` also has `run`, `status`, `secrets`, `bring-tables`, `resize` and
  `remove`
- phlo: other providers can be added with the `project_host` capability, and
  other orchestrators with `SleepingOrchestrator`
- phlo-core-plugins: the Fly.io provider
- phlo-dbos: says when its next run is due, so that a machine can sleep until then
- phlo-transform: `phlo try` matches a phlo-transform model's rows on its `@key`, or the `key` of an
  incremental model, without `--key`
- phlo: a new stack, `pond`, for a small team sharing one machine: DuckLake with its catalogue in the
  stack's PostgreSQL and its files in SeaweedFS, queried by DuckDB and run by DBOS
  (`phlo init <name> --stack pond`)
- phlo-ducklake: `DUCKLAKE_CATALOG: postgres` keeps the catalogue in the project's own PostgreSQL,
  with nothing else to set
- phlo-transform: the engine is downloaded for Linux, macOS and Windows on first use, so a project
  without Docker needs no Rust and no 15 to 20 minute build
- phlo: a puddle can add a tool that only runs in a container, such as notebooks. Only that tool needs Docker
  or Podman, and everything else keeps running without. `phlo services`, backups, restores, new passwords,
  storage and the monitor include it (ADR 0188)
- phlo: a tool says with `no_use_without_containers` in its `tool` block why it does not work on a puddle, and
  `phlo services tools` and the Tools page show it
- phlo: a service that runs as a process says with `dev.for_containers` how a tool in a container reaches it
- phlo: support Python 3.14 (tested nightly with 3.13 next to the 3.12 PR lane)
- phlo: `query_auth.users` in `phlo.yaml` adds query users that are not services (people, BI tools, downstream consumers), each with `read` or `write` access and its own generated password secret (`QUERY_USER_<USER>_PASSWORD` unless named). They sign in like service identities, the engine declares their passwords so `phlo services init` and `phlo services start` generate them, and `phlo secrets rotate` rotates them (#1534).
- phlo-dlt: `rejected_rows=` on `@phlo.ingest.dlt` loads the good rows of a batch and keeps the bad ones in `<table>_rejected`, each with the rules it broke
- phlo-delta, phlo-clickhouse: tables can be created from an Arrow schema
- repo: add a dev container (`.devcontainer/`) with Python, uv, Node.js and
  Docker; local check evidence now goes in the ignored `.artifacts/` folder
- phlo-reports: a new package for reports: pages of text, charts and tables, written as Markdown and SQL in `reports/`. Add it with `phlo services add reports`. phlo rebuilds a report after its tables load
- phlo: `reports/<name>.yml` says who may open or change a report, when it is built, and where it is sent. Until the author shares a report, only the author and administrators can open it
- phlo: `get_report_renderers` lets a package draw reports in its own format
- observatory: a Reports page, to read, write, preview and share reports, and to download one as a PDF. **Make a report** below a query's answer starts one
- phlo-api: `/api/v1/reports`. Agents can read what a report says, and ask a person to let them save, build or delete one
- `phlo restore <backup> --table raw.orders` brings back one table from a backup while everything keeps running, in its place or under another name with `--as`. `phlo backup tables <backup>` lists the tables a backup has. Observatory's Backups page can do it too.
- `phlo migrate tables` also moves tables to and from Delta and ClickHouse.
- phlo: `phlo wap settle RUN_ID --live` or `--not-live` says how a
  held run ended when phlo cannot tell (`merge_outcome_unknown`,
  `independent_gold_review_required`). The next promotion check finishes the
  run, or publishes it again through its checks and approval
- phlo-dbos: `phlo status` shows how fresh each table is, and has `--stale`
- phlo-dbos, phlo-airflow: the first number of `freshness_hours` sends a
  warning, as it does on Dagster
- phlo: an orchestrator can tell which runs were killed (`InterruptedRuns`)
- phlo-observatory: save a query for yourself, or for everyone in the workspace. **Your queries** and
  **Workspace queries** are listed below the tables. The **...** menu shares a query of yours, and takes
  it back.
- phlo-api: `/api/v1/queries/saved` keeps a `scope` (`user` or `workspace`) and an `owner` with each
  query, and says whether you can share.
- phlo-transform: `[phlo_transform.schedules]` in `phlo.toml` rebuilds SQL models on a
  schedule, by name or pattern
- phlo-dbt: `meta: {phlo: {cron: "0 6 * * *"}}` rebuilds a dbt model on a schedule
- phlo: `schedules.cron` in `phlo.yaml` runs every load, model and export that has no `cron` of its own, each after what it reads. `cron="never"` keeps an asset out (ADR 0159)
- phlo: a scheduled run also loads the days that were missed, up to `schedules.catch_up_days` back (7), on Dagster, Airflow and DBOS
- phlo: a table with a schedule counts as late when it was not loaded `schedules.late_after_hours` after its time (2), and raises an alert. `freshness_hours` is no longer needed for that
- phlo: `schedules.tidy` tidies every table on a schedule, and `schedules.heartbeat` requests a web address every 5 minutes while schedules run, so that an outside service notices when they stop
- phlo-dbos, phlo-airflow: `phlo backfill`, which only Dagster had
- phlo-seaweedfs (preview, opt-in): SeaweedFS as the stack's object store, in place of MinIO or RustFS. `weed mini` serves the `lake` bucket over signed S3 with a generated secret; only the S3 port is published. `phlo services start --native` runs the same server as a `weed` process on the host, with no container, its data in `.phlo/seaweedfs` and every port on 127.0.0.1. Uploads that a killed writer left unfinished are cleared after a day
- phlo-ducklake: a project that enables an in-stack object store (`services.enabled: [seaweedfs]`, `[rustfs]` or `[minio]`) keeps its DuckLake data there with no `DUCKLAKE_*` settings: the bucket, address and keys come from the store. A lake whose files are already on disk is refused with the two ways to settle it, instead of looking for them in the bucket
- phlo: `phlo services init --secure` turns on the hardened set in one go: internal TLS, query sign-in, and the `phlo.yaml` settings each installed service declares in a new `hardening:` block (MinIO encryption at rest, the Trino query audit log). Settings the project already has are kept. Off by default (#1536).
- observatory: set when a table counts as late wherever Observatory says whether it is up to date. phlo saves the hours in the project's files, in `descriptions/`, and they count at once in Observatory, `phlo status` and alerts, unless your project requires a review
- observatory: where a page says that nobody has said what a table or column is, a button lets you say it. The same goes for what happened in an incident, and the owner of an incident, of a dataset and of a job that updates one table. The Columns tab always shows its pencil where a description is missing
- observatory: add a draft metric to the project from the Metrics page
- phlo: a file in `descriptions/` can say after how many hours the table is late, as `freshness_hours`. It wins over the code, the settings and incident policies
- phlo: `phlo assistant use here` sets up Flo with a model on your own computer. It finds the Ollama that you have or runs its own, downloads the model that suits your query engine, makes it read enough at a time, asks it something and only then fills in the settings. `phlo assistant use openai` and `phlo assistant chat openai` (or `anthropic`) do the same with a company's model, and `phlo assistant show` and `off` show it and turn it off
- phlo-observatory: one guided setup for Flo, from choosing a model to the open chat. Home, search, Settings and Passwords and keys lead to it. You paste a key once and choose from the models that it opens
- phlo-core-plugins: Ollama as a service, for `phlo assistant use here`
- phlo: a package can add a `model_server`, and a service can say `dev.not_in_containers_on` to stay a process on a Mac
- phlo: `phlo share on` also works for a project on a machine from `phlo host add`. It installs Tailscale on
  that machine, shows a link for adding the machine to your network, and gives its Observatory an address there.
  The machine stays awake while somebody uses it.
- phlo: `host.awake` in `phlo.yaml` sets the hours in which the machine of a hosted project stays awake for
  the people it is shared with.
- phlo: `phlo deploy --replace-roles` uses the version's files in `access/`, even where the project's own
  were changed since.
- phlo: a package's private network can also be installed on such a machine, using `InstallsItself`.
- phlo: `phlo share on` gives the Observatory of a project without containers a private HTTPS address in
  your Tailscale network, and signs people in by their Tailscale name. `access/roles.yaml` says what each
  person may do, and anyone without a role gets no access. `phlo share status` shows who has access and
  `phlo share off` closes the address. It is off until you turn it on.
- phlo: packages can add other private networks with `get_private_networks`.
- phlo-observatory: Observatory's components, theme and app frame can be used in other apps, as the
  npm package `@phlohouse/ui`. An app sets its own main colour with `--primary`, and links, focus and
  what is picked follow it. Observatory itself looks and works the same. The package is
  AGPL-3.0-or-later, like phlo.
- phlo-kafka: a consumer takes `cron`, `freshness_hours`, `max_runtime_seconds`,
  `max_retries` and `retry_delay_seconds`
- phlo-lineage: `phlo lineage export` writes one asset with everything before and after it, and refuses a name that it does not know
- observatory: show memory and Restart on the Services page for services that run as
  processes, not only for containers
- observatory: say "Dropped" in the list of tables beside a table that was dropped
  in the last 30 days
- phlo-snowflake: new preview package that makes a Snowflake account the project's query engine through the Snowflake SQL API, with a programmatic access token or key-pair authentication; phlo-transform builds models in it (`phlo[snowflake]`)
- phlo: let `phlo.yaml` and `phlo.toml` include other files. Commands and
  Observatory change a setting in the file that has it
- phlo: read `access_policies` from every file in `access/tables/`
- phlo-transform: read contracts from every file in `contracts/`
- phlo-observatory, phlo-api: the Query page and SQL cells in notebooks can change tables, when your role lets you; afterwards the table's checks run, and you can go back to the version before or make the table a model (ADR 0158)
- phlo, phlo-duckdb, phlo-trino: query engines declare the `sql_write` capability to take changes; DuckDB and Trino do
- phlo-observatory, phlo-api: SQL for access, such as `CREATE ROLE`, `GRANT SELECT ON SCHEMA gold TO ROLE finance`, `GRANT ROLE finance TO USER carla` and `SHOW GRANTS`, on the Query page and in notebooks
- phlo: `phlo authz sql` runs the same statements from a terminal
- phlo-observatory: People and access adds people, makes roles and chooses their tables, and shows the SQL for each
- phlo: a service definition can say `internal: true`
- `phlo secrets key` shows this machine's public age key, and makes one if it has none, so that somebody can let the machine read a project's secrets
- phlo: viewers, analysts, developers and operators start with rules that let them do their work; run `phlo services init --force` in an existing project (ADR 0154)
- phlo: `phlo storage use r2`, `s3` and `here` move the files of a puddle's or
  pond's tables to a bucket, or back into the project. They try the bucket and
  its keys first, and put everything back when a step fails. Observatory's
  Storage page does the same with **Move the files**
- phlo: `phlo storage show` says where the files of the tables are
- phlo-ducklake: a lakehouse on disk moves into the project's own object store with
  `phlo storage use here`
- phlo: find columns that look like personal data, by their names and some of
  their values, and get the SQL that hides each: `SHOW PERSONAL DATA` and
  `phlo authz personal-data`. Nothing is hidden until someone runs it
- phlo: say that a column is not personal data with `ALTER TABLE ... ALTER
  COLUMN ... SET NOT PERSONAL DATA`, or in `not_personal_data` beside the
  table's rules
- phlo-api: `GET /api/v1/admin/personal-data` and
  `POST /api/v1/admin/personal-data/looks`
- phlo-observatory: the page Personal data, and suggestions on the tab "Who can
  see it" of each table
- phlo-superset: works on a puddle and a pond, where it reads tables through phlo's API, with access
  policies and metrics
- phlo-api: `POST /api/v1/queries/rows` runs a read-only query and answers with its rows
- phlo-api: a tool of the stack can sign in with a token that reads tables and nothing else
- phlo: a service can ask for the role `sql_endpoint`, which the provider for the project's query
  engine fills
- phlo-nessie: `phlo branch create NAME --from BRANCH@COMMIT` starts a branch from an earlier commit, so you can read a table as it was. The start of the commit hash is enough.
- phlo: catalogues that keep their own table history can offer it with the `CatalogTableVersions` capability, and table stores with `TableHistoryStore`.
- phlo: work out which domain each table is about, such as Shop or Diabetes, from its group, its folder or the tables it is built from (ADR 0222)
- phlo: add `phlo assets domain` to say which domain assets are in, and show and filter domains in `phlo assets list`
- phlo-observatory: change a table's domain on its page
- phlo: a table store offers `phlo tables` by implementing `TableInventory`
- Observatory's Tools page and `phlo services add` say what you will see once a tool is in, and what to do before it is of use. If that is one command, the page can run it.
- phlo: `phlo services tools`, `add` and `remove` cover tools that are only a package: Airbyte, Fivetran, Files, Sling, Snowflake, BigQuery, Databricks, OpenTelemetry and the MCP server (ADR 0197)
- phlo-observatory: the Tools page lists those tools, adds and removes them, and links to the guide for each
- phlo-transform: `-- @warn` at the top of a test makes the rows that it finds a
  warning. The run passes, the models after it are built, and the check shows
  the warning
- `phlo run` on DBOS prints a check that ran with its asset, failed, and
  does not block
- transforms: `phlo migrate stack`, `phlo migrate stacks` and `phlo dbt portability` look up the
  column types of your tables, and list SQL that means something else on Trino because of them: adding
  days to a date as `date + 1`, comparing a date or a number with text, rounding halves, and numbers
  and times written as text.
- metrics: a day, week, month, quarter or year of a time with a time zone starts at midnight in the
  project's `timezone`, on DuckDB, Trino and ClickHouse alike. It was midnight UTC, or in the
  column's own zone on ClickHouse.
- metrics: a query stops with an explanation when a joined table has several rows with the same key,
  because rows would be counted more than once.
- Opt-in sign-in to Trino through the stack's identity provider:
  `query_auth.identity_provider` in phlo.yaml lets people use the Trino web UI
  and CLI with OAuth 2.0 and lets tools send the provider's tokens (JWT).
  Access is granted to the people listed under `identity_provider.people`;
  service identities and `query_auth.users` keep their passwords. Off by
  default.
- phlo: add `phlo try run MODEL`, which builds a changed model and everything downstream on a
  private copy of the lakehouse and shows the rows and columns that differ from the live tables.
  `phlo try list`, `inspect` and `discard` manage the tries, which are kept for 7 days
- phlo: add the `LakeCopyStore`, `RelationColumnsEngine` and `PrivateRunOrchestrator` capabilities,
  the `phlo/private_run` asset tag, and `private_runs` on `HookRegistration`, so a table store, query
  engine, orchestrator or transform package can take part in a try without core knowing it
- phlo-ducklake: make private copies of the lakehouse, with a SQLite or Postgres catalogue. Clean-up keeps
  the data files an open copy reads
- phlo: `phlo try` works on a puddle and a pond as `phlo init` creates them: with models in
  phlo-transform, and with runs on DBOS
- phlo-dbos: run assets on a private copy of the lakehouse. Such a run leaves no trace in the run history
  and sends no alerts
- phlo-transform: build on a private copy of the lakehouse, with a copy of the engine's state
- phlo: turn an asset off with `phlo assets off dlt_orders`, and on again with `phlo assets on dlt_orders`. `phlo assets list` shows what is off. Schedules, watches, backfills and selections such as `dlt_customers+` leave it out, running it by name is refused, and nobody is told that it is late. Its data stays readable, and what is built from it goes on with the last data. It works the same on DBOS, Dagster and Airflow, and is saved in the project's files, in `descriptions/`
- observatory: turn a table, a file that is sent out or a whole job off and on, on its page. Jobs and schedules lists what is turned off
- phlo-api: `POST /api/v1/turned-off` turns assets or a job off and on
- phlo: bring back a table after a `DROP`, with its rows, whatever dropped it. `phlo storage dropped` lists them and `phlo storage undrop` brings one back
- phlo-api: `UNDROP TABLE` in the SQL of the Query page and notebooks, and `/api/v1/dropped-tables`
- observatory: **Bring the table back** under a `DROP`, and a list of dropped tables on the Tables page
- phlo-mcp: `list_dropped_tables` and `undrop_table`
- phlo: the `DroppedTableStore` and `CatalogDroppedTables` capabilities, which Iceberg with Nessie, DuckLake and ClickHouse have
- phlo: alerts tell you when a load has far more or fewer rows than the table
  usually gets (`load_unusual`). phlo learns the usual size by itself, so there
  are no limits to set. `alerts.ignore_unusual_loads` leaves tables out
- phlo: Flo can look into new problems by itself. `phlo upkeep set look-into`
  or the Upkeep page turns this on. It looks once at each problem, sees no
  rows and changes nothing
- phlo: phlo can make an issue in GitHub or Jira about a problem that nobody
  took, and close that issue when the problem is over. Turn this on with
  `phlo upkeep set make-issues` and `phlo upkeep set close-issues`
- phlo-observatory: the Upkeep page shows what phlo does about problems, and
  turns it on and off
- phlo-github, phlo-jira: phlo can close an issue and say why
- phlo: `phlo storage tidy --all` tidies every table
- phlo: a new alert, `upkeep_failed`, is sent when tidying tables or deleting
  old data did not work
- phlo-observatory: the Upkeep page now also shows tidying and deleting old
  data
- phlo: a timetable for phlo's own jobs, apart from your runs. `phlo upkeep`
  lists them, changes their times and runs one now
- phlo: phlo looks for a newer version of itself once a day while its helper
  runs, and says so. It installs nothing. `upkeep: {updates: never}` turns it off, and
  `phlo upgrade check` checks right away
- phlo-observatory: an Upkeep page under Lakehouse shows when each of phlo's
  own jobs runs and how the last run went. You can run a job now or turn it
  off there. Home and the menu say when there is a newer phlo or a job did not
  work
- phlo-api: `GET /api/v1/upkeep` returns the same information
- cli: after `uv tool install "phlo[puddle]"`, `phlo` in a project runs the project's own phlo,
  and installs the project's packages first if they are missing. You no longer need `uv run` or an
  activated `.venv`
- phlo-dagster: with WAP enabled, `phlo run --select` and the new `phlo backfill --select` launch a whole asset selection (groups, tags, `+asset`, lists) as one Dagster run on one `pipeline-run-*` branch, published as one commit. The selection is resolved against the launching Dagster endpoint before the branch is created and sealed in the launch manifest; workers and promotion refuse a run whose assets differ.
- Nightly WAP matrix (`.github/workflows/wap-matrix.yml`, `scripts/benchmarks/wap_matrix.py`): every Write-Audit-Publish path (manual, mixed dlt/dbt/seed/export selections, incremental dbt, failing checks, retries, approval, overlapping runs, cron, watch, backfill) on a fresh lakehouse, on Dagster, Airflow and Dagster with TLS.
- phlo-dagster: `phlo run --wait [--timeout SECONDS]` under WAP returns only once the run is published, blocked or failed, exits zero only when it was published, and reports the publication commit hash (or the failure reason code, such as `asset_checks_failed` or `approval_required`) in its output and `--json`. `phlo backfill --timeout` bounds each partition's wait.
- `phlo wap discard RUN_ID` deletes an ended, unpublished WAP run's staging branch and query catalogue on the promotion sensor's next tick, instead of waiting for retention.
- phlo-dagster: `cron` and `watch` keep running with WAP enabled. Each cron (per partitioning) becomes a `phlo_wap_cron_<hash>` schedule and each watch sensor launches through WAP: the trigger prepares and submits the WAP launch itself, runs the assets as one WAP run and records `schedule:<name>` or `sensor:<name>` as the publication's author. A retried tick or repeated change never launches twice.
- Added Hypothesis `RuleBasedStateMachine` suite for the durable WAP launch and promotion report lifecycle (`tests/operations/test_wap_lifecycle_machine.py`).
- Added `phlo.backup.prune.plan` to `[tool.mutmut]` and `.github/workflows/mutation.yml` with 89/89 (100%) mutants killed and zero exceptions.
- phlo: `connections:` in `phlo.yaml` names warehouses and other outside databases once, with credentials from project secrets; `phlo connections list` checks them and `phlo connections test` connects (ADR 0134)
- phlo-snowflake: Snowflake as a `connections:` type, signed in with a programmatic access token, a key pair or a password
- phlo-bigquery: new package; BigQuery as a `connections:` type, signed in with a service account key or, when asked, the environment's Google credentials
- phlo-databricks: new package; a Databricks SQL warehouse as a `connections:` type, signed in with a personal access token or a service principal
- phlo-sling: `source_conn`, `target_conn` and `phlo sling run` take a `connections:` name; `connection://<name>/<schema>` export destinations load outputs into warehouse tables
- phlo-testing: warehouse emulators (fakesnow, goccy's BigQuery emulator, a DuckDB-backed Databricks SQL warehouse) served under the vendors' host names, and a shared live round trip
- phlo-observatory: the Upgrades page shows what is new in phlo before an upgrade: its release notes since the installed version, for the tools that the project has
- phlo: `phlo upgrade plan` shows the same release notes, and works in a project without containers, where it lists the newer packages
- phlo: `phlo upgrade packages` takes the token of a plan, and then installs exactly the packages that the plan showed
- phlo-observatory, phlo-api: work in one of your roles with `USE ROLE sales` on the Query page and in notebooks, or with the role pickers of Observatory and of each notebook; the API takes the role as the `X-Phlo-Role` header
- phlo-api: `POST /api/v1/workbooks/{name}/leave-out` loads without the workbooks that do not fit. They wait in `inbox/left-out` until a corrected one is added, or the layout is changed so that they fit.
- phlo-observatory: when some Excel workbooks do not fit, their page offers to load the ones that do, and keeps showing which are not in the tables.

#### Changed
- phlo-observatory: the page of a change lists its models and what each one does, shows what goes live before it does, and afterwards the time of each step and what is worth doing next
- phlo-pandera: `accepted_values` lets empty values pass, like dbt's test and
  the other rules; `not_null` is the rule for those. `accepted_values_check`
  has no `include_nulls` any more
- phlo-duckdb: refuses table allow-lists, since DuckDB has no users to limit
- docs: seven decision records whose reason was never written down now explain why the choice makes sense, and say that this was worked out later. They cover Dagster, dlt, Pandera, Marquez and DataHub, write-audit-publish being off by default, the AGPL and Docker Compose
- docs: 17 older decision records say what has changed since they were written
- phlo: a rejected query names the kind of error the engine gave
- phlo-api: in the steps of `/api/v1/action-requests`, `secrets` is now a list of fields, each with a name, a label, a kind, whether it is required and help. It was a list of names, and `optional` is gone
- phlo-airbyte: phlo no longer runs Airbyte. Airbyte runs only on Kubernetes, so
  the Airbyte containers `phlo services add airbyte` added never ran a sync (ADR
  0129). Connections now sync in an Airbyte you run with `abctl` (or Helm) or in
  Airbyte Cloud, through Airbyte's public API: set `AIRBYTE_API_URL` and the
  `AIRBYTE_CLIENT_ID` / `AIRBYTE_CLIENT_SECRET` project secrets (see
  docs/guides/sync-airbyte-connections.md). Projects that enabled the old
  services: `phlo services stop`, then `phlo services remove airbyte`.
- phlo: a service.yaml can name the `orchestrator` it belongs to; such a service is a default only while that orchestrator is active, so installing a second orchestrator's package adds none of its services to the stack.
- phlo: a service declares `host_identity` in its service.yaml to run as the host user; core no longer names Dagster's services for that, for restarts after `phlo services add`, or for the dbt compile hook.
- phlo: run rules shared by orchestrators (isolated-write checks, approval refusal, retry classification, run groups, partition keys, pipeline loading) moved from phlo-dagster into `phlo.orchestrators`.
- phlo-api: FastAPI 0.142 or later (Airflow 3.4 needs it); the route table reads lazily included routers.
- phlo: WAP launch, verification, promotion and cleanup moved from phlo-dagster to `phlo.orchestrators.wap`; orchestrators supply a `WapRunStore`.
- phlo: the WAP evidence profile requires the terminal evidence of the orchestrator that ran the batch (`dagster.terminal` or `airflow.terminal`), not always Dagster's.
- phlo: `phlo governance check` prints how many tables it checked, says when no pipeline declares anything, and reports `tables_checked` in `--json`
- phlo: the providers for OpenAI, Anthropic and your own server come with phlo itself, so
  `phlo settings` has the `assistant` settings also without phlo-api
- phlo-api: `POST /api/v1/assistant/asks/{ask_id}/offers/{number}/dismiss` takes the place of
  `.../undo`. A file that the chat changed is put back with the undo of its request.
- phlo-api: `POST /api/v1/action-requests` takes `check: true` to look at a request without keeping it.
- phlo: a transformation provider's `plan_descriptions` now gets the descriptions for all tables at once. It returns the files to write, and the descriptions that it has no place for
- observatory: Flo knows every action and command of phlo from the start, so it no longer searches for what phlo can do. It reads what each one takes, and how phlo's Python such as `phlo.ingest.dlt` works, from the phlo that is installed. It never asks the web about phlo
- phlo: a role such as `analyst` becomes the Postgres role `phlo_analyst`, which `phlo authz sync` creates without a sign-in
- phlo: a restore unpacks the project's files beside the current ones and swaps them in when all are there, so it needs free space for both
- phlo: `phlo backup create --target` refuses a folder that is itself part of the backup
- phlo: `phlo backup schedule enable` refuses when scheduled runs could not open the secrets or the bucket without variables that only your shell has
- phlo-observatory: windows for upgrades, services, tools, backups and table updates close once the work has begun
- phlo-dagster: `phlo dev` keeps the run journal, so `phlo logs` shows its runs
- Observatory: graphs that phlo picks for Home show all values of a dimension of numbers, such as
  the hours of a day, in their own order, and split up a metric that adds up in place of an average
- phlo-api: `/api/v1/home/graphs` replaces `/api/v1/semantic/by-day`
- development: CI test jobs reuse compiled Python packages from `main` instead of
  compiling them in every test worker
- development: `make check-quick` also checks the Observatory frontend when it changed
- packages write YAML with the same emitter as core, so `phlo minio migrate-image`
  no longer reformats the generated Compose file
- ci: an image scan that loses its connection to the registry is tried again, up to
  three times, instead of failing the whole run
- ci: every pull request checks that each package declares what it imports. The
  merge queue no longer repeats the package tests, which ran with every package
  installed and so could not notice; the nightly run still tests each package alone
- ci: `make check-quick` checks the example lock files when a requirement changes
- ci: the Go tests of the monitor screen run on every pull request that builds it
- ci: cache `docs-site/.next/cache` (written on `main`, restored on PRs), validate `changes/*.md` release notes in `quality / source and file contracts` without triggering a full docs site build, and pull the pinned `phlo-minio` image on PRs unless `packages/phlo-minio/` or `.github/actions/build-minio-image/` changed
- tests: speed up `packages/phlo-pandera/tests/test_cli_schema_generate_behaviour.py` and `packages/phlo-dbt/tests/test_asset_full_refresh.py`, and add Hypothesis property-based tests for schema codegen, grouped dbt full-refresh DAG scheduling, and CI shard balancing
- ci: cut PR validation from 22 jobs to 5–8 jobs (10 on full/merge-queue runs) to avoid 20-runner Free-tier starvation by folding commit identity and dependency risk into `pr / changed lanes`, running targeted non-coverage unit tests on PRs, collapsing integration into two parallel jobs, scoping `docs.yml` cancellation to `build`, and configuring merge-queue batching (up to 5 PRs per run)
- ci: move workspace line/branch coverage floors (`coverage.yml`) and installed-provider Docker verification (`provider-artifacts.yml`) to post-merge (`optional-checks.yml`) and nightly runs
- tests: speed up `packages/phlo-dbos/tests/test_cli.py`, `packages/phlo-dbt/tests/test_seeds.py`, and `tests/operations/test_grouped_dbt.py`, and close the local run journal drain in `phlo.telemetry.reset_for_tests`
- ci: a push that replaces a running one starts its checks about two minutes sooner
- ci: the docs check on a pull request no longer uploads the built site, which took about a minute
- ci: the live-stack checks of a pull request run in rounds, so that the next pull request doesn't wait for runners
- ci: image build caches are written on `main` only, so a pull request no longer
  spends minutes uploading a cache that no other branch can read
- ci: the release rehearsal tries an image pull up to three times and prints why
  it failed
- ci: each workspace test job loads only its own test files instead of all of them
- ci: optional live-stack lanes start after a pull request's required checks have
  finished, so they no longer take runners from them
- ci: the merge queue does not repeat package tests that the pull request passed
  on the identical code
- ci: a change to a local action that no release uses no longer starts the release
  rehearsal
- ci: the storage contracts run two at a time, and the installed-package checks use
  the MinIO image the job already built when their build files are identical
- cli: commands read YAML and the list of installed packages much faster, so
  `phlo services init` and `phlo services upgrade` take about half the time
- dagster: starting a step no longer scans every live object with a function call,
  which took about 0.3 seconds per step
- ci: the live-stack lanes no longer compress the images they build and run
- ci: a release rehearsal on a pull request builds three images at a time, which
  leaves runners for the checks a merge waits for
- ci: `make check-quick` finds skips and suppressions without a reason, and installs
  the Observatory's npm packages when they are missing
- development: optional checks start only when no pull request or merge queue
  entry is waiting for its required checks
- ingestion: `phlo` commands no longer load dlt in projects that don't use it
- cli: commands write YAML with a faster emitter; long quoted strings in generated
  files may wrap at different columns
- ci: run the Python and integration jobs of pull requests on GitHub's faster ARM runners
- development: the installed-package checks build images with Docker's own builder,
  which saves over a minute of copying them
- ci: the installed provider job no longer compresses the images it builds, since
  they never leave the runner
- ci: only one of the two installed provider jobs compiles MinIO next to its own
  images; the other uses the shared build cache
- development: the slow live-stack checks and the release build run on `main` after
  a merge, one run at a time, and a red run opens an issue that names the merges;
  the label `slow-checks` runs them on a pull request
- phlo: commands that delete something you can't get back now say what goes and ask first, and take `--yes` to skip the question: `phlo secrets unset`, `phlo secrets recipients remove`, `phlo branch delete`, `phlo services remove` and `phlo wap discard`. Without a terminal, in CI or with `--json` they exit 2 unless `--yes` is passed
- phlo: `phlo branch delete --force` is replaced by `--yes`; `--force` never changed anything
- phlo: `phlo services remove` names the dependent services it also removes before it removes them
- phlo: errors that point to a fix now end with a `Run:` line, and `--json` callers get the same command in `next_steps`
- phlo: `phlo backfill` reports a missing asset or date range, a bad date or `--parallel 0` as a usage error (exit 2), and no longer prints "Error: Error:"
- phlo: `--no-color` and `--non-interactive` work after any command (`phlo services list --no-color`), not only right after `phlo`. Root help lists them under Global Options; every other help page points there
- phlo: `--no-color` (and the `NO_COLOR` environment variable) now turn off colour in phlo's own output too, not only in Rich tables
- phlo: `phlo services stop --volumes` now shows what it deletes and asks first; scripts pass `--yes`. With `--service` it is refused, because Compose only deletes volumes for the whole project (use `phlo services reset --service`); with `--profile` it says that the default services and all of the project's volumes go too
- phlo: a run without a terminal, with `--non-interactive` or `--json`, or in CI (`CI` set) never prompts; a missing value or confirmation fails with exit code 2 and names the option to pass (`secrets set`, `secrets rotate` with or without `--json`, `authz identity assign`, `services reset`, `migrate schema apply`, `pipeline create`)
- phlo: cancelling (Ctrl+C, or No at a confirmation, including `services reset` and `migrate schema apply`) prints `Cancelled.` and exits 130 instead of `Aborted!` and 1
- phlo: a command group run without a subcommand, including with only options such as `phlo --json services`, shows its help and exits 0, like `phlo services` always did
- phlo: with `--json`, a failed command now writes nothing to stdout and its error document as one line on stderr, so stdout only ever holds a successful answer. Results that carry data alongside a failure (doctor, preflight, bulk checks) stay on stdout
- phlo: `--format json` is gone from `branch list|diff`, `tables list|history`, `schema list|diff`, `migrate run|status`, `migrate schema diff|plan|history`, `sling discover`, `duckdb query`, `config inspect` and `operations maintenance`; use `--json`. `operations maintenance apply --plan` accepts the saved result of `plan --json`
- phlo: CLI commands now use one name per concept, with no aliases for the old names: `phlo catalog tables|describe|history` is `phlo tables list|inspect|history`, and `phlo catalogue` (the phlo-catalog data catalogue) is `phlo catalog`
- phlo: `phlo schema-migrate` is `phlo migrate schema`, beside the other migrations
- phlo: commands that show one item's details use `inspect`: `phlo config inspect`, `phlo products inspect`, `phlo schema inspect`, `phlo lineage inspect` and `phlo plugin inspect` (were `show` or `info`)
- phlo: `phlo wap pending` is `phlo wap list`, and `phlo sling conns` is `phlo sling connections`
- phlo: `phlo validate-schema` is now `phlo schema validate`, which loads the schema and checks its fields; turn checks off with `--no-check-constraints` or `--no-check-descriptions` (those flags did nothing before)
- phlo: `phlo validate-workflow` is gone; `phlo pipeline check` checks the same things and now also accepts a folder
- phlo-clickhouse: new tables keep decimals as `Decimal` and dates as `Date32`. In an older table, dates stay `Date`; a decimal column is `String` there, and the load says which `ALTER TABLE` changes it
- phlo: what phlo does for itself (finding services and plugins, reading settings, each part of a load) is logged at debug, so ClickStack and other log stores show what runs did and what went wrong
- phlo: a sign-in is logged once, and not for every request. Refused requests are still logged each time
- phlo-otel: the text of a log line has the line's own fields in it, such as the table and the error
- phlo-otel: the `lineage.edges` span is gone, since it was a moment without a length. The lineage metrics stay
- phlo-api: one span for each request, without three more for its parts
- ci: Expanded the nightly `leak-check` job and `make test-leaks` to run the full non-integration suite with `-n 4 --dist loadfile`, enforcing `scripts/check_slow_tests.py --max-seconds 20` nightly and adding non-failing `--warn` annotations to PR unit shards.
- tests: Added SQLite round-trip Hypothesis tests and exact error-message checks for `phlo.helpers.sql.quote_identifier`, and wired `phlo.helpers.sql.quote_identifier` into weekly mutation testing.
- ci: Added a nightly `trino-integration` job that runs `TestTrinoIntegrationReal` against a pinned Trino container with `-p scripts.ci_required`.
- tests: Restored full 144 half-hour schedule evaluation coverage in `packages/phlo-dagster/tests/test_adapter_assets.py` for `test_a_schedule_runs_whatever_the_asset_reads`.
- phlo-nessie, phlo-trino, phlo-dagster, phlo-polaris, phlo-airbyte, phlo-iceberg, phlo-delta: object store location, region and addressing come from the `object_store` role instead of MinIO's fixed `s3://lake`, `us-east-1` and path-style values
- phlo-nessie: `phlo branch list` lists branches only. `--all` adds the tags, which were always
  listed, as branches.
- phlo: a tool that cannot connect says what it needs and what would make it possible, instead of only that the stack has no Trino
- phlo-ducklake: the connection details warn that roles, hidden columns and row rules do not apply to tools that open the lakehouse's files
- phlo-api: `GET /api/v1/connect` has `advice` for each tool that cannot connect
- phlo, phlo-pandera: the contract refresh before each `phlo run` discovers the project's native quality schemas once per refresh, not once per table, and the discovery no longer walks a dbt project's `target`, `logs` and `dbt_packages` folders. In a medium lakehouse a 50-model dbt group run went from 21.6 to 19.5 seconds.
- phlo: phlo names the Python versions it supports (`>=3.12,<3.15`), so `uvx` picks one of them for a phlo from GitHub when the machine's own Python is newer
- Converted `phlo_testing` and `phlo_testing.fixtures` to lazy imports (`1.25 s` → `0.21 s` import time per pytest worker).
- Cut pytest collection overhead across tooling, runtime, and live test modules (full-suite collection reduced from `12.85 s` to `~8.6 s` locally).
- Cached per-request source asset authorization and detail lookups in `GET /api/v1/metric-models` so listing large metric collections resolves each unique source asset once instead of once per metric.
- Consolidated overlapping Dagster repository checks in `test_asset_check_inventory.py` into a single `WorkspaceProcessContext` (`12.64 s` → `3.25 s`).
- Cached per-request dataset projection lookups in `GET /api/v1/data-products` so listing large product collections resolves each unique member dataset once instead of once per product.
- Cut slow-tail bottlenecks across tooling, Trino, DuckLake, Dagster, and API tests (~180 s of summed test time saved without weakening assertions).
- phlo-dagster: the generated `dagster.yaml` uses `phlo_dagster.pooled_storage.PooledPostgresStorage`, Dagster's Postgres storage with the same configuration whose event log keeps one connection per process instead of opening a new connection for every event a run writes. A 50-model dbt run writes about 150 events; in a medium lakehouse the dbt group fell from 22 s to 19 s and 25 small ingestion assets from 48 s to 45 s. Run and schedule storage still connect per query, so many concurrent runs stay within Postgres's connection limit
- `phlo services start` starts Dagster's code server and webserver while Nessie and Trino start, instead of after both are healthy. Loading definitions and serving the UI touch neither; the Dagster daemon, which runs schedules, sensors and queued runs, still waits for them, and `phlo services start` still waits for every service before it reports success. In a medium lakehouse (25 dlt assets, 50 dbt models) the Dagster UI was healthy at 36 s instead of 47 s, and the whole start finished in about 71 s instead of 78 s.
- phlo-dagster: on Linux, a run's step worker processes now fork from a server that has already imported Dagster, dlt, pyiceberg, pandas and pyarrow, instead of starting a new Python each time, and a run with a single step (one asset, or one dbt group of many models) runs it in the run's own process. In a medium lakehouse (25 small ingestion assets, 50 dbt models) materializing the 25 assets fell from 72 s to 44 s and the dbt group from 27 s to 19 s. A `start_method` in a run's executor config and `PHLO_FORCE_MULTIPROCESS_EXECUTOR` keep Dagster's own behaviour
- phlo: a new puddle or pond no longer installs dbt, because it does not use it. You still get dbt when you create the project with
  `--transform dbt` or from a dbt template. If you have a puddle or
  pond that already uses dbt, add the `dbt` extra, as in `phlo[puddle,dbos,dbt]`, before you run `uv sync`
- phlo-dbt: the start hook no longer waits 5 seconds first, runs `dbt deps` only when the project declares packages, and no longer restarts the Dagster webserver and daemon (Dagster's code server holds the definitions, so the restart only delayed start).
- phlo-iceberg: a `Decimal` field becomes a real decimal column, `decimal(38, 9)` or the precision and scale that the field sets. It used to become a floating-point column, which rounds amounts. A table created before keeps its column, and a load says that the types differ: load into a new table, or declare the field as `float`.
- phlo-delta: a merge with an empty merge key is refused. Before, such rows were added again by
  every load
- phlo-delta: retention on a text column refuses text that does not start with a date such as
  `2026-12-01`. Before, it could delete recent rows
- phlo-dagster: in dev mode the Dagster containers install their local extra packages (`PHLO_DEV_EXTRA_PACKAGES`) in one `uv pip install` instead of one per package, falling back to one at a time if the batch fails. With the default 14 packages this cuts each container's install from about 17 s to 5 s; `phlo services start` on a dev stack fell from 121 s to 109 s
- phlo-dagster: dev mode no longer rebuilds a local package that is already installed editable from the same folder and whose `pyproject.toml` has not changed (uv rebuilds every requested editable package, about a second each). A declared local package installed by that step is not installed a second time.
- phlo: `phlo compliance export-evidence` puts the project's audit log, its signed approvals and a
  description of the system in the file. Without extra options the file was empty.
- phlo: `PHLO_AUTH_STATIC_ENABLED`, `PHLO_AUTH_PROXY_ENABLED`, `PHLO_AUTH_SERVICE_ENABLED`,
  `PHLO_AUTH_JWT_ENABLED` and `PHLO_DEV_MODE` take true or false, and another word is refused.
- docs: the course says what `shop.py` is before you need it, shows what it prints, and says that a new day has orders only when you run it. The server chapter runs it every day.
- Documentation: 28 concept pages have an example with real rows from the online shop of the Learn course, there is one glossary, and overlapping guides are merged. "Deliver exports" is part of "Export and send files", the error codes and their fixes are on one page, and the example projects are listed in "Choose your stack".
- phlo: the CLI reference shows each command's help, usage line and option descriptions
- phlo: links to the documentation point at phlohouse.com/docs
- phlo-mcp: `get_service_status` takes `env` and reports each service's health in that environment
- docs: the guides, the concepts pages and the Learn series are rewritten in plain language for a reader who is new to data work. Details for operators moved to reference pages: security, API workers, upgrades and write-audit-publish.
- docs: the reference pages are rewritten in plain words, sorted by subject, and have a front page. New pages cover load options, access policies, Trino limits and how to change generated files. The Python API page has 14 options that were missing, and the configuration page has every key of `phlo.yaml`.
- docs: the pages about templates, capabilities and Observatory extensions are now part of the project files and plugin API pages.
- api: every endpoint has a description that says what it does, also in the OpenAPI schema.
- docs: the description of about 230 settings says in plain words what the setting does.
- The documentation has a page that says where to start, and a front page for the how-to guides, sorted by what you want to do
- The guides for quality checks, dbt, schema changes, tests and APIs work in any project. Before, they needed the project of the first tutorial
- phlo-duckdb: a query on the Query page, in a notebook or from an agent starts sooner. The next two
  DuckDBs wait with their extensions loaded and nothing attached, and each still serves one statement
- phlo-duckdb, phlo-ducklake: the API answers others while DuckDB loads its extensions
- phlo-ducklake: a load with an empty merge key is refused. Before, such rows were added again by
  every load
- phlo-ducklake: retention on a text column refuses text that does not start with a date such as
  `2026-12-01`. Before, it could delete recent rows
- phlo-ducklake: warn when `partition_spec` differs from how the table is partitioned
- phlo-duckdb, phlo-ducklake: leave DuckDB's downloaded extensions out of
  backups, which makes each backup of a new puddle about 39 MB smaller
- phlo-ducklake: load many tables about twice as fast. Each operation on the lakehouse
  loaded DuckDB's extensions again; they now stay loaded between operations, while
  the lakehouse itself is still closed after each one
- phlo-duckdb: answer read-only queries, table previews and quality checks about
  150 ms sooner each, by keeping DuckDB's extensions loaded between them
- Dagster's event log no longer opens a second database connection for every materialization to check that its asset event tags table exists. The pooled event log storage remembers a table once it has found it, and forgets them all when the schema is upgraded. Storing the events of a 50-model dbt group went from 2.1 s to 1.35 s.
- phlo-dagster: `--select "+model"` and `"model+"` now take every asset upstream or downstream, as documented, instead of one layer; `++model` still means two layers
- phlo: `phlo services restart` returns once the restarted services are ready, and a full restart includes the optional services the project enabled
- phlo-dagster: `phlo run --wait` on a run held for approval says that it waits for approval and gives the approve command, instead of reporting a failure
- phlo-delta, phlo-clickhouse, phlo-ducklake: a `Decimal` field becomes a real decimal
  column, `decimal(38, 9)` or the precision and scale that the field sets, as in Iceberg. It
  used to become a floating-point column, which rounds amounts. A table created before keeps
  its column: load into a new table, or declare the field as `float`
- phlo-stencil: now uses stencilpy 0.13. Its layouts can leave a column out (`C: null`). They can also say whether a table has headings (`header: true`).
- phlo-stencil: bring the pages for Excel workbooks and the **Excel** tab on **Sources**. They have
  the same addresses as before, and are there only when phlo-stencil is installed.
- `phlo init` run from a phlo that was installed from a git repository writes that repository into the project's `pyproject.toml`, so the project gets the same phlo without another command
- phlo: a database table that an export fills is called `<export>` when the output has the export's name, in place of `<export>_<output>`
- phlo-api: the Observatory action-availability page looks up the installed upload source once per request instead of once per CSV action (each lookup rediscovered every capability provider), about 2x faster on its own
- phlo-catalog-plugin: the catalogue hook ignores events it never turns into catalogue events (log records among them) before it resolves its client, so API requests and runs stop building settings for every log line
- phlo: Backups compress a project's files on all processor cores, which was most of the time a backup took without containers
- phlo: An upgrade stops the services once, before its backup, and starts them once, when it is done. Before, they also ran for a moment after the backup, and what a schedule loaded then was not in it
- phlo-transform: Backups leave out phlo's own transform program, which phlo downloads again when it is missing
- phlo: the first log event or hook event in a process now loads only hook plugins (`phlo.plugins.hooks`) instead of every installed plugin family, which cost about 1.8 s per process; CLI commands with `PHLO_LOG_EXPORT_LEVEL=INFO` drop from about 2.5 s to 0.5 s. Hook providers in other plugin families still receive events once their family is loaded
- ci: compile MinIO again only when its Dockerfile changes, and build the Observatory image without
  npm's audit
- development: run `Makefile` checks directly from `.venv/bin` and `node_modules/.bin` with `uv`/`npm` fallbacks, after one `uv sync --locked` that updates `.venv` and refuses an out-of-date `uv.lock`, parallelize `check-example-locks`, enable ESLint `--cache`, Prettier `--cache`, and TypeScript `incremental: true`, and upgrade `scripts/run-parallel` with CPU-scaled concurrency, event-driven PTY I/O, and per-task timings
- development: prune `node_modules` from `os.walk` scans in `validate_support_manifest.py`, `check_import_cycles.py`, `check_version_drift.py`, `generate_reference_docs.py`, `test_phlo_env_reads.py`, and `test_service_file_package_data.py`, and add local mtime+size caches (disabled on CI and with `--no-cache`) plus parallel builders where safe
- tests: make `conftest.py` startup and SQLite connection tracking lazy, session-scope static env and DNS fixtures, schedule slow files first under xdist, add `--jobs` parallelism to `check_changed.py`, parallelize `test_package_extra_artifacts.py`, reuse session-scoped DuckDB fixture templates, and switch Observatory Vitest to `pool: 'threads'`
- phlo-api: Observatory opens pages and follows clicks faster in a project that has containers.
  phlo asks Docker's engine about all of them at once, where it started the `docker` program again
  for each container
- phlo-ducklake: reading a table's history takes the same few queries however often the table
  changed, and the rows of a version are counted once
- phlo-api: permissions, settings and routes are worked out once for a request, not for each
  thing that it checks
- phlo-observatory: Settings no longer reads the frame around the page twice, and Query asks for
  its tables while it checks that queries can run
- ci: start the Docker services and npm's install beside the Python install, keep the installs that
  uv has to build between jobs, skip npm's own audit, and split the unit tests over four jobs
- phlo: every service with a healthcheck is probed every second while it starts (`start_interval`), so services that wait on it start as soon as it is ready instead of up to 30 s later; `phlo services start` on a default stack goes from about 70 s to about 53 s
- phlo: settings read the process environment and `.phlo` dotenv files once per change instead of on every construction, so API requests, definitions loads and CLI commands stop re-parsing unchanged inputs (Observatory API requests 2-4.5x faster); values still follow any environment or file change at once
- ci: Renovate opens a pull request for a vulnerable dependency once a fix
  exists, and the weekly image rescan covers only the MinIO image
- phlo: `phlo services init` chooses the phlo API's provider extras from phlo-api's published extras and what the project selects, installs and runs, instead of lists in the CLI. `PHLO_API_EXTRAS` is now always written for stacks with the API (ADR 0122).
- phlo-api: development containers map extras to workspace packages from phlo-api's own optional dependencies instead of a hand-kept list.
- phlo-api: promoting a notebook cell uses the project's transformation provider (`TransformationProviderPlugin.get_model_promotion`). phlo-api gains a `dbt` extra, so that the image has the provider.
- phlo-pandera: the default partition date, the rolling-window start and the generated pipeline name use UTC instead of the host's local time.
- phlo-api: request and kernel log timestamps use UTC.
- phlo-loki: log timestamps are still naive local-time strings, now derived from a timezone-aware instant.
- phlo: `phlo.references.quote_identifier` delegates to `phlo.helpers.sql.quote_identifier` and keeps its `quote_char` keyword.
- Hardened Hypothesis property suites with independent oracles: DuckDB round-trip oracle for `literal`, `sqlglot` parser oracle for `validate_read_only_sql`, brute-force minute-scan and DST transition checks for `phlo.backup.cron`, full write/read round-trip for `phlo.config.dotenv`, and wider secret formats including nested JSON for `redact_sensitive_text`.
- phlo-postgrest: `phlo postgrest generate-views` makes the roles `anon`, `analyst` and `admin` that its views are for
- phlo-duckdb, phlo-trino: on the Query page, in notebooks and in previews, `access_policies` hide data only from the people that they name, and no longer from everyone
- phlo-api: people from whom nothing is hidden can change a table with `access_policies`
- phlo-observatory: **Who can see it** says what is hidden from whom, and from you
- `phlo run`, `phlo backfill` and `phlo logs` no longer import Dagster on the host. The `phlo_dagster` package now loads its public names on first use, and the default partition key is worked out without building Dagster's partition definition. A `phlo run` spends about 0.7 s less before it reaches the container (2.1 s to 1.45 s on a 4 vCPU machine).
- phlo-iceberg: a merge refuses rows whose key is null, and names the column and the number of rows. A UUID column can't be a merge key and is refused by name.
- phlo-iceberg: a log warning says when a table keeps a partitioning other than the one its asset now asks for.
- phlo: packages extend service images through one generic contract. Images that accept additions declare `build.extension_point` (Dagster and the phlo API offer `phlo-runtime`) and mark where contributed build stages and runtime steps go; packages register an `ImageBuildContribution` under the `phlo.image_builds` entry point, used only when the project needs it. An extended image is built locally; a contributor that fails stops `phlo services init` (ADR 0121).
- phlo-transform: the engine build stage, `PHLO_TRANSFORM_*` build arguments and approved-binary option now come from the phlo-transform package, so lakehouses that do not use it no longer get them in their Dagster and API Dockerfiles or Compose file. The approved prebuilt engine now also reaches the Dagster image.
- phlo-api: the image no longer keeps a list of package extras in its Dockerfile; after installing, the build log names any `PHLO_API_EXTRAS` entry the installed phlo-api does not publish (until now these were dropped silently).
- ci: Nightly fails when the median time of a pull request job is above its limit in
  `.github/job-time-limits.json`
- phlo: jobs that phlo makes are called after what they build and when, such as "orders and payments, every day at 06:00". "Ad-hoc materialization" is now "Selected tables"
- observatory: Flo knows the settings in `phlo.yaml` as well as every action and command, so it says yes or no when someone asks whether phlo can do something
- observatory: the list of jobs is found by name as well as by id
- phlo: convert 35 workspace package `__init__.py` roots to PEP 562 lazy `__getattr__` exports matching `phlo_dagster` so importing a submodule does not eagerly load heavy provider dependencies
- phlo: lazily import provider resource/migrator classes in `phlo_delta`, `phlo_iceberg`, `phlo_duckdb`, and `phlo_ducklake` plugins
- phlo: replace generic `copy.deepcopy` in `phlo.plugins._service_yaml` with a YAML-safe recursive clone
- phlo-dbt: a source called `dagster_assets` or `raw_...` is no longer assumed to be written by a dlt load. The load that declares the table is used.
- phlo-dlt: the incremental cursor of a dlt source is kept in the project under `.phlo/state/dlt/`, so it survives a new container or a move to another stack. The first run after upgrading reads an incremental source from its start, so an append table gets those rows again
- phlo: `phlo migrate tables` says that views are not copied, and the guide lists what moves to another stack, what stays behind, and how to move back
- phlo: structured log events below the configured level are dropped before redaction, timestamps and context merging run on them; most debug and info events in a process never pass the level, so API requests and CLI commands stop paying for them
- phlo-api: count the runs of a backfill as one in `/api/v1/run-activity` and list them as one in `/api/v1/run-activity/runs`
- phlo: `phlo backfill --resume` goes on with the same load in Observatory
- phlo-airflow: name a run `<dag>~<run>` in the journal, alerts, `_phlo_run_id` and `phlo run`, as Observatory does
- phlo: `compare_columns` of a catalogue's branches returns a `TableDifference`, which also says whether both branches have the same rows
- phlo-mcp: `get_run_logs` and `render_run_trace_tree` need `env` and read the run's own log, so they work without a log store. `get_run_logs` returns numbered lines in `items`, takes `problems`, `info` or `debug` as `level`, and pages with `after` and `before` instead of `cursor`
- phlo-mcp: `list_partitions` returns the API's answer in `payload`, as the other tools do
- phlo: `phlo metrics` reads the project's run journal, so it works on every orchestrator with no service running. The JSON and exported fields are renamed to match (`runs_ok`, `rows_written`, `p95_duration_seconds` and so on); a number nothing recorded is `null`, never zero
- phlo: `phlo metrics export --format prometheus` exports the run summary along with the maintenance metrics
- phlo: the SQL portability check separates SQL that another engine reads differently from SQL that depends on the types of its columns, and points out divisions that lose their fraction on the other engine
- Extended weekly mutation testing to cover `phlo.config.dotenv` (`value_of`, `text_of`) and `phlo.helpers.sql` (`validate_read_only_sql`, `_only_reads`), added telemetry worker teardown in root `conftest.py`, expanded the nightly process leak check suites, and refreshed `SLOW_FILES` in `scripts/ci_shard.py` from measured test timings.
- docs: the README starts with the two ways to install phlo, and shows Observatory, phlo-transform
  and a load that stops bad rows
- phlo, phlo-observe-plugin: require phlo-observe 0.3, and run the phlo-observer
  0.3.0 image
- phlo-iceberg, phlo-nessie, phlo-polaris: `ICEBERG_S3_ACCESS_KEY` and `ICEBERG_S3_SECRET_KEY` are the only key settings; `AWS_*`, `S3_*` and `MINIO_ROOT_*` are no longer read under Iceberg's name, so a shell's AWS keys are never sent to the project's store, nor the project's keys to a shell's `S3_ENDPOINT`
- phlo-delta: `DELTA_S3_*` are the only S3 settings on the host; `AWS_*` is read only in the stack's own containers
- phlo-observatory: update its JavaScript packages, with Nitro's stable 3.0 release in place of the beta
- phlo-monitor: build with Go 1.27.5
- phlo: `phlo upgrade plan` succeeds and says so when there is nothing newer
- phlo-observatory: runs that are checked first are listed by their tables and part, in place of the name of their private copy
- phlo-observatory: merging a branch shows the checks and the try as two steps, and says beforehand when someone can't sign
- phlo-api: `/api/v1/action-availability` also covers signing and the staging actions, and `/api/v1/wap/runs` gives the tables and the part of a run
- observatory: checks in a browser find things by fixed `data-check` names, so new
  wording or layout no longer breaks them
- development: check, format and test Observatory's code with Bun, which takes seconds for what
  took ESLint, Prettier, TypeScript and Vitest minutes; `npm run lint`, `format`, `typecheck` and
  `test` stay the commands
- Observatory: Jobs and schedules, Logs, Sources, Data products, Metrics, Connect, Branches, Incidents and the Audit log show a list with what you picked in it beside it, like Home and Tables do. The timeline, Models, Changes, Map, Staging and the page of one incident are closer together too.
- Observatory: Logs shows when the unusual lines were written, and a line's page shows what else its run wrote.
- Observatory: the page of a job shows how long its last runs took and why the last one failed.
- Observatory: these pages use plain words, and times in your own time zone.
- phlo-api: the notes with a load and with a data product say in plain words what phlo does and does not know.
- phlo-observatory: "Add a check" asks what should always be true in plain
  words, offers a range only for columns with numbers, and shows a pull request
  only where Git review is set up
- phlo-pandera, phlo-dlt: the check of a table's schema says "Every row fits the
  table's description"
- phlo-observatory: a table made from files says "Remove this table" instead of
  "Undo this load", as it takes away the table and all of its files
- phlo-observatory: where tables have no branches, an upload opens as a new
  table instead of on the page that tries a load on a branch
- api: refuse to start a job for a day that it does not have. The Run dialog says which days there
  are, which one an empty field means, and which tables are updated
- api: keep an incident when phlo may not send its alert or pause its schedules, and say why on its
  page
- access: allow the administrator of a local project to send the alerts of an incident
- phlo-api: a query may ask for up to 100,000 rows within the same 2 MB and two minutes, so **Download** gets every row of an answer
  that shows 1,000
- phlo-api: the list of earlier queries has your own SQL and says who ran each; the SQL of others stays hidden
- phlo-api: `GET /api/v1/admin/audit/records` gives the newest events first, with how many there are and everyone and everything they name; go on with `before`
- phlo: a backup has `phlo.yaml`, the files it includes and `access/` in it, and a restore puts them back
- Observatory: the menu has five areas: Home, Data, Build, Runs and Lakehouse. Home replaces the Overview.
- Observatory: a run's page is `/runs/{run_id}`. `/pipelines/{job}/runs/{run_id}` is gone.
- `phlo logs`: a service that went down five times or more says "keeps stopping", with how many times.
- phlo-observatory: jobs that only a schedule made are called after their time,
  such as "Every day at 06:00", and commands start with `uv run`
- phlo-transform: checks say what they look for, such as "id is never empty"
- phlo: Passwords and keys leaves out secrets for a service that the project
  does not run; a service declares them with `only_with`
- Observatory: Home, Tables, a table's own page, Query, All runs and Services show far more at once. Each is a list with what you picked in it beside it, so you can go through problems, tables, rows, runs or services without leaving the page. On a phone you see one of the two at a time.
- Observatory: rows, headings and panels are closer together on every page. Text is no bigger or smaller than before.
- Observatory: small grey marks show how the last 24 loads of a table, or the last 24 hours of a service or a problem, went. Only what went wrong has a colour, and it stands taller too.
- Observatory: Home's list of what is coming up counts the loads and names their tables, instead of the schedule that starts them.
- phlo-api: `GET /api/v1/run-activity/upcoming` gives the next `turns`, each with its time and tables. They replace `next_at` and `next`.
- phlo: `phlo try` shows the first rows of a table that is not live yet, and hides the rows of every try when `access_policies` hides something in another table
- phlo: `phlo backup` keeps the record of the changes that went live
- phlo-observatory: Tools, Backups and Upgrades show their list and the picked entry side by side, and the address keeps what you picked
- phlo: moving a stack that runs Observatory to a puddle keeps Observatory
- phlo: a move builds all of the new stack's own images before it copies tables, so a build that fails no longer costs a copy
- phlo: turning alerts on in Observatory, or choosing which events to hear about, no longer restarts
  the services that run loads. A new address still does.
- phlo-dagster, phlo-dbos: the watcher reads `alerts` in `phlo.yaml` each minute, so it no longer has
  to be registered by a restart.
- phlo-airflow: Apache Airflow moved to the `phlo-airflow[runtime]` extra; `phlo[airflow]` still installs it
- phlo: orchestrator adapters declare the services that keep each run's `phlo/ref` tag (`run_ref_tag_services`), which turns Observatory actions on for Airflow stacks
- phlo-observatory: People and access shows in plain words what each person and role can do, and moved to `/people`
- phlo: `phlo secrets rotate` restarts only the services that read the changed secrets and those that run the project's code
- phlo: `phlo secrets rotate` works while another service is broken, unless that service holds the secret
- phlo-api: a new invitation replaces an older one for the same email address
- phlo-observatory: an answer on the Query page shows up to 1,000 rows instead of 100
- phlo-api: a query may return up to 1,000 rows and 2 MB and run for two minutes; the catalogue lists up to 5,000 tables
- phlo-api: a refused query names the column, table or word it is about instead of a place in SQL that was rewritten
- phlo: a terminal in Observatory opens with the project's Python environment
  active, so `phlo` works there without `uv run`
- phlo: `phlo services upgrade --output` prints the command that applies the plan
- phlo: giving someone a role, making a token, merging a branch, going back to an older table and loading one in full no longer need a second sign-in step, unless `api.second_factor` or regulated mode asks for one
- Observatory: every page draws its tables, headings, notices, buttons, dropdowns, inputs, side panels, fold-out parts and fact lists with the same shared components, so they look and behave alike. Labels and text have one size on every page.
- phlo-observatory: Storage says that a disk is nearly full by the same measure as System health, so
  a large disk with plenty of room left no longer gets a warning
- Observatory: a table's page starts with whether the table is up to date, whether it is right and who looks after it. Its tabs are Overview, Data, Columns, Where it comes from, History, Checks and Who can see it.
- Observatory: a failed load is in the table's history, between the versions it kept. Each version has a button to go back to it.
- phlo-dbt: a model without a description has none, instead of "dbt model" and its name.
- phlo: `phlo services init` makes the folders `inbox` and `domains/files`. For an older project, run `phlo services init --force` once.
- phlo: a new project's `.gitignore` leaves out `inbox/`, so that data files do not reach the repository.
- phlo: messages about a CSV file that cannot be read name the row and say what is wrong with it.
- Observatory: "Update now" offers only what the table can do, for example no older days for a table without days.
- phlo: `phlo services add` puts the project back as it was when the new service does not start
- phlo: `phlo services add` starts only what is new, and creates again only the services whose configuration changed
- phlo: `phlo services remove` also removes the helpers that only that service needed
- phlo-observatory: Branches says that tables without branches have none, and
  where to try a change to a model instead. New branch is not offered there.
- phlo-duckdb: in a write-audit-publish run on Iceberg, a quality check, table
  export or SQL helper that uses DuckDB now fails, because DuckDB cannot read the
  staged branch. It read the published tables before. Use Trino for these
- phlo: `phlo materialize` is now `phlo run`, `phlo workflow` is `phlo pipeline` and `phlo dataset` is `phlo products`, with no aliases for the old names
- phlo: the permissions on a table are `table.query` and so on, in place of `dataset.query`
- phlo: `PHLO_WORKFLOWS_PATH` is now `PHLO_DOMAINS_PATH`, and `phlo dev --workflows-path` is `phlo dev --domains-path`
- phlo: a run that `--json` describes has the reason `run_completed`, `run_failed`, `run_planned`, `run_submitted` or `run_published`
- phlo-api: `POST /api/v1/assets/{asset_id}/run` starts an asset, `/api/v1/authoring/pipelines` writes a pipeline, and `/api/v1/data-products/declared` lists what the project's code offers
- phlo-observatory: jobs are at `/jobs`, and the Datasets page is part of Data products
- phlo-dbt: the dbt project that `phlo init` makes is in `dbt/`
- phlo: every command prints in one look. A command that takes a while shows its steps, and takes them away once it worked. Then come the result, a few facts and the next commands. A step that fails stays, with its reason. Process ids, file modes and the output of other tools are behind `--verbose`. What `--json` prints is the same as before
- phlo: `phlo run` ends with what it loaded: the days, the rows and the checks. When it fails, it says why, where, and which command shows more
- phlo: a command that works inside a container prints as it would on your computer, with colours, steps and tables that fit the terminal
- phlo: errors begin with what is wrong, without the word "Error"
- phlo-observatory: Branches is there only when the project's catalogue keeps branches, and Staging only when one environment feeds another
- phlo-api: everyone who is signed in gets the pages that packages bring, not only administrators
- phlo-observatory: Query, Notebooks, Reports, Models and Changes are there only when something installed can fill them, and so are the buttons and links that lead to them
- phlo-observatory: Tools says where Reports opens, and its button no longer says Add a source
- phlo: `phlo packages` lists, searches, inspects, installs and updates packages. These commands were under `phlo plugin`, which now has only `create` and `check`, for people who write a package.
- phlo: `phlo wap approve` and `phlo wap reject` take `--copy`, which was `--candidate`. `phlo wap settle` takes `--live` or `--not-live`, which were `--published` and `--not-published`.
- phlo: commands, Observatory and the docs use one word for each thing. Data and code are put live, a checked run writes to a private copy, and a lakehouse is the whole running system. The glossary has the list.
- docs: phlo is written in lowercase everywhere.
- phlo: `phlo services start`, `stop`, `restart`, `status` and `reset` take plain service names, such as `phlo services stop trino`
- phlo: `phlo config validate` no longer warns that the optional `infrastructure:` section is missing
- phlo: `phlo config validate` refuses a phlo setting in lower case under `env:`, which counted for some commands and not for others
- phlo-seaweedfs: SeaweedFS has a minute to finish open writes when it stops
- all packages: every phlo-* package is now licensed AGPL-3.0-or-later, like phlo itself, and ships a copy of the licence in its wheel. Earlier releases of the packages said MIT (phlo-catalog-plugin: Apache-2.0) because their metadata was never updated when phlo moved to the AGPL; those releases keep their licence. phlo-monitor and phlo-observatory also carry the MIT notices of the third-party code they bundle (`AGPL-3.0-or-later AND MIT`).
- phlo-observatory: making a table from a CSV file is there only when an installed package loads
  such files, as phlo-dlt does. Without one, the buttons and the page are gone.
- phlo-observatory: Passwords and keys mentions a vault only when a package for one is installed, and
  names the vaults that it works with. Tools says how to find such a package.
- phlo-pgweb: supported as an optional package, no longer development only. Regulated mode
  still blocks it
- phlo-ducklake: reads at the same time share one DuckDB instead of starting one each, so pages that read many tables open sooner, and phlo-api keeps about 60 MB and 130 threads less
- phlo-pandera: pandas and Pandera load when a check is used, not when phlo looks for plugins, so phlo-api takes about 30 MB less and starts sooner
- phlo-monitor: `phlo monitor` opens on an overview of what matters now: runs in progress with what they are doing, what needs attention (failed runs with their error, stale assets, services that are down), every service's health on a line or two, recent runs and activity. Runs, Assets, Pipelines and Services are plain tables on tabs 2 to 5, in an order that stays put.
- phlo-monitor: the overview keeps the graphs: CPU, memory, network and disk totals with a dotted line of the last minutes, a strip of the day's runs, and thin bars of each service's share of CPU and memory. The Services tab charts the selected service's CPU and memory over time.
- phlo-monitor: the same keys work on every tab: `enter` opens (a run's steps with why it failed, a service's live output, an asset's or pipeline's details), `r` runs it again (materialize, launch, retry or restart), `c` cancels a running run, `p` pauses or resumes a schedule. Every key is lower case, and the key line shows only the keys that work on the selected row.
- phlo-monitor: service numbers are at most a second old. The feed keeps the runtime's `stats` running instead of asking for a two second reading every two seconds, and the screen shows readings as they arrive instead of counting and gliding to them.
- phlo-transform is part of blessed core next to dbt (dbt stays the `phlo init` default), covered by the release gates and the transform-stack golden path, which now also builds a daily-partitioned model and restores a backup (ADR 0126)
- The WAP run-evidence profile fills its transform stage from the project's transformation provider, and only the root contributions and their dependencies add requirements, so an installed but unused engine no longer demands evidence
- phlo-transform: the adapters and features phlo uses come from the installed engine's own report (`phlo-transform capabilities --json`), not a hard-coded list; an engine too old to report them is refused with reinstall guidance
- phlo-transform: the Dagster and API images copy the pinned engine from its published image (`ghcr.io/phlohouse/phlo-transform-engine`, by commit and digest) instead of compiling Rust, so a transform lakehouse's first start no longer spends 15 to 20 minutes building the engine; `PHLO_TRANSFORM_REF` still compiles another commit
- phlo: `phlo plugin install NAME==VERSION` stops when another version was released with your phlo; before, it installed that other version without a word
- phlo: `phlo migrate run` also refuses a CSV with rows shorter than its header, two columns of one name, or no header
- phlo: `phlo plugin create` refuses names that cannot be a package, such as `1st` or `a--b`
- phlo-api, phlo-dagster: the images ship compiled bytecode for their Python packages. Both run as a non-root user (the host user on Linux) that cannot write `__pycache__` into site-packages, so every API worker and every Dagster run, step and sensor process used to compile every module it imported: importing the API went from about 8.9 s to 4.7 s and Dagster's core libraries from about 5.6 s to 2.3 s per process. The images are about 260 MB larger
- phlo-observatory: a problem that phlo found closes by itself once the tables have loaded or the check passes. When it comes back, it shows the notes of the last time
- phlo-observatory: how a changed column goes into a merge is chosen where you merge the branch
- phlo: days start at midnight UTC unless the project has a `timezone`. They started at midnight in London for everybody. Set `timezone: Europe/London` to keep that
- phlo: `partition_key_today`, `rolling_partition_range` and `timestamp_partition_key` use the project's time zone unless you name another
- phlo-observatory: the nightly tidying, the search for unused files and the email summary go by the project's time zone, and pages say which one a schedule uses
- phlo: with `changes.review: required`, a second person has to approve a table before it is published
- phlo-api: keep data products under the project's name, so that the command line finds them too
- phlo-postgrest: PostgREST serves a new, changed or dropped table by itself, without `phlo postgrest reload-schema`
- phlo: `phlo init` makes a puddle, which needs no Docker, unless you name another stack. For a lake,
  which was the default, add `--stack lake`. `--object-store` and `--wap` need it too, and say so.
  Projects you already have do not change
- phlo: a new project names its stack in `pyproject.toml`, such as `phlo[lake,dagster]`.
  `phlo[defaults]` still installs a lake on Dagster
- phlo-dbt: the templates `basic` and `dbt-medallion` use dbt on every stack
- phlo: in a project without containers, `phlo deploy` also puts a version live
  that uses a different release of phlo, after taking a backup. It cannot go back
  past such a change: restore that backup instead
- phlo: the stacks are called `puddle` (was `ducklake`), `pond` and `lake` (was `lakehouse`),
  and `phlo init` says what each is for. A stack starts on its own orchestrator and SQL
  engine: DBOS and phlo-transform on a puddle and a pond, Dagster and dbt on a lake
- phlo: the extras are `phlo[puddle]`, `phlo[pond]` and `phlo[lake]`, with an orchestrator's extra
  beside them (`phlo[lake,dagster]`). `phlo[defaults]` still installs a lake on Dagster
- phlo-observatory: on a puddle, the Tools page offers the tools that work there, and says what each needs
- nessie: phlo-nessie allows pynessie 0.67 only, because it makes that version's configuration itself
- phlo: `phlo init` projects declare `requires-python = ">=3.12,<3.15"`, so uv picks a supported Python when the machine's default is 3.15; `phlo doctor` warns on Python 3.15 and names the supported range
- phlo: the repository pins its development Python to 3.12 in `.python-version`, matching CI and the service images
- phlo-observatory: what Flo and other agents ask for has one small **Details** line at the end, in
  place of "Everything it is given", "What it answered" and "What phlo says it would do". It also has
  what a step that failed gave back.
- phlo: raise third-party dependency floors and pinned container images across provider packages to current stable releases
- phlo-api: require FastAPI 0.170 and, for the notebook host, DuckDB 2
- phlo-pandera: require pandas 3.1 and Arrow 27
- phlo-postgrest: move to PostgREST 18, which drops the older JSPath syntax for `jwt-role-claim-key`
- docs: the release guide says that PyPI holds three pending publishers for each person, and
  how to create more new projects than that before a release.
- ci: when the slow checks break on main, an agent proposes a fix as a draft pull request
- ci: an automatic repair of main merges once its checks pass, unless it changes or removes a test
  or a check, or adds a test that runs code while tests are collected, which leaves it a draft for a person
- phlo-reports: set reports in Geist and Geist Mono, as the rest of Observatory
- observatory: the report page for a run has moved from `/reports` to `/runs/report`
- phlo: `phlo diff`, `phlo why` and `phlo logs` say a duration in the same words: `240ms`, `1.5s`, `1m 05s`
- phlo-dagster: `phlo status --stale` goes by each asset's `freshness_hours` or
  `cron`, not by a fixed 24 hours. A table with neither is never too old
- phlo: `phlo backfill --timeout` is refused on Dagster and DBOS without
  write-audit-publish, where it did nothing
- phlo: `PartitionSpec` refuses a `kind` other than `daily`, which every
  orchestrator ran as an asset without partitions
- phlo-dlt: a new pipeline gets `freshness_hours=(26, 48)`, which does not warn
  every day for a table that is loaded once a day
- phlo-rustfs: run RustFS 1.1.0 (was 1.0.0-beta.11), wait for `/health/ready` (storage quorum and IAM loaded) before dependants start, and upgrade existing RustFS stores in place within a major version
- development: enable high-signal Ruff rules (`PLE`, `ISC002`/`ISC003`, `TC004`/`TC005`, `RUF006`/`RUF015`/`RUF019`/`RUF100`, `PERF102`, `FURB`, and blocking-call `ASYNC2xx`) and clean up existing violations across the repository
- phlo-api: check the folders and changed files of staging in a worker thread, so a slow disk does not hold up other requests
- phlo-api: a query that you save is yours alone unless you share it. Whoever may run queries may save
  their own. Those of the workspace still take the right to write. Queries that were saved before stay
  with everyone, and so do all queries in a lakehouse without sign-in.
- phlo-dagster: with write-audit-publish, `phlo run` and `phlo backfill` load the project's files again when they changed. A run used the old code until someone restarted `dagster-code`
- phlo: enabling one object store by name in `services.enabled` puts it in place of the bundled MinIO, so `services.disabled: [minio]` is no longer needed, and commands on the host use that store too
- phlo-ducklake: `DUCKLAKE_S3_ACCESS_KEY_ID` and `DUCKLAKE_S3_SECRET_ACCESS_KEY` are read as a pair. With only one set, the lakehouse is refused rather than completing it from the project's `S3_*` secrets
- phlo-api: trying a change to a model takes `asset.execute`, because a try runs the changed SQL
  with the rights of the pipelines. Someone without it writes the change and asks for a review, and
  Observatory offers a reviewer to try it.
- phlo: `access/roles.yaml` is refused when it has a block that phlo does not know, such as a
  misspelt `subjects`. Such a block used to give nobody its roles, without a word.
- phlo: `phlo doctor --security` reports security options left off (Trino and Nessie sign-in, plain-HTTP Trino, internal TLS, Postgres TLS, MinIO encryption and audit logging, the Trino query audit log, web UI sign-in, HTTP authorization, plaintext secrets) as warnings when the project is regulated or `PHLO_ENVIRONMENT` is not a development one, not only when ports are exposed. A developer's loopback stack still reports them as info. Providers use the new `AdvisorContext.severity_for_gap()`.
- phlo-observatory: the **Ask Flo** button shows whenever Flo is on. Without a model for the chat it says what is missing and sets one up
- phlo-observatory: "Ask a question" on Home is now "Write a query", because it opens Query
- phlo: `phlo init . --force` keeps your files: your `README.md` stays, `.gitignore` gets phlo's lines too, and any other file it replaces is kept as `NAME.bak`
- phlo: a command typed in a folder below the project stops and names the project's folder, instead of answering as if the project had no settings or tables
- phlo: a name set twice in one block of `phlo.yaml` is an error; before, the last one won without a word
- phlo: `phlo config validate` finds misspelled keys under `api`, `infrastructure` and `infrastructure.network`, a container naming pattern that cannot work, and a `format_version` that needs a newer phlo, and warns about a misspelled block
- phlo: a pipeline setting is no longer replaced by a shell variable that happens to have its name, such as `PATH` or `USER`; use `PHLO_SETTINGS__<NAME>`
- phlo: `phlo secrets set` keeps a new project's secrets readable until you turn encryption on
- phlo: `phlo deploy` keeps roles and rules that were changed in Observatory since the last version, where
  before it refused to continue. When the new version changes the same file, it asks you to merge the
  two.
- phlo-api: a project without containers no longer reads a caller's address from `X-Forwarded-For`.
- tests: the backup drill installs its libraries once instead of twice, and only Iceberg's tests wait
  for the shared MinIO and Nessie
- ci: after a merge, compare each slow check with the commit where it last passed, so that one
  failure no longer repeats the checks that passed beside it
- ci: the course and the full write-audit-publish matrix run weekly and before a release publishes,
  instead of nightly and after merges, and a merge builds images only when an image changed
- phlo: refuse `phlo services add` for a tool that can do nothing on the stack, such
  as Superset on a pond, and say so on the Tools page
- observatory: say in plain words what loading a CSV file on a branch of its own
  does, and offer "Make a table" beside it for a file that is already uploaded
- phlo-dlt: say what a value broke in words, such as "is not more than 0", instead of
  the raw check
- phlo: keep roles and their rules in `access/roles.yaml` and
  `access/policies.yaml`, where git sees them, instead of in
  `.phlo/authorization/`. `phlo services upgrade` moves them
- phlo: with `--json`, commands that change settings list each file that
  changes
- phlo: refuse to write a settings file that was edited since it was read
- phlo-dlt: `partitioned_sql_resource` hands each fetched batch to DLT as an Arrow table typed the way DLT types rows, instead of one Python dict per row. DLT normalizes Arrow without a per-row pass: a 250k-row Postgres partition's extract fell from 8.4 s to 1.0 s and its whole run from 12 s to 4.8 s. Column hints (including text columns from the validation schema) are honoured; a batch Arrow cannot hold as DLT would (nested values, mixed types) goes to DLT as rows, and so does the rest of the partition. `run_partitioned_sql_batches` and `column_hints` are exported
- phlo-api: roles are only in `access/roles.yaml`, and a change to the files in `access/` applies without a restart
- phlo: someone who is in `roles.yaml` has exactly the roles that it gives them, whatever groups they are in, and can be in it by email address
- phlo: analysts can run notebooks, in projects that get the starting rules from now on
- ci: start a pull request's tests without waiting for its commit and dependency checks
- phlo-api: with the project's rules in force, a person's roles count for every scope but `admin`, and a token that names a scope can do no more than it says
- `phlo run` turns Python's cyclic garbage collector off while the run process loads Dagster and the project's definitions, then freezes what it loaded and turns the collector back on before the run executes. Loading allocates millions of long-lived objects, and the collector walked them about 700 times for nothing. In a medium lakehouse (25 dlt assets, 50 dbt models) a one-asset materialize went from 9.9 s to 8.7 s and the 50-model dbt group from 20.5 s to 17.0 s.
- phlo-superset: `SUPERSET_TRINO_PASSWORD` is kept only in a project with Trino
- phlo-api: the log says why the query engine could not be asked
- phlo-observatory: put a heading for each domain in every list of tables, and show the domain on Home, runs, jobs, the map, models, Query, search and notifications
- phlo-observatory: show a table's domain and its owner as two things, in place of one "team"
- phlo-api: answer with `domain` and filter by it where routes had `team`
- phlo: `phlo tables list`, `inspect` and `history` work with every table store,
  so also on a puddle, a pond, Delta and ClickHouse. They no longer come from
  phlo-nessie. `history` still names the commits of a catalogue with branches,
  and an error now gives its reason
- phlo: `phlo tables inspect --json` names the column of each partition instead
  of its number
- tests: speed up `phlo-dlt` schema tests with `InMemoryCatalog`, cache
  `published_fleet` in `test_container_security`, and use `CSafeLoader` in
  `scripts/container_security.py`.
- tests: speed up `phlo-dagster` step-thread tests, `quality_algorithms`
  benchmark fixture reuse, and `phlo-iceberg` history adoption tests.
- tests: speed up `phlo-dbos` contested lock/cancel tests, `phlo-dagster` retry
  delay test, and 23 `tests/cli/` suites via opt-in `installed_once` manifest
  reuse; add domain-located Hypothesis property tests for `backup.cron`,
  `backup.prune`, `capabilities.refs`, `helpers.sql`, `redact_sensitive_text`,
  `pii`, `config.env`, `asset_selection`, and `ci_shard.balanced_shards`; update
  `SLOW_FILES` weights in `scripts/ci_shard.py`.
- phlo-dagster: a run's steps now run on threads instead of one worker process per step, so the definitions load once per process rather than once per step. On Linux, when many steps are ready at once they are split into batches over the run's process and up to one warm worker process per CPU. macOS hosts, which ran every step one at a time, now run them on threads of the run's process. On the scale envelope at 0.25 (fresh lakehouse, 4 vCPU), 25 small ingestion assets fell from 28.8 s to 13.1 s and the Python CPU the whole pipeline used from 70 s to about 31 s. `PHLO_FORCE_IN_PROCESS_EXECUTOR` and `PHLO_FORCE_MULTIPROCESS_EXECUTOR` keep the old behaviours
- phlo-dbt: generated dbt profiles use 8 threads instead of 2 (`DBT_QUERY_THREADS`); dbt's threads mostly wait on the query engine
- phlo-dlt: staged rows get their `_phlo_row_id` ULIDs from one vectorised call instead of a Python object per row (250k rows: 0.7 s to 0.08 s)
- phlo-iceberg: a merge skips its per-key delete when the table's file bounds show no file can hold an incoming key, as on a first load or a new day's keys (a 250k-row merge into a new partition: 6 s to 2.2 s)
- phlo: capability discovery is reused while the installed plugins, environment and project configuration are unchanged, so the steps of one run share one discovery
- The descriptions of all tools say what they do in this project. Each was checked against the code, and most of them by adding the tool.
- Adding Grafana brings Prometheus, Loki, Alloy and the PostgreSQL exporter. Adding Alloy brings Loki, and adding Snowflake, BigQuery or Databricks brings Sling.
- phlo-observatory: the Tools page counts the tools that cannot work in the project apart from those you can add, and says where to change what is not on the list
- phlo-transform: the engine's messages write phlo in lowercase and use the glossary's words.
- phlo-trino: run Trino 484. The `trino` and `trino-preview` services start Trino's own launcher (484 removed `run-trino`), `node.properties` names the node after the container hostname, and the healthchecks and entrypoint scripts no longer need `grep`, `sed` or `awk`, which the hardened 484 image does not ship. Query-usage ingest now accepts Trino 484 events. Trino 484 keeps the case of user names in `GRANT` and `REVOKE`.
- phlo: list a run on a private copy in `phlo logs --runs` with a mark, and leave it out of the
  history that `phlo logs` and `phlo why` judge live runs by
- phlo: `SessionQueryEngine.engine_session` takes a `ref`, and gives a session on that private copy
- phlo: every orchestrator refuses to write to a private copy outside the run that owns it, and
  refuses an asset there that has not said it can build on one
- phlo-observatory: Home and the table pages mark the same unusual loads as the
  alerts do. They compare with the loads of the last 100 days, by weekday and
  hour, instead of with those of the last week
- phlo-observatory: the Upgrades page checks for a newer phlo when you open it, and shows one thing at a time: the check, that phlo is up to date, or what is new
- phlo-observatory: the release notes on the Upgrades page are open and use the whole width, below how many changes there are and how much newer they are
- phlo: an issue tracker from another package now needs a `close` method
- phlo: phlo now tidies tables and deletes old data itself while it is
  running. These jobs no longer appear among the runs of Dagster, Airflow or
  DBOS. `phlo upkeep` and the Upkeep page show when they run and how they
  went. `schedules.tidy` still sets the time for tidying, and the new
  `upkeep.old_data` sets the time for deleting old data. With `helper: false`,
  run `phlo storage tidy --all` and `phlo retention run` from a scheduler of
  your own
- phlo: `phlo services start` starts phlo's helper in every project, unless
  `helper: false` is set
- phlo: phlo now makes scheduled backups itself while it is running, instead of
  through a crontab line for each project. They follow the project's
  `timezone`. If one is missed, phlo makes it soon after it is running again.
  Run `phlo backup schedule enable` once in each project where they were on
- phlo: the docs install and run phlo with `uvx`, `uv add` and `uv run`, so no virtual environment has to be activated and `uv sync` no longer removes a package added by hand
- phlo: `phlo wap list --json` lists runs that failed or are held too; `candidate` is set only for
  those that wait for a person
- phlo: the WAP report records `evidence_completeness`, `missing_evidence` and the composed `evidence_profile` after promotion; the release golden path requires a promoted run to be complete.
- phlo-dagster: the `dagster.terminal` contribution is proven by the terminal event, not a lineage stage.
- phlo: the WAP transform requirement follows the engine a run used (dbt or phlo-transform) rather than the project's selected transformation provider (ADR 0125 replaces ADR 0126's transform slot).
- phlo-dagster: a WAP launch can mix unpartitioned assets with assets that share one partitioning, as Dagster runs them without WAP. `phlo run --select`, `phlo backfill --select`, WAP cron schedules and watch sensors run seeds, daily marts and exports as one run published as one commit; the partitioned assets build the partition and the rest are rebuilt whole (in each partition's run for a backfill). Only two different partitionings in one selection are refused. Assets on one cron no longer split into a WAP schedule per partitioning.
- WAP runs whose target moved after launch are rebased onto the target and published when they changed different tables, instead of being held as `target_hash_drift`. Overlapping scheduled, watched and manual runs now all publish (ADR 0128). Nessie offers this as `rebase_branch`.
- WAP runs of the same assets no longer block each other: a schedule tick, watched change, `phlo run` or backfill partition whose assets an earlier run is still writing waits in a launch queue and launches once that run settles, and later ticks join the launch already waiting (Dagster's `phlo_wap_queued_launches` sensor; Airflow's `start_batch` waits).
- A fresh process no longer rebuilds capability providers on its second discovery, which made held runs fail with `wap_launch_context_invalid` ("WAP process catalogue does not match launch context").
- phlo: `phlo services init --force` and `phlo services add`/`remove` no longer drop hand edits to generated files without a word. They list each edited file and the lines that changed, name the `phlo.yaml` setting that controls a line when the service declares one (service definitions gain `file_settings`; Trino declares its guardrails, TLS and sign-in lines), point at a file override otherwise, and keep the edited copy in `.phlo/replaced-edits/<time>/` (#1538).
- phlo-observatory: in a project without containers, the Upgrades page looks for newer packages first, and upgrades to those that it showed
- phlo-api: the Query page and SQL cells check the rules for every table that a query reads, so a role with a rule for one schema can query that schema and sees only its tables
- Step workers for phlo's definitions now start with Python's garbage collector paused, as the `phlo run` run process already does. The forkserver pauses it before preloading Dagster, dlt and pandas, and each worker resumes it once its definitions are loaded. Workers for any other code location collect as usual. In a medium lakehouse, materializing 25 small dlt assets went from 43.8 s to 38.5 s.

#### Removed
- phlo-mcp: `--enable-write-tools`, `PHLO_MCP_ENABLE_WRITE_TOOLS` and the tools that changed things without a person, such as `materialize_asset`; use `do_action`
- phlo-airbyte: the `airbyte`, `airbyte-temporal`, `airbyte-manifest` and
  `airbyte-bootloader` services, the `airbyte` runtime resource, and the
  `AIRBYTE_HOST`, `AIRBYTE_PORT`, `AIRBYTE_SYNC_TIMEOUT_SECONDS` settings (a
  connection's `max_runtime_seconds` bounds its sync).
- phlo-trino: the code that wrote grants in Trino, which takes none for the tables that phlo makes, so it never worked. `access_policies` hide rows and columns there
- phlo-openmetadata: `LineageExtractor`, `QualityCheckPublisher`, `QualityCheckMapper` and client methods that nothing in phlo used
- phlo-hasura: metadata diff and merge helpers, permission export and `RoleHierarchy`, which nothing used and which gave weaker roles the rights of stronger ones
- phlo: `phlo --quiet`, which never changed any output
- phlo-clickhouse: `CLICKHOUSE_HTTPS_PORT`, `CLICKHOUSE_TLS_CERT_FILE`, `CLICKHOUSE_TLS_KEY_FILE`, `CLICKHOUSE_MAX_MEMORY_USAGE` and `CLICKHOUSE_MAX_SERVER_MEMORY_USAGE_RATIO`, which did nothing
- phlo: remove `phlo authz revert`, which worked for one service of four and needed ids that no
  command showed. Change the rules back and run `phlo authz sync` instead.
- phlo: remove `--environment` from `phlo authz plan`, `sync` and `verify`. It did nothing.
- phlo: remove `quality_threshold`, `max_failures` and `notify` from `SLA`. Nothing used them. Use
  `warn_threshold` on a check, and `phlo alerts on` to be told.
- phlo: remove the `PHLO_AUTHENTICATION_METHOD` name of `PHLO_AUTHENTICATION_PROVIDER`.
- phlo: remove eight error codes, and the exceptions behind them, that no failure ever showed.
- ci: the daily dependency scan and its issues, the daily scan of vendor images,
  and the daily repeats of checks that already run on pull requests
- phlo-postgrest: `phlo postgrest setup-auth`, which failed in every project and left two accounts with well-known passwords behind. PostgREST checks tokens itself with `jwt-secret`
- phlo: `TransformationProviderPlugin.get_image_build_args` and the service manifest `build.local_args` key; use an `ImageBuildContribution` instead.
- phlo-mcp: `search_run_logs`, `follow_run_logs` and `get_run_status`; use `get_run_logs` and `get_run`
- phlo: `phlo.metrics.MetricsCollector` and its Postgres, Nessie, Prometheus and query engine settings (`METRICS_QUERY_ENGINE`, `METRICS_QUERY_CATALOG`)
- phlo-api, phlo-mcp: a backfill no longer takes `partition_set_name`; phlo asks
  the orchestrator for it
- phlo-observatory: the "Harder states" page, which showed made-up examples
- phlo-transform: the editor it added to Observatory, with `.phlo/editors`. The Models page replaces it for every transformation provider
- phlo-api: `/api/v1/notebooks/promote` and `PHLO_NOTEBOOK_MODELS_DIR`. A query becomes a model through a change
- phlo: `phlo dataset migrate-overlay`, and the old file of dataset states that it read
- phlo-observatory: the settings that turned Query, Notebooks, Reports and Models off. What is installed decides
- phlo-dagster, phlo-lineage, phlo-loki, phlo-pandera, phlo-trino: the Observatory extensions, and
  the `observatory` extra. Their menu entries led to pages that do not exist or that Observatory
  has itself.
- phlo-observatory: the Incidents pages, with their kinds, severities, follow-ups and kept queries. Problems take their place. Incidents that a lakehouse already has are not kept
- phlo-api: `/api/v1/incidents`
- phlo-mcp: the tools for incidents
- phlo: four settings about incidents and who hears of them: opening one when a table is late, holding what is built from it, and telling owners and consumers. `alerts:` says who hears of what
- phlo-dagster: the sensor that opened an incident for a late table
- phlo: `DAILY_TIMEZONE` in `phlo.orchestrators.partition_keys` and `phlo_dagster.partition_keys`; use `partition_timezone()`
- phlo: the extras `ducklake`, `ducklake-core` and `lakehouse-core`
- phlo-pandera: `target_table` and `hash_algorithm` of `ChecksumReconciliationCheck`, and `group` of `phlo.quality.pandera`,
  which did nothing
- repo: remove the Amp project plugin (`.amp/`), the Cloudflare GitHub writer
  (`apps/phlo-github-writer`), the Amp workspace scripts (`.agents/setup`,
  `.agents/resume`) and their CI lane
- phlo-dbt: `phlo dbt publishing scaffold`; it wrote a `publishing.yaml` that nothing read
- phlo-dbt: `phlo dbt publishing scaffold --iceberg-schema`, deprecated in 0.20.0; use `--physical-schema`
- docs: the second documentation site at phlohouse.github.io/phlo and its build (`pymdx`, `make docs-build`,
  `make docs-dev`). The documentation is at phlohouse.com/docs. Pull requests still check links, diagrams and
  the list of decision records.
- phlo, phlo-transform: `phlo.transform.sql` and the `phlo.transform` module. Running one of these assets
  reported success without running its SQL. Write the model as a `.sql` file for phlo-transform or dbt
- phlo-api: the old pipeline wizard, search, actions and overview of Observatory, which no page and no address has used since they were replaced
- phlo-api: the setting `PHLO_WORKFLOW_WIZARD_SECRET`, which only the old pipeline wizard read
- The `get_run_status` and `get_materialization_history` methods of orchestrator operations providers, which nothing called
- phlo: the settings `PHLO_NO_AUTO_DISCOVER` and `PLUGINS_AUTO_DISCOVER`, which did nothing: phlo loads plugins when something asks for them
- phlo-dbt: `phlo_dbt.dbt_inject` and `phlo_dbt.dbt_schema`, phlo-dlt: `validate_with_pandera`, and phlo-trino: `trino_type_to_pandas`, which nothing in phlo used
- phlo-dagster: the second, unreachable `phlo logs` and the unused `failure_alert_sensor`
- phlo: `ENVIRONMENT` no longer stands in for `PHLO_ENVIRONMENT`; it changed the logs but not the security checks
- phlo: `container_name`, `service_name`, `host` and `internal_host` under `infrastructure.services`, which stopped `phlo services init`; the block takes the keys that `services` takes
- phlo: `infrastructure.container_naming_pattern`, `network.name` and `network.driver`, which did not change any container or network
- phlo: `PHLO_DEPLOYMENT_ID`, which nothing read
- phlo-nessie, phlo-trino, phlo-grafana, phlo-prometheus: `NESSIE_VERSION`, `TRINO_VERSION`, `GRAFANA_VERSION` and `PROMETHEUS_VERSION`, which did not choose the version that runs
- phlo-trino: `TRINO_QUERY_CACHE_ENABLED`, `TRINO_QUERY_CACHE_MAX_SIZE` and `TRINO_QUERY_CACHE_TTL`, which did not turn on a cache
- phlo-postgres: `POSTGRES_SSL_CERT_FILE`, `POSTGRES_SSL_KEY_FILE` and `POSTGRES_SSL_CA_FILE`, which did not reach PostgreSQL; `tls:` in phlo.yaml turns on TLS
- phlo-kafka: `KAFKA_SCHEMA_POLICY` and `KAFKA_DEAD_LETTER_RETENTION_MS`, which nothing read
- phlo-iceberg, phlo-delta: `ICEBERG_STAGING_PATH`, `DELTA_STAGING_PATH` and `DELTA_DEFAULT_NAMESPACE`, which nothing read
- phlo-openmetadata, phlo-sling, phlo-polaris: `OPENMETADATA_SYNC_INTERVAL_SECONDS`, `SLING_CONNECTIONS_DIR` and `POLARIS_QUERY_ENGINE`, which nothing read
- phlo-api, phlo-observatory: invitations and the members kept in the database; give someone a role by their email address instead
- phlo: `phlo authz identity`, which `phlo authz sql` replaces
- phlo-nessie: remove the `iceberg-cli` extra, which only the old `phlo tables`
  needed

#### Fixed
- phlo: stop warning that a scheduled run may use a change that is not live
- phlo: recognise DuckDB's error about a missing column as a missing column
- phlo-transform: build the other models of a run when one names a column that does not exist. Before, the mistake stopped all of them
- phlo: `shop.py repair` in the course gives a bad item its old quantity back, where it always made it 1
- phlo: The first start after an upgrade without containers gives roles and access rules from before 0.21 today's permission names. If the services do not start, those files go back to `.phlo/authorization/`.
- phlo-trino: an `access_policies` entry for one `catalog` hides nothing in another, and a user whom one entry about roles spares by name no longer gets its masks because of a second entry
- phlo: `phlo services restart` also restarts the services that `phlo services start --native` runs beside containers, and starts no container in their place
- phlo-api: `SHOW MASKS` says what is wrong with invalid `access_policies`
- phlo: `phlo services start --native` starts a lake: what a container needs, such as PostgreSQL for Nessie, runs in a container too
- phlo-api: a data frame column that mixes decimals and whole numbers is saved with its whole numbers as they are
- phlo: a package that `phlo services add` or `phlo plugin install` adds to a project is no longer pinned to one version in `pyproject.toml`; the lock holds the exact version. The pin stopped an update of a project whose phlo comes from GitHub, and kept the package behind in others
- repo: the agent workflows accept the OpenCode client ID as a repository
  variable or secret named `OPENCODE_CLIENT_ID`; a client ID saved as a secret
  was ignored, so every run skipped itself
- repo: agent review comments no longer repeat the hidden review marker when
  the model copies it from its previous comment
- repo: agent maintenance no longer fails after the agent finishes: collecting
  its changes named the git-ignored `.artifacts` folder, which `git add`
  rejects; the agent may also use scratch files under `/tmp`
- phlo: `phlo semantic query` works in a project that declares no environments, such as a puddle
- phlo-mcp: agents can cancel a run that still waits, and a trace that cannot be read is no longer
  reported as a run without one.
- phlo-mcp: `get_model_source` and `save_model_change` take a model's name as `list_models` shows it.
- phlo-mcp: the server finds the API on the project's `PHLO_API_PORT`.
- phlo-api: a refused request says which field is wrong and why.
- phlo-api: a run for a partition that the table does not have is refused, not started.
- phlo-dlt: checking a pipeline no longer asks a load without partitions for `partition_date`.
- `phlo authz validate` also says when the query engine cannot enforce `access_policies`.
- `phlo env export` in a project without containers says so instead of failing with a traceback.
- phlo-api: a request to turn alerts on in Observatory no longer asks for "Values", which it never needed. Undoing one stops the alerts in Observatory, and leaves an address that alerts also go to
- phlo-observatory: when Flo or another agent asks for something that takes a password, an address or a key, the card names each thing and says what it is
- `ai_` functions: refuse a sample of rows (`USING SAMPLE`, `WHERE random() < 0.1`), which gave
  empty answers because the rows were others when the query ran, and point to
  `ORDER BY random() LIMIT 100`
- `ai_` functions: a run no longer fails when the model's answer to its only new text cannot be read.
  That row gets `NULL` and a warning, as with more texts
- `ai_` functions: work on a field of a column (`payload.body`), and beside a `GROUP BY` of a column
  that has the name of the answer
- phlo services: `phlo services start` names services that `phlo.yaml` enables
  but no installed package provides any more, and `phlo services remove` can
  remove such a name.
- phlo-airbyte: `phlo airbyte` commands exit non-zero with the reason when
  Airbyte is unreachable or refuses them, instead of crashing.
- phlo-airbyte: the wheel now ships the `airbyte-temporal`, `airbyte-manifest` and `airbyte-bootloader` service definitions, so an install from PyPI can start Airbyte
- phlo: `phlo logs` gives runs whose ids share their start (Airflow's `manual__<time>`) distinct short ids.
- phlo: discovery fails when a provider the project uses cannot set up (for example a dbt project whose manifest cannot be built) instead of quietly leaving its assets out.
- phlo-dbt: dbt runs from the interpreter's environment, so a scheduler started without its virtual environment on PATH still finds it; a failed parse is logged with dbt's output.
- phlo-observatory: Vite 8.4 (fixes a critical advisory in 8.3.5).
- phlo-api: moving the unversioned routes to /api/v1 no longer empties the routers it unmounts them from, so a router included in another app (or a test) keeps its routes.
- phlo: the Dagster console-level sweep no longer fails a run when a live object resolves its class lazily (Airflow's operators import cloudpickle that way).
- phlo-airflow: a WAP batch that started no run is failed instead of published.
- phlo: run reconciliation no longer fails on catalogue changes stored with a publisher's outcome (`promoted`, `rejected_quality`, `skipped_quality_evidence_unavailable`); they read as the merge result, so promoted WAP runs finish.
- phlo: a WAP run that merged and cleaned up but was not yet reconciled is retried instead of staying `promotion_pending`.
- phlo-dagster: a table later than its `freshness_hours` sends an alert on Dagster, once each time it becomes late
- phlo: `phlo governance check`, `phlo governance export` and the `phlo products` commands read the project's own pipelines, instead of passing or listing nothing unless each module was named
- phlo-transform: a model's `-- @owner` is recorded on its asset
- phlo: keep an alert that a destination does not take and send it to that destination again later;
  on DBOS and Airflow it was lost, and one broken destination made the others repeat it every minute
- phlo: take passwords out of errors before they go to alert destinations, the run journal and observers
- phlo: show a run with several assets as running until all of them are done in `phlo logs --runs`,
  `phlo why`, `phlo metrics` and `phlo monitor`
- phlo: name the error that the project's code raised as the cause of a failed dlt load
- phlo: report an unusual load after a longer gap, and no old ones after alerts were off
- phlo: go on writing the run journal once a full disk has room again
- phlo: refuse options of `phlo logs` that do not go together, and say why `phlo metrics export`
  cannot write its file
- phlo-monitor: start in a project without environments, and give Airflow runs short names that differ
- phlo-alerting: send to email addresses with a plus sign, show `<` and `&` in Slack, and keep the
  PagerDuty key out of `phlo alerts status`
- phlo-dagster: alert for every failed check when Dagster keeps its events in SQLite
- phlo-airflow: alert when the nightly retention job fails
- phlo-alerting: `phlo alerts off` restarts the services only when the address was in use. An address
  left among the secrets no longer cuts off a load.
- phlo-api: the tokens of `PHLO_API_TOKENS` work beside a sign-in service, as the reference says.
- phlo-api: an incident opens again when its problem comes back after somebody resolved it.
- phlo-api: with `PHLO_PROJECT_NAME` set, people who are not administrators see the pages again.
- phlo-api: operators and developers can sign for what they may do, such as resolving an incident.
- phlo-api: whoever uploads a CSV file can also review and remove it.
- phlo-api: a change to a table made from files is refused before it is saved, and two changes at once
  no longer lose one of them.
- phlo-api: audit records name the project's roles, not the groups of the sign-in service.
- phlo-api: odd claims in a token, impossible notebook paths and NUL characters give a clear refusal
  instead of an error of the server.
- phlo-api, phlo-mcp: the list of contracts has the ones that phlo-transform and dbt models carry
  themselves.
- phlo-api, phlo-mcp: `diff_schema` and the API's schema comparison work for models, and on a puddle or
  pond for tables that each run builds again.
- phlo-ducklake: the history of a table that is built again goes back past the last build. Going back to
  an older version of such a table matches columns by name, and the API says which column stops it when
  its type changed.
- phlo-api: old Flo chats and the record of what was sent go after `keep_days`, also when nobody
  asks anything. When rows, errors or logs may no longer be shown, earlier answers that used them are no
  longer sent with the next question.
- phlo: a query with an `ai_` function stops when the model's answers cannot be read ten times in a row.
- phlo: the security record says that a request was allowed when only some of its tables were refused.
- phlo-api: making a service account again works after giving it its role failed.
- phlo-mcp: `phlo mcp install vscode` and `phlo mcp install amp` write to the files that those programs
  read, and leave a settings file with comments alone.
- phlo-api: the development container (`PHLO_DEV_MODE`) installs what the workspace phlo itself depends on. Without that, a new dependency of phlo left out the orchestrator, and starting a run failed
- phlo-api: a run, retry, cancel or backfill that is refused because no orchestrator is installed answers 503 and no longer locks its target
- phlo: when a feature lacks a provider, such as an orchestrator, the error names the installed packages that did not load, and why
- api: service health finds the orchestrator again after capabilities were reloaded,
  instead of reporting it as unknown until a restart
- phlo: importing Pandera set `PYARROW_IGNORE_TIMEZONE=1` for the whole process, so pyarrow stored timezone-aware datetimes built from Python values at their local wall-clock time as UTC (12:00+02:00 became 12:00 UTC instead of 10:00 UTC). This affected `phlo migrate tables` copies from sources that return non-UTC timestamps, Kafka and Polaris rows built with `Table.from_pylist`, and user code doing the same. Importing phlo now clears the switch, before or after Pandera, unless PySpark (which needs it) is installed
- phlo-clickhouse: the read-only path takes queries of up to 4 MB, as the other engines take 1 MB
  and more
- phlo-observatory: an answer that was stopped shows what it had done or offered until then.
- phlo-observatory: a chat whose answer makes phlo start again follows it when phlo is back, and no longer
  stays stuck.
- phlo-api: a request for an empty command is refused when it is made, and not when it is approved.
- phlo-api: planning the load of a CSV file and reading its result again wait for a person, since both
  change what phlo keeps about the load.
- phlo-api: a step that uses the result of an earlier step shows that result, and asks for a signature
  where it needs one, before it runs. A command or a file has to be written out.
- phlo-api: a plan stops before a step that deletes a file of the project.
- phlo-observatory: a key that an action can do without is optional when you approve it.
- phlo-dbt: descriptions for many models in one YAML file are now written all at once. Before, this took minutes for a large file
- observatory: Home no longer counts a table as missing a description after someone has described it
- phlo-api: refuse to make an issue for a problem that is over.
- phlo-nessie: do not offer to take single columns between two tables that only share
  a name.
- phlo-observatory: say in the bell that someone made an issue or looked into a problem.
- phlo-observatory: when you make one of the models that Flo suggested, the others stay. So do
  suggested metrics and drafted descriptions. They are still there after you leave the page or load
  it again, and those that you made link to their change.
- phlo-observatory: leaving the page no longer stops the model while it writes suggestions.
- observatory: going from Flo's own page to another page no longer puts the cursor in the chat
- phlo-api: Flo tells the model about every metric, also those made of other metrics,
  such as an average order value, and about filters on the parts of a metric,
  with each filter written over the table's own columns
- phlo-api: a model on your own computer reads the tables again less often, so it answers sooner
- phlo-api: let everything that Flo offers for a problem wait for its button, also
  what the project lets agents do without asking. "Look into it" changes nothing.
- phlo-api: keep what Flo says about a problem to the person who asked, when it
  builds on an earlier answer that used rows of data.
- phlo-observatory: link a code change that Flo adds to a report to its lines.
- observatory: the chat no longer says the same thing twice in one answer. What it says while it looks things up now stands in the list of what it looked up
- observatory: the chat no longer asks which environment you mean, or for other things that it can find out or choose. It says what it chose
- phlo-api: after an agent's request wrote a new model or load, the next step knows its table at once. Before, the chat said that there was no such table
- phlo: runs that failed because a file was missing, a different one each day, now count as one reason, and the page says which file and which days
- observatory: the chat hears which days are still not loaded, instead of only how often a load failed
- observatory: Flo no longer pulls you back down when you scroll up at the moment that its answer grows
- phlo-api: after an agent's step writes a file, the next step waits until every environment has read it. A change to a file that was there already counts too, and a file that adds no table no longer costs 20 seconds. An orchestrator that is away no longer stops the file from being written
- observatory: Flo's note that a page stayed open goes away with the next question
- observatory: when Flo could not send a question to the web, its card can be used again without reloading the page
- phlo-api: only a person can approve a question that Flo wants to look up on the web, not a program with a token. If the question could not be sent, the button works again
- phlo-api: after an agent's step deletes a file, the next step waits until the file is really gone for the orchestrator too
- phlo-dlt: a page of Observatory that opens while the API still loads a project's files waits for
  its dlt assets, instead of leaving them out.
- ci: the course's check of the nightly backup has phlo's helper make it, now that cron no longer does.
- phlo-minio: a rule that `phlo authz sync` copies also covers the files of Delta and DuckLake tables, wherever their folder is
- phlo-minio: a rule that would open another table store's folder is refused, and a bucket name may have a hyphen
- phlo: regulated mode no longer reports every access rule as missing from every service at startup, and names a rule that a service refuses
- phlo: `phlo authz sync` works for a rule on a schema, such as `sales.*`; one refused grant no longer stops the ones after it
- phlo: `phlo authz plan`, `sync` and `verify` cover the services that the project runs, not every installed package
- phlo-trino: Iceberg and Delta tables take no grants, which `phlo authz sync` now says instead of failing
- phlo: `phlo authz plan`, `sync` and `verify` with `--path` use the services of that project, not of the current folder
- phlo-minio: `phlo authz sync` creates the group of a role, and its rules name the folder where the tables are
- phlo-minio: a rule for one table no longer opens tables whose name starts the same
- phlo-nessie: `phlo authz sync` says when Nessie does not follow its rules yet, and when it needs a restart
- phlo-duckdb: with TLS on, DuckDB could not reach Nessie's Iceberg catalogue over HTTPS (it ignores SSL_CERT_FILE); it now trusts the stack's CA bundle
- phlo: `phlo backup create` no longer writes every volume archive a second time into the container engine's log. The helper containers streamed whole volumes on stdout and Docker's default `json-file` log driver stored that stream again at about four times its size, which could fill the disk (on WSL 2, the Windows system drive) and crash the machine. Helpers now run with `--log-driver none`.
- `phlo backup schedule enable` no longer writes `backup.schedule` to `phlo.yaml` when the schedule cannot be installed, and says at once that a project without containers is backed up by copying its folder.
- `phlo backup create` returns once the services it stopped are ready again; before, it returned while some were still starting, so an API query straight after a backup failed with "Query engine is unavailable"
- phlo-observatory: the Backups page shows the warnings of a backup or restore that is done, such as a service that is not ready yet
- phlo: `phlo backup create` names a service that did not answer before the backup and still does not
- phlo: the preview of `phlo restore --keep-current` repeats `--keep-current` in the command to run next
- phlo: a backup made with `--online` while services wrote to PostgreSQL could not be restored, because its row counts were taken after the dump
- phlo: pruning a bucket that several projects share deleted the backups of the other projects
- phlo: pruning could delete the last whole backup when a newer one was damaged, also when the newer one is an incomplete one in a bucket, or a copied folder
- phlo: a restore could clear the project's state and then fail, on a link to an absolute path or a full disk. It now checks first, and puts everything back when it fails
- phlo: a backup of a project whose state holds a link that cannot be restored was reported as good. It is now refused, with the path
- phlo: `--remote` used a damaged local copy of a backup instead of downloading it again
- phlo: `phlo backup create --target` closed an existing shared folder to everyone else
- phlo: a linked state folder ended a backup with a Python traceback and without an alert
- phlo: deleting a backup from a bucket could leave its files behind when its manifest could not be read
- phlo: the warning about sending backups to the project's own object store knew only MinIO
- phlo: a load that ran during `phlo upgrade` made the upgrade fail and roll back
- phlo: `phlo migrate run` gave the first column of an Excel CSV file a wrong name, kept the old rows when it overwrote a table from a file without rows, and loaded rows that are longer than the header
- phlo: `phlo migrate schema` could pick the schema of another table whose name contains this one's
- phlo-api: a load of older days, and a job started on Airflow or DBOS, keep who started them
- phlo-api: a table that is tried again shows as running, and no longer as failed
- phlo-nessie, phlo-iceberg: a branch with a slash in its name (`feature/new-model`)
  works everywhere, not only in `phlo branch`
- phlo-nessie: a refused or failed answer from Nessie is an error, and no longer
  reads as a branch that does not exist
- phlo-nessie: the catalogue scanner finds the tables through Nessie itself, so
  OpenMetadata sync works without a query engine
- phlo-polaris: `phlo polaris migrate-from-nessie --confirm` is accepted as
  documented and registers the tables; it and `phlo polaris bootstrap` exit with an
  error when something fails
- phlo: a sign-in token with letters outside ASCII is refused instead of ending in a server error, and no message repeats a token
- phlo: `PHLO_AUTH_STATIC_USERS` that is not valid JSON, or names a user without a subject, is refused; before, phlo.yaml's users or the token itself took its place
- phlo: a run whose catalogue does not answer while it is published waits and is tried again, on Nessie and on DuckLake; before, it was held as if someone else had published
- phlo-openmetadata: check results reach OpenMetadata; the address that phlo used no longer exists there, and phlo skipped them without a word. Lineage and checks name tables as OpenMetadata does
- phlo-openmetadata: the health check gives up after its timeout
- phlo-hasura: `phlo hasura relationships --json` and `permissions --json` work, and `order_identity_id` gives the relationship `order_identity`
- phlo-hasura: foreign keys of two tables whose constraints share a name are no longer mixed up, and a key to a table in another schema gets its relationship
- phlo-alerting: values in an email are escaped, its server's certificate is checked, and the address of a Slack webhook is not written to the log
- phlo-polaris: a principal for which Polaris returns no credentials is an error instead of being saved without them
- phlo-nessie: a rebase that Nessie could not answer is tried again instead of counting as a conflict, and the table scan quotes names
- phlo-postgrest: the database password is no longer visible in the list of processes, and settings may contain `#` inside quotes
- phlo-lineage: quotes in a name no longer break the Graphviz export
- phlo-airflow: `phlo run` no longer reports another asset's rows and checks as the result of the run
- phlo-transform, phlo-catalog-plugin: a run no longer lists the models that
  another model reads a second time in phlo-catalog, under their bare names
- phlo-transform, phlo-dbt, phlo-catalog-plugin: the results of a model's tests
  show in phlo-catalog, also when a failed test stops the build
- phlo-catalog-plugin: **Tools** in Observatory opens the Catalogue page. It
  opened `localhost:8085`, which has no page
- phlo-observatory: removing an owner in the catalogue updates the page. The
  owner was removed, but stayed on the page until it was loaded again
- phlo-duckdb: queries read tables whose files are in a bucket over HTTPS, such
  as Cloudflare R2. DuckDB was not allowed to read the computer's certificates
- observatory: editing a change can no longer make it larger than phlo can store. Before, a change that grew too large disappeared from the list
- observatory: Home and the table lists now show a project's first change as soon as it is live. Before, they could show the old descriptions for up to five minutes
- phlo: `phlo assistant chat` and the setup in Observatory keep the chat's model when your own server has a
  model with the same name. Before, the chat said that no model was chosen
- phlo-api: Flo no longer says that the API stopped when one look-up takes longer than 45
  seconds, as the first list of phlo's commands can on a slow machine
- observatory: the chat with Flo stays at its newest line while it looks things up. Before, it stopped following when tools were used. If you scroll up to read, it leaves you there
- phlo-duckdb: a query may write `schema.table.column` for a table with hidden columns or rows.
- phlo-dagster: in a development container, a package that the project does not use no longer registers its plugins. phlo-stencil did, without the libraries it needs, so every files source failed
- phlo-ducklake: a rollback to a version with a column whose name another column has since taken says so, instead of failing with DuckDB's own error
- phlo-transform: a build that is refused shows `PhloConfigError (PHLO-005)` again, as the guides say, instead of an internal name
- images: the API, Dagster, Airflow and DBOS images no longer carry the package
  installer's download cache in a hidden layer, so they are smaller to download
- clickhouse: installing the package brings Pandera, which its schema conversion needs
- duckdb: installing the package brings fsspec, which reading files from object
  storage needs
- kafka: installing the package brings PyArrow, which writing batches needs
- dagster: the `postgres` extra installs what the pooled PostgreSQL storage needs
- dlt: the `pandera` extra installs what schema validation needs
- pandera: the `dlt` extra installs what reading a schema from data needs, and the
  command says so when dlt is missing
- testing: the `warehouses` extra installs what the warehouse emulators need
- ci: Nightly no longer runs on macOS, where GitHub often has no runner free, so it is no longer red with nothing broken
- ci: an image upload that the registry loses is tried once more
- ci: `make check-quick` also runs the commit hooks, such as the spelling check and a syntax check of the workflows, on the changed files,
  and looks for unexplained lint exceptions in files not yet added to git
- development: a check that sets up Docker twice no longer fails because systemd
  refuses to start it again so soon
- phlo: running any phlo command, even `--help` or `--version`, outside a project no longer creates `.phlo/logs` in the current folder; inside a project the log file is created on the first record
- phlo: `phlo authz identity <command> --help` works without `--api-url`
- phlo: help examples keep one command per line, and Markdown code fences no longer show in help
- phlo: commands that need the settings store say to start the stack instead of printing a traceback (`phlo trino` outside a running stack)
- phlo: a command that needs a credential the project never generated now says how to set it and exits 1, instead of printing a traceback (or "Unexpected command failure" with `--json`)
- phlo: `services remove --json` reports `stopped` from what happened and warns when the service could not be stopped, instead of always saying it stopped
- phlo: `test --json` keeps pytest's stderr in the result, and its last line is the error when pytest fails
- phlo: `authz verify --json` names the drifted backends in `errors`
- phlo: `lineage export` and `lineage column` commands now exit 1 with a recovery step when the lineage graph is empty or no lineage database is configured, as their help already said
- phlo: `schema validate` reports a file it cannot load, or one with no schemas, as an error with a recovery step
- phlo: `phlo schema validate` found no schemas in files that use `pandera.pandas` models such as `PhloSchema`, and listed imported base classes as schemas
- phlo: `phlo pipeline create` says why it failed when it can't choose an authoring provider (pass `--provider`), instead of only "could not create pipeline"
- phlo-clickhouse: refuse a ref when asked for a table's state or to expire its history,
  instead of answering for the only copy that ClickHouse keeps
- phlo-clickhouse: a merge put its keys into SQL as text, so some keys broke the load or deleted other rows, and long loads failed. Keys now stay in a table
- phlo-clickhouse: a load that ClickHouse refuses no longer deletes the rows it was going to replace
- phlo-clickhouse: columns that may be empty are `Nullable`. An empty number was stored as 0, and an empty text or time failed the load
- phlo-clickhouse: decimals, lists, structs, times and dates before 1970 load. A value that a column cannot hold is refused and not changed
- phlo-clickhouse: `partition_spec` follows its transform, so `("ts", "day")` makes a partition per day
- phlo-clickhouse: the Query page and notebooks read every database of the project, not only `CLICKHOUSE_DB`
- phlo-clickhouse: retention refuses text dates that do not start like `2026-12-01`, which it compared as text
- phlo-clickhouse: dropped tables that cannot come back are not listed
- phlo-clickhouse: a table preview names its column types
- phlo-dbos: runs started with `phlo run` in a project without containers now reach ClickStack. They sent nothing
- phlo: each process of a project without containers has its own name in logs and traces. All were called `phlo`
- phlo: a load without a quality schema in the `schemas` folder no longer gives a `schema_contract_refresh_failed` warning
- phlo-otel: loads, models and publishes are counted once in the metrics, and not once more when they begin
- phlo-clickstack: services wait until ClickStack takes in data, and not only until its page opens
- phlo-clickstack: signing in to ClickStack opens it. It sent the browser to `http://localhost:8080`, where nothing answers
- phlo-clickstack: accounts, dashboards and saved searches made in ClickStack are kept when its container is made again. The first start with this version asks for an account once more
- ci: the nightly and release rehearsal issues now close themselves when a scheduled run, or a manual run on main, is green, and the arm64 smoke issue closes when the arm64 smoke passes in a later release promotion, instead of staying open until closed by hand
- phlo-api: a notebook kernel that takes longer than a second to start (a busy or slow host) is no longer reported as dead; the gateway waits while the kernel process is still running and reports a failure only once it has exited or the start timeout passes
- renovate: the pin that keeps CI's Python on the supported version now matches setup-python's `python-version`, so the weekly update no longer moves it to an unsupported Python
- phlo: services declared inline in `phlo.yaml` now start with a plain `phlo services start` when the local Observatory is set up, and `phlo services ports` lists them
- phlo: a published port without a host port (`127.0.0.1::4566`) no longer stops `phlo services start`
- phlo: `phlo authz plan` shows the services that it could not ask, and exits with 1 for them.
- phlo: `phlo authz plan`, `sync` and `verify` refuse a `--backend` that does not exist.
- phlo: `phlo authz sync` counts the grants that it took away, too.
- phlo: `phlo authz sql` refuses statements together with `--stdin`. It ignored them.
- phlo: `phlo change live` and `phlo change undo` with `--json` ask for `--yes`, like every
  command that replaces something. They went ahead without it.
- phlo: `phlo restore BACKUP --service NAME` is refused. It ignored the name and would have restored
  everything.
- phlo: `phlo try run MODEL --partition` says when the model has no partitions, or when the value is
  not a day. It showed a Python traceback, or built nothing for the day `banana`.
- phlo-catalog-plugin: `phlo catalog status`, `sync` and `export-yaml` say in one line that the
  service does not answer, or why it refused.
- phlo-dagster, phlo-airflow, phlo-dbos: `phlo run ASSET --select OTHER` is refused. It
  built only the selection.
- phlo-dagster: `phlo run --no-contract-refresh` is refused with Write-Audit-Publish on, and
  phlo-dbos refuses `--timeout` without `--wait`. Both did nothing.
- phlo-sling: `phlo sling run --replication FILE` refuses `--source`, `--target`, `--stream`,
  `--object` and `--mode`, which it ignored.
- phlo: `phlo pipeline create` says what is wrong with a `--field` or `--cron`, and checks the
  schedule. It refuses `--api-base-url` with `--source-kind partitioned-sql`, which has none.
- phlo: `phlo doctor --security` refuses `--verbose`, which it ignored.
- phlo: `phlo storage clear` without `--yes` ends with exit code 2 in a script, like other commands
  that delete something.
- phlo: a failed `phlo plugin install` shows whole lines of the reason.
- phlo: `phlo authz sql` in a project without access files names the command that writes them.
- phlo-transform: `phlo transform use` no longer tells a project without Dagster to restart Dagster.
- phlo-nessie: the read-only catalogue warned about `NESSIE_READER_S3_ENDPOINT` when `connect.host` is set even though a bucket outside the stack (the `object_store` block) is reached at its own address; a store inside the stack still gets the warning
- phlo: `phlo connect --reader/--catalog`, `phlo services add/remove` and backup restore regenerated the stack without the project's inline services (`type: inline` in phlo.yaml), so the next start failed with "service has neither an image nor a build context"
- phlo-ducklake, phlo-duckdb: secrets that a person saved for their own DuckDB no longer load into phlo's connections, where they made every operation start a new DuckDB
- phlo-transform: write a contract with every column of a model that has
  `select *` and more in it. It had only the columns that were written out
- phlo-duckdb: say `timestamp with time zone` for such a column, not `timestamp`,
  so that a contract written from it holds
- phlo-duckdb: let models on a puddle or pond use `now() - interval 1 day`
- phlo: `phlo contracts check` answers "no changes" for a table whose snapshots
  are all equal, instead of asking for a second one
- phlo-dbos: `phlo run` names the checks that failed without blocking in
  the line that says an asset is done
- docs: the course encrypts the shop's secrets before it sends the project to git. Encryption is a
  choice since the last changes to secrets, so letting the server read them failed.
- phlo: the `uvx` commands in the docs and in the hints name a supported Python, because uv could choose 3.15 and then had to compile dependencies
- phlo: `phlo upgrade` runs the target release on the Python that phlo already runs on
- phlo: the course says when to go back to your own user on the server, and shows the output that phlo gives now
- phlo: the install guide gives a command that does move a project to the newest phlo from GitHub
- phlo: after a command in a terminal changed the project's settings, Observatory's Storage
  page showed for a moment where the tables were before
- phlo-api: the Query page said that queries cannot run when the first answer took longer than
  4 seconds, as it can with a catalogue in MotherDuck
- phlo-dlt: the load that phlo writes for an uploaded CSV file finds the project again. Since the domain folders it looked for its contract inside `domains/` and failed.
- phlo-dbos: end `phlo run` as cancelled when Ctrl-C also stops a program that it
  runs, such as the phlo-transform engine. It could end as a failure, "phlo-transform
  produced no run report"
- Trino's healthcheck now also waits for Trino to finish starting. Trino reports `ACTIVE` while it is still loading its catalogues, and a query sent then fails with "Trino server is still initializing". Until now the Dagster services happened to start only after Trino and hid this; `phlo upgrade` checking table counts right after a start could hit it.
- phlo-dagster: `phlo run --select` refuses a group, tag or kind that no asset has, instead of building every asset or leaving that part out
- phlo-dagster: `phlo exports deliver` and `phlo retention run` find the project's pipelines again when they run in Dagster's container
- phlo-api: Write-Audit-Publish runs show in the Observatory's run list on Airflow, and one batch is
  listed once
- phlo-api: an asset that several jobs can run is materialized through the first of them, instead of
  being refused as having no unique job
- phlo-airflow: a failed check that is declared not blocking no longer stops a staged run from being
  published
- phlo-nessie: a staged run that changed nothing is published when its target moved meanwhile, instead
  of being held as `target_hash_drift`
- phlo-api, phlo-observatory: an asset can be materialized from the Observatory in a project whose
  table store has no branches (DuckLake), instead of being refused as "Nessie is unavailable"
- `phlo`: Ctrl-C while a command is still loading always stops it. Python could discard it, and
  `phlo run` then ran to its end
- `phlo doctor` checks every service the stack runs, including the API and the Observatory
- phlo-dbos: `phlo run` with the default SQLite run database ends about
  0.9 seconds sooner, and a resumed launch notices finished work sooner. Both
  waited out DBOS's one-second polls
- phlo: steps that run side by side in one process keep their own printed lines and debug detail in
  `phlo logs`, instead of each line appearing once per running step
- phlo: `phlo logs --run` shows the error of every failed step, not only the first, and
  `phlo why <asset>` explains that asset when several failed
- phlo: a check that runs as its own step (Airflow) is shown under its asset instead of as another
  attempt at it, and a run you cancelled is no longer listed as unusual
- phlo: `phlo why <asset>` answers for an asset that a provider built together with others in one
  step (dbt models on Airflow), instead of saying that it did not run
- phlo-dbt: `phlo dbt compile`, `run` and `test` on the host write the profile for the project's
  query engine; on DuckLake they tried to reach Trino
- phlo: the README of an Airflow project names Airflow's address instead of Dagster's
- phlo-alerting: a project without a local stack gets no "service health cannot be checked" alert
- phlo-dbos: a run that starts while another is writing its state to Postgres no
  longer fails with "deadlock detected"
- phlo-dbt: a dbt project whose model would write over a table one of its sources reads is refused at load instead of replacing the ingested rows
- phlo-duckdb: `phlo duckdb portability` now reports DuckDB date casts of timestamp text, which Trino rejects at run time
- phlo-dlt: an ingestion asset that returns a plain list of rows, a DataFrame or an Arrow table without a pyarrow table schema no longer fails with "Resource name is missing"
- phlo-ducklake: ingestion runs (plain and change-tracking merges) that start together on a new lakehouse no longer fail with "database is locked" or a DuckLake commit conflict, and a failed commit reports its own error instead of "cannot rollback - no transaction is active"
- phlo-dbt: a dbt test with `severity: warn` no longer stops a load when it fails
- phlo-dbt: an ephemeral model no longer makes its run fail
- phlo-dbt: each version of a versioned model is its own asset, named like `customers_v2`; two versions no longer share one
- phlo-dbt: a model whose name is also a folder, a project or a versioned model builds alone, not together with everything
  under that name
- phlo-dbt: a full rebuild of one table also works on DBOS and Airflow, and in a run with other models; it was ignored there
  and the old rows stayed
- phlo-dbt: a model waits for the seed that its relationship test reads, so the first run on a new lakehouse no longer fails
- phlo-dbt: a test that reads several models runs after the last of them is built
- phlo-dbt: a seed whose table is gone is loaded again, even when its file did not change
- phlo-dbt: a build that failed because another one created the same schema at that moment runs once more
- phlo-dbt: two dbt builds in one run both keep their manifest and results as evidence
- phlo-dbt: a new file in a custom model, seed, macro or test folder, or a change to `dependencies.yml`, is noticed
- phlo-dbt: when dbt cannot read a project or a build fails, the error says what dbt said
- migrate: keep dbt when a project that has both dbt and phlo-transform moves off a lake
- migrate: move a lake to a puddle also when its Observatory is stopped
- migrate: start every service of a lake or pond in a container after a move from a stack whose services ran without them, and when going back to one
- phlo-dbt: regenerating `profiles.yml` now replaces only phlo's own target output and default target. Targets and profiles a project adds, such as one for another warehouse, are kept, and a profile phlo did not write that is not valid YAML is refused rather than overwritten (#1541).
- phlo-dbt: the dbt compile that runs after `phlo services start` failed in every project, because the hook wrote the dbt profile on the host (with the host's published Trino port) for a compile that runs inside the Dagster container. The changed profile also made the first dbt run after each start parse the whole project again. The hook now leaves the container's profile alone.
- phlo-api: a dbt table's page in Observatory listed only the columns named in its YAML. It now lists every
  column that the table has, with its type.
- phlo-dagster: a table without a description no longer says "Execute capability asset logic".
- phlo-dbt: a seed or model that dbt cannot build now shows dbt's reason in the
  summary of the run, and a seed whose columns changed says to use
  `--full-refresh`
- phlo-dbt: `phlo dbt compile` installs the packages a project declares first
- phlo-dbt: `phlo dbt portability --compiled` no longer reports the database name that dbt itself writes
- phlo-dbt: accepted values and relationships written under `arguments:` are read
- phlo-dbt: making a query a model turns only the tables that dbt builds into `ref()`: a `with` name or a table of the same
  name in another schema is left alone, and versions, aliases, seeds and snapshots are found
- phlo-dbt: a description can be changed on one version of a versioned model
- phlo-dbt: `phlo dbt publishing scaffold` keeps the versions of a model apart
- phlo: the check of SQL for another engine keeps Jinja comments as they are, writes quotes inside text so that Trino reads
  them, and no longer stops on SQL it cannot read
- phlo: `phlo query` works, with a warning, when a dbt model or other asset of the project does not load
- phlo-iceberg: a `Decimal` field accepts decimal, whole and floating-point values that fit without losing a digit. Decimal values used to be refused.
- `phlo migrate schema plan` calls a type change safe only when Iceberg can make it, and says what to do otherwise. Changes such as a date to a timestamp were called safe and then failed.
- `phlo migrate schema apply` refuses to add a required column to an Iceberg table that has rows. It used to add the column as optional without a word.
- phlo-iceberg: a schema migration can widen a decimal column.
- phlo: a relative `@phlo.export` destination is relative to the project folder, not to the process's working directory, so the orchestrator and the CLI find the same published sets
- phlo: `phlo retention run --json` printed a second, failed result when it ran inside the orchestrator container; the container's result is now the command's result
- phlo-delta: a merge fails when the data has a column that the table does not have. Before, the
  column was left out without a word
- phlo-delta: `vacuum` deletes the files that it reports. Before, it only listed them
- phlo-delta: the merge key can have a space or capitals in its name
- phlo-delta: table statistics and `load_table_schema` work with current versions of `deltalake`
- phlo: `deduplication_method="last"` accepts empty values in the order column, and prefers a row
  that has one
- security: the daily dependency scan no longer blocks on an advisory whose
  only fix is a git commit or an older release line (orjson PYSEC-2026-4406
  has no fixed release for 3.10.6 to 3.13.0); it is reported as a notice until
  a fixed release exists for the locked version
- ci: Renovate updates npm lockfiles with npm 11, as the Observatory image
  build does; npm 12 refused the Tailwind WebAssembly package's bundled
  dependencies, so the weekly update PR carried stale lockfiles
- services: disabling a service also leaves out the default and profile
  services that depend on it. Disabling `minio` for RustFS kept `minio-setup`,
  whose dependency brought MinIO back into the stack
- phlo-api: a changed Docker context counts at once in Observatory. An engine that can't be reached
  no longer leaves an open socket behind on each read
- phlo: a dataset can be promoted and published. phlo never read the results of a table's checks, so
  it always said that the table had none. `pii=True` on a contract now also says how sensitive the
  data is.
- phlo: `@phlo.publish(approve=True)` holds the runs that write the table until a person approves
  them. It did nothing.
- phlo: the audit log has every command that changes the project or its services, with who ran it
  and whether it worked. It was empty unless Observatory or an assistant made the change.
- phlo: `phlo audit query` and `phlo audit tail` say when there is nothing, and read older files
  too.
- phlo: the package that `phlo plugin create` writes includes its `service.yaml` when it is built.
- phlo-mcp: `search_contracts` gives the matches after the first page, too. They were left out without
  a word.
- phlo-dlt: a load with `add_metadata_columns=False` and a `validation_schema` works. It failed,
  because the table asked for phlo's own columns.
- phlo-dlt: a load no longer says that a new column will not be written when it is.
- phlo-transform: a model that the engine refuses to build gives the reason, such as that it needs
  `--full-refresh`. It said `the engine reported status 'missing'`.
- phlo: `enabled` and `authorization` of a service under `infrastructure.services` count.
- phlo-api: the container reads the domains folder that `PHLO_DOMAINS_PATH` names in the shell.
- phlo-catalog-plugin: `phlo catalog` commands use `PHLO_CATALOG_PORT` when no address is set.
- phlo: a misspelled command with `--json` reports its error as JSON
- phlo: `phlo migrate stack` in a script stops and says to pass `--yes`, like other commands, and no longer waits for an answer
- phlo: `phlo authz sql --check` says first that nothing has changed yet
- phlo-monitor: the tables that a model reads, and the ones that read it, are separated by commas and no longer run together
- phlo-observatory: resolving an incident and loading a table in full no longer say that a second sign-in step is needed in a project that does not ask for one
- docs: the user of a project without sign-in is an administrator and can also change settings and access
- phlo-mcp: `phlo mcp install` writes a configuration that starts in a uv project
- init: the example in a new `phlo.yaml` names the `default` authorization backend. It named `opa`, which no package supplies.
- phlo-ducklake: keep every DuckDB extension in the project's folder. The first load
  downloaded one to `~/.duckdb` even when the project had it, so it failed without internet
- tests: the DuckDB-reads-Iceberg integration test also works when `MINIO_ROOT_PASSWORD` is set but empty; it sets the credential on the catalogue's settings instead of through the environment
- tests: the DuckDB-reads-Iceberg integration test gives the catalogue the local MinIO credentials instead of failing on a missing secret before it can skip on an unreachable Nessie
- phlo-duckdb: `phlo duckdb query --format csv` quotes values that contain a comma, a quote or a
  line break
- phlo-duckdb: `phlo duckdb query --json` keeps columns that have the same name, as `id` and `id_1`
- phlo: moving SQL from DuckDB to Trino finds what Trino refuses or reads differently, such as `median`, `any_value`,
  `log(100)`, `INTERVAL 1 DAY`, `ILIKE`, `QUALIFY` with `SELECT *`, `regexp_replace` without `'g'` and names reused in
  the same `SELECT`. It rewrites what it can and reports the rest; it used to pass about 50 of these without a word
- phlo-duckdb: a query or a change on the Query page that runs out of time, or is cancelled, always stops; before, the stop was lost when it came between two statements, and the change could still be made later
- phlo-dlt: a source whose records hold lists of objects no longer mixes dlt's child-table rows into the parent table. The run is refused with the field names and how to keep them (a JSON column hint or `max_table_nesting=0`).
- phlo-ducklake: reading a fresh project's lakehouse before its first write (for example a staged Sling load's schema probe) no longer fails on the missing catalogue file.
- phlo-ducklake: a rollback after a column was added, dropped or renamed puts every value in its
  own column, or refuses. Before, it could fail or fill the wrong columns
- phlo-ducklake: `phlo migrate tables --replace` takes over the source's columns when they changed,
  and keeps the old table if the copy fails
- phlo-ducklake: a new column in which every value is empty no longer fixes the wrong type
- phlo-ducklake: deletes, retention, rollbacks, imports and compaction are tried again when
  another writer was faster
- phlo-ducklake: a table is no longer created with a column type that it could never be loaded with
- phlo-ducklake: a column that differs from the table's only in capitals fails the load. Before,
  `drop_extra` stored empty values
- phlo-ducklake: tables with a dot in their name can be moved to another store
- phlo-dbt: `phlo dbt run`/`compile` and the services compile hook run dbt in the orchestrator container through `python -m phlo_dbt.exec_env`, which resolves the profile there and sets the variables it refers to before starting dbt. Before, a profile with `env_var()` credentials (a bucket data path's keys, or a password-bearing catalogue) failed in the container with "Env var required but not provided".
- phlo-ducklake: tables saved at the same moment by one process no longer hold
  each other up for five seconds at a time in a SQLite catalogue; they take turns
- phlo-ducklake: recording a load no longer gets slower as the lakehouse's history
  grows; finding a table's latest version read every snapshot of the lakehouse
- phlo-ducklake, phlo-duckdb: reads and writes in one process no longer block each other for
  five seconds in a SQLite catalogue, after which one of them failed
- phlo-ducklake: a table, view, database or secret created inside DuckDB itself,
  rather than in the lakehouse, is gone when the operation ends
- phlo-nessie: `phlo branch` commands reach the project's Nessie instead of always trying localhost:19120; `phlo branch diff` works with current Nessie, with branch names containing a slash, and lists every page; `phlo branch merge --dry-run` lists the tables that would change
- phlo-api: a table that exists only on the compared branch shows as added, not deleted
- phlo-iceberg: writes to one table at the same time (for example `phlo backfill --parallel`) retry on the new table version instead of failing with a commit conflict
- phlo-dbt, phlo-transform: a failed model shows the engine's own error in `phlo logs`, `phlo why` and the run, and dbt steps show the model's own build time and row count
- phlo-dlt: a failed contract names the columns and rules that broke, never the values
- phlo: a step that failed on a temporary error inside a library names that error, so repeated attempts are recognised as the same failure
- phlo-dagster: `phlo backfill` shows why each partition failed and the `phlo why` command for it, and `phlo why` suggests the partition to try again
- phlo: a wrong value in phlo.yaml is named in one line instead of a traceback
- phlo: `phlo connect --reader on` right after turning on query sign-in brings the stack up to date first instead of leaving Trino down
- phlo-dagster: `phlo status` checks MinIO, Nessie and Trino over HTTPS when TLS is on
- phlo-nessie: `phlo tables` works with TLS on, and `phlo tables history` shows dates and plain operation names
- phlo: `phlo products` commands find the installed state store
- phlo: services replaced by a phlo command, and setup jobs that finished, are no longer reported as having gone down
- phlo-dlt: `phlo pipeline create` writes code that passes the project's own lint settings and tests, including for nullable fields
- phlo-api: the Observatory pipeline wizard's generated token and API key headers read the secret from the environment
- docs: reload the project's code with `phlo services restart --service dagster-code`
- phlo-delta, phlo-clickhouse: a number with more digits than its decimal column has is
  refused. It was rounded before
- phlo-delta: `phlo migrate schema` can add decimal columns
- phlo-dlt, phlo-pandera: a `Decimal` field accepts fractions, and whole and floating-point
  numbers that fit its column. The contract check refused every value with decimals unless the
  field set a scale
- phlo-api: a workbook that was left out no longer comes back after a corrected one was copied into the folder by hand and then set aside.
- phlo, phlo-dbt: `phlo dbt`, the dbt deps/compile hook, `phlo exports`, `phlo semantic query`, `phlo retention` and `phlo services exec` now run commands in the Dagster services as the host user those services run as, not root. Root-owned files they left in dbt `target/`, `/tmp/phlo`, `data/` and `.phlo/` made the next `phlo run` fail with permission errors (#1542). `phlo services exec --user root` still runs as root when needed. The dbt hook also uses the project's container backend instead of always calling `docker`. The Dagster entrypoint also hands back what its root bootstrap leaves in the project (the editable install's `*.egg-info`, uv's cache under `.phlo`), and `phlo services start` creates missing bind-mount directories such as `.phlo/nessie` as the host user instead of letting the container engine create them as root.
- `phlo connect duckdb` links to DuckDB's own documentation about its clients instead of a page about Iceberg
- phlo: a CSV file loaded into a database keeps leading zeros and long numbers as text, and
  may have line breaks inside cells
- phlo: CSV exports write lists and nested values as JSON, and tables with a list of times
  can be exported
- phlo: UUID and JSON columns can be delivered to databases
- phlo-clickhouse: with `mode: append`, a delivery that failed half way no longer adds rows
  twice when it runs again
- phlo-clickhouse: accept times with an offset such as `+00:00` as their zone
- File exports (`@phlo.export`) had no way to honour `access_policies`: a writer read tables with its own query, so masked columns and filtered rows left the stack in the files it delivered. `ExportContext.select(table, columns)` now returns SQL with every column mask and the row filter of the table's policy applied, whichever users the policy names, since the files' readers are nobody phlo knows. The export guide shows it; a writer's own query still reads raw data.
- tests: pass `--no-experimental-webstorage` to Observatory Vitest workers so Node 26's stub `localStorage` does not break `jsdom` tests
- phlo: the first runs of a new project can start at the same time; one of them could fail with "database is locked"
- Updated `phlo.telemetry.reset_for_tests()` to call bounded `shutdown(timeout=0.05)` on the active `observe-core` runtime before detaching it, preventing orphaned `observe-core-0` worker threads and shutdown flush errors across tests.
- Updated `scripts/pytest_leaks.py` to ignore Python's own `multiprocessing.resource_tracker` helper process.
- phlo, phlo-pandera: `@phlo.quality.rules(table="raw.events", ...)` and `@phlo.quality.pandera` attach to the asset that writes the table, so they run with it. They used to attach to an asset named after the table, which nothing builds for an ingested table, so the rules never ran. Pass `asset_key` to choose the asset yourself
- phlo-pandera: checks on one partition of an ingested table no longer fail with a Trino type mismatch on `_phlo_partition_date`
- phlo-pandera: `accepted_values` and `CustomSQLCheck` work in the default stack; the package now installs DuckDB, which they run on
- phlo-pandera: the run log says which check failed and why, and why a check could not read its table
- phlo-dlt: a failed contract reports how many rows failed, not how many rules they broke, so one row that breaks two rules is no longer "2 of 3 rows failed"
- phlo-trino: a query whose row count Trino does not report is no longer recorded as -1 rows, which `phlo logs` listed as a change in row count
- phlo-iceberg: `phlo migrate schema apply` can rename a column and change whether it accepts nulls. Both used to stop with a Python error. A plan now applies completely or not at all, and a column that holds nulls is refused before it is made required
- phlo-dlt: running a partition again after a column was renamed or removed from its schema no longer fails with `Unexpected columns`. dlt remembered the old column and wrote it into every later load of that partition
- phlo: `phlo test --coverage` works in a new project, which does not declare `pytest-cov`, and measures `domains/` rather than phlo itself
- phlo-testing: pytest no longer collects `test_asset_execution` and its siblings as tests when a test module imports them
- phlo: `phlo services add` now finishes setting up what it adds. PostgREST, Hasura, Superset and Kafka each need a step once they are ready, which only `phlo services start` ran, so a newly added PostgREST could not find any published table
- phlo-postgrest: adding another service, or running `phlo services init` again, no longer hides the published tables. PostgREST now reads the schemas to serve from the database, not from a file that both commands overwrite
- phlo-hasura: callers without credentials can read published tables, as documented. The permissions phlo asked for were rejected by Hasura every time and nothing said so
- phlo-hasura: the service tracks the published schema only. It used to track every table in the database, including Dagster's run storage
- phlo-hasura: `phlo hasura auto-setup` prints what it configured, exits 1 when something failed, can be run again, and uses the published schema by default. `sync-permissions` replaces a permission that already exists
- phlo-iceberg: commands run on your machine can read and write table files. The catalogue answered with the object store's address inside the stack, so `phlo operations maintenance` and `phlo migrate run` stopped with `Could not connect to the endpoint URL "http://minio:9000/..."`
- phlo-iceberg, phlo-delta: an `AWS_ACCESS_KEY_ID` in your shell is no longer sent to the project's own object store, which refused it
- phlo: `phlo operations maintenance apply` works without setting `PHLO_OPERATIONS_JOURNAL_DIR`. A project keeps its journal in `.phlo/operations-journal`
- phlo: `phlo migrate run` creates the destination table when it does not exist, and parses CSV text into the types the table has. It used to refuse any table with a column that was not text. A failure prints the reason, not a traceback
- phlo: `phlo services exec` starts in the project directory when the service mounts it, so a relative path means the same file as on your machine
- phlo-nessie: `phlo branch merge --dry-run` lists what the merge would bring to the target, and exits 1 naming the tables that changed on both branches. It used to list every difference between the branches, so tables that a merge would leave alone were shown as deleted
- phlo-nessie: `phlo branch diff` says which branch a table is on, not "added" and "deleted"
- phlo: `phlo services restart` brings back the read-only server that Observatory's Query page and notebooks use. It used to stop it and leave it down
- phlo: commands no longer pause for several seconds and print `observer unreachable`. Adding any service pointed the stack at an observability service that was not running
- phlo-trino, phlo-postgres, phlo-minio: `phlo trino --execute ...`, `phlo postgres -c ...` and `phlo minio ls` exit 0 when they succeed without a terminal, so scripts, CI and coding agents can use them
- phlo: `phlo contracts` uses the project's own database without a setting, and `phlo contracts snapshot` accepts the file that `phlo migrate schema export-contract` writes
- phlo-lineage: `phlo lineage inspect dlt_events` finds the table that the asset writes, and exits 1 when an asset is not found
- phlo: `phlo logs` and `phlo why` no longer list a number that did not change as unusual
- phlo-dbt: projects created with a dbt template ignore dbt's `target/`, `logs/`, `dbt_packages/` and `.user.yml` in git
- phlo-observatory: when an action makes phlo start again, the chat waits and carries
  on by itself. What you approved is done once, and the steps after it are done too
- phlo-api: when Flo looks into a problem and what it writes stays too long, it stops
  after three tries and sums up what it has, instead of trying up to 48 times
- observatory: Flo stays open beside a page when you refresh it, with the same chat. An answer that was on its way still arrives. Flo also comes back by itself when phlo was starting again during the refresh
- phlo-api: Flo no longer ends with "The model had no answer" when it writes something
  long, such as several reports at once. It has room for 64,000 tokens instead of 8,000,
  and goes on in smaller pieces when that is still not enough
- phlo-api: when Flo has no answer, it says why: the answer was too long, it had looked
  up as much as it may, or the model stopped by itself after it was asked twice
- phlo: say that the account of the model reached its spend limit or has no credit left,
  and say so when the connection to Claude breaks off in the middle of an answer
- phlo-iceberg: PyIceberg configuration for AWS virtual-hosted requests was refused because path-style access was required
- phlo-trino: catalogues rendered with TLS pointed at `https://minio:9000` whatever the object store
- phlo-delta: a warehouse outside S3 or local disk was handed to Sling as a local file connection
- phlo-api: building the API image with an extra the installed phlo-api does not publish fails again, so a selected provider is never silently left out. Development stacks (`phlo services init --dev`) pass `PHLO_DEV_MODE=true` to the build, where the workspace installs such extras at start.
- phlo-ducklake: merge deduplication runs in a UTC session, so results no longer depend on the host timezone.
- phlo-api: notebook kernel package locations are resolved through symlinks, so macOS temporary directories match.
- Fixed `phlo.config.dotenv.text_of` to quote values beginning with `#` so writing and re-reading dotenv files preserves leading `#` characters instead of parsing them as comments.
- phlo-postgrest: people with an `analyst` or `admin` token can read the views of models tagged `public`; before, only people without a token could
- phlo-hasura: `phlo hasura sync-permissions` names each permission that it could not set and fails; before, it said that all was synced
- phlo-catalog-plugin: `phlo catalog sync` sends the tables of every table store; before, it sent none from DuckLake
- phlo-catalog-plugin: `phlo catalog sync --prune` stops when the project's tables cannot be listed; before, it could hide all of them in the catalogue
- phlo: `phlo settings set` and `phlo services restart` restart services that `phlo services start --native` runs as processes
- `phlo migrate tables --replace` loads the new rows before it drops the old table, so a load that fails leaves the table as it was. It also takes over columns that were added or removed.
- phlo-iceberg: a table of 100 columns or more is partitioned by the column you name. It could be partitioned by another one.
- phlo-iceberg: a table that has a `ts_day` column can be partitioned by the day of `ts`.
- phlo-iceberg, phlo-trino: tidying, compacting and expiring work for a table whose name has a hyphen or starts with a digit.
- phlo-kafka: when one batch holds a key twice, the last record wins. The batch used to fail.
- phlo: `phlo upgrade` creates the writable directories a service binds before running that service's migration container, so a release that adds a bind no longer fails the upgrade and rolls back.
- phlo-dlt: an explicit `table_schema` on `@phlo_ingestion` gets the load columns every row carries (`_dlt_*`, and `_phlo_*` with `add_metadata_columns`), so the first load no longer fails with "Unexpected columns"; `schema_policy="drop_extra"` keeps the schema as written (#1599)
- phlo-dlt: a partitioned ingestion whose source returns no rows for the day is an empty `no_data` load instead of a failed run; `quality_checks` still run on an empty frame, and `allow_empty=False` (or `True` for unpartitioned sources) chooses otherwise (#1600)
- phlo: `phlo migrate stack` refuses to move a project that uses
  write-audit-publish to a stack without branches, where its runs would be refused
- phlo: `phlo init` checks only the candidate package name with
  `importlib.metadata.distribution` instead of reading metadata for every
  installed distribution.
- phlo-api: notebook table previews serialize finite whole-number `Decimal`
  values (such as DuckDB `sum()` results with polars installed) as JSON numbers
  instead of text.
- phlo-kafka: work without phlo-postgres, by keeping the positions in the project
- phlo-kafka: `phlo kafka status` and `phlo kafka topics` fail with the broker's reason
- phlo-dbt: writing phlo's dbt target no longer re-dumps `profiles.yml`; only
  the changed lines are rewritten, so comments in the file are kept, and a
  profile the user took over (no generated-file line) is not marked as
  generated again
- `phlo services add`, `phlo services remove`, `phlo services init` (`--secure`, `--tls`, `--query-auth`, `--profile`), `phlo services upgrade` and `phlo config upgrade` no longer drop the comments in `phlo.yaml`. They rewrote the whole file from its parsed values, so every comment `phlo init` wrote, and every note the user added, was lost on the first change. Only the lines of keys whose values change are rewritten now, nested keys included; the result is checked to load as the intended settings.
- `phlo dbt publishing scaffold` keeps the comments of an existing publishing file the same way.
- phlo: `phlo services init`, `services add` and `phlo upgrade` no longer rewrite
  `access/policies.yaml` when they grant the local development
  identity new rights; the grants are appended and the user's comments and
  layout are kept
- Fixed a DuckDB query that was cancelled before it started leaving a thread running for as long
  as the process lived.
- Tests no longer leave log handlers, signal handlers or threads behind for the tests after them.
- pytest no longer logs to the checkout's own `.phlo/logs`; only the phlo processes that a few
  tests start there still do.
- phlo-files: the lock files that Excel makes while a workbook is open, such as `~$report.xlsx`, are left out
- phlo-dlt: two runs that load the same table at once no longer fail with a missing file. The second waits until the first is done
- phlo-api: making a table from a file reads the list of tables anew. For up to ten minutes it refused the name of a table that you had dropped, and missed one that you had just made
- phlo-api: somebody with no role in the project can open a report that is shared with them, not only see its name
- phlo-reports: Chromium goes only into the images of projects that use reports, not into those of every project with a `uv.lock`
- phlo: an image is built again when you change a setting that a package reads in its build, such as `PHLO_TRANSFORM_REF`
- phlo-dlt: `pii` also covers a column that the source spells differently or nests. Its
  original value was stored before
- phlo-dlt: refuse a source with several tables instead of mixing them into one
- phlo-dlt: a load no longer picks up rows that a stopped run left behind
- phlo-dlt, phlo-sling: a row without a value in its merge key fails the load instead of
  replacing other such rows
- phlo-dlt: accept declared decimals, 32-bit numbers and times on the first load, and
  whole numbers, dates and empty values that fit the contract
- phlo-dlt: a function that returns `None` fails unless `allow_empty` is set
- phlo-dlt: a function may return one dict, or be an async generator
- phlo-files: read folders with brackets in their name, `.gz` files, forwarded e-mails, very
  long CSV cells and files with an unknown character set
- phlo-files: a file that cannot be read no longer fails the others, and a new parser
  version or a higher `max_file_bytes` reads the files it concerns again
- phlo-files: reconnect when an SFTP server has restarted
- phlo-dlt, phlo-files: with write-audit-publish, rows of a run that was not published are
  read again by the next run. They were skipped before
- phlo-files: when a new parser version returns fewer parts of a file, the parts that the old
  version returned no longer count as the current ones. The `version` of a parsed file now
  names its parser too
- phlo-dlt: keep infinite numbers, which were stored as empty values
- phlo-sling: deliveries to a `connection://` database keep the texts `\N` and `NULL`, which
  arrived as empty values
- phlo: Parquet files with intervals can be delivered to databases, as ISO 8601 text
- phlo-catalog-plugin: lineage names the tables a model read when one load writes several, and for phlo-transform models too.
- phlo-sling: a replication declares the table it writes, so checks on that table run with it.
- phlo-dagster: `phlo dev` keeps its runs and loaded partitions in `.phlo/state/dagster/` unless `DAGSTER_HOME` is set, instead of deleting them when it stops
- phlo-dlt: a load that fails validation no longer moves the incremental cursor, which made the next run skip the rejected rows
- phlo-dlt, phlo-pandera: `datetime` schema columns no longer fail validation because the staged values have another time unit or a UTC zone
- phlo-pandera: quality rules on an unpartitioned table no longer fail by comparing a text partition column with a date
- phlo-files: a run whose table is missing reads every file again instead of reporting success with nothing loaded
- phlo: `phlo duckdb portability` reports `left()`, `right()` and models that output a bare `TIMESTAMP`, which Trino or Iceberg refuse
- phlo-trino: an access policy that uses `left()` or `right()` is refused when it is generated, instead of breaking every query on the table
- phlo-airflow: show the log and the cause of a run in Observatory, which looked for them under another name and found none
- phlo-airflow: count a run that was cancelled while it loaded as cancelled, not as failed, and send no alert for it
- phlo-dbos: `phlo backfill --resume` skips the days that were loaded before the backfill was stopped, where it built all of them again
- phlo, phlo-dbos: commands that only look (`phlo status`, `connect`,
  `dataset list` and `inspect`, `storage show` and `dropped`, `settings list`,
  `semantic query`, `try inspect`, `migrate schema diff`, `doctor --security`)
  no longer fail because one dbt model or pipeline file does not load. They
  show the rest and name what they left out
- phlo-dbt: `phlo dbt portability` works while a model of the project does not parse
- `phlo operations maintenance` uses the table store the project selects and shows its name. It used to look for Iceberg by name. With a store that does not plan maintenance, such as DuckLake or Delta, it says so.
- phlo-observatory: merging a branch no longer offers a choice of columns that cannot work because both branches loaded rows. It says so, and what to do
- phlo-observatory: a link to a problem opens the page that says most about a failed load
- phlo-mcp: a refused environment points at `list_environments` instead of only saying "access denied"
- phlo: `phlo services add phlo-api` on a puddle gives an API that answers, also without Observatory
- phlo-api: a refused pipeline, held-run decision, branch change or rollback no longer blocks the next attempt
- phlo-api: branch changes on a stack without branches are refused with the reason; a pond created branches that held nothing
- phlo-api: when a backend fails, the API's log says what it answered
- phlo: `phlo metrics summary` printed zeros for every number on a working stack, and `phlo metrics asset` printed 0 rows for every run. A project with no runs, an unknown asset and an unreadable `--period` are now said as such
- phlo-dagster, phlo-airflow: runs record how many rows a load wrote (`rows_inserted` was not read), so run records and the observer show them
- phlo-airbyte: a sync's row count is recorded in the run
- phlo-iceberg, phlo-ducklake: each load records its size and the size of the table after it; DuckLake loads now appear as commits in `phlo logs --run`
- phlo-airflow: each asset of a grouped build (a dbt project) records its own result and duration in the run, so one failed model no longer reads as every model failing
- phlo: `phlo why <asset>` explains a failed asset of a grouped Airflow build instead of saying it did not run, and `phlo logs --run` lists each asset of the build as a step
- phlo: a migration plan never drops the columns that a load adds itself. It
  did for Delta tables, and for Iceberg tables with change tracking
- phlo: `phlo migrate schema` names a table that does not exist, or a schema
  that cannot be read, instead of printing a traceback
- `phlo minio migrate-image` no longer refuses a generated stack's MinIO as a
  custom entrypoint: the secret_env wrapper around the image's own `minio`
  entrypoint is kept. Upgrading a 0.20.0 project to the MinIO 0.17.6 image
  stopped at this step.
- phlo: a request that is refused because no access backend is set up says `backend_unavailable` again, not that the person could not be recognised
- phlo-monitor: `phlo monitor` shows and restarts the services of a stack without containers
- phlo-monitor: network and disk use that Docker or Podman does not report shows as not counted, and no longer as 0
- phlo-monitor: installing phlo from GitHub never runs Go. A Go that did not work, such as one whose `GOROOT` pointed at a removed version, stopped the whole install, and a working one compiled the screen for six platforms first
- phlo-monitor: `phlo monitor` works after an install from GitHub without Go, by downloading its ready-made screen on first use (ADR 0130)
- phlo: `phlo migrate domains` and `phlo upgrade` leave the files alone that an install in a container wrote as root, such as `<project>.egg-info`. They stopped halfway with "Permission denied". Other files that you may not change are now named before anything moves, with the command that makes them yours.
- ci: the weekly mutation tests run again (mutmut 3.9.0 supports pytest 9.2), and a red scheduled run now opens an issue
- ci: let one release add several packages that are new to PyPI, each from its own GitHub environment
- A WAP publication interrupted by a crash now finishes when main still sits on
  an earlier run's publication commit; it was left "merge outcome unknown".
- The Trino preview entrypoint no longer uses GNU-only `head -n -1`, which
  failed on macOS hosts.
- phlo-api: committing notebooks to git from Observatory (`PHLO_NOTEBOOK_GIT_COMMIT=1` in `phlo.yaml` `env:`) works in the generated stack. The API image now includes git, `phlo services init` binds the project's `.git` writable into the API (only when opted in; the rest of the project stays read-only), git trusts the mounted project, and the signed-in person is the committer when the repository names none.
- phlo-api: each notebook kernel accepts only messages signed with a key of its own; its key was empty, so with `notebooks.kernel_network: open` one person's notebook could run code in another's
- phlo-api: a notebook kernel that is stopped while its packages install or its process starts no longer comes up afterwards, under a user that may already belong to another kernel
- phlo-api: restarting a notebook kernel that is still starting, or twice at once, leaves one running process, and the earlier start no longer stops the later one
- phlo-api: a cell that prints nothing for more than 35 minutes keeps its kernel when `PHLO_NOTEBOOK_CELL_TIMEOUT` allows that long
- phlo-api: when Dagster answers a reload of the project without data, in another shape or without JSON, the API says that the files were written and could not be loaded, instead of failing with an internal error
- phlo-api: a program's account named only with spaces is refused as invalid instead of failing with an internal error, and so are impossible times and cursors in runs
- Observatory: a service with several containers shows the restarts and exit code of the container whose status it shows, and a port published for this computer alone, like Ollama's, gets its link; the services of a project whose name or folder has spaces, capitals or underscores no longer all show as unknown when phlo-api runs outside Docker
- phlo-iceberg, phlo-delta, phlo-nessie, phlo-polaris: commands run on the host reach table files on any S3 object store. The endpoint and keys come from the selected store's provider instead of MinIO's setting names, and the address a catalogue server returns for the stack's own network no longer replaces the host's
- phlo-api: the API container gets the selected object store's address and keys, so it reads table files on RustFS or a bucket outside the stack, not only on MinIO
- phlo: `phlo services upgrade` and `phlo upgrade` refuse to move a service with `image_change: same-major` (PostgreSQL, RustFS) back to an older release, which may not read data the newer one wrote
- phlo: a service listed under both `services.enabled` and `services.disabled` is disabled everywhere; `phlo services init` and `start` used to treat it as enabled
- phlo: a restore, backup or upgrade no longer fails because of a service that was already broken before it
- phlo: a failed upgrade says which service did not start, with the last lines of its log, in place of the progress of every container
- phlo: going back to the release before counts as done when only a service stays down, and names that service
- phlo: an upgrade that was cut off, say by a power cut, can be undone right away, also from the page
- phlo: planning a failed upgrade again keeps the record and the saved files of the first try
- phlo: `phlo services start` names only the services that are not ready
- phlo-observatory: a table on a phone shows all its rows
- phlo-api: bringing staging live no longer fails when the project is mounted twice, as it is in the containers that phlo makes
- phlo-api: a branch lists only the tables that it changed itself, and not those that changed on main since
- phlo-api: a branch that was merged no longer looks as if it still has to be, and a rebase no longer repeats what was merged
- phlo-api: a run that someone approved or rejected stops asking for it right away
- phlo-api: the changes on a branch say who made them
- phlo-observatory: a run that is not live yet no longer has the mark of one that is
- phlo-observatory: Staging says how many checks passed, in place of "ready to run"
- phlo-observatory: a new branch no longer gets the name of its environment twice
- phlo-observatory: a due date stays the same day in every time zone
- phlo-observatory: the page of a run says when what it was for is no longer in the project, in
  place of an error and of buttons that could not work
- phlo-api: a failure of something that is no longer in the project stops counting as a problem on
  Home and Runs
- phlo-api: something left to do after an incident can have a date. It was refused before.
- phlo-observatory: an exported file has a page of its own kind. It says where the file goes, when
  it was last sent, when it goes next and which table it is made from, in place of rows, columns,
  checks and an owner that a file does not have. Tables lists exported files apart, and the map,
  Home, Runs and search no longer call them tables
- phlo-observatory: the Data tab of something that names no table in the lakehouse says so, in
  place of an error with a button that could not help
- phlo-api: `/api/v1/assets` says what an export writes, where it goes and whether it arrived, and
  the counts of tables no longer include exported files
- phlo: when a write-audit-publish run is published, an exported file whose destination is no longer
  in `phlo.yaml` counts as a failed delivery, and no longer stops the other files of that run
- Observatory: a CSV upload no longer stops with "The original base branch changed" when any other table is loaded after its destination is prepared. It stops only when its own table has appeared on the base branch, and says to choose another name. The page also waits long enough for the pipeline code to reload.
- Observatory: errors show what the API said, with secrets removed, instead of only a status number and a reference. A slow API is no longer called unreachable.
- Observatory and `/api/v1/schedules`: assets with a `cron` are listed as schedules, with their cron and time zone, and their automatic runs can be paused and resumed.
- A contract that fails before its asset stops with an error is recorded as a failed check, on Dagster, Airflow and DBOS. The Overview counted it as not evaluated.
- The local development admin can open Governed Datasets and see what installing a package would change. Existing projects get this with `phlo services init`.
- Observatory: opening a dbt model on the Transform page shows its file, read only, instead of failing with a 503.
- Observatory and `/api/v1/services`: every service of the stack is listed with how it is, so one that keeps restarting is visible with its restarts and exit code.
- Observatory: a notebook says why it cannot run when notebook kernels are not installed, and how to add them.
- `phlo why` no longer blames a service for an error that is not about it.
- phlo-api: load any older day again, not only the newest 501, and say which
  days there are when a range is refused
- phlo-api: try a range on a decimal column, and say so when a check does not
  fit what its column holds
- phlo-observatory: a table's page follows a load that was started from it, and
  "Update now" starts afresh the next time it opens
- phlo-transform: name each column of a check that no two rows are the same
- phlo-api: a table's page says how many rows its loads left when only its
  versions know it, as for tables built with SQL
- phlo-api: a new data product with a short name that is taken says so
- phlo-ducklake: a table whose rows are too few for files of its own no longer
  has a size of 0 bytes
- phlo-observatory: the page of a table made from files says that its last load
  failed and why, and that files changed since the last load
- phlo-observatory: the page of a dropped table says so and offers it back
- phlo-observatory: the Sources page and a table's own page say the same time
  for its last load
- phlo-observatory: a new data product says beside each field what is wrong
- phlo-observatory: an unknown table, data product or file table gives a
  not-found page with a link to the list instead of an error, and a page number
  past the end of the tables opens the last page
- phlo-observatory: a wrong part of an address, such as an unknown tab, no
  longer breaks the page
- phlo-observatory: a new schedule for a folder no longer shows the next look of
  the schedule before it
- observatory: a failed day stays a problem until that day has loaded, and says which days are
  missing
- observatory: a table that fails for another reason now is not called fixed, and one that failed
  again is not called loading
- dlt: a day whose source returns an empty data frame is an empty day, and no longer fails on a
  missing column
- observatory: show what happens to an incident that you own in your notifications
- observatory: name only the tables of your own teams under My teams
- observatory: show the lines of the log about the table that failed
- observatory: list an error as unusual when its run worked in the end, and count only the lines
  that match the search, team and service
- observatory: say which schedules an incident paused, or that there was nothing to pause
- observatory: leave out the branch and the check of an incident that has none, and the branch
  decision in a lakehouse without branches
- observatory: name the exported files that a change reaches
- observatory: say that a run is being stopped as soon as you cancel it
- observatory: answer with 404 and a page that says so for a run, job, change or incident that does
  not exist
- observatory: give the day of older failures, name schedules by their times, and use the project's
  time zone in notifications
- observatory: show when a table was loaded on Home at smaller widths, and open the timeline on a
  phone at today
- evidence: allow several first runs at the same time to open a new store of run evidence
- phlo-api: a change that was refused before it began no longer blocks the next one on the same table, branch or job
- phlo-api: a saved query keeps its comments and layout, and saving one that somebody else changed or deleted says so
- phlo-api: an answer with infinity, NaN or a very large number no longer fails
- phlo-observatory: a query whose record could not be kept shows its answer, and a page that lost the API stops waiting
- phlo-observatory: **Stop** in the chat no longer sends the question again
- phlo-observatory: a new terminal starts empty instead of with the text of another one, and people who may not open one read why
- phlo-observatory: the notebooks, models and menu say what is wrong instead of something else, and what to do about it
- phlo-observatory: the audit log finds every event, however long the log is, and says so when nothing is being recorded
- phlo-api: a page that only asks what someone may do no longer fills the audit log with changes that nobody made
- phlo-api: the audit log says what was done, such as which password was replaced, and never its value
- phlo-observatory: while phlo's API does not answer, an open page stays with what it showed, the menu stays on the others, and every page goes on by itself when the API is back
- phlo-observatory: something that phlo's helper left half done says so instead of going on for ever, and every page that needs the helper offers to start it
- phlo-observatory: after a change, a page says that it is looking again while it still shows how things were before
- phlo-observatory: Backups says that this computer has no cron before someone fills in a time, and `phlo backup schedule status` says it too
- phlo-observatory: Settings asks before the menu takes someone away from changes that are not saved, keeps them when someone else saved first, and says which setting is wrong at that setting
- phlo: a wrong `assistant.address` is refused in words that say how an address starts
- phlo-dbos: a worker that was killed, gave up on a job or could not load the pipelines writes that as a warning, with the date
- phlo-observatory: warnings and errors of services that run without containers are among the problems in Services and Logs
- phlo-observatory: a column that is hidden stays on the Personal data page, with a way to show it again
- phlo: a tool can say which providers it `needs`, so that the Tools page names only the stacks where it works
- phlo-observatory: making a role says when a table in it does not exist
- phlo: one service that does not get ready no longer keeps phlo's helper from starting, without which Backups, Settings, Tools and System health could do nothing
- phlo-observatory: the page of a service that keeps restarting shows what it wrote
- phlo-observatory: a table whose first load failed says that it has no rows yet, not that there is no such table
- phlo-observatory: a phlo installed from GitHub builds Observatory's web server while it installs, so `phlo services add observatory` works there without containers
- phlo-observatory: pages, notices, command boxes, forms and notebooks fill the
  panel instead of stopping part of the way across, and lists beside a detail
  get wider on a wide screen. Only long written text and short inputs keep a
  limit.
- Observatory: the link in Settings that says where alerts go opened Services, which
  has no such choice. It opens Home.
- `phlo logs` and the API see what the services did when they run inside a container of the stack.
- Nessie is no longer reported as down in a project that keeps its tables in another catalogue.
- Observatory: Home draws the processor out of 100%, marks a full disk or memory
  in red, and warns about them in a new project too.
- phlo: the helper on the host no longer follows a link that stands in for its folder of requests, and leaves other files alone
- phlo: `phlo helper stop` and `phlo services stop` let the helper finish its work on Windows too
- phlo-alerting: `phlo alerts on` and `off` leave a stopped stack without containers stopped, and keep `alerts:` settings with their own `events:`
- phlo-api: the services of a stack without containers show their state when the project's name has capitals or spaces, or is left out
- phlo-observatory: columns of a table keep a readable width in a window about 1100 pixels wide
- phlo-observatory: the jobs list shows its groups again when all of them are closed
- phlo-api, phlo-observatory: Sources says when a table that loads one day at a
  time was last loaded, and how many rows each load wrote; it said "Never"
- phlo-observatory: History says how many rows a load added to a DuckLake table
  and which run did it; it said "Added no rows"
- phlo-observatory: charts and pivots take exact numbers, such as prices
- phlo-observatory: Map opens in a project that has no tables yet
- phlo, phlo-api, phlo-duckdb, phlo-clickhouse: SQL with a mistake says which
  line and word it is near; an open quote was an unexpected error
- phlo-api, phlo-observatory: Logs names the tables that a failure stopped
- phlo, phlo-observatory: Upgrades and Notebooks say what to do in a project
  without containers, where they named commands that do not work there
- phlo-api, phlo-dlt: Sources offers a file on a branch of its own only where
  tables have branches
- phlo-observatory, phlo-dagster: Settings leaves out upkeep of tables, such as
  joining small files every night, where the orchestrator does not do it
- phlo-observatory: New incident says what is missing before it can be created
- phlo, phlo-api: a data product says in plain words why it cannot be published
- phlo-api: a load of more than about 300 days shows the right time left and the log of the day it is on; Observatory asked about only 200 of the waiting days at a time, so it missed most of those that had finished
- phlo-api: keeping Observatory open no longer slows down a load of hundreds of days, since it reads them in a few pages instead of one by one
- phlo-api: a load of more than 500 days no longer hides older runs that wait for approval under "Checked first"
- phlo-observatory: Jobs shows how the latest days of a long load went, and not the last days, which have not begun
- phlo: the event stream reports the days of a long load as they begin and end, on DBOS and Airflow
- phlo-transform: a test that fails says why in one sentence, such as `test returned 1 row(s)`, instead of printing the whole record of it.
- phlo: a service's line that gives its level as info, in any case or in a field of its own, no longer counts as a warning because of a word further on.
- phlo-superset: when its first start cannot install the Trino driver or prepare its database, it now stops there and says so. It used to carry on and fail later with `no such table: tables`.
- phlo-observatory: the text of **Search or do** and its shortcut stay inside their box when the
  menu is narrow, and a long environment name no longer pushes past the edge of the menu
- phlo: a failing `--json` command that another phlo command ran keeps its own error instead of one long string
- phlo-dbt: a model whose file was removed leaves the list of models
- phlo: when a table does not build, the reason comes before the checks that failed because of it, and `phlo try` no longer names those checks
- phlo-transform: a failed model says what went wrong as a sentence instead of a printed record
- phlo: when building an image fails, phlo shows what the failed step said instead of a piece of the Dockerfile
- phlo: SQL with a name that only DuckDB puts in quotes, such as the schema `default`, is no longer reported as not working on Trino
- phlo: `phlo services add --check` and `remove --check` write nothing at all, also in a project with TLS or a uv lockfile, and a failed `add` takes the certificates and build inputs it wrote away again
- phlo: `phlo services add --check` with `--profile` and a service that is not installed names the services of the profile too
- phlo: `phlo services add` no longer stops halfway when the containers cannot be inspected in time
- phlo: the Tools page opens a tool at the port that `phlo.yaml` gives it
- phlo-api: a stale materialization estimate, a run or schedule in the wrong state, or an orchestrator refusal no longer blocks later actions on the same asset, run or schedule
- phlo-api, Observatory: orchestrator-neutral wording where text said Dagster on any orchestrator
- phlo-observatory: the buttons that show a password or turn on terminals go by where
  the services listened in the last 30 seconds, not up to five minutes ago
- phlo-observatory: a command that shows a password and fails leaves nothing that it
  printed in the list of what the host did
- phlo-observatory: pages lay themselves out by their own width, so a wide side panel or chat no longer squeezes them
- phlo-api: someone who was invited can accept, before they have any role
- phlo-api: checking what you may do counts the roles that come from your sign-in groups
- phlo: a rule about a built-in role that `roles.yaml` does not list no longer makes every role in that file stop working
- phlo-observatory: Upgrades no longer offers a change while the helper is not running
- phlo: `phlo migrate stack --undo` is offered only when the move can be undone
- phlo-observatory: the bell in the menu is no longer pushed behind the page
- phlo: `phlo services start` no longer gives up on a working Observatory whose home page takes more than 10 s to render (as it did in a lakehouse with about 125 assets): each readiness attempt may now use the time left before the start deadline instead of a fixed 10 s
- `/api/v1/services`: an environment that names no Compose project no longer shows the health of the stack the API runs in.
- Observatory: error messages leave out SQL in any case, the query part of links (which can hold a signature) and internal errors.
- Observatory and `/api/v1/schedules`: pausing automatic runs from a job page names the assets of other jobs that stop too.
- phlo: `phlo why` offers to build again what failed, not what ran first, and
  offers `--diff` only where there is an earlier good run to compare with
- phlo-observatory: a lakehouse without containers no longer shows the command
  that adds a sign-in page, which cannot work there
- phlo-observatory: saving late tables, alerts, tidying and the pages in the menu works. The API refused it every time
- phlo: the admin of a lakehouse without sign-in may save settings and change who has access. Existing projects get this with `phlo services init --force`
- phlo: on a project without containers, a worker that stops right after it starts no longer counts as started
- phlo: `phlo secrets set` refuses a name that decides how programs run, such as `PATH`, also without `--apply`
- phlo: `phlo secrets rotate` does not start on a secret when the service that has to check the new value is stopped
- phlo: a service that reads a secret through one of your own Compose files restarts when the secret changes
- phlo: a role in `roles.yaml` may include a built-in role that the file does not list
- phlo-api: People and access offers a change only to someone who may make all of them
- Observatory: on a phone, the jobs page no longer draws the run panel over the list of jobs, and a table's columns are readable.
- phlo: a service that someone stopped is shown as stopped, and no longer as failed when
  its program ends with an error on the way out, or as gone when it ran as a process.
- phlo: `phlo services start --service` and `phlo services restart --service` bring a
  service that was started with `--native` back as a process, and not as a container.
- With the Observatory enabled, `phlo services start` named only the onboarding services (Observatory, Dagster, Nessie) to Compose, which then started just those and what they depend on. A default service that none of them depends on, such as Superset, was rendered but never started, though a start without the Observatory starts it. The start now also names every rendered service without a Compose profile, so both starts bring up the same services.
- phlo-api: a table's earlier versions can be read in a new lakehouse. The API asked Nessie on the port of the host machine and got no answer.
- phlo-api: filters on a table's rows work on stores other than Iceberg.
- Observatory: data products, incidents and the search box find every table, not only the first few hundred.
- Observatory: a query opened from a table is no longer named after another table.
- phlo-ducklake: Observatory and other read-only queries can read tables whose rows are in files on disk. Only very small tables worked.
- Observatory: a page that is open shows new answers also when they take longer than the time between two reads.
- phlo-api: a list that was asked for just before a change no longer brings the state before it back.
- Observatory: the search box, incidents and data products find every table in a lakehouse with more than 1,000.
- phlo-api: one table with a schema that cannot be read no longer hides the other tables, and a search says so when the query engine left out a table's columns.
- phlo: `phlo why last-failed` and `phlo logs --run last-failed` say so when no run has failed
- phlo-observatory: a terminal opened again does not answer old questions of its programs a second time
- phlo-observatory: a terminal says when you are signed out, and goes on after you sign in again
- phlo: a service that keeps crashing, or that could not be inspected in time, no longer counts as started
- phlo-superset: Superset no longer starts on an empty database after its driver failed to install
- phlo-catalog-plugin: `phlo services add catalog` installs the package when it is missing
- phlo: `@phlo.observe(freshness_hours=...)` now makes the table late after that
  many hours without a load, which shows in Observatory and sends an alert.
  Until now the hours were only listed and nothing looked at them
- phlo-duckdb: quality checks in a `phlo try` now read the private copy. They
  read the live tables, so a change that broke a check seemed to pass
- phlo: a check in a `phlo try` whose query engine cannot read the private copy
  now fails and says so, instead of reading the live tables
- phlo-core-plugins: someone who comes in through Tailscale is no longer turned away now and then
  on a busy computer, where the kernel's list of connections can leave one out
- phlo-core-plugins: phlo no longer gives up on Tailscale on a machine of its own when the program
  takes a moment to load
- phlo-dbos: a connection that a thread still used when the run database closed is closed too
- phlo-api: the page cache closes its connection when its file is locked
- phlo: refuse a project in which two packages have an asset with the same name,
  such as a model called `dlt_orders`. One took the place of the other without a
  word, so a load could stop running
- phlo: a project whose code is still in `workflows/` gets an error that says how to move it, where it would otherwise look empty
- phlo: internal event names no longer appear between the lines of a command
- phlo-dagster: `phlo run` says when nothing went live because the run failed, and why it failed
- phlo-observatory-example: the example page opens in Observatory
- phlo: `phlo services status`, `logs`, `exec` and `stop` work while the secret manager or the age key cannot be reached
- phlo: `phlo migrate stack` works for a project that keeps its secrets in OpenBao; before, the images of the new stack did not build
- phlo: a failed or undone `phlo migrate stack` leaves no files of the stack that it did not move to
- phlo: `phlo doctor` runs its other checks when the project's secrets cannot be read
- phlo: a broken phlo.yaml is named as the cause, not services that were never set up
- phlo: a project without containers is no longer told to start or set up services that it does not have
- phlo-alerting: stopping a service with phlo no longer sends an alert that it is unhealthy; a paused service does
- phlo-alerting: `phlo alerts on` with an empty address stops with an error
- phlo-sling: `phlo sling run` checks its options and connections before it downloads Sling
- Observatory: a page that has just opened beside another one no longer takes the focus back from
  someone who already clicked into the other page
- phlo: a change to a list in a settings file keeps the comment above each item with that item,
  also when the item moves up
- phlo-dagster: a paused schedule no longer loads tables that are loaded by the day. The part that makes up missed days ran them anyway, a day late. They are now loaded once the schedule runs again
- phlo-dagster, phlo-airflow: a table no longer raises a "Late" alert while its schedule is paused, as on DBOS already
- phlo-trino: serve the stack certificate to clients that send no TLS server name, so JDBC and ODBC drivers can verify Trino
- phlo: recreate services when a rotated secret reaches them only through a Compose config, so `phlo secrets rotate` of query passwords takes effect
- phlo-api: install the stack's object store package (MinIO, RustFS or S3) so the API can describe it
- phlo-observatory: show the detail pane on narrow screens on the Metrics semantic layer page
- phlo-dagster: cancelling a `phlo run` run stops it. Nothing delivered the cancel to the process running it, so it ran on to the end; the run is now interrupted, ended after 10 seconds if a step does not return, and recorded as cancelled, and `phlo run` says it was cancelled.
- phlo: confirming a materialization in `phlo monitor` after another run wrote to the branch shows the refreshed plan to confirm again, instead of an error. Other refusals, such as the same work already in progress, are shown as phlo-api words them.
- phlo-monitor: when runs, phlo-api or services cannot be read, the overview and title say so instead of reading as all good.
- phlo: a table receipt in the run journal no longer lists that table's asset as one of the run's assets.
- phlo: logs from a retried step are filed under the retry's run instead of the parent run.
- phlo-dagster: a failed `phlo run` shows the error itself instead of the orchestrator's traceback, and names a partition the asset does not have.
- phlo: a CPU spike event needs the CPU to stay high for three readings, so a single busy sample no longer raises one.
- phlo-api: a job whose owner is stored as JSON `null` no longer lists the owner "null".
- phlo-dagster: cancelling a run stops it. Steps run on threads now get the interrupt at once, and a step stuck in a call that does not return is failed as interrupted after 10 seconds, so the run ends as cancelled instead of staying "canceling" until the step finished.
- phlo-dagster: a cancelled run is recorded as cancelled in the run journal, not as failed; `phlo logs`, `phlo why` and `phlo monitor` say "cancelled", and a run that recorded no finished step says where it ended.
- phlo-dagster: jobs made with `define_asset_job` and schedules made with `build_schedule_from_partitioned_job` in pipeline files are loaded; they were silently ignored.
- phlo: `phlo monitor` shows a service line that went quiet as one event, instead of a new one every time its "last seen" age changes.
- `phlo backup` of a DuckLake project now includes the lakehouse's catalogue and data files (`.phlo/ducklake`); before, a backup held no table data
- `phlo restore` no longer leaves phlo-transform's state newer than the restored tables, which made the engine skip models as up to date
- phlo-dbt: services that start together on one project (Dagster code server, phlo-api) no longer run `dbt parse` at once; one parses while the others wait and reuse its manifest, so startup no longer fails intermittently with `manifest_unavailable`
- phlo-dbos, phlo-airflow: generate the key for hashing personal data (`pii`), so that it
  works on a pond and with Airflow without setting a secret by hand
- phlo: `phlo upgrade apply` holds scheduled runs from the backup on, so going back never loses what one loaded in the meantime
- phlo: `phlo plugin list` and `phlo plugin inspect` show the installed plugins, and `phlo plugin update` finds newer versions
- phlo: `phlo plugin check` reports plugins that do not load
- phlo: a new service plugin made with `phlo plugin create` works; before, it stopped every `phlo services` command. A new hook plugin loads
- phlo: `phlo plugin list --all` and `phlo plugin search` find ingestion, hook and resource plugins by `--type`
- phlo: `phlo migrate decorators-2026-05 --write` changes no file when one of them cannot be read
- phlo: `phlo deploy --status` names the version that `phlo deploy --back` returns to
- phlo: `phlo deploy` checks a version that uses a package from a folder beside the project
- phlo: `phlo backup pitr` on a project without containers changes nothing and says what to use instead
- phlo: a backup schedule that never comes, such as 30 February, is refused
- phlo: the command to restore a backup made with `--target`, and the commands to go back after a failed upgrade, are complete
- phlo: on a project without containers, `phlo upgrade plan` points to `phlo upgrade packages`
- phlo: a regulated project without access rules gets an error that says so, instead of a traceback
- phlo-polaris: a Kafka record replaces the row that has its key, as it does with Nessie. Updates of an existing key used to be dropped.
- phlo-polaris: Kafka records load into tables with 32-bit and decimal columns, and a record that does not fit says why.
- phlo-polaris: a run can stage a table again after its release. The released candidate used to stay open and could not be promoted.
- phlo-kafka: a field that only some records of a batch have is no longer lost.
- phlo-ducklake, phlo-duckdb: a pond, or any lake with its catalogue in PostgreSQL, can be
  read and written again. It failed with `Unknown secret storage found: "local_file"`
- phlo-observatory: on a computer that does not run the project's backup schedule, such as
  your own when the server does, the Backups page says so calmly instead of as an error
- phlo-postgres: PostgreSQL without Docker keeps working on a Linux server after
  its user signs out. systemd then clears that user's shared memory, and
  Observatory answered "Authorization is unavailable"
- pgweb, PostgREST, Hasura, Grafana, the postgres exporter and phlo-observer now reach PostgreSQL with `sslmode=verify-full` against the stack's CA when internal TLS is on; before, they connected in plain text (pgweb with `sslmode=disable`). A service's `tls` block can now override its file-delivered credentials (`secret_env`), such as a connection URL.
- `phlo doctor --security` no longer reports Postgres TLS as fine while services still reach it without verifying the CA: `postgres.tls` names them.
- PostgREST and Hasura serve published marts to anonymous callers; they now declare `sign_in`, so `phlo services init --auth` puts them behind the sign-in gateway like the other web UIs.
- `auth.web_ui_without_sign_in` is now judged from each service's own `sign_in` ports rather than a fixed list of service names, and reports a service whose port the gateway does not front even when oauth2-proxy is in the stack. Superset, which has its own login, is no longer reported.
- Settings under `env:` in `phlo.yaml` now apply to every command. Before, they
  reached some commands only after `phlo services init`, which a puddle never
  needs: with `DUCKLAKE_METADATA_SCHEMA` or a bucket set there, a load wrote to
  one place and `phlo duckdb query` read from another.
- `phlo connect` describes a DuckLake whose catalogue address or bucket keys are
  project secrets. It used to say that the project had no DuckLake.
- phlo: `phlo services add observatory` works after an attempt that failed. The access rules of that attempt stayed behind, and the next one left you signed out
- phlo-trino: publishing marts to Postgres or another publish target no longer copies tables protected by `access_policies` raw; the copy has the masks and row filter applied, as for every reader of the preview server. `apply_access_policies=False` publishes the raw table on purpose
- phlo: a data product finds the quality checks of its tables whether the project names the table, such as `raw.orders`, or the asset that writes it, such as `orders`. It said "no quality checks yet" for a table named one way whose runs were recorded the other way, so it could not be published
- phlo: the tests that dbt and phlo-transform run with a model count when you publish its table. They were left out of the record of the run
- phlo: `@phlo.contract`, `@phlo.publish` and `@phlo.access` are read together when one names the table and another its asset
- phlo: `phlo products` and `phlo governance check` know which loads write which tables, and who owns them
- phlo: `@phlo.observe` watches the age and the rows of a table that you name by its asset
- phlo-observatory: a data product says "Published" once all its tables are, and how many are so far. It always said "Draft"
- phlo-observatory: a declared data product is listed under its domain when the project names it by its asset
- phlo: `phlo doctor --security` fix hints link the published "Secure the stack" guide instead of a `docs/` path a PyPI install does not contain (#1539).
- phlo: every `PhloError` now links its section of the published troubleshooting guide. The old `docs.phlo.dev` links did not resolve.
- phlo: a service that runs without a container no longer keeps the terminal open that started it, so `ssh server phlo services start` ends
- phlo-dbt: the next step that `dbt-medallion` prints builds all its models, instead of failing on a
  table that does not exist yet
- phlo: make `phlo contracts` and `phlo products`, and the dataset pages of the
  API, work on a project without containers. Their records are in
  `.phlo/state/records.sqlite` there, and no longer need PostgreSQL
- phlo: say in `phlo contracts check` that a table has no snapshot yet, or had
  one schema so far, instead of counting snapshots
- phlo: a settings error no longer tells a project without services to start them
- phlo-postgres: find the same dataset states from the host and from a
  container. The record belongs to the project's name, not to the path of its folder
- phlo-postgres: commands that look for a setting, such as `phlo storage undrop`,
  work on a project without containers that never had a PostgreSQL
- phlo: image builds no longer read the project's tables, database, credentials and logs from `.phlo`
- phlo: a service started as a process is refused when another program uses its port, and is no longer
  waited for after it has ended
- phlo-dlt: projects and users on the same machine no longer share one temporary folder for the files of a
  load, which could fail with "Permission denied" or mix the files of two projects with the same table
- phlo: `phlo deploy` can replace a version whose secrets are readable with one
  whose secrets are encrypted, and the other way round
- phlo: a backup of a project without containers leaves out that computer's
  settings for sharing Observatory, so restoring it on another computer locks nobody out
- phlo-ducklake: a puddle whose tables are already in Parquet files moves to a pond, instead of
  stopping because those files are still on disk
- phlo-transform: after an upgrade phlo uses the engine it is pinned to, not the one an older phlo
  installed in `.phlo/bin`. `phlo transform install --from-source` builds to the same place
- phlo: `phlo connect` and the Observatory show `<POSTGRES_PASSWORD>` in a pond's catalogue address
  instead of an internal placeholder
- phlo: a stack whose Observatory was removed with `phlo services remove observatory` starts, instead of
  asking for the Observatory's ports
- phlo-transform: a try refuses a `PHLO_TRANSFORM_TRINO_ENDPOINT` that names another server than the
  project's Trino, because the try's copies are not there
- phlo: moving back to a stack takes along days that were loaded again since, at their new time
- phlo-ducklake, phlo-duckdb: an error about a PostgreSQL catalogue that does not answer no longer
  shows its password, and `phlo duckdb` reports it without a traceback
- phlo-api: previews of tables that phlo-transform builds work instead of answering 503
- phlo: `phlo connect` gives tools outside the stack an address of the object store they can reach
- phlo: restoring a backup of a puddle no longer replaces the lock of the running helper, which left several
  helpers running and the pages for changes waiting
- phlo-postgres: a puddle's PostgreSQL starts again after a backup was restored as root
- phlo-api: a notebook whose Python cannot start says why, instead of "Internal Server Error"
- phlo, Observatory: Upgrading a project without containers, such as a puddle, moves its code into a folder for each domain. The upgrade stopped at "Start the services" and went back. If the services do not start, every file goes back to its old place.
- phlo, Observatory: An upgrade that did not work shows phlo's whole message, and not only its last three lines.
- Observatory: "Put the packages of before back" shows as done when it worked, as do the other steps that put things back.
- nessie: `phlo branch` and the other Nessie commands work on Python 3.14; they reported that Nessie was not available
- phlo: close urllib HTTP errors after handling them, which Python 3.14 reports as leaked temporary files
- phlo: the settings reference inventory reads class annotations through `inspect`, so it works with Python 3.14's lazily evaluated annotations
- phlo-pandera: the checks that compare two tables run on every query engine; they only worked on Trino
- phlo-pandera: comparing two tables reads the source for the same days as the checked table, and finds groups that only
  one of them has
- phlo-pandera: `MultiAggregateConsistencyCheck` without `group_by` compares each total with its own column
- phlo-pandera: `CountCheck(min_rows=...)` and the comparisons fail on an empty table instead of being skipped
- phlo-pandera: a failure of a check with `blocking=False` is a warning, so a staged table is still published, and a
  `SchemaCheck` follows `blocking` too
- phlo-pandera: `warn_threshold` is a share of the bad rows, as documented, not of the failed checks
- phlo-pandera: a table without `_phlo_partition_date`, such as one that a model builds, is checked without `full_table=True`
- phlo-pandera: a `query` with `OR`, `GROUP BY`, `LIMIT` or `UNION` is read for the right days
- phlo-pandera: `FreshnessCheck` reads times without a zone as UTC on every computer
- phlo-pandera: two checks of the same kind on one table each keep their result
- phlo-pandera: a `SchemaCheck` runs beside the schema of a load and beside another `SchemaCheck` of the same table. It is
  named after its function, `pandera_contract_<function>`; the shared name dropped one of the two, or stopped Dagster
- phlo-pandera: two files whose check functions have the same name for one table are refused; only the last one ran
- phlo-pandera: `phlo schema validate` counts missing descriptions and constraints as suggestions in its last line
- phlo-transform: `phlo transform run --ref dev` builds into the branch on Trino. It is refused where the query engine has
  no such branch, as in a puddle; both built into the live tables
- phlo-trino: a session on a branch names the catalogue of that branch
- phlo: `phlo.quality.rules` takes `phlo.ref(...)` as its table for every rule
- phlo: `phlo.ref("dlt_orders")` names the table with its schema, `"raw"."orders"`; it said only `"orders"`
- phlo-dbt: "Make it a table" no longer turns a `WITH` into the `ref()` of a model with the same
  name, prefers a source whose schema matches over a model with the table's name, keeps quoted table
  names, and keeps `{{` in a text as text
- phlo try: say what is wrong without a Python traceback when the run cannot start, such as with
  `--partition` for a model that has no partitions
- phlo-ducklake, phlo-duckdb: the Query page, notebooks and models work before
  anything has been loaded; they said "The DuckDB lakehouse could not be opened"
- phlo-api, phlo-duckdb: when the query engine does not work, the Query page
  says why
- phlo-api: the Query page's catalogue and table details wait for their turn when other pages
  are reading, instead of saying "Query catalogue is unavailable" or leaving details out
- phlo: a run whose data was already published can no longer be marked as a launch that was
  refused
- phlo: `phlo query` works again in projects that run in containers, where the user has no name
- phlo-observatory: an agent request says which environment it changes, if that is not the one on the page.
- phlo-api: an agent request shows a new value also where phlo cannot read the present one.
- phlo: `validate_read_only_sql` no longer refuses a `SELECT` with a word such as `update` in a string, a comment, a
  quoted name or a function name, nor `SHOW CREATE TABLE`
- phlo: `limit_sql` keeps its `LIMIT` when the query ends in a `--` comment
- phlo: the check for SQL that changes data, in the engines' command lines, skips names in backticks
- phlo-delta: a batch that lacks a column, because no row had a value for it, sets that column to null. An append or an overwrite with such a batch failed, and a merge kept the old values without a word.
- phlo-delta: merges, deletes and retention run again when another writer got ahead of them, instead of failing the load
- phlo-delta: rolling a table back to the version it is already at does nothing, instead of failing
- phlo-airflow: a day that a schedule missed is loaded together with the tables that read it, also when those were built without that day
- phlo-airflow: under write-audit-publish, changing or removing a schedule, a watch or an asset while its run was going held up later runs of its tables for up to 18 hours, or for good. That run now counts as failed.
- phlo-dagster: `phlo try` says why a model was refused or failed as a whole. It gave only the name of the step.
- phlo, phlo-duckdb, phlo-api: exports and query results write small decimals with all their digits. The zero of a decimal column arrived as `0E-9`.
- phlo: the background service recorder stops when its project folder is deleted.
  It could write its files again and bring part of the folder back.
- phlo: `phlo.ref("asset")` works whichever file is imported first: a quality
  rule looks the table up when it runs. A reference to an asset that is not
  there, or names no table, is an error that says what to do, where it used to
  become the bare asset name in SQL
- phlo-kafka: keep events on the Kafka volume. Until now they were lost when its container was replaced, as an upgrade does
- `phlo services init` on an existing project no longer says it created
  `.phlo/docker-compose.yml` when it kept the shared file. When phlo.yaml (or a
  newer phlo) now generates a different one, it says so and names
  `phlo services init --force` (or `phlo upgrade plan`). The guide for
  `query_auth.users` now says `--force`.
- phlo: `rejected_rows` on a protected table needs an `access_policies` entry that masks
  `rejected_row` for the same users, not just any entry for the rejected table
- phlo: `phlo query --tables` follows `--limit`, and lists every table without it
- phlo: `phlo services start` recognises an Observatory image of another version instead of
  waiting for it until it fails
- ci: the release pull request updates again after a UI package release, whose tag
  made the release tool count changes from there.
- ci: a release tags the Airflow and DBOS images with the version that their service files
  ask for, so a new project can pull them.
- ci: a release whose notes are too long for GitHub shows the first part and links to the rest,
  where publishing used to stop at its last step.
- ci: the release pull request can be updated again. Two example locks took phlo from
  PyPI, where the coming version is not published yet
- ci: an update of the release pull request that fails or runs out of time opens an issue
- Release publishing waits for PyPI provenance and a newly created GitHub release to become readable, instead of failing a release that did publish
- Polaris and its bootstrap, phlo-catalog, and Airbyte (server, bootloader and Temporal) now reach PostgreSQL with `sslmode=verify-full` against the stack's CA when internal TLS is on, instead of in plain text. A test now fails for any packaged service that depends on Postgres without a `tls` block.
- Airbyte: its database migrations failed with `type "public.actor_type" does not exist` once the database had a schema named after the database user (phlo creates `phlo`), because they ran in that schema. Airbyte's JDBC URLs now pin `currentSchema=public`.
- Removing a tool now also stops the tools that came along with it, unless you added them yourself or something else needs them. Removing Grafana used to leave Prometheus, Loki and Alloy running.
- `phlo services add mcp` links to the MCP server's page again.
- phlo: adding or removing a tool that is only a package, such as phlo-transform or phlo-reports, now reaches the images and the API of a project in containers. Before, it took `phlo services init --force`
- phlo: an image that a package adds to is built again when what goes into it changes, or when phlo is updated
- phlo: a restore on a lake or pond leaves `domains/` as it is. It put the models and pipelines of the backup over later changes to them.
- Missing values stay missing when phlo loads or delivers them into a ClickHouse column of the type `LowCardinality(Nullable(String))`. They became empty texts.
- A project without containers that keeps its catalogue in PostgreSQL starts again after a restore on another computer. PostgreSQL refused its restored folder because others could open it.
- Retention now cleans tables with many orphan files, and tables that are written to while it runs. Orphan cleanup no longer stops at a fixed number of files, and a new snapshot between the plan and the delete no longer invalidates the plan. The checks for branches, tags, dropped tables and writes in flight are unchanged.
- A retention step that the table store blocks now fails the run. It used to report success.
- phlo: `@phlo.observe(row_count_change=...)` now checks the table. It compares
  the number of rows with the load before, and warns or fails above the limits.
  Until now the limits were only listed and nothing looked at them
- phlo: `phlo logs`, `phlo why` and `phlo diff`: a duration just under a second or a minute reads `1.0s` or `1m 00s` instead of `1000ms` or `60.0s`
- phlo: `phlo logs`: a damaged record of what a service normally writes no longer stops the command
- phlo: an observer that is slow or cannot be reached no longer holds back the run journal and the terminal view. Remote observe drains now deliver on their own thread (failed critical events are still spooled and replayed), so `phlo logs --run` and `phlo run` show a run's steps and its cause instead of "No steps were recorded for this run"
- phlo-dagster: a run's own events reach the run journal before its result is written, so a short run's steps no longer depend on the process's exit flush (they were lost when it did not finish)
- phlo: `phlo services add` applies the new service's settings to running services (adding the observer or the catalogue now reaches Dagster and phlo-api straight away instead of after the next `phlo services start`)
- phlo-airflow: a development stack puts only the installed packages' mounted sources on the Airflow path, so packages the project does not use no longer load their plugins and warn in every task's run tree
- phlo-dbos: the alert for a failed asset is sent when it fails, not when the
  whole run ends
- phlo-dbos, phlo-airflow: a `watch` that never answers is given up after five
  minutes, reported once and tried again later. On DBOS it stopped that watch
  for good, without a word
- phlo-dagster, phlo-dbos, phlo-airflow: tables without partitions that a missed
  day reads are loaded before that day, not after it
- phlo-dbos: after the process of a run is killed, `phlo logs`, `phlo why` and
  `phlo monitor` say that it was interrupted and how to carry on, not that it
  is running
- phlo: `phlo upgrade` no longer lets a service with `image_change: same-major` but no `major_change` reload move to a new major version
- phlo-airflow: assets that share a `cron` and read each other now run in order, from one
  DAG, instead of all starting at the same moment
- phlo-dagster: run an asset at its `cron` when it reads tables with another schedule, with none or
  loaded by the day; it never ran
- phlo-dagster: cancel the run when `phlo run` or `phlo backfill` is stopped with Ctrl-C, and
  carry on with every day that is left with `phlo backfill --resume`; stopped at the wrong moment, it
  started one more day, or reported the run as failed and sent an alert
- phlo-dagster: keep launches apart by `--delay` when `phlo backfill --parallel` runs several at once,
  and let a day take longer than an hour
- phlo: refuse days written another way than `YYYY-MM-DD`, twice, or beside a date range in
  `phlo backfill`
- phlo-dagster: accept asset names with dots in `phlo backfill` and in every selection
- phlo-dbos: end a launch whose failure could not be recorded or shown; it hung
- phlo-dbos: do not count a day as built when a table that it needs had failed in the same backfill
- phlo-dbos: refuse a schedule that never comes, such as 30 February; it ended the worker
- phlo-dbos: refuse days that have not ended or lie before the asset's first day, as Dagster does
- phlo-dbos: do not call a launch interrupted that the worker has yet to start
- phlo-dbos: start a schedule that comes back to the project at its next time, not with a missed one
- phlo-dbos: end the worker when the command that started it is killed
- phlo-dbos: read the pipelines from `PHLO_DOMAINS_PATH`, as Dagster does
- phlo-airflow: give the checks of a group's assets names of their own; two with the same name
  kept every DAG from loading
- phlo-airflow: build the day that a schedule was due for in runs that start after midnight
- phlo-airflow: end a load as soon as its run is cancelled, from Observatory or with Ctrl-C on
  `phlo run`, which left it running; it went on and wrote its rows. `phlo logs` now shows
  it as cancelled, and it sends no alert
- phlo-airflow: keep a task alive when a log line has a field called `target` or `msg`; an alert that
  could not be delivered ended the alert job and was sent twice later
- phlo-airflow: read the pipelines from `PHLO_DOMAINS_PATH`
- phlo-dagster, phlo-dbos, phlo-airflow: retry at once with `retry_delay_seconds=0`, and on DBOS wait
  longer than an hour when the asset says so
- phlo-dbos: when a load failed, models that do not read it were held back too, if they were built in one step with one that does
- phlo: a script that imports phlo no longer prints phlo's debug lines
- `on_schema_change` with `freeze`, `discard_columns` or `discard_rows` accepts a data frame for a table with required columns. Before, `freeze` refused every load after the first one, and `discard_columns` emptied the required columns and then failed. Empty values in a required column are still refused
- Commands that need this machine's age key skip a damaged line in the key file, and say what to do when no line can be used. Before, they stopped with a Python error
- phlo-pandera: `phlo schema inspect` shows which columns may be empty, their rules and descriptions, and with `--iceberg`
  the types that phlo creates
- phlo-pandera: `phlo schema diff` sees a column that starts or stops taking empty values, and says why it cannot read a schema
- phlo-pandera: `phlo schema generate --update` imports the types that the new columns need
- phlo: `phlo contracts snapshot` accepts a field without `nullable`, as its help says
- phlo: `phlo governance check --module` with a module that does not exist gives an error, not a traceback
- phlo-iceberg, phlo-delta, phlo-ducklake, phlo-clickhouse, phlo-pandera: a
  column of a table made from a schema has the name in `Field(alias=...)`, as
  the checks of its rows already expected
- phlo: a native service's `dev.environment` can now read project values and secrets (`${NAME}`), and a value its environment, command or health check needs but cannot find stops that service's start instead of failing with a traceback. `${NAME:?why}` also refuses an empty value, and an empty value takes the `${NAME:-default}` default, as in Compose
- phlo: `phlo services start --native` runs a service's `post_start` hooks, as starting it in a container does
- phlo: `phlo services status` lists services started with `--native`, and works when no container runtime is installed or running and they are the only ones asked for
- phlo: a lake or pond installed from GitHub builds its service images from the installed
  commit, instead of starting the containers of the last release with newer settings
- phlo: `phlo services start` uses a port or other `env:` setting that changed in `phlo.yaml`,
  which reached the containers only after `phlo services init`
- phlo-api: the days of one backfill are listed in order, newest first, in Observatory's runs
- phlo-dlt: a load of a day without rows no longer prints long warnings about its columns
- phlo-observatory: the backup dialog of a project without containers says that the backup
  waits for a run that is going on, not that it cuts it off
- phlo-dbt: "Make it a table" works in a lake without a dbt project, which it starts, and the
  new table is linked to the tables that it reads
- phlo-observatory: "Update now" goes to the live tables, also when someone has left a branch
- phlo-observatory: the browser checks the names of new branches and metric models again
- phlo-observatory: "say where alerts go" in the settings opens the dialog that does it,
  also in a new project
- phlo-dagster: `phlo services start` waits for the Dagster daemon, and names it when it is not
  ready. It said that everything runs while the daemon failed again and again
- phlo: Observatory asks the computer again after phlo was updated from git, instead of saying
  that a page could not be loaded
- phlo: going back to a backup keeps the phlo that is installed, also one from git
- phlo: services that a backup stops for a moment are no longer reported as killed, in
  `phlo logs` and in alerts
- phlo: changing a setting no longer turns notebooks on in a project that does not run them
- phlo-pandera, phlo: `phlo schema list` and `phlo config validate` say what they looked at
- phlo-airflow, phlo-dagster, phlo-dbos: a table on another schedule that was built for a day
  without its input is built again when that day is caught up on
- phlo-duckdb: `SUMMARIZE` and `DESCRIBE` of a table with hidden columns or rows work, and so does a
  join in brackets with one.
- phlo: a change can be tried in a project that keeps settings in `access/tables/`, `contracts/` or
  other files that `phlo.yaml` and `phlo.toml` include.
- phlo: a job on the host that fails says why, also when its command ran another one.
- semantic layer: `OFFSET` in `FROM semantic.metrics` works, and clauses that phlo left out without a
  word (`GROUP BY` something else, `DISTINCT ON`, `QUALIFY`, a sample, `NULLS FIRST`, `LIMIT` in
  percent) are refused
- semantic layer: columns come in the order of the `SELECT`, a table alias works, and names can be in
  any case
- semantic layer: a count is 0 instead of empty where one of two tables has no rows, a division by
  zero in a derived metric is empty instead of infinite, and grouping by a foreign key keeps the
  values that the other table does not have
- phlo semantic validate: refuse broken SQL, aggregates and subqueries in expressions, unknown or
  repeated inputs of a derived metric, fields that a metric's type does not read, and unknown keys
- phlo semantic query: return more than 1,000 rows when `--limit` asks for them
- phlo query, phlo semantic query and phlo try: `--json` stays valid JSON with infinite numbers
- phlo change live: refuse a metric that cannot be asked for, such as one that filters on a dimension
  that is not there
- phlo semantic query and compile: refuse options beside `--sql` instead of ignoring them
- phlo: `phlo services add s3`, or another store outside the stack, no longer fails by starting a container that does not exist
- phlo: `phlo services remove --json` prints only JSON for a service whose package is gone, and `--check` says what would change
- phlo: `phlo services add` and `remove` no longer name running services as restarting when their containers stay as they are
- phlo: a command refused in a project that is not set up no longer makes a `.phlo` folder, which let the next command go ahead
- phlo: `phlo services preflight --observatory-dev` says that a project has no stack yet instead of ending in a traceback
- phlo: what `phlo services start` and `phlo doctor` say about ports and secrets no longer names `.phlo/.env.local`, which newer projects do not have
- `phlo services reset NAME` deletes the data of that service; before, it kept the volume and said that the reset was complete
- phlo-pandera: `phlo schema generate --from domains...` finds the files of the project
- `phlo.helpers` works in a script of your own inside a project; before, it said that no query engine was selected
- phlo: `phlo services stop --profile`: a misspelt or empty profile is refused. It stopped every service, and with `--volumes` deleted all data
- phlo: `phlo services list`: a running service that publishes a range of ports no longer stops the command
- phlo-dbos: `phlo run` and `phlo status` work when the worker runs as a process (`phlo services start --native`)
- phlo: `phlo storage`, `phlo retention` and Observatory's Storage page do too
- phlo: `phlo services start --native` starts phlo's helper, which Backups, Settings and Tools need
- phlo-observatory: Services shows the services that run as processes beside containers, and leaves out a setup step that is done
- phlo: a backup says so when a database runs as a process beside containers, instead of starting an empty container of it
- observatory: a table whose limit comes from an incident policy or the settings shows that limit
- observatory: Query shows a table as late by the limit of its own
- phlo: `phlo governance`, `phlo products` and the Data products page know the owner that a SQL model names, for a table whose declaration names none
- phlo: the chat works with OpenAI's newest models, which refuse to look things up over chat completions. phlo now uses OpenAI's Responses API
- phlo: `phlo services remove` stops a service that runs as a process beside containers
- phlo-observatory: Settings no longer says "No setting like that" while it is still reading the settings
- phlo, phlo-api: apply `authentication:` and `api.authorization.mode` in phlo.yaml to the API in the stack; empty variables no longer win over them
- phlo: `phlo services init` writes the sign-in choice once, under `authentication:`, so changing it there is enough
- phlo-api: pass `PHLO_ENVIRONMENT` and `PHLO_REGULATED` from the shell to the API, so its checks of who may do what match the environment
- phlo: `phlo services preflight` counts for production a sign-in service or no sign-in chosen in phlo.yaml
- phlo: changing `services.nessie` or `services.dagster` before the first `phlo services init` no longer leaves out Observatory and phlo-api; only a command or workspace of your own asks for `environments:`
- phlo: leave a container of your own out of the stack with `enabled: false`
- phlo: `services.<name>.logging` with only `max_size` or only `max_files` takes the other from `infrastructure.logging`
- phlo-kafka: a broker whose `KAFKA_PORT` is changed tells programs outside the stack that port
- phlo-oauth2-proxy: the default sign-in callback follows `TRAEFIK_DOMAIN` and `PHLO_API_HOST`
- phlo-catalog-plugin, phlo-api: outside the stack, the catalogue is reached at `PHLO_CATALOG_PORT`
- phlo-dagster, phlo-airflow, phlo-api: read the pipelines from the folder that `PHLO_DOMAINS_PATH` names, as the CLI does
- phlo-dagster, phlo-airflow, phlo-api, phlo-trino, phlo-nessie: `ICEBERG_WAREHOUSE_PATH`, `ICEBERG_S3_REGION`, `S3_PATH_STYLE_ACCESS` and `TRINO_CATALOG` under `env:` reach every container that uses them
- phlo: the settings page says which sign-in settings must agree with phlo.yaml, and lists each variable once
- phlo: `phlo settings set` checks that a service it adds has started, and removes it again when it has not
- phlo-observatory: giving someone a role without a recent second sign-in step says so, instead of blaming the role
- phlo: `phlo storage undrop` and other commands that read the Observatory settings work in a
  project without a PostgreSQL, which has the default settings. Before, they always failed there.
  When a database is configured and does not answer, they still fail
- phlo: a secret with `$`, ` #`, quotes or spaces is the same in phlo as in the services, and `phlo secrets set` stores it as given and keeps the file's comments
- phlo: `phlo secrets encrypt --recipient` no longer locks out this computer and the people who had access before
- phlo: two commands that change secrets at the same time no longer lose one of the changes, also with OpenBao
- phlo: a secret with several lines is refused everywhere; before, an encrypted project accepted it and could not start
- phlo: `phlo settings set` keeps the comments of a `phlo.yaml` that starts with `---`, the comment behind a changed value, letters such as é, and Windows line ends
- phlo: `PHLO_*` names in `env:` of `phlo.yaml` count for typed commands also where a setting is read from the environment only
- phlo: `env:` gives `true`, lists and mappings as JSON, and leaves out a name without a value
- phlo: `phlo init` makes a project that installs in folders called `My Shop`, `café`, `123` or like a package
- phlo: `phlo services add` turns on again what the service needs, such as postgres for pgweb after `phlo services remove postgres`
- phlo: `phlo pipeline check` no longer fails on schema files and helpers beside the pipelines
- phlo: a service, Docker or Podman that does not answer gives an error with what to do, and `| head` no longer ends in a traceback
- phlo: `phlo services logs`, `restart` and `stop` name a service that the project does not have
- phlo: `phlo backup schedule disable` and `phlo services boot disable` work on a computer without cron
- phlo: files that are not UTF-8 text, and a damaged record of a secret rotation, are named instead of a traceback
- phlo: `phlo deploy` can put live a version older than the last one on a machine from `phlo host add`.
  Before, it stopped with "Refusing to create empty bundle".
- phlo: sign-in works with services that leave the optional `alg` out of their signing keys, such as Microsoft Entra; phlo refused to start with them
- phlo: `groups: admin` of a static user or service token is one group, not one for each letter, and an empty `groups:` no longer fails every request
- phlo: a token signed with a shared secret no longer counts before its `nbf` time
- phlo: the startup check of regulated mode names the services that it blocks
- phlo: the event recorder closes the engine's event stream, and does not start a new one after it was told to stop
- phlo-api: the context of an operation (`GET /api/v1/operations/{operation_id}/agent-context`) holds the log lines of its run; its `logs` were always empty
- phlo-sling: `pii` also covers source columns in capitals. Their original values were
  stored before
- phlo-sling: a load no longer asks for the password of an installed service that it does
  not use
- phlo-sling: UUID columns load a second time, and other widths of a decimal or time are no
  schema change
- phlo-sling: errors say what went wrong, and results have the number of rows
- phlo-sling: `build_partition_where` keeps the time of a window's start and end
- phlo-kafka: keep fields that the first message of a batch does not have
- phlo-kafka: an empty message, or one that is not JSON or has no key, no longer blocks a topic
- phlo-kafka: a misspelled topic or a broker error fails the run instead of loading nothing
- phlo-kafka: messages count as dead letters only when the broker has confirmed them
- phlo-airbyte: a lost answer no longer fails a run, and a run joins a sync that is under way
- phlo-airbyte: `phlo airbyte sync` checks permissions in regulated mode
- phlo-sling: a database address stored with `phlo secrets set NAME` works as a connection
- phlo-kafka: a project without PostgreSQL keeps its place in Kafka in `.phlo/state/kafka/checkpoints.sqlite`; before, a load on a puddle failed
- phlo-lineage: the address of its database can be in `phlo.yaml` or a secret, as `LINEAGE_DB_URL`
- phlo-lineage: `phlo lineage inspect` and `impact` join a load, its table and the models that read it; before, the chain ended at the table
- phlo-lineage: a load that no model reads yet shows with its table, also when Sling made it
- dagster, dbos, airflow, nessie, trino: the first start may take up to ten minutes before Docker calls the service unhealthy, so
  services that wait for them start on a slow container VM too
- services: when a service is not ready in time, `phlo services start` says how to allow it longer
- dbt: reading a dbt project may take up to ten minutes instead of one, so a large project or a slow machine no longer ends in
  "dbt asset discovery failed: manifest_unavailable"
- phlo: give a service that runs without a container 180 seconds to answer
  instead of 60, let `phlo services start --ready-timeout` change that, and
  say so when one is too slow
- observatory: name people in Notifications, incidents, Services, Query and loads
  instead of showing the ids of their accounts
- observatory: list the errors of services that run as processes under Unusual on Logs
- phlo-api: count the problems in service logs whose lines have no date, and show the
  error of a traceback instead of its first line
- phlo: run `phlo query` and `phlo semantic query` on a stack started with
  `phlo services start --native`, where they said that phlo-api is not running
- phlo-dlt: date, decimal and other object-typed validation schema columns were forced to text when staging rows, so the load failed against the table the contract created (`string -> date32`)
- phlo-dlt: staged files from one load that mixed Arrow and row items could not be combined (`_dlt_load_id` dictionary vs string)
- phlo-trino: the Query page can read views on a lake
- phlo-trino: the read-only Trino uses changed access rules without a restart
- phlo-api: a rule that names a catalogue also counts on the Query page
- phlo: containers reach MinIO, RustFS, SeaweedFS, Polaris and ClickHouse on the port they listen on, also when the published port is another one
- A project without containers starts from a clone. Before, `phlo services start` stopped with `No such file or directory: .phlo/overrides/.env`
- `phlo services init` and `phlo services start` give a clone the local user's access again. phlo.yaml sets it up and git does not keep the files, so the API refused everybody
- phlo: `phlo authz plan`, `sync` and `verify` accept the rules that phlo writes
- phlo: a check that passed no longer shows as an error in a run's log
- phlo-api: requests no longer fail now and then while the API reads the project's pipelines again
- phlo-api: a project that moved off containers no longer lists the ones it had
- phlo-observatory: pages for administrators say so to everyone else, and no longer show an error
- phlo-api: a token that names a scope is held to it also when its owner is in a group called `admin`
- phlo-api: the rules alone say who sees values from files that become a table, and no scope is needed for it
- phlo: an environment that you closed to the starting roles stays closed
- `phlo logs --run` lost the end of a step (its write, checks and outcome) when the step ran in a worker process and the machine was busy. Worker processes end without running `atexit` handlers, so run-journal events still queued for delivery were dropped; on Python 3.12, a worker that exited right after its last event lost all of them. Workers now deliver queued events before they exit.
- A run's journal-only records (such as its outcome) were dropped in a process that had not logged anything before them. The journal now sets telemetry up on first use.
- phlo: `phlo services stop` also stops the services that run as processes beside containers (`phlo services start --native`)
- phlo-dagster: `phlo run` and `phlo backfill` say that they wait for Dagster to start, and stop with its last log lines when it cannot
- phlo-alerting: stopping a service that is already unhealthy sends no alert, neither that it is unhealthy again nor that it recovered; it counts as recovered once it runs healthy
- phlo-sling: `phlo sling run` uses the `use_bulk` setting of a connection in phlo.yaml
- phlo-iceberg: checking what old versions a table would lose says that their size is not known, instead of 0
- phlo: `phlo storage` and `phlo retention` work in this process on a stack without containers
- phlo: `phlo storage tidy` takes a table's name without its schema when only one table has that name
- phlo: `phlo storage` says to start the project when the service that it runs
  in is stopped, and `undrop` says why it cannot bring back a name with a dot
- phlo: a backup says when the files of a puddle's or pond's tables are in a
  bucket, and so not in the backup
- phlo: `phlo settings set` on a project without containers takes a changed
  `env:` value into the generated settings at once
- phlo-api: a table that someone makes, drops or renames with SQL counts right
  away where Observatory lists columns, and not after up to ten minutes
- phlo-superset: publishing the semantic layer no longer deletes metrics people added in Superset to a published dataset; phlo now updates or removes only the metrics it wrote
- phlo: `phlo services add` gives running services the settings for a new one before its setup, which
  could fail without them
- phlo: a service without a profile can need one that has a profile
- phlo: a bearer token that nobody knows is refused, also in development without sign-in
- phlo: on a puddle, `phlo services add` gives running services the settings for a new tool before the
  tool's setup, so that Superset gets the project's metrics when the API runs already
- phlo-superset: starts again after a move from Trino to DuckDB
- phlo-api: on a puddle, a tool can use the token of a service account, as regulated mode needs
- phlo: `bearer` in an `Authorization` header is read in any letter case
- phlo-nessie, phlo-iceberg, phlo-api: `phlo tables history` and a table's snapshots in Observatory list every version. They read the Iceberg metadata, in which Nessie keeps only the current snapshot, so they always showed one. The versions now come from Nessie's commit log, and `phlo tables history` shows the commit and the row count of each.
- phlo-nessie, phlo-iceberg: rolling a table back to an earlier snapshot works with Nessie. The earlier version is committed again, and the history stays.
- phlo-observatory: show tables in Flo's answers and in the text cells of notebooks as tables, not as
  lines with pipes. Links, nested lists, checklists, quotes, dividing lines and struck words show as
  such too.
- phlo-openmetadata, phlo-postgrest, phlo-lineage: a dbt model is known by the
  table dbt makes of it, so aliases and versions are right and ephemeral models
  are left out, with what they read passed on to the models that read them
- phlo-openmetadata: `phlo openmetadata sync` files each dbt model once, under
  its own schema, instead of under every schema of the project
- phlo-testing: `free_port()` returns a port that outgoing connections never take, so a service under test no longer finds it in use now and then
- phlo-transform: run a test that reads several models once the last of them is
  built. It failed on every earlier one, so nothing after that could be built
- phlo-iceberg: pyiceberg's shared worker pool could deadlock when several tables committed at once in one process; nested pool work now runs in the submitting worker
- phlo: a failed `phlo services start --build` in a project with TLS on no longer
  says Trino's generated files are stale and should be refreshed with
  `phlo services init --force`; the check now compares with the files the
  project's settings generate (TLS variants, backup overlays, generated content)
- Grafana's charts and logs stayed empty after it was added to a new project, because the tools that collect the data were left out without a word.
- Alloy, Prometheus and Traefik no longer take in the containers of other projects on the same computer.
- The Tools page no longer has a button that opens a web page of Hasura, which is off.
- `scripts/generate_plugin_registry_data.py` keeps the tools that are only a package.
- phlo: a project whose phlo comes from GitHub gets its other phlo packages from there too, instead of older ones from PyPI
- phlo-transform: the engine finds columns and CTE names as the database does, updates of rows in place reach the models
  that read them, and a run of one partition no longer marks the others as built
- phlo-transform: a model can read another model in a new project; models at the top of `transforms/` build into the `default` schema, a reserved word in DuckDB, and the engine wrote that reference unquoted, so the run failed
- phlo-transform refuses a `[model.<name>]` section in phlo.toml that names no model. Before, it ignored the section, so a contract or an incremental setting under a misspelt name did nothing
- phlo-transform: refuse a misspelt `[phlo_transform.…]` section and a table name
  without quotes, name the commands that exist in its errors, and let
  `phlo transform check` find two models with the same file name
- phlo-transform: say which setting is wrong, such as `PHLO_TRANSFORM_JOBS=many`.
  `phlo run` said that the project has no such asset
- phlo-transform: make `phlo transform translate --json` return JSON
- phlo-transform: refuse `phlo transform use dbt` when `phlo.yaml` or the shell
  names another engine. It said that dbt was active, and nothing changed
- phlo-transform: one model with a mistake no longer stops every other model. It
  fails with the engine's message, as do the models that read it, and the rest
  is built. `phlo transform status` names them
- phlo-transform: a test that reads only sources is a check now, runs before the
  models that read them, and no longer fails runs that have nothing to do with it
- phlo-transform: an ephemeral model no longer fails when its asset runs
- phlo-transform: a test that reads a model that is not built yet names that model
- phlo-transform: a run in which one model fails still reports the lineage of the
  models that it built, and says why it failed when no model of it did
- phlo-transform: `phlo transform status` shows the adapter that the project's
  query engine decides, and `phlo transform check` refuses one that the engine
  does not have
- A blocking check that did not run, because its asset failed, is no longer
  reported as a check that failed
- transforms: with phlo-transform, a test file with a mistake in it only fails that test. It stopped every
  model of the project.
- ai functions: a `LIMIT` inside a query, without an order or with equal rows in it, keeps the same
  rows while phlo asks the model and when it runs the query. Some rows had no answer on Trino.
- ai functions, Flo: a provider of your own (`own`) at an address on the internet asks for
  `send_texts` like the others. Only one on this computer or in your network does not need it.
- try: stopping `phlo try run`, also with a termination signal, stops the engine that builds the
  model, and the run no longer shows as going on.
- try: numbers inside a list or a struct that differ only in the last digits no longer count as a
  change.
- try: rows with an empty key column are matched with the live ones, instead of counting as removed
  and added.
- metrics: a filter such as `ordered_at__day >= '2026-07-01'` works on Trino, which does not compare
  a time with text.
- clickhouse: a query without rows still shows its columns.
- clickhouse: `AT TIME ZONE` works in queries and in the definitions of metrics.
- metrics: `phlo.semantic` no longer has `rewrite_semantic_sql`. `rewrite_query_sql` and `compile_for`
  are now awaited, because they look at the tables.
- phlo-trino: with `tls` on, the read-only preview Trino behind Observatory's Query page now trusts the stack CA, so its queries reach Nessie instead of failing with "Cannot obtain metadata".
- trino: access rules from `access_policies` and `query_auth` take effect
  without a restart. Both Trino servers re-read them every 10 seconds
  (`security.refresh-period`), and the read-only preview server rebuilds its
  merged rules when `phlo services init` rewrites them, so editing
  `access_policies` and running `phlo services init` revokes access within
  seconds without interrupting running queries or pipelines
- trino: with `access_policies` set and no `query_auth`, Trino refused
  `CREATE CATALOG` and `DROP CATALOG`, so finished WAP runs could not drop their
  branch catalogue and stayed "cleanup pending". The generated rules now keep
  catalogues as open as a project without `access_policies`
- phlo-trino: starting Trino no longer makes `.phlo/trino/catalog` owned by
  Trino's container user (uid 1000) on the host. Trino joins the directory's
  group to write dynamic catalogues, and a directory an earlier release took over
  is given back to the user who generated it
- phlo-trino: a mask or filter for a table or column that `phlo.yaml` writes with capitals now works. Trino's own names have none, so the rule matched nothing and the real values were readable
- phlo-trino: a table published to Postgres hides everything that any of its policies hides, not only the first one
- phlo-trino: a grant for some columns is refused. It was given for the whole table
- phlo-trino: publishing replaces the rows of a table whose columns did not change, so its views, grants and indexes stay. If the columns changed and views are in the way, the error names them
- phlo-trino: `varbinary` columns can be published
- phlo-trino: `DESCRIBE`, `VALUES`, `EXPLAIN`, and `CREATE SCHEMA` on a branch, work while `main` is protected
- phlo-trino: `read_dataframe(schema_class=...)` converts columns written as `Series[int]` or `Optional[int]`
- phlo-trino: `DECIMAL '1.10'` keeps its digits in SQL from the Query page and in changes. It was sent as `1`
- phlo: `EXPLAIN ANALYZE` of a statement that changes data counts as a change
- phlo-trino: the wheel now ships the `tls/` folder, so `phlo services init --tls` and `--query-auth` work from a PyPI install (#1537). A test now checks that every `source:` file in every package's service definitions, overlays included, is matched by that package's package data.
- phlo: a service file missing from an installed package now stops `phlo services init` with the package and file named, instead of being skipped with a log line.
- phlo-dbt: give a run on a branch its own `profiles.yml`, so it cannot redirect a live build that
  starts at the same moment, and refuse it when the project's profile is for another engine
- phlo-api: a notebook schedule set in the very second one of its slots begins waits for the next slot
  instead of running at once
- phlo-transform: a run that the engine refuses because another model does not compile names that
  model and its error, instead of failing with "not reported"
- phlo: `phlo run --select '*'` builds every asset on DBOS and Airflow, as it does on Dagster
- phlo-api: a table that is turned off with `phlo assets off`, or in its file, is no longer counted as stopped on Home right away, and not minutes later
- phlo-api: alerts about a table that is turned off leave the bell, and its last checks no longer count as failing in the overview
- phlo: nobody is told that files are late for a table that is turned off. An alert about late files now links to its table
- phlo-dagster: no incident is opened for a table that is turned off when it gets older than its limit
- observatory: a job that was just turned off no longer says that its schedule starts it, and a job's times are not written twice
- phlo-api: a table could be renamed onto the name of one that needs approval before it is published
- phlo-api: a table with a dot in its name shows the rows, checks and result of
  each of its loads
- phlo-api: "Update now" on a table loaded by day can also update the tables built from it when those have no days of their own
- phlo: `phlo services start` moves roles and their rules to `access/` in a
  project without containers. After an update from an older phlo, Observatory
  let nobody in
- phlo: say what to run when Observatory lets nobody in because
  `phlo services upgrade` has not moved the roles yet
- phlo: stop telling a project without containers to run `phlo services init`
  when a command needs generated files
- Release checks: the Observatory upgrade acceptance now upgrades from a release whose own init already binds its environments (0.20.0 on), instead of stopping at a reconciliation guard meant for older releases
- `phlo migrate database` also works on a stopped stack: reading the schema started the database, after which phlo looked for the migration only in that one service
- `phlo upgrade apply`: when the backup fails and scheduled runs cannot be started again, the error names both
- phlo: an upgrade of a project that takes phlo from GitHub finds what was merged minutes ago.
  Before, it could install the version from before that merge and say nothing about it
- phlo-observatory: the Upgrades page no longer says that phlo is the newest because of a check from hours before
- phlo: the release notes before an upgrade leave out notes about phlo's own tests and scripts
- phlo: `phlo retention run --json` says which tables failed, and why
- phlo: hints from `phlo init`, `phlo pipeline check` and `phlo plugin create` suggest `uv add` or `uvx` instead of `pip install`, which `uv sync` undoes
- phlo: the plugin guide passed an existing folder to `phlo plugin create --path`, which the command refuses
- phlo-dagster: a WAP `phlo run` of an unpartitioned asset no longer sends the default partition to Dagster.
- phlo: delete the branch of a failed or held write-audit-publish run after a day on Nessie; it was
  kept for ever
- phlo: publish a run whose publication was cut off half way, also when the target has moved since;
  it could stay stuck as `merge_outcome_unknown`
- phlo-dagster: start a write-audit-publish run of a `cron` or `watch` once Dagster's webserver
  answers again; the tick or the change was lost
- phlo: keep an approval when phlo moves the run onto a newer target, and a rejection when the
  catalogue does not answer for a while
- phlo: let `--wait` and `phlo backfill` wait on when the catalogue refuses a publication that phlo
  tries again
- phlo: keep the place in line of a `phlo run` whose computer slept, and never start one
  queued launch twice
- phlo: show in `phlo wap list` every run that was not published, with its reason, and let
  `phlo wap discard` delete a run whatever holds it
- phlo-api: approve a held run that someone re-executed in Dagster
- phlo-airflow: load a watched change that came while an earlier run of the asset waited in line
- phlo-dbt: dbt sources that name the lakehouse catalogue (`database: iceberg`) read the WAP run's branch instead of the published target; WAP runs always load the seeds they select.
- phlo: exports built in a WAP run become current and are delivered only once the run is published; `phlo.helpers.io` readers read the run's ref.
- phlo: the first scheduled or watched runs on a new lakehouse no longer block each other with `target_hash_drift` (the empty target gets a first commit before branching).
- phlo: a step retried inside a WAP run no longer fails evidence recording, and its run no longer stays `promotion_pending` (`'retrying' is not a valid RunStatus`); reconciliation that keeps failing settles after five ticks.
- phlo-dagster: a watch or cron launch and the queued-launch sensor can no longer launch the same run twice; the queued-launch sensor no longer crashes on a waiting `phlo run`; failed, cancelled and aborted runs report `dagster_run_failed`, `dagster_run_canceled` and `dagster_run_aborted`.
- phlo-dlt: an unpartitioned source function no longer needs a `partition_date` argument.
- phlo-airflow: a group DAG (a dbt project) builds only the selected assets, and a WAP task refuses assets its launch did not seal.
- phlo-transform: WAP runs say why models failed; `phlo run` under WAP no longer needs the transform engine on the host.
- phlo: phlo errors are shown without a traceback; WAP on a catalogue without branches names the catalogue and the fix.
- phlo: inside a container, a service name that does not resolve (the service is restarting) is no longer rewritten to `localhost`; a code server or daemon started while Trino restarted kept pointing at itself, and WAP refused every promotion as configuration drift.
- phlo: promoted WAP runs can now reconcile complete. Stages are recorded under the provider that reported them (`evidence_provider` on hook events and observations) instead of all under `hook`, and the WAP profile is composed per run from the orchestrator, the publishing catalogue and the providers the run's assets declare (`phlo/evidence.<provider>` tags) or its evidence shows (ADR 0125).
- phlo-iceberg: snapshots are recorded as `publish` evidence of the run that wrote them (`evidence_scope`).
- phlo-dbt: transform and lineage evidence carries the logical run and project, and dbt's manifest and run results are recorded as artifacts of dbt's transform stage.
- phlo-transform: transform and lineage evidence is recorded under its `transform` provider, its models declare `phlo/evidence.transform`, and the engine's run report is recorded as the transform stage's artifact, so a WAP run that built phlo-transform models can reconcile complete.
- phlo: a run report shows a table write once when the ingestion provider and the table store both record it (same table, ref and snapshot); records that disagree stay separate.
- phlo: a WAP run blocked for launch context drift now names the setting that changed (for example `backend_id`).
- phlo-dlt: Pandera results from a staged contract are recorded as quality results of the run.
- phlo: Ctrl-C on a `phlo run` (Dagster or Airflow) waiting in line for an earlier Write-Audit-Publish run now stops the launch inside the stack too; before, it printed "Aborted" and the run still launched and published
- phlo: a launcher that dies while waiting in line no longer blocks later runs of its assets for up to six hours; its place in line lapses within a minute
- phlo: a WAP launch whose launcher died after preparing its branch but before submitting settles as `launch_rejected` (`launch_abandoned`) after ten minutes, its empty branch is deleted, and it can be discarded
- phlo-dagster: a run started or re-executed from the Dagster UI under WAP fails once, without three retries, and says it was not started by phlo
- phlo-api: under WAP, the Observatory's Materialize and Backfill buttons queue WAP launches that Dagster's queued-launch sensor, or Airflow's new `phlo_wap_requests` DAG, prepares and starts; before, they started runs that WAP refused
- phlo: `phlo wap discard` accepts runs held because the same table moved on (`target_hash_drift`) and launches that never started
- phlo: rejecting and then discarding a run no longer flips it back to pending and blocks its assets for six hours
- phlo-airflow: a `phlo run` that stopped before starting every planned DAG run (interrupted, or a run failed or timed out without `--keep-going`) no longer publishes the part that ran
- phlo-airflow: a new `phlo_wap_request_sweep` DAG starts Observatory WAP requests whose start was lost, instead of leaving them to hold their assets for six hours
- phlo-dagster: partitioned WAP runs carry the run configuration Dagster derives for their partition; before, they launched with none
- phlo-dagster: `phlo run <asset>` with `wap.enabled` failed from the host in a fresh project ("WAP query engine and catalogue have different backend endpoints"): the host reaches Nessie on its published port while Trino reaches it inside the stack. The host CLI now runs the launch in the Dagster container, as `phlo run` without WAP already does, and passes on who ran it
- phlo-dagster: a WAP launch inside the stack addressed Dagster on its published port (`DAGSTER_PORT`) instead of the port it listens on (3000)
- phlo-dagster: a WAP backfill stops waiting as soon as a partition's run is failed, cancelled or rejected instead of waiting until its timeout.
- phlo: the WAP launch manifest seals the partition key and which assets build it. The worker and promotion refuse a run of another partition, and each asset step refuses a partition other than the one sealed for it.
- phlo-dagster: a WAP selection with partitioned assets and `--no-default-partition` is refused before a branch is created instead of launching without a partition.
- phlo-dagster: watch sensors build the latest partition of partitioned `with_assets` instead of requesting a run without a partition.
- phlo: a plugin cleanup failure during a registry clear is logged after the clear, so the log line can no longer re-enter the clear through the hook bus's first discovery.
- phlo: views published by a WAP run (dbt or phlo-transform `materialized='view'`) no longer break once the run's Trino catalogue is dropped. After the merge, promotion points each published view at the target's catalogue, and the run's report lists them in `views_rebound`.
- phlo-dagster, phlo-airflow: with TLS on, every orchestrator container gets the object store's TLS `S3_ENDPOINT`, so WAP runs no longer fail with `ICEBERG_INVALID_METADATA` when dbt reads the lake (#1601)
- phlo-trino, phlo-nessie, phlo-polaris: run and generated Trino catalogues take `s3.endpoint` from Trino's own `S3_ENDPOINT`, as the main `iceberg` catalogue does, so they can't drift from it
- phlo-airbyte: with TLS on, Airbyte reaches MinIO over HTTPS and trusts the stack CA through the JVM truststore
- WAP runs no longer fail on dbt (and phlo-transform) models materialised as views. A run's Trino catalogue is now the main Iceberg REST catalogue pointed at the run's branch (`iceberg.rest-catalog.prefix`), instead of Trino's `nessie` catalogue type, which cannot create views (issue 1610).
- A WAP run that fails, is cancelled, fails its checks or is rejected drops its Trino query catalogue when it ends; its branch is still kept for audit until retention cleans it up.
- `phlo logs --runs` no longer lists entries that stay "running" forever: ids that only correlate events (WAP batches and logical runs, sensor ticks, Airflow's housekeeping DAG runs) are not listed as runs.
- A failed or cancelled WAP run on Airflow is reported as `airflow_run_failed` / `airflow_run_cancelled`, not `dagster_run_...`.
- phlo: extra CA certificates in `.phlo/certs/*.crt` now join the TLS trust bundle and Java truststore every service uses, so the API trusts a corporate proxy's CA like the Dagster containers do
- phlo-sling: `phlo sling run` now carries a connection's `use_bulk: false` into writes, as replications already did, so a warehouse without stage rights no longer fails on the bulk load
- phlo-sling: Sling's first-use binary download notice goes to stderr, so it no longer breaks `--json` output such as `phlo exports deliver --json`
- config: with pydantic-settings 2.16 or later on Windows, settings read a
  second time in the same environment missed every case-sensitive variable
  (such as `PHLO_PROJECT_PATH`), so API audit records from other processes
  were written under the working directory instead of the project
- secrets: `services init` keeps the committed `.phlo/secrets.sops.env` byte
  for byte when it gathers the same secrets in another order, as it does on
  Windows; it re-encrypted the file and changed the shared layout
- phlo-stencil: the picture of a workbook marks only the cells that are wrong, not the whole table around them.
- phlo-stencil: dates are shown year first everywhere, such as 2026-12-01.
- phlo-observatory: the page of a form with a workbook that does not fit says so in plain words, not with the error of the last load.

#### Security
- phlo: an access_policies allow-list may have `tables: []`, holding its users at no table access, so revoking a user's last table no longer drops them back to read access on every table; `phlo services init` and `phlo doctor --security` warn about query_auth read users that no allow-list names while others are limited
- phlo-api: Flo leaves a failed run's error out of the log lines too while `show_errors` is off,
  and **Suggest models** never sends values from other people's queries.
- phlo-api: a token that names its scopes goes no further than them on every route. Changing something
  takes `lakehouse:operate`, `project:write` or `admin`, as the reference says.
- phlo-api, phlo-mcp: the project's configuration is shown without the secrets that are written out in
  it.
- phlo-api: a refusal to read or change one table is in the audit log too, when that is on.
- phlo-api: with OIDC sign-in, a person's email address counts for roles and access rules only when
  the sign-in service has checked it, as with other kinds of sign-in.
- phlo-api: changes of access, and of the project's changes and tries, go only through their own
  routes, which check more. Turning `api.second_factor` off needs the second factor.
- phlo-duckdb: `access_policies` and rules about tables hold for a query whose `WITH` shares its
  name with a table or view.
- phlo-api: a preview of a table asks for the right to query that table, as the Query page does.
- phlo-api: the rows of a try follow the access rules as they are now, and the rules about its table.
- monitor: the terminal screen is built with Go 1.26.12, which fixes 30 vulnerabilities
  in Go's standard library
- images: the vulnerability scan sees the packages installed in the API, Dagster,
  Airflow and DBOS images, which the leftover download cache hid from it
- ci: the introduced dependency risk check no longer blocks moving a package to a version with the same or fewer known advisories in the same lockfile when the new version replaces the old one outright (such as a patch release of a line with no fix yet); a version with any advisory the old one lacked still blocks
- phlo: with regulated mode on, `phlo authz sql`, `phlo change live` and `phlo change undo` ask
  whether the person may do that. They let everybody through.
- observatory, github-writer: semver 6.3.2 and 7.8.6 (GHSA-rfgr-cjwv-66j6,
  ReDoS in range parsing)
- phlo, phlo-duckdb: check every table that a query reads, whichever way it names it, and refuse
  functions in the place of a table where phlo cannot tell what they read
- phlo-ducklake: retention writes the files that hold deleted rows again without them, so the
  rows are gone once `snapshots` has passed. Before, the files that the table still read kept them
- phlo-duckdb, phlo-ducklake: a Postgres or MySQL DuckLake catalogue whose connection string carries a password no longer writes that password into the project's generated dbt `profiles.yml`. The attach path reaches dbt as an `env_var()` reference, like the bucket keys already did (`EngineAttachment.path_is_secret`).
- the example lakehouses lock sqlparse 0.6.1, which fixes GHSA-xmww-55xg-h3vc
- phlo-api: hold a HEAD request to the same sign-in and role checks as the GET that answers it, which FastAPI 0.170 does by itself
- phlo-dlt, phlo-pandera, phlo-files, phlo-testing, phlo-trino: require dlt 1.34
  and version 0.341 of the Trino driver, which no longer use orjson. The orjson
  releases that phlo can use, up to 3.13.0, have no fix for PYSEC-2026-4403,
  PYSEC-2026-4405 and PYSEC-2026-4406; dlt now uses meteorjson, a fork with the
  fixes
- phlo-superset: leave orjson out of the Trino driver that Superset gets, which
  reads JSON with Python's own module instead
- minio: image `0.17.6` also builds with Go 1.26.12 and `golang.org/x/net`
  v0.64.0 (CVE-2026-97044, CVE-2026-97047, CVE-2026-97048, CVE-2026-97049,
  CVE-2026-97053), found by the publisher's scan before anything was pushed
- minio: image `0.17.6` moves `klauspost/compress` to v1.20.2
  (CVE-2026-116591) and `go-openapi/swag/yamlutils` to v0.27.1
  (CVE-2026-85280), and rebuilds on an Alpine base with busybox 1.37.0-r32
  and OpenSSL 3.5.10 (CVE-2026-140044, CVE-2026-107494, CVE-2026-124709)
- minio: image `0.17.7` is rebuilt with busybox 1.38.0-r13, which fixes two high
  findings in `0.17.6` (CVE-2026-124747, CVE-2026-38754)
- phlo: no longer install orjson, which has advisories without a fix.
  phlo-observe-core 0.4.1 reads and writes JSON with Python's own module, so new
  projects no longer hold orjson below 3.12. An existing project can delete
  `constraint-dependencies = ["orjson<3.12"]` from its `pyproject.toml` once it
  has updated
- phlo: `validate_read_only_sql`, which `safe_query`, `query_scalar` and `query_exists` use, now accepts only
  statements that read. It used to let `CALL`, `COPY`, `ATTACH`, `SET` and `INSTALL` through
- phlo-duckdb: `access_policies` hold for what follows a table's name in a query, such as `PIVOT`,
  and for older versions of a table that was renamed or dropped since, which are refused.
- phlo-api: the values that a check refused, and what is in the files behind a table, are shown
  only to people who may query that table and from whom nothing in it is hidden. Others see counts.
  `access_policies` that name the only tables of a person hold for this too.
- phlo: `pii` also covers fields of the rows inside a list, as in `contacts__email`.
- phlo: passwords, keys and tokens are taken out of errors and logs in more of the ways that SQL,
  command lines, connection strings and web addresses write them.
- phlo-api, phlo-dagster: the audit log names the roles that someone has in the project, and not
  the groups of the sign-in service.
- phlo: `--production` closes the ports and routes of ClickHouse, RustFS, SeaweedFS and Polaris too, and its checks look at them. It knew only Postgres, MinIO, Nessie and Trino

## [phlo 0.20.0 + 45 packages] - 2026-12-11

### Added
- phlo: Snowsight-style notebooks in Observatory on Jupyter kernels (#1292)
- phlo: publish every workspace package with each release (#1308)
- phlo: whole-lakehouse backup and in-place restore (#1327)
- phlo: plan, apply and roll back lakehouse upgrades in place (#1328)
- phlo: deliver service credentials as files, not container environment (#1329)
- phlo: versioned, forward-only migrations for the metadata database (#1334)
- phlo: versioned phlo.yaml formats with checked rewrites (#1336)
- phlo: upgrade PostgreSQL across major versions and Nessie in place (#1337)
- phlo: add a read-only security advisor to phlo doctor (#1338)
- phlo: choose the kernel network with notebooks.kernel_network (#1339)
- phlo: optional Trino query guardrails (run time, memory, resource groups) (#1342)
- phlo: add on_schema_change policy enforced with DLT schema contracts (#1341)
- phlo: encrypt project secrets at rest with SOPS and age (#1335)
- phlo: optional S3 destination with server-side encryption and object lock (#1345)
- phlo: add --allow-unready-production to start production despite failed readiness checks (#1348)
- phlo: let trino.guardrails override the preview Trino query limits (#1349)
- phlo: read declared asset roles instead of checking for dlt and dbt (#1352)
- phlo: add opt-in internal TLS for the generated stack (#1347)
- phlo: read table revisions through the table store capability (#1355)
- phlo: opt-in query audit log (#1346)
- phlo: bind services to declared roles instead of naming MinIO (#1353)
- phlo: run quality checks on any query engine (#1354)
- phlo: declare upgrade rules in service manifests (#1356)
- phlo: add opt-in PII pseudonymisation at ingest (#1351)
- phlo: opt-in column masks and row filters through a query-engine capability (#1360)
- phlo: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo: feed environment events from declared event sources (#1366)
- phlo: run notebook SQL on the selected query engine (#1364)
- phlo: local stack on DuckLake and DuckDB (#1406)
- phlo: copy tables between table stores with phlo migrate tables (#1407)
- phlo: run the Observatory Query page on the selected query engine (#1410)
- phlo: read Iceberg tables alongside Trino (#1414)
- phlo: enforce retention on every table store that can support it (#1412)
- phlo: let each SQL cell pick its query engine (#1413)
- phlo: hold WAP publication for human approval (#1411)
- phlo: enforce access_policies on DuckDB and require the selected engine to enforce them (#1409)
- phlo: schedule, prune and online backups, and point-in-time recovery (#1419)
- phlo: check only the hardening a project turned on in production readiness (#1420)
- phlo: rotate container logs and cap memory for every service (#1422)
- phlo: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo: add phlo secrets rotate for generated credentials (#1426)
- phlo: qualify nightly rehearsals at production scope (#1427)
- phlo: rotate Polaris principals and query preview passwords (#1430)
- phlo: send alerts from one phlo.yaml setting (#1423)
- phlo: show who sees masked data on a table's Access tab (#1437)
- phlo: expire maintenance plans, make API audit opt-in, and prove the API matrix and /reports (#1439)
- phlo: keep project secrets in OpenBao or Vault (#1438)
- phlo: prove alert delivery and OpenBao secrets in the golden path (#1446)
- phlo: telemetry works out of the box with ClickStack (#1448)
- phlo: Delta tables are queryable through the query engine (#1450)
- phlo: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo: build the Sources page from installed ingestion packages (#1449)
- phlo: make files a first-class source (#1452)
- phlo: validate every ingestion workflow with its own provider (#1455)
- phlo: add a native semantic layer (#1456)
- phlo: support phlo-transform as a tested dbt alternative (#1457)
- phlo: show a run as a tree in phlo logs (#1460)
- phlo: sync Fivetran connections as ingestion assets (#1470)
- phlo: do not retry errors a retry cannot fix (#1471)
- phlo: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo: materialize several partitions in one call (#1476)
- phlo: leave seeds unpartitioned and reload them only when they change (#1475)
- phlo: opt-in sign-in for the stack's query identities (#1478)
- phlo: group sidebar, add extension slots, and polish workbench UX (#1454)
- phlo: add phlo why and phlo logs --run --diff (#1474)
- phlo: show what the services did during a run (#1481)
- phlo: make phlo logs show what is running and what is unusual (#1482)
- phlo: keep a step's debug detail only when it fails (#1483)
- phlo-airbyte: deliver service credentials as files, not container environment (#1329)
- phlo-airbyte: add on_schema_change policy enforced with DLT schema contracts (#1341)
- phlo-airbyte: bind services to declared roles instead of naming MinIO (#1353)
- phlo-airbyte: add opt-in PII pseudonymisation at ingest (#1351)
- phlo-airbyte: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo-airbyte: hold WAP publication for human approval (#1411)
- phlo-airbyte: rotate container logs and cap memory for every service (#1422)
- phlo-airbyte: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-alerting: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-alerting: send alerts from one phlo.yaml setting (#1423)
- phlo-alloy: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-alloy: rotate container logs and cap memory for every service (#1422)
- phlo-alloy: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-api: Snowsight-style notebooks in Observatory on Jupyter kernels (#1292)
- phlo-api: publish every workspace package with each release (#1308)
- phlo-api: whole-lakehouse backup and in-place restore (#1327)
- phlo-api: plan, apply and roll back lakehouse upgrades in place (#1328)
- phlo-api: deliver service credentials as files, not container environment (#1329)
- phlo-api: versioned, forward-only migrations for the metadata database (#1334)
- phlo-api: upgrade PostgreSQL across major versions and Nessie in place (#1337)
- phlo-api: choose the kernel network with notebooks.kernel_network (#1339)
- phlo-api: read declared asset roles instead of checking for dlt and dbt (#1352)
- phlo-api: add opt-in internal TLS for the generated stack (#1347)
- phlo-api: read table revisions through the table store capability (#1355)
- phlo-api: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-api: feed environment events from declared event sources (#1366)
- phlo-api: run notebook SQL on the selected query engine (#1364)
- phlo-api: local stack on DuckLake and DuckDB (#1406)
- phlo-api: run the Observatory Query page on the selected query engine (#1410)
- phlo-api: let each SQL cell pick its query engine (#1413)
- phlo-api: hold WAP publication for human approval (#1411)
- phlo-api: enforce access_policies on DuckDB and require the selected engine to enforce them (#1409)
- phlo-api: rotate container logs and cap memory for every service (#1422)
- phlo-api: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-api: add phlo secrets rotate for generated credentials (#1426)
- phlo-api: rotate Polaris principals and query preview passwords (#1430)
- phlo-api: show who sees masked data on a table's Access tab (#1437)
- phlo-api: expire maintenance plans, make API audit opt-in, and prove the API matrix and /reports (#1439)
- phlo-api: keep project secrets in OpenBao or Vault (#1438)
- phlo-api: telemetry works out of the box with ClickStack (#1448)
- phlo-api: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo-api: build the Sources page from installed ingestion packages (#1449)
- phlo-api: make files a first-class source (#1452)
- phlo-api: validate every ingestion workflow with its own provider (#1455)
- phlo-api: add a native semantic layer (#1456)
- phlo-api: support phlo-transform as a tested dbt alternative (#1457)
- phlo-api: sync Fivetran connections as ingestion assets (#1470)
- phlo-api: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-api: opt-in sign-in for the stack's query identities (#1478)
- phlo-api: group sidebar, add extension slots, and polish workbench UX (#1454)
- phlo-catalog-plugin: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-catalog-plugin: group sidebar, add extension slots, and polish workbench UX (#1454)
- phlo-clickhouse: deliver service credentials as files, not container environment (#1329)
- phlo-clickhouse: run quality checks on any query engine (#1354)
- phlo-clickhouse: run notebook SQL on the selected query engine (#1364)
- phlo-clickhouse: run the Observatory Query page on the selected query engine (#1410)
- phlo-clickhouse: enforce retention on every table store that can support it (#1412)
- phlo-clickhouse: let each SQL cell pick its query engine (#1413)
- phlo-clickhouse: rotate container logs and cap memory for every service (#1422)
- phlo-clickhouse: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-clickhouse: add phlo secrets rotate for generated credentials (#1426)
- phlo-clickhouse: add a native semantic layer (#1456)
- phlo-clickstack: rotate container logs and cap memory for every service (#1422)
- phlo-clickstack: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-clickstack: telemetry works out of the box with ClickStack (#1448)
- phlo-clickstack: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo-core-plugins: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-dagster: whole-lakehouse backup and in-place restore (#1327)
- phlo-dagster: plan, apply and roll back lakehouse upgrades in place (#1328)
- phlo-dagster: deliver service credentials as files, not container environment (#1329)
- phlo-dagster: versioned, forward-only migrations for the metadata database (#1334)
- phlo-dagster: add opt-in internal TLS for the generated stack (#1347)
- phlo-dagster: bind services to declared roles instead of naming MinIO (#1353)
- phlo-dagster: add opt-in PII pseudonymisation at ingest (#1351)
- phlo-dagster: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo-dagster: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-dagster: feed environment events from declared event sources (#1366)
- phlo-dagster: local stack on DuckLake and DuckDB (#1406)
- phlo-dagster: hold WAP publication for human approval (#1411)
- phlo-dagster: schedule, prune and online backups, and point-in-time recovery (#1419)
- phlo-dagster: rotate container logs and cap memory for every service (#1422)
- phlo-dagster: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-dagster: add phlo secrets rotate for generated credentials (#1426)
- phlo-dagster: send alerts from one phlo.yaml setting (#1423)
- phlo-dagster: telemetry works out of the box with ClickStack (#1448)
- phlo-dagster: make files a first-class source (#1452)
- phlo-dagster: support phlo-transform as a tested dbt alternative (#1457)
- phlo-dagster: show a run as a tree in phlo logs (#1460)
- phlo-dagster: do not retry errors a retry cannot fix (#1471)
- phlo-dagster: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-dagster: materialize several partitions in one call (#1476)
- phlo-dagster: leave seeds unpartitioned and reload them only when they change (#1475)
- phlo-dagster: opt-in sign-in for the stack's query identities (#1478)
- phlo-dagster: add phlo why and phlo logs --run --diff (#1474)
- phlo-dagster: show what the services did during a run (#1481)
- phlo-dagster: keep a step's debug detail only when it fails (#1483)
- phlo-dbt: deliver service credentials as files, not container environment (#1329)
- phlo-dbt: read declared asset roles instead of checking for dlt and dbt (#1352)
- phlo-dbt: add opt-in internal TLS for the generated stack (#1347)
- phlo-dbt: run quality checks on any query engine (#1354)
- phlo-dbt: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo-dbt: local stack on DuckLake and DuckDB (#1406)
- phlo-dbt: hold WAP publication for human approval (#1411)
- phlo-dbt: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-dbt: show a run as a tree in phlo logs (#1460)
- phlo-dbt: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-dbt: leave seeds unpartitioned and reload them only when they change (#1475)
- phlo-dbt: opt-in sign-in for the stack's query identities (#1478)
- phlo-delta: enforce retention on every table store that can support it (#1412)
- phlo-delta: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-delta: Delta tables are queryable through the query engine (#1450)
- phlo-dlt: add on_schema_change policy enforced with DLT schema contracts (#1341)
- phlo-dlt: add opt-in PII pseudonymisation at ingest (#1351)
- phlo-dlt: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo-dlt: hold WAP publication for human approval (#1411)
- phlo-dlt: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-dlt: build the Sources page from installed ingestion packages (#1449)
- phlo-dlt: make files a first-class source (#1452)
- phlo-dlt: validate every ingestion workflow with its own provider (#1455)
- phlo-dlt: show a run as a tree in phlo logs (#1460)
- phlo-dlt: do not retry errors a retry cannot fix (#1471)
- phlo-dlt: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-dlt: add phlo why and phlo logs --run --diff (#1474)
- phlo-duckdb: local stack on DuckLake and DuckDB (#1406)
- phlo-duckdb: copy tables between table stores with phlo migrate tables (#1407)
- phlo-duckdb: run the Observatory Query page on the selected query engine (#1410)
- phlo-duckdb: read Iceberg tables alongside Trino (#1414)
- phlo-duckdb: enforce access_policies on DuckDB and require the selected engine to enforce them (#1409)
- phlo-duckdb: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-duckdb: show who sees masked data on a table's Access tab (#1437)
- phlo-duckdb: support phlo-transform as a tested dbt alternative (#1457)
- phlo-ducklake: local stack on DuckLake and DuckDB (#1406)
- phlo-ducklake: copy tables between table stores with phlo migrate tables (#1407)
- phlo-ducklake: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-files: make files a first-class source (#1452)
- phlo-files: validate every ingestion workflow with its own provider (#1455)
- phlo-fivetran: sync Fivetran connections as ingestion assets (#1470)
- phlo-grafana: deliver service credentials as files, not container environment (#1329)
- phlo-grafana: encrypt project secrets at rest with SOPS and age (#1335)
- phlo-grafana: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-grafana: rotate container logs and cap memory for every service (#1422)
- phlo-grafana: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-grafana: add phlo secrets rotate for generated credentials (#1426)
- phlo-grafana: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo-hasura: deliver service credentials as files, not container environment (#1329)
- phlo-hasura: encrypt project secrets at rest with SOPS and age (#1335)
- phlo-hasura: rotate container logs and cap memory for every service (#1422)
- phlo-hasura: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-hasura: add phlo secrets rotate for generated credentials (#1426)
- phlo-iceberg: whole-lakehouse backup and in-place restore (#1327)
- phlo-iceberg: add on_schema_change policy enforced with DLT schema contracts (#1341)
- phlo-iceberg: add opt-in internal TLS for the generated stack (#1347)
- phlo-iceberg: read table revisions through the table store capability (#1355)
- phlo-iceberg: add opt-in PII pseudonymisation at ingest (#1351)
- phlo-iceberg: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo-iceberg: copy tables between table stores with phlo migrate tables (#1407)
- phlo-iceberg: read Iceberg tables alongside Trino (#1414)
- phlo-iceberg: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-iceberg: show a run as a tree in phlo logs (#1460)
- phlo-kafka: read declared asset roles instead of checking for dlt and dbt (#1352)
- phlo-kafka: rotate container logs and cap memory for every service (#1422)
- phlo-kafka: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-lineage: versioned, forward-only migrations for the metadata database (#1334)
- phlo-lineage: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-loki: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-loki: rotate container logs and cap memory for every service (#1422)
- phlo-loki: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-loki: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo-mcp: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-mcp: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-minio: Snowsight-style notebooks in Observatory on Jupyter kernels (#1292)
- phlo-minio: whole-lakehouse backup and in-place restore (#1327)
- phlo-minio: deliver service credentials as files, not container environment (#1329)
- phlo-minio: add a read-only security advisor to phlo doctor (#1338)
- phlo-minio: encrypt project secrets at rest with SOPS and age (#1335)
- phlo-minio: add opt-in internal TLS for the generated stack (#1347)
- phlo-minio: bind services to declared roles instead of naming MinIO (#1353)
- phlo-minio: declare upgrade rules in service manifests (#1356)
- phlo-minio: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-minio: schedule, prune and online backups, and point-in-time recovery (#1419)
- phlo-minio: check only the hardening a project turned on in production readiness (#1420)
- phlo-minio: rotate container logs and cap memory for every service (#1422)
- phlo-minio: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-minio: add phlo secrets rotate for generated credentials (#1426)
- phlo-nessie: whole-lakehouse backup and in-place restore (#1327)
- phlo-nessie: deliver service credentials as files, not container environment (#1329)
- phlo-nessie: add a read-only security advisor to phlo doctor (#1338)
- phlo-nessie: add opt-in internal TLS for the generated stack (#1347)
- phlo-nessie: bind services to declared roles instead of naming MinIO (#1353)
- phlo-nessie: declare upgrade rules in service manifests (#1356)
- phlo-nessie: feed environment events from declared event sources (#1366)
- phlo-nessie: check only the hardening a project turned on in production readiness (#1420)
- phlo-nessie: rotate container logs and cap memory for every service (#1422)
- phlo-nessie: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-oauth2-proxy: deliver service credentials as files, not container environment (#1329)
- phlo-oauth2-proxy: encrypt project secrets at rest with SOPS and age (#1335)
- phlo-oauth2-proxy: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-oauth2-proxy: rotate container logs and cap memory for every service (#1422)
- phlo-oauth2-proxy: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-oauth2-proxy: add phlo secrets rotate for generated credentials (#1426)
- phlo-observatory: Snowsight-style notebooks in Observatory on Jupyter kernels (#1292)
- phlo-observatory: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-observatory: run notebook SQL on the selected query engine (#1364)
- phlo-observatory: run the Observatory Query page on the selected query engine (#1410)
- phlo-observatory: let each SQL cell pick its query engine (#1413)
- phlo-observatory: hold WAP publication for human approval (#1411)
- phlo-observatory: rotate container logs and cap memory for every service (#1422)
- phlo-observatory: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-observatory: show who sees masked data on a table's Access tab (#1437)
- phlo-observatory: build the Sources page from installed ingestion packages (#1449)
- phlo-observatory: validate every ingestion workflow with its own provider (#1455)
- phlo-observatory: add a native semantic layer (#1456)
- phlo-observatory: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-observatory: group sidebar, add extension slots, and polish workbench UX (#1454)
- phlo-observatory-example: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-observe-plugin: deliver service credentials as files, not container environment (#1329)
- phlo-observe-plugin: rotate container logs and cap memory for every service (#1422)
- phlo-observe-plugin: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-openbao: keep project secrets in OpenBao or Vault (#1438)
- phlo-openmetadata: deliver service credentials as files, not container environment (#1329)
- phlo-openmetadata: rotate container logs and cap memory for every service (#1422)
- phlo-openmetadata: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-openmetadata: add phlo secrets rotate for generated credentials (#1426)
- phlo-otel: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-otel: telemetry works out of the box with ClickStack (#1448)
- phlo-otel: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo-pandera: run quality checks on any query engine (#1354)
- phlo-pandera: local stack on DuckLake and DuckDB (#1406)
- phlo-pandera: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-pandera: validate every ingestion workflow with its own provider (#1455)
- phlo-pgweb: deliver service credentials as files, not container environment (#1329)
- phlo-pgweb: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-pgweb: rotate container logs and cap memory for every service (#1422)
- phlo-pgweb: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-polaris: whole-lakehouse backup and in-place restore (#1327)
- phlo-polaris: deliver service credentials as files, not container environment (#1329)
- phlo-polaris: bind services to declared roles instead of naming MinIO (#1353)
- phlo-polaris: check only the hardening a project turned on in production readiness (#1420)
- phlo-polaris: rotate container logs and cap memory for every service (#1422)
- phlo-polaris: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-polaris: add phlo secrets rotate for generated credentials (#1426)
- phlo-polaris: rotate Polaris principals and query preview passwords (#1430)
- phlo-postgres: whole-lakehouse backup and in-place restore (#1327)
- phlo-postgres: deliver service credentials as files, not container environment (#1329)
- phlo-postgres: versioned, forward-only migrations for the metadata database (#1334)
- phlo-postgres: add a read-only security advisor to phlo doctor (#1338)
- phlo-postgres: add opt-in internal TLS for the generated stack (#1347)
- phlo-postgres: declare upgrade rules in service manifests (#1356)
- phlo-postgres: schedule, prune and online backups, and point-in-time recovery (#1419)
- phlo-postgres: check only the hardening a project turned on in production readiness (#1420)
- phlo-postgres: rotate container logs and cap memory for every service (#1422)
- phlo-postgres: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-postgres: add phlo secrets rotate for generated credentials (#1426)
- phlo-postgrest: deliver service credentials as files, not container environment (#1329)
- phlo-postgrest: rotate container logs and cap memory for every service (#1422)
- phlo-postgrest: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-prometheus: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-prometheus: rotate container logs and cap memory for every service (#1422)
- phlo-prometheus: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-prometheus: monitoring links and logs come from pluggable monitoring sources (#1451)
- phlo-rustfs: deliver service credentials as files, not container environment (#1329)
- phlo-rustfs: bind services to declared roles instead of naming MinIO (#1353)
- phlo-rustfs: declare upgrade rules in service manifests (#1356)
- phlo-rustfs: rotate container logs and cap memory for every service (#1422)
- phlo-rustfs: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-rustfs: add phlo secrets rotate for generated credentials (#1426)
- phlo-sling: add on_schema_change policy enforced with DLT schema contracts (#1341)
- phlo-sling: add opt-in PII pseudonymisation at ingest (#1351)
- phlo-sling: add opt-in data retention enforced through a declared table-store capability (#1358)
- phlo-sling: hold WAP publication for human approval (#1411)
- phlo-sling: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-sling: build the Sources page from installed ingestion packages (#1449)
- phlo-sling: validate every ingestion workflow with its own provider (#1455)
- phlo-sling: integrate phlo-catalog plugin, API proxy, and Observatory extension host (#1453)
- phlo-superset: deliver service credentials as files, not container environment (#1329)
- phlo-superset: encrypt project secrets at rest with SOPS and age (#1335)
- phlo-superset: rotate container logs and cap memory for every service (#1422)
- phlo-superset: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-superset: add phlo secrets rotate for generated credentials (#1426)
- phlo-superset: add a native semantic layer (#1456)
- phlo-superset: opt-in sign-in for the stack's query identities (#1478)
- phlo-testing: encrypt project secrets at rest with SOPS and age (#1335)
- phlo-testing: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-testing: keep project secrets in OpenBao or Vault (#1438)
- phlo-traefik: optional sign-in for every web UI (--auth), with a local identity provider (#1333)
- phlo-traefik: rotate container logs and cap memory for every service (#1422)
- phlo-traefik: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-transform: read declared asset roles instead of checking for dlt and dbt (#1352)
- phlo-transform: hold WAP publication for human approval (#1411)
- phlo-transform: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-transform: support phlo-transform as a tested dbt alternative (#1457)
- phlo-trino: Snowsight-style notebooks in Observatory on Jupyter kernels (#1292)
- phlo-trino: deliver service credentials as files, not container environment (#1329)
- phlo-trino: add a read-only security advisor to phlo doctor (#1338)
- phlo-trino: optional Trino query guardrails (run time, memory, resource groups) (#1342)
- phlo-trino: let trino.guardrails override the preview Trino query limits (#1349)
- phlo-trino: add opt-in internal TLS for the generated stack (#1347)
- phlo-trino: opt-in query audit log (#1346)
- phlo-trino: bind services to declared roles instead of naming MinIO (#1353)
- phlo-trino: run quality checks on any query engine (#1354)
- phlo-trino: opt-in column masks and row filters through a query-engine capability (#1360)
- phlo-trino: check only the hardening a project turned on in production readiness (#1420)
- phlo-trino: v1 stability and deprecation policy, versioned plugin API and /api/v1 routes (#1425)
- phlo-trino: add phlo secrets rotate for generated credentials (#1426)
- phlo-trino: show who sees masked data on a table's Access tab (#1437)
- phlo-trino: Delta tables are queryable through the query engine (#1450)
- phlo-trino: support phlo-transform as a tested dbt alternative (#1457)
- phlo-trino: show a run as a tree in phlo logs (#1460)
- phlo-trino: opt-in sign-in for the stack's query identities (#1478)

### Changed
- phlo: move PostgreSQL major and Trino row-count upgrade rules into their plugins (#1361)
- phlo: remove core links to dlt, dbt and other plugins (#1362)
- phlo: key WAP backend identity by provider-declared facts (#1363)
- phlo: rename phlo-catalog-plugin to phlo-catalog (#1486)
- phlo: keep the phlo-catalog-plugin package name (#1487)
- phlo-api: remove core links to dlt, dbt and other plugins (#1362)
- phlo-api: rename phlo-catalog-plugin to phlo-catalog (#1486)
- phlo-api: keep the phlo-catalog-plugin package name (#1487)
- phlo-catalog-plugin: rename phlo-catalog-plugin to phlo-catalog (#1486)
- phlo-catalog-plugin: keep the phlo-catalog-plugin package name (#1487)
- phlo-core-plugins: remove core links to dlt, dbt and other plugins (#1362)
- phlo-dagster: remove core links to dlt, dbt and other plugins (#1362)
- phlo-dagster: key WAP backend identity by provider-declared facts (#1363)
- phlo-dagster: rename phlo-catalog-plugin to phlo-catalog (#1486)
- phlo-dagster: keep the phlo-catalog-plugin package name (#1487)
- phlo-dbt: remove core links to dlt, dbt and other plugins (#1362)
- phlo-dlt: remove core links to dlt, dbt and other plugins (#1362)
- phlo-iceberg: remove core links to dlt, dbt and other plugins (#1362)
- phlo-nessie: key WAP backend identity by provider-declared facts (#1363)
- phlo-observe-plugin: remove core links to dlt, dbt and other plugins (#1362)
- phlo-openmetadata: remove core links to dlt, dbt and other plugins (#1362)
- phlo-pandera: remove core links to dlt, dbt and other plugins (#1362)
- phlo-polaris: remove core links to dlt, dbt and other plugins (#1362)
- phlo-postgres: move PostgreSQL major and Trino row-count upgrade rules into their plugins (#1361)
- phlo-postgres: remove core links to dlt, dbt and other plugins (#1362)
- phlo-trino: move PostgreSQL major and Trino row-count upgrade rules into their plugins (#1361)
- phlo-trino: remove core links to dlt, dbt and other plugins (#1362)
- phlo-trino: key WAP backend identity by provider-declared facts (#1363)

### Fixed
- phlo: block releases only on fixable severe findings that ship (#1301)
- phlo: keep migrated Compose recognised as generated output in upgrade plans (#1305)
- phlo: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo: serve published marts through a read-only anon role (#1309)
- phlo: hold back added services until their required settings exist (#1310)
- phlo: make the first start of a new lakehouse work (init, notebook kernels, Docker down) (#1312)
- phlo: rebuild the notebook kernel image's OS layer on every publish (#1316)
- phlo: fail closed when generated credentials are missing (#1320)
- phlo: remove OpenMetadata's default login and keep the kernel token out of Compose (#1330)
- phlo: keep OpenMetadata's catalog on named volumes across upgrades and backups (#1331)
- phlo: adopt data from stopped containers and drop half-copied volumes on any failure (#1332)
- phlo: honour explicit opt-outs instead of refusing them (#1340)
- phlo: honour explicit opt-outs for the remaining production refusals (#1343)
- phlo: keep sops comments when rewriting encrypted secrets (#1344)
- phlo: allow production Compose layers by explicit opt-out and start postgrest on a fresh database (#1350)
- phlo: pick transform engines through the query engine capability (#1357)
- phlo: warn instead of refusing a snapshots window under 7 days (#1365)
- phlo: warn instead of refusing an explicit window under 7 days (#1369)
- phlo: bump filelock, semver, cross-spawn, minimatch and ws past open advisories (#1401)
- phlo: file one dependency issue per package and close it once the scan clears it (#1402)
- phlo: load phlo services on Windows and repair nightly integration tests (#1403)
- phlo: give native processes their phlo.yaml service environment (#1416)
- phlo: run the start-up schema check against the API's own code (#1421)
- phlo: read asset-check results and event types from real Dagster events (#1424)
- phlo: lock the N-2 upgrade baseline without pinning phlo (#1431)
- phlo: reclaim storage on Nessie tables (#1429)
- phlo: remove /api/observatory routes due in 0.20.0 and check removals before release (#1433)
- phlo: pin the multi-arch phlo-observer image (#1435)
- phlo: remove the unversioned route families in 0.20.0 (#1434)
- phlo: let projects from before 0.19.0 upgrade without false conflicts (#1432)
- phlo: repair the nightly macOS and full integration failures (#1436)
- phlo: repair the API access matrix and /reports golden path steps (#1441)
- phlo: unblock the WAP launch, let local developers read run reports, keep rollback past uv tool state (#1442)
- phlo: pin the engine with redacted setup SQL errors (#1459)
- phlo: add the host user to services a newer release brings in (#1468)
- phlo: generate the key MinIO auto-encryption needs (#1472)
- phlo: run dbt unit tests with their model (#1469)
- phlo: refuse Trino security settings phlo never applied (#1473)
- phlo: stop the nightly hang and the Delta-Trino test failure (#1477)
- phlo: keep generated host overrides in one order across processes (#1479)
- phlo: keep the release PR green after a version bump (#1480)
- phlo: close the remaining logging gaps (#1488)
- phlo: unblock the nightly run and the release dependency scan (#1491)
- phlo: report existing advisories with no fix as notices in the daily scan (#1492)
- phlo: generated catalogue credentials, signed proxy, and catalogue facts from asset declarations (#1485)
- phlo-airbyte: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-alerting: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-alloy: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-api: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-api: rebuild the notebook kernel image's OS layer on every publish (#1316)
- phlo-api: remove OpenMetadata's default login and keep the kernel token out of Compose (#1330)
- phlo-api: honour explicit opt-outs instead of refusing them (#1340)
- phlo-api: honour explicit opt-outs for the remaining production refusals (#1343)
- phlo-api: warn instead of refusing an explicit window under 7 days (#1369)
- phlo-api: reclaim storage on Nessie tables (#1429)
- phlo-api: remove /api/observatory routes due in 0.20.0 and check removals before release (#1433)
- phlo-api: remove the unversioned route families in 0.20.0 (#1434)
- phlo-api: repair the nightly macOS and full integration failures (#1436)
- phlo-api: generated catalogue credentials, signed proxy, and catalogue facts from asset declarations (#1485)
- phlo-catalog-plugin: generated catalogue credentials, signed proxy, and catalogue facts from asset declarations (#1485)
- phlo-clickhouse: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-clickstack: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-clickstack: close the remaining logging gaps (#1488)
- phlo-core-plugins: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-dagster: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-dagster: fail closed when generated credentials are missing (#1320)
- phlo-dagster: load phlo services on Windows and repair nightly integration tests (#1403)
- phlo-dagster: read asset-check results and event types from real Dagster events (#1424)
- phlo-dagster: reclaim storage on Nessie tables (#1429)
- phlo-dagster: close the remaining logging gaps (#1488)
- phlo-dagster: generated catalogue credentials, signed proxy, and catalogue facts from asset declarations (#1485)
- phlo-dbt: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-dbt: pick transform engines through the query engine capability (#1357)
- phlo-dbt: run dbt unit tests with their model (#1469)
- phlo-delta: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-delta: fail closed when generated credentials are missing (#1320)
- phlo-delta: stop the nightly hang and the Delta-Trino test failure (#1477)
- phlo-delta: unblock the nightly run and the release dependency scan (#1491)
- phlo-dlt: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-dlt: close the remaining logging gaps (#1488)
- phlo-files: keep the release PR green after a version bump (#1480)
- phlo-grafana: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-grafana: remove OpenMetadata's default login and keep the kernel token out of Compose (#1330)
- phlo-hasura: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-hasura: fail closed when generated credentials are missing (#1320)
- phlo-iceberg: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-iceberg: fail closed when generated credentials are missing (#1320)
- phlo-iceberg: warn instead of refusing a snapshots window under 7 days (#1365)
- phlo-iceberg: warn instead of refusing an explicit window under 7 days (#1369)
- phlo-iceberg: reclaim storage on Nessie tables (#1429)
- phlo-kafka: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-lineage: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-lineage: fail closed when generated credentials are missing (#1320)
- phlo-loki: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-mcp: remove /api/observatory routes due in 0.20.0 and check removals before release (#1433)
- phlo-minio: keep migrated Compose recognised as generated output in upgrade plans (#1305)
- phlo-minio: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-minio: fail closed when generated credentials are missing (#1320)
- phlo-minio: generate the key MinIO auto-encryption needs (#1472)
- phlo-nessie: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-nessie: fail closed when generated credentials are missing (#1320)
- phlo-nessie: reclaim storage on Nessie tables (#1429)
- phlo-nessie: unblock the nightly run and the release dependency scan (#1491)
- phlo-oauth2-proxy: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-oauth2-proxy: hold back added services until their required settings exist (#1310)
- phlo-observatory: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-observatory: bump filelock, semver, cross-spawn, minimatch and ws past open advisories (#1401)
- phlo-observatory-example: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-observe-plugin: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-observe-plugin: pin the multi-arch phlo-observer image (#1435)
- phlo-openmetadata: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-openmetadata: remove OpenMetadata's default login and keep the kernel token out of Compose (#1330)
- phlo-openmetadata: keep OpenMetadata's catalog on named volumes across upgrades and backups (#1331)
- phlo-otel: generated catalogue credentials, signed proxy, and catalogue facts from asset declarations (#1485)
- phlo-pandera: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-pgweb: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-polaris: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-postgres: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-postgres: fail closed when generated credentials are missing (#1320)
- phlo-postgrest: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-postgrest: serve published marts through a read-only anon role (#1309)
- phlo-postgrest: fail closed when generated credentials are missing (#1320)
- phlo-postgrest: allow production Compose layers by explicit opt-out and start postgrest on a fresh database (#1350)
- phlo-prometheus: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-rustfs: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-rustfs: fail closed when generated credentials are missing (#1320)
- phlo-sling: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-sling: fail closed when generated credentials are missing (#1320)
- phlo-superset: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-testing: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-testing: fail closed when generated credentials are missing (#1320)
- phlo-transform: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-transform: pick transform engines through the query engine capability (#1357)
- phlo-transform: pin the engine with redacted setup SQL errors (#1459)
- phlo-trino: make a fresh phlo init lakehouse work out of the box (#1307)
- phlo-trino: warn instead of refusing a snapshots window under 7 days (#1365)
- phlo-trino: refuse Trino security settings phlo never applied (#1473)

### Contributors
Thanks to our contributors for this release:
- @iamgp (598 commits)

### Release notes

#### Added
- phlo-duckdb: enforce `access_policies` column masks and row filters on notebook SQL, asset previews and table previews, including through lake views
- phlo: turn on alerts with one opt-in `alerts:` key in phlo.yaml (`alerts: ${ALERTS_URL}`); the stack alerts on failed runs, failed quality checks, runs held for approval, failed `phlo backup create` and unhealthy or recovered services (ADR 0104)
- phlo: `alert_destination` and `alert_source` capability families, so plugins choose destinations by URL and add alert sources without changes to core
- phlo: services can declare `project_code_networks`, and a service with `enabled_by` and no `companion_of` joins the stack whenever its phlo.yaml key is set
- phlo-alerting: Slack, PagerDuty, SMTP email and generic JSON webhook destinations chosen by URL, a `service_health` alert source, and the opt-in read-only `alerts-docker` proxy
- phlo-dagster: `phlo_alerts` sensor, registered and running whenever phlo.yaml sets `alerts`
- phlo: opt-in approval before publish. `approve=True` on ingest, publish and transform decorators (the `phlo:approve` tag or `meta.phlo.approve` on dbt and phlo-transform models), or `wap.require_approval` for every run, holds an audited WAP candidate until a person approves it with `phlo wap approve`, the API or Observatory's WAP tab; decisions are bound to the exact candidate and kept in the run's evidence
- phlo: rotate every service's container logs (10 MB x 3 by default) and give every bundled service a memory limit, so one service cannot fill the disk or exhaust the host's memory. Change or remove them in phlo.yaml with `infrastructure.logging`, `infrastructure.memory_limits` and `services.<name>.memory` / `services.<name>.logging`
- phlo-catalog-plugin: `phlo catalogue sync` and the pipeline hook describe each table from the project's asset declarations (the `asset` capability): description, owner, consumers, SLA, layer, retention, dbt column docs, `pii` columns (classification `pii`, tag `pii:<action>`), column masks from `access_policies` and declared upstream assets
- phlo-catalog-plugin: the Observatory catalogue edits a column's classification and tags, and shows the owner and layer declared in code
- phlo-catalog-plugin: a live test runs the catalogue in a fresh lakehouse in the nightly live-packages lane
- ci: nightly and on-demand crash recovery test on a live stack: kills the catalog, object store, query engine and orchestrator mid-ingest, mid-WAP write, mid-publish and while a run waits for approval, then checks for partial publishes, lost or duplicated rows and a clean resume (`scripts/benchmarks/crash_recovery.py`, docs/reference/crash-recovery.md)
- phlo: a step that fails keeps its debug detail. While a step runs, debug-level log lines from phlo and from the project are held in memory; a successful step throws them away and a failed one writes them to the run, each under the stage and at the time it was written. `phlo logs --run <id> --verbose` (or `--level debug`) shows them, and the default view says how many lines were kept. Nothing extra reaches the console or log files, third-party libraries keep their own level, and `PHLO_RUN_KEEP_DEBUG=false` turns it off
- phlo-delta: tables written to Delta Lake are queryable through the project's query engine straight away. The table store announces each table it creates and the engine registers it; with Trino the table appears as `delta.<schema>.<table>` with no `register_table` call by hand.
- Query engines can implement the optional `FileTableRegistrar` capability to make tables of catalog-less formats queryable. Trino implements it for Delta Lake.
- phlo-delta is a supported optional package: a nightly live run ingests into Delta Lake in a fresh project and queries the result.
- phlo-iceberg: let DuckDB read Iceberg tables read only through the REST catalog and object store PyIceberg uses, as catalog `iceberg`, so a stack can query the same tables from Trino and DuckDB
- phlo: `EngineAttachment` carries session secrets, a default schema and the remote locations an engine reads (`EngineSecret`)
- ci: add a nightly DuckLake stack lane (`run_golden_path.py --stack ducklake`) that runs a fresh `phlo init --stack ducklake` project through dlt ingestion, quality rules, dbt with tests, and queries through the DuckDB CLI, the API and the Observatory Query page
- phlo-files: new package that makes files a first-class source. `phlo.ingest.files` catalogues files from folders, SFTP, S3, Azure, GCS and IMAP mailboxes, extracts text and rows into tables with lineage to the exact file version, and reruns on change through a sensor. Parsers plug in through the `phlo.file_parsers` entry point. The Observatory Sources page offers a Files source when the package is installed (phlo-api extra `files`).
- phlo: `RunSpec.watch` (`WatchSpec`) lets an asset declare a change check that the Dagster adapter turns into a sensor.
- phlo: ingestion providers can declare that they load Python rows (`build_row_asset`), so other packages can write tables without depending on a specific provider. phlo-dlt implements it.
- phlo-fivetran: new preview package that makes Fivetran connections phlo ingestion assets. `@phlo.ingest.fivetran("<connection id>")` starts a sync (or, with `schedule="fivetran"`, records each sync Fivetran schedules through a sensor), waits for it, fails closed on failed, paused or unknown states, and records the landed tables as lineage. `phlo fivetran` lists connections, their tables (with a dbt sources block) and status, and syncs one by hand. The Observatory Sources page offers a Fivetran source when the package is installed (phlo-api extra `fivetran`). Credentials are project secrets; phlo never changes a connection.
- release: the golden path now moves the running stack's secrets into a real OpenBao server and recreates the stack from them, then delivers a `phlo alerts test` alert and a failed WAP check alert from the Dagster daemon to a webhook configured by one `alerts:` setting; the support manifest's evidence for phlo-openbao and phlo-alerting points at these demonstrations
- phlo-ducklake: DuckLake table store and catalogue (Parquet on local disk, SQLite catalogue by default), with snapshots, schema policies, retention, compaction and Observatory table history
- phlo-duckdb: DuckDB query engine on the selected table store, read-only notebook SQL, dbt-duckdb profiles and `phlo duckdb query|tables|portability`
- phlo: `phlo init --stack ducklake` and the `phlo[ducklake]` extra for a project with no storage services; service manifests can declare optional roles with `uses:`
- phlo: `phlo logs` with no arguments shows what is running now (each run's stage, how long it has taken and how long it usually takes) and what is unusual in the last hour: failed runs, numbers outside the range of earlier good runs, services that went down, kinds of line a service never wrote before, a service writing far more than usual, and regular lines or scheduled assets that have gone missing. Services with nothing to report are one line. `--since` widens the window and `--json` emits it as data
- phlo: `phlo logs --follow` keeps going after that view, printing every run's stages and your own log lines as they happen and each new unusual thing once
- phlo: steps and stages note in the run journal when they begin, so a run view can name the stage under way and a run that was cut off is described by the stage it was in
- phlo: the background recorder learns what each service normally writes (the shape of each line, how often, and how many lines per ten minutes; not the lines themselves) under `.phlo/runs/normal/`
- phlo-api: opt-in durable API audit with `api.audit: true` in phlo.yaml, in any mode. Every access denial and every permitted change is sealed into the metadata audit log, and a permitted change whose record cannot be written is refused with `503`. `phlo services init` generates `PHLO_AUDIT_HMAC_KEY`.
- release: the golden path demonstrates the API's `401`, `403` (with its audit record) and `503` responses, and the Observatory acceptance visits `/reports`.
- phlo-dagster: `phlo materialize` builds several partitions in one call, in the order given (`--partition a,b`
  or `--partition-range START..END`), loading the definitions once; it stops at the first failure unless
  `--keep-going` is passed, and reports each partition's outcome (also in `--json`)
- phlo: `phlo migrate tables --from <store>` copies tables between table stores (for example DuckLake to Iceberg), with schemas, NOT NULL columns and partitioning, checking row counts on both sides; stores take part by implementing `TableTransferStore`
- phlo-ducklake, phlo-iceberg: export and import tables for `phlo migrate tables`
- phlo-duckdb: `phlo duckdb portability` flags incremental models with a `unique_key` and no `incremental_strategy`, which dbt-trino appends instead of replacing
- phlo: a service can declare the shape of a generated secret with `generate: {format: "name:{base64:32}"}` on the variable; a conditional block's trigger set to `off`, `false`, `0` or `no` now counts as unset
- Monitoring tools plug in through a new `monitoring_source` capability. A package registers what its tool offers: links into its UI (`MonitoringLinks`) and reading the logs it collected (`LogReader`). ClickStack, Loki, Grafana and Prometheus each ship one
- phlo-clickstack: `/api/v1/logs` reads run and asset logs from ClickStack, with nothing to configure once `phlo services add clickstack` has run
- phlo-api: the log endpoints take a `store` parameter to choose the log store when a project runs more than one, and `/api/v1/logs/connection` names the store that answered
- phlo-api: `grafana`, `loki` and `prometheus` extras, added to the API image when the project runs that service
- phlo-api, phlo-observatory: each notebook SQL cell can pick which installed query engine it runs on, so a notebook can read Trino and ClickHouse (or any engine with a read-only path) side by side; cells that pick none keep running on the selected engine
- phlo: service manifests can hand settings to every enabled client of a kind (`client_settings` and `client_of`); phlo-clickhouse hands the API its credentials, so notebook cells read ClickHouse with no manual setup
- phlo-api: run Observatory notebook SQL on the selected query engine through a declared `read_only_query` capability instead of assuming Trino
- phlo-clickhouse: add a read-only notebook query path with server-side row and time limits and cancellation
- phlo: add opt-in data retention. A `retention={"column": "event_ts", "keep": "400d", "snapshots": "30d"}` argument on the dlt, Sling and Airbyte ingestion decorators, a `phlo/retention` key in a dbt model's `meta`, and a `retention:` block in `phlo.yaml` for other tables delete rows older than the window and optionally expire old table history. The table store declares `supports_row_delete` and `supports_snapshot_expiry` (Iceberg does); with none installed the run fails with an error built from what is installed. A `phlo_retention` Dagster job and daily schedule appear only when a policy is configured, `phlo retention run [--dry-run]` runs it, and `phlo doctor --security` lists `data.retention` while none is set. Off by default; nothing is deleted without the argument
- phlo, phlo-trino: add opt-in column masks and row filters: an engine-agnostic top-level `access_policies` list in `phlo.yaml` declares, per table, `column_masks` (SQL expressions) and a `row_filter` for chosen users. A new `access_policy_enforcer` capability lets a query engine declare that it enforces them; `phlo-trino` does, with Trino's file-based access control on the main Trino and merged into the read-only preview Trino so Observatory's Query page cannot bypass them. Off by default; a project without the key renders unchanged, the key fails clearly when no installed engine enforces it, and `phlo doctor --security` reports `data.access_policies` at `info` while it is missing (ADR 0084)
- phlo: add opt-in PII pseudonymisation at ingest, engine-agnostic: a `pii` argument maps columns to `hash` (keyed HMAC-SHA256), `drop` or `redact` before rows reach a queryable table, with the policy recorded in asset metadata. `pii` and `on_schema_change` are implemented once in `phlo.ingest_policies`; each ingestion provider declares `ingestion_support` (`in_flight`, `staged` or `none`) and the shared resolver accepts or refuses a policy from that declaration. phlo-dlt applies them in flight and phlo-sling now supports both on a private staged parquet load; phlo-airbyte, whose destination Phlo never sees, is refused from its declaration. The key is a generated per-project secret (`PHLO_PII_HASH_KEY`); a missing key fails the run, never an unkeyed hash. Off by default
- phlo-pandera: quality checks run on any installed query engine. `backend=` names a `query_engine` capability (Trino and ClickHouse ship one) or in-process `duckdb`, and when omitted uses the project's configured default; engines implement the new `TabularQueryEngine` contract (`query` and `is_nan`) instead of pandera special-casing Trino and DuckDB. Default behaviour is unchanged: with Trino installed, checks still run on Trino
- phlo-api: table history, schema, snapshot and rollback reads go through the project's `table_store` capability instead of importing `phlo_iceberg`. Stores implement the new `TableRevisionStore` contract (`get_catalog` and `rollback_table`); Iceberg does, a store without it fails closed with a clear 503, and Iceberg is the declared `table_store` family default so behaviour is unchanged
- phlo: add opt-in internal TLS (`phlo services init --tls` or `tls: {enabled: true}` in `phlo.yaml`): a local CA and per-service certificates in `.phlo/certs`, PostgreSQL, MinIO, Nessie and Trino served over TLS, and the stack's clients verifying them; `phlo doctor --security` reports TLS off and certificates expiring within 30 days
- phlo-trino: add an opt-in query audit log: `trino.audit_log` in `phlo.yaml` records who ran which SQL on Trino and on the preview Trino (time, duration, rows, bytes, success or error) through Trino's HTTP event listener into `.phlo/audit/trino`, with optional `retention_days`; read it with `phlo audit queries --user --since --status --limit`. Off by default; a project without the key renders unchanged, and `phlo doctor --security` reports `trino.query_audit_log`
- phlo-trino: `trino.guardrails.preview` overrides the read-only preview Trino's 20s query run time (and sets its memory limit) for Observatory's Query page and notebook SQL; unset keeps the bundled limits
- phlo-trino: add optional query guardrails: a `trino.guardrails` block in `phlo.yaml` sets Trino's maximum query run time and memory and, with `resource_groups`, separates pipeline and interactive sessions with Trino's file-based resource groups. Off by default; a project without the block renders unchanged, and `phlo doctor --security` points at the key
- phlo: add `phlo doctor --security`, a read-only security advisor that lists the hardening options a project has left off and the flag or `phlo.yaml` key that turns each on; `--json` uses the shared envelope and `--strict` exits non-zero on warnings. Provider packages contribute checks through the new `security_advisor` capability family; MinIO, Trino, Postgres and Nessie ship checks
- phlo-observatory: group the sidebar into Observe, Data and Build, and let UI extensions add actions to asset pages and panels to Settings
- phlo-catalog-plugin: add a Catalogue action on asset pages and a catalogue status panel in Settings
- phlo: keep a project's secrets in an external secret manager, opt-in with `secrets: {provider: ...}` in phlo.yaml; `phlo secrets use <provider>` moves them there and `phlo secrets use file` moves them back. Backups record the manager's version and restore puts it back.
- phlo-openbao: new secret backend for OpenBao and HashiCorp Vault (KV v2) with token or AppRole sign-in; included in `phlo[defaults]` and `phlo[ducklake]`.
- ci: nightly and on-demand live run of every supported optional package in a fresh `phlo init` lakehouse (`.github/workflows/live-packages.yml`): Hasura, PostgREST, Traefik (open and behind sign-in), Superset, RustFS in place of MinIO, ClickHouse, Sling, lineage and the MCP server are started with `phlo services start` and asked to do their job. A package joins the run by shipping a test module marked `pytest.mark.live`
- phlo-testing: `phlo_testing.live` harness for tests that need a real project and running containers
- docs: generated package support page (`docs/reference/package-support.md`) listing every package as supported, preview or development only, with whether `phlo[defaults]` installs it and its release-set version; regenerated from `registry/support/v1.json` with the other references and at release
- phlo-openbao: full README covering sign-in (token and AppRole), settings, policy, behaviour, backups and troubleshooting
- phlo-catalog-plugin: add the opt-in `catalog` service (phlo-catalog), pipeline hooks that record tables, models, columns, lineage and run, quality and contract signals, `phlo catalogue status | sync | export-yaml`, and the Observatory Catalogue extension
- phlo-api: proxy `/api/v1/catalog/*` to an enabled data catalogue service
- phlo-observatory: host installed UI extensions in the sidebar, command palette and `/extensions/<name>`, and group Settings into feature and extension tabs
- phlo-dbt: report the `schema.table` behind each dbt asset on transform and lineage events
- phlo: `phlo init --transform phlo-transform` starts a project on the Phlo Transform engine instead of dbt (adds the new `phlo[transform]` extra, selects the provider, writes a `phlo.toml` workspace); dbt stays the default
- phlo: optional `SessionQueryEngine` query-engine capability (`EngineSession`) that tells another SQL tool how to open its own session; Trino and DuckDB implement it
- phlo-dagster, phlo-api: images compile the phlo-transform engine from the revision the installed package pins (`PHLO_TRANSFORM_REF`, set by `phlo services init`), and a set `build.local_args` value builds the image locally instead of pulling it
- phlo-transform: nightly and pull-request lane runs a fresh phlo-transform project end to end on Trino/Iceberg/Nessie and on DuckLake
- ci: nightly platform lanes run the golden path on arm64 Linux and on rootless Podman, start a fresh project's services on macOS through Colima, run the workspace tests natively on Apple Silicon macOS, and check that every service image ships linux/amd64 and linux/arm64
- support: the support manifest lists macOS, arm64 Linux and rootless Podman as tested
- phlo: `phlo services start --ready-timeout SECONDS` waits longer for services to turn ready on slow hosts, such as a small container VM
- phlo: `phlo services preflight --production --live` runs the runtime attestation against the running stack: it fetches the identity provider's signing keys and compares phlo-managed grants on each selected backend with the RBAC policy
- phlo: `phlo support status` names the release gates that have not passed yet and points to `phlo services preflight --production` for the deployment
- release: the nightly and manual release rehearsals qualify the candidate at production scope (`scripts/release_golden_path.py --qualification production`), so they also run the live production readiness preflight on the candidate's stack, the evidence the support manifest's release gates rest on. PR rehearsals keep the scope the manifest requires
- phlo: opt-in sign-in for the stack's query engines (`query_auth: {enabled: true}`, recorded by `phlo services init --query-auth` together with `tls`). Services declare a `query_identity` (user, read or write access, generated password secret) and an engine declares `query_auth`; core hands the engine one identities file
- phlo-trino: with `query_auth` on, Trino accepts only passwords over HTTPS, from the identities `admin`, `phlo-dagster`, `phlo-api` (write) and `superset` (read), with access rules by group and no impersonation. `phlo trino`, the Trino resource, candidates, dbt profiles, the API's Query page and Superset sign in with their own identity, and `phlo secrets rotate` changes each password
- phlo: `CatalogLiveMetadata` capability, through which a catalog that keeps references lists the table metadata that is still live; Nessie implements it
- phlo-iceberg: orphan-file cleanup executes an exact, token-bound deletion set, through `phlo operations maintenance plan --operation orphan_cleanup`, the continuity API and scheduled maintenance, and refuses when the catalog cannot prove which states are live
- ci: PR validation rejects commits authored or committed under a coding tool's identity, or carrying its co-author trailers or attribution lines, so squash merges never pick them up
- phlo-delta: enforce retention on Delta tables (age-based delete, and vacuum for `snapshots`)
- phlo-clickhouse: enforce retention on ClickHouse tables with a synchronous delete; no history is kept, so `snapshots` needs no extra step
- phlo: a retention policy can name the table store that holds its table with `store`, so projects that write to several stores retain each table where it lives
- phlo: add `phlo secrets rotate`, which replaces generated credentials in the project's secrets and in the services that keep them (PostgreSQL role, Superset, Grafana, OpenMetadata, Polaris), restarts and checks the stack, and undoes everything if a step fails; works with encrypted secrets
- services: each generated secret declares how it rotates (`rotate:` in the service manifest: restart, apply/verify functions, or refuse with a reason)
- phlo-polaris: `phlo secrets rotate` resets the writer and reader principals through Polaris's management API and saves them to `.phlo/polaris-principals.json`
- phlo-api: the generated Query page preview Trino's passwords are derived from a new generated `PHLO_V1_PREVIEW_PASSWORD_KEY`, which `phlo secrets rotate` rotates (password files and server hashes re-derived before the restart, then checked)
- phlo: `phlo why <asset or run>` says why an asset or a run failed: the recorded error and where it was raised, then, labelled as guesses, the numbers furthest from normal and warnings seen for the first time, then whether anything was written and what to run next. It reads the project's run journal and needs no service
- phlo: `phlo logs --run <id> --diff` compares a run with the last good run of the same steps: what is the same, what changed (judged against up to ten earlier good runs), what is new and what is missing
- phlo-dlt: the extract stage records how many rows and files it produced
- phlo: `phlo logs --run` shows what the project's services did while the run was going: a container that exited, was killed, ran out of memory, restarted or turned unhealthy, with the stage that was under way, the service's last lines before it went down, and the warnings and errors other services wrote in the run's time window
- phlo: a run whose container ran out of memory, or went down before any step reported, is listed as failed with that as its cause. `phlo materialize` prints it in place of the orchestrator's stack trace
- phlo: `phlo why` lists services that went down during the failed run under its guesses, and rules out those that were just as down in the last good run
- phlo: while services are up, a small background process on the host records container exits, kills, memory kills and restarts to the run journal, because container runtimes forget them within minutes. It stops by itself when the project has no containers; `infrastructure.record_service_events: false` in `phlo.yaml` turns it off
- phlo: container runtimes can provide the `ContainerActivity` capability (events, container state and limits, output by time window); the Docker and Podman backends do
- phlo: `phlo logs --run <id>` shows a run as a tree: each step, every attempt, the stages inside it, and the log lines, queries and commits under each stage, ending with the cause of a failure (the error, the stage, the line of your code that raised it, and what never ran). It takes a run id, the start of one, `last` or `last-failed`; `phlo logs --runs` lists recent runs
- phlo: every project keeps a run journal in `.phlo/runs` that these commands read. It needs no extra service and nothing leaves the project; set `PHLO_RUN_JOURNAL=false` to turn it off, and `PHLO_RUN_JOURNAL_DAYS` (default 14) for how long it is kept
- phlo: `phlo.log("message", key=value)` writes a line into the run you are in. Your own `logging` calls (INFO and up) and `print` output inside an asset are captured the same way
- phlo: `phlo logs --all` names the raw output of every service explicitly
- phlo-trino: queries phlo starts carry the run, step and asset as client tags, and their events record what Trino read
- phlo-iceberg: snapshots record the run, step and asset that wrote them as snapshot properties
- phlo-dlt: an ingestion reports its extract, validate and write stages
- ci: add a scale benchmark that runs Phlo at its documented scale envelope on a live stack every night, and on demand, and fails when a step exceeds its budget (`scripts/benchmarks/scale_envelope.py`)
- phlo: opt-in scheduled backups: `phlo backup schedule enable|disable|status` installs `phlo backup run` in cron or Task Scheduler, records `backup.schedule`, and `phlo doctor` reports a failed or missed run
- phlo: opt-in backup pruning with `backup.retention` (`keep_last`, `keep_days`, `remote`) and `phlo backup prune [--apply]`; the newest set and sets an upgrade can roll back to are always kept, and archived WAL no kept base backup needs is removed
- phlo: opt-in online backups (`backup.online`, `phlo backup create --online`): services declaring `phlo.backup.online` keep running, so only the API and Observatory pause briefly
- phlo: opt-in point-in-time recovery for PostgreSQL (`phlo backup pitr enable`, `phlo restore --to TIME`): WAL archiving through the PostgreSQL service's `backup.pitr` overlay and a base backup in every set
- phlo: an opt-in semantic layer. Semantic models and metrics (simple, ratio, derived) are defined once in `semantic/*.yml`, in dbt's shape, and compiled to the selected query engine's SQL dialect. They are served by `/api/v1/semantic` (catalogue, compile, query), by `SELECT … FROM semantic.metrics` in the Query page and notebook SQL cells, and by `phlo semantic validate|list|compile|query|publish`. Queries run through the engine's read-only path, so access policies and masking apply.
- phlo: `semantic_sink` capability for BI tools that take semantic models as datasets.
- phlo-superset: publishes each semantic model as a dataset with its metrics (`phlo semantic publish`, and on `phlo services start`).
- phlo-observatory: the Metrics page shows the semantic layer and runs its metrics by dimension and time grain.
- phlo-observatory: an Access tab on the asset page shows which columns are masked, the row filter, who is restricted, and what a named user sees on each engine
- phlo-api: `GET /api/v1/tables/{table_name}/access` describes a table's `access_policies` and where each engine applies them
- phlo: `access_policy_enforcer` specs declare `surfaces` (where the policies apply and to whom), declared by `phlo-trino` and `phlo-duckdb`
- phlo-api: `GET /api/v1/authoring/source-kinds` lists the source kinds the installed packages can add
- phlo-dlt: declare the reviewed CSV upload as a source kind, so the upload option appears only when a package provides it
- phlo: the plugin API has a version (`phlo.plugins.base.PLUGIN_API_VERSION`, 1.0); plugins declare the range they support in `PluginMetadata.plugin_api`, and discovery refuses a plugin that declares none or excludes the running version
- phlo: `phlo.deprecation` helpers name the removal release and replacement, and count each use
- phlo: `phlo upgrade plan --allow-untested-path` accepts an upgrade of more than two release lines
- phlo-api: every unversioned route family is served under `/api/v1` (`/api/v1/config`, `/api/v1/plugins`, `/api/v1/logs`, `/api/v1/service-definitions` and the rest)
- docs: stability and upgrade policy (ADR 0100)
- phlo-clickstack: telemetry works from the first start. `phlo services add clickstack` is the whole setup: the stack gives Dagster and the Phlo API the collector's address and a generated ingestion key, and the API a generated read-only account to serve run traces from. Nothing is set in `phlo.yaml`
- phlo-clickstack: the OpenTelemetry collector ports are published (`CLICKSTACK_OTLP_GRPC_PORT`, default 14317; `CLICKSTACK_OTLP_HTTP_PORT`, default 14318)
- ci: nightly live runs of phlo-clickstack and phlo-otel in a fresh lakehouse
- phlo: a service manifest can list `unsupported_env` settings with what to use instead; setting one is an error rather than silently ignored

#### Changed
- phlo: `access_policies` require the selected query engine to declare `access_policy_enforcer`; only that engine checks the masks' dialect
- phlo-api: the Observatory table-preview endpoint refuses a protected table unless the engine's preview applies the policies
- phlo: `phlo[defaults]` and `phlo[ducklake]` include phlo-alerting, now in the supported core
- phlo-alerting: `phlo alerts test`, `list` and `status` use the phlo.yaml destinations, and `test` exits non-zero when delivery fails
- phlo-catalog-plugin: the pipeline hook sends each run's events as one batch, logs the events the catalogue could not apply, and sends lineage as the full upstream set of each table, so an input a model stops reading leaves the catalogue
- phlo-catalog-plugin: requires phlo-catalog with partial pushes (a field left out keeps its stored value) and metadata schema step 2 (column tags and classification set by people)
- phlo-dlt: rows sharing a unique key in different staged files of one load are now handled like duplicates within one file (with Iceberg, the load fails unless `deduplication_order_by` says which row wins), instead of the arbitrary file order deciding
- phlo-dbt: dbt seeds are no longer daily partitioned. A seed is one table that a partitioned run loads at most
  once, and phlo reloads it only when its file, config or relation changed since its last load (or on a full
  refresh of the seed); its tests still run when the load is skipped.
- phlo-duckdb: a locked-down read-only query can reach the attached store's own remote locations and nothing else; a store DuckDB can read but not write says so
- registry: phlo-ducklake and phlo-duckdb move from preview to supported optional packages, backed by the DuckLake stack lane
- ci: the daily dependency scan files one issue per vulnerable package instead of one per advisory and version, keeps it current, and closes scan issues once a complete scan no longer finds them
- phlo: capability discovery registers resource providers before asset providers
- phlo-dbt: a generated profile follows the selected query engine and a changed profile re-parses the manifest; a user's own profile is still kept
- phlo-api: asset previews use the selected engine's read-only path when it is not Trino
- phlo: an asset with retries retries only failures Phlo recognises as temporary (a dropped connection, a timeout or other network error, an HTTP 5xx, 408, 425 or 429, a database driver's connection error, an S3 client connection error) and the new `phlo.exceptions.RetryableError`; any other error, including one Phlo does not recognise such as a crashed worker process, fails at once with its own message and why it was not retried
- phlo: `phlo logs` with no arguments no longer prints container output. `phlo logs --all`, naming a service, any raw-output option (`--tail`, `--until`, `--timestamps`, `--backend`) and `phlo services logs` still do
- phlo: `phlo services stop` and `phlo services restart` note in the run journal that the services were stopped on request, so that is not reported as unusual
- phlo: maintenance plans expire one hour after they are made, and their confirmation token is a digest of the whole plan. Apply refuses an expired, edited or expiry-less plan.
- phlo: the production preflight audit-key check follows `api.audit` or regulated mode, not whether a key happens to be set.
- Core and the API no longer name Grafana, Loki, Prometheus or ClickStack. Dashboard, log and metric links come from the monitoring sources the project runs, so a project shows every dashboard it has (ClickStack and Grafana together) instead of the first one found, and no link to a tool it does not run
- phlo-api: `/api/v1/logs` answers 503 `backend_unavailable` when the project has no log store, and 400 naming the choices when it has several and none was chosen. It used to assume Loki at `http://loki:3100`
- phlo-loki: the LogQL query code moved from phlo-api into phlo-loki. Filter values are now escaped before they reach LogQL
- phlo-prometheus: the metric in a query link is URL-encoded
- phlo: an asset with retries no longer retries an error the same input repeats on every attempt (`ValueError`, `TypeError`, `KeyError`, validation and configuration errors, pandera schema errors, strict contract and domain quality failures, HTTP 4xx other than 408, 425 and 429, or the new `phlo.exceptions.NonRetryableError`); it fails at once with the original message. Connection errors, timeouts, HTTP 5xx and unknown errors are still retried (#1464)
- phlo-api: label notebook SQL cells with the selected query engine; stored `trino` cells keep working and keep their schedule signatures
- phlo: `phlo services upgrade` reads each service's `upgrade` declaration (`retain_storage`, `image_change`, `label`, `instructions`) instead of hard-coding MinIO, PostgreSQL and Nessie rules. Those services declare the same rules as before; RustFS now keeps its objects across upgrades like MinIO, and any third-party service can declare its own
- phlo: service manifests declare roles (`provides` / `requires`, ADR 0082). MinIO and RustFS provide `object_store`; Trino, Nessie, Polaris, Dagster and Airbyte require it and read its endpoint and credentials instead of naming MinIO. `phlo services remove minio` and `phlo services add --service rustfs` now move the lake to RustFS. The default stack is unchanged apart from `depends_on` order, and Trino catalogs read `s3.endpoint=${ENV:S3_ENDPOINT}`
- phlo-api: classify every ingestion asset without a declared layer as bronze
- support: phlo-clickhouse, phlo-rustfs, phlo-superset and phlo-mcp move from preview to supported optional, on the strength of their live runs. A supported optional package must now name a live proof the nightly runs
- ci: the nightly no longer turns red when no hosted macOS Apple Silicon runner picks up the platform job; it warns instead. A platform job that started and failed or was cancelled still fails the nightly
- phlo-transform: supported optional (was development only); targets come from the query engine's session, so models build into DuckLake on the DuckLake stack, and nothing names an engine
- phlo-transform: `phlo transform install` builds the pinned engine revision with cargo; `--release VERSION` downloads a published release
- phlo-transform: the engine targets DuckDB 2.0.1, matching the DuckLake format phlo projects write
- phlo: plugins no longer import each other or core telemetry helpers; they reach one another through declared capabilities (`quality_backend`, `coordination_lock`, `operation_control_store`, `orchestrator_launcher`), enforced by import-linter
- phlo: production readiness (`phlo services preflight --production`, and the production `phlo services start`) checks only the hardening a project turned on: sign-in, TLS, signed audit, managed backend grants and separate workload identities. Anything left off is reported as `not_enabled`, with a warning where it matters, and passes; anything turned on is checked and fails closed. A fresh `phlo services init --production` stack now passes
- phlo: the backend readiness check covers the selected services whose providers register a readiness adapter, instead of a fixed list of backends
- phlo: production readiness accepts service tokens (`PHLO_AUTHENTICATION_PROVIDER=service_token` with `PHLO_AUTH_SERVICE_TOKENS`) as a verified sign-in provider, as regulated startup already does
- phlo: a protected backend whose published ports are all bound to loopback passes the readiness port check with a warning instead of failing; ports on any other address still fail
- phlo-api: the Observatory Query page, its catalog browser, saved queries and readiness run on the selected query engine's read-only path instead of assuming Trino; engines declare catalog listing, explain and setup checks as optional capabilities
- phlo-duckdb: list, describe and explain DuckLake tables read-only for the Query page
- phlo: generated stacks assert the single API process the Query page needs whenever phlo-api runs one worker, and local development sign-in gets Query page rights with phlo-api
- release: the support manifest's `security`, `run_evidence`, `maintenance` and `golden_path` release gates are passed, on a production-scope release rehearsal of `main` on amd64 and arm64 that ran every golden-path demonstration, including the live production readiness preflight (recorded in `docs/reference/release-qualification.md`). Production readiness stays `false` until a release is cut from qualified artifacts, so `production.status` is `required_before_release`
- release: the `secure_production_deployment` entry no longer says the live readiness stage is unimplemented; it lists what the live stage does not probe yet
- ci: Renovate opens one weekly PR for all minor, patch, digest and lock file updates; major upgrades wait for approval on the Dependency Dashboard; security fixes still open immediately
- phlo-dlt: a failed Pandera contract says how many rows failed ("1,430 of 5,000 rows failed") in its error; the failing values are not included
- phlo-dagster: `phlo materialize` shows each stage, warning and line of your own output as it happens. A failed run prints its tree and cause instead of "Last output", and points at `phlo logs --run`
- phlo-dagster: `phlo materialize` with a name that matches no asset says so and suggests the asset you meant
- phlo-observatory: build the Add a source options from the source kinds that installed ingestion packages declare, and remove the hard-coded tiles (lab systems, databases, folders, email) that could not be used
- phlo-sling: name the replication source fields `table_name` and `unique_key` like every other source kind (`target_table` and `primary_key` are still accepted)
- phlo: the API image gets an extra for every installed ingestion provider it has one for (`sling`), so installing phlo-sling adds its source kind to the Sources page
- phlo: `phlo upgrade plan` blocks an upgrade more than two release lines ahead and names the release to step through
- phlo-mcp: calls only `/api/v1` routes
- phlo: the local Observatory development identity may read services, observability, maintenance metrics and logs through `/api/v1` (`phlo services upgrade` adds the grants to existing development stacks)
- support: phlo-clickstack moves from preview to supported optional; every supported optional package now has a nightly live run
- phlo-clickstack: depends on phlo-otel, the exporter that feeds it
- phlo-api: no longer names ClickStack in its service manifest. It is a client of whichever telemetry service the stack runs (`client_of: [telemetry, observability]`), and its image gets a provider extra for each such service the project runs
- phlo-otel: requires OpenTelemetry 1.36 or newer
- services: a service hands settings to its clients only when it starts with the project. Every installed profile service is rendered into the Compose file, so an installed monitoring package the project never added no longer points Dagster or the API at an address nobody answers. Add it with `phlo services add` (or `phlo services init --profile`) to switch it on
- security: the merge-queue and daily dependency scans report an existing advisory that has no fixed version yet as a notice (`unfixed`) instead of failing; it blocks again as soon as a fix is published, as unfixed container findings already do (ADR 0063)
- phlo: workflow validation (`phlo workflow check`, `phlo validate-workflow` and the Sources page) now works for every installed ingestion provider. A shared check imports the workflow file, finds the assets each provider registered and checks their cron expressions; each ingestion package adds its own checks through the optional `IngestionProviderPlugin.check_workflow`. Sling and files sources created from the Sources page are now validated instead of showing "Not validated".
- phlo: the `workflow_validation` capability now validates schema files only; `WorkflowValidator.validate_workflow_file` is removed.
- phlo-api: CSV upload readiness and loading use whichever installed package offers an upload source, instead of importing `phlo_dlt` by name.
- phlo-sling: workflows created from the Sources page no longer write an unused `<table>_sling.yml` file.

#### Deprecated
- phlo-dbt: `phlo dbt publishing scaffold --iceberg-schema`, removed in 0.21.0; use `--physical-schema`

#### Removed
- phlo-api: the `loki_url` query parameter on the log endpoints, which existed only to be refused. The log store address is server-side configuration and no parameter can set it
- `DefaultObservabilityBackend` no longer takes `grafana_url`, `prometheus_url` or `loki_url`
- phlo-api: remove the 67 deprecated `/api/observatory` routes, as ADR 0053 decision 3 scheduled for 0.20.0. The HTTP API reference's legacy route replacements table lists the `/api/v1` route that replaces each one, or `None`.
- phlo-api: remove the unversioned `/api/authoring`, `/api/backends`, `/api/config`, `/api/continuity`, `/api/contracts`, `/api/loki`, `/api/maintenance`, `/api/observability`, `/api/plugins`, `/api/registry` and `/api/services` routes. Each is served under `/api/v1` (`/api/loki` as `/api/v1/logs`, `/api/registry` as `/api/v1/plugin-registry`, `/api/services` as `/api/v1/service-definitions`); the HTTP API reference's unversioned route replacements table lists every route.
- phlo: the unused `phlo.plugins.SemanticLayerProvider` and `phlo.plugins.SemanticModel` sketch, replaced by `phlo.semantic` and the `semantic_sink` capability.
- phlo-trino: the `TRINO_AUTH_TYPE`, `TRINO_LDAP_*`, `TRINO_OAUTH2_*`, `TRINO_HTTPS_ENABLED`, `TRINO_HTTPS_KEYSTORE_PATH` and `TRINO_ACCESS_CONTROL_*` settings, which phlo never applied to Trino. Setting one now stops `phlo services init` and `phlo services start` with the supported route (`phlo services init --tls` for HTTPS, `access_policies` for access control); the security advisor no longer reports them as hardening (#1465)

#### Fixed
- phlo-dagster: the incident sensor now opens an incident for a failed asset check; it read the check result from the wrong place on real Dagster events and never saw a failure
- phlo-dagster: run evidence now reads each Dagster event's type, so real runs record their start, steps, checks and success instead of only unknown events, and check stages carry their asset and pass or fail result
- phlo-dlt: an ingestion staged as several files (DLT file rotation or several load packages) is written in one table commit; it was committed file by file, so a crash part-way through left part of the load published
- phlo-dagster: a WAP publication interrupted after recording its intent (code server or catalog killed) no longer stays at `merge_outcome_unknown` forever; the promotion sensor settles it from the catalog, publishing the audited candidate exactly once
- phlo-dagster: runs whose worker process died no longer show as running forever. Run monitoring fails launched runs the code server no longer executes (new `PhloRunLauncher` in the generated `dagster.yaml`), and `phlo materialize` runs record their process so a dead one is failed when the webserver restarts or the next `phlo materialize` starts
- phlo-dagster: an unpartitioned asset in a partitioned run no longer receives the run's partition key.
- phlo-dbt: dbt unit tests (`unit_tests:` in YAML) now run with their model in every phlo dbt build, grouped or single; a failing unit test fails the model with the unit test's message instead of the run succeeding without it (#1463)
- phlo-dagster: `phlo status` no longer reports Trino, MinIO and Nessie as down on stacks that do not run them, such as the DuckLake stack
- phlo: `phlo services start` in a fresh development project no longer stops with "the metadata database schema needs a migration": the check runs against the API's mounted sources, and a check that cannot run says why instead of asking for a migration
- phlo: `phlo services upgrade` and `phlo services start` add the host user to services a newer release brings in (such as `dagster-code`) when a project's `.phlo/overrides/compose.host.yaml` was written by an older release, keeping the file's existing values; before, `dagster-code` could not read the secrets file after an upgrade (#1467)
- phlo-api: the run-log regex filter no longer counts the time its worker takes to start against the evaluation deadline, so the first filter on a slow or busy host no longer fails with `regex_evaluation_timeout`
- phlo: logging could deadlock when one thread's log record made the hook bus discover plugins while another thread
  registering plugins logged; the log router no longer holds its handler lock while it dispatches
- phlo-dagster: `phlo status` shows each asset's last run (success, failed, cancelled or running), when it was last written and its freshness, read from Dagster's record of every run, instead of "unknown" for every asset; an asset that never ran shows "never run"
- phlo: services in a generated stack report themselves by their own name (`dagster`, `dagster-code`, `dagster-daemon`, `phlo-api`) in logs, run events and OpenTelemetry resources instead of all saying `phlo`. Compose sets `PHLO_SERVICE_NAME` on every service that runs Phlo; `PHLO_SERVICE_NAME`, then `OTEL_SERVICE_NAME`, then `PHLO_LOG_SERVICE_NAME` name any other process
- phlo: info logs reach ClickStack. Log destinations can take a lower level than the console with `PHLO_LOG_EXPORT_LEVEL`; ClickStack sets `INFO` for the services that export to it, and the console and log files keep `PHLO_LOG_LEVEL` (warnings by default)
- phlo-dagster: a short `phlo materialize` no longer spends most of its time starting up (about 24 s down to 11 s for a 2 s asset in a fresh lakehouse): one asset runs in the materializing process instead of a second worker process that loaded every definition again, the process exits without tearing down the interpreter, and the CLI loads only the extension that provides the command
- phlo-dagster: `phlo logs` no longer shows a run that has just finished under NOW for up to half a minute. The run's executor notes its result in the run journal the moment the last step reports, instead of the run waiting for the daemon's run-status sensor
- phlo: regulated mode now writes API audit to a durable sink; before, it had none, so permitted API changes could not satisfy their durable-audit requirement.
- phlo: the local Observatory development identity (`--observatory-dev`) can read durable run reports, so `/reports` shows them instead of `403`.
- phlo: backup and restore leave `.local` tool state (such as uv's credentials store a root container wrote under `.phlo/dagster`) in place, like `.cache`, so `phlo upgrade rollback` no longer stops on a file the operator cannot remove.
- phlo: telemetry no longer deadlocks when observe-core logs a warning while it starts, such as when it cannot create its spool folder. `phlo materialize` run inside the dagster container with a root-owned home hung before launching the run.
- phlo-iceberg: snapshot expiry and orphan-file cleanup (`phlo operations maintenance plan`,
  the API and the table helpers) honour an explicit window shorter than 7 days with a warning
  instead of refusing it. A non-positive window, or one shorter than a `minimum_retention_hours`
  the caller set, is still refused
- phlo-minio: `MINIO_AUTO_ENCRYPTION: "on"` now works. Phlo generates `MINIO_KMS_SECRET_KEY` (a static key in the shape MinIO reads) into the project's secrets and passes it to MinIO only while encryption is on, so new objects are stored with SSE-KMS; the security advisor reports encryption as ok only when that key exists, and `phlo secrets rotate` refuses to rotate it (#1466)
- phlo: `phlo services start --native` now gives each native process its `services.<name>.environment` values from phlo.yaml, as the Docker containers already get them
- phlo-nessie: give Nessie two minutes to start before failed health checks count, so a slow machine (such as a 4-CPU Colima VM) no longer marks it unhealthy while it is still starting
- security: the release dependency scan no longer stops with "assessment unavailable" when an advisory's GitHub alias isn't published on OSV yet; the advisory counts as unrated instead
- phlo-transform: the execution adapter follows the project's query engine by name. Before, any engine with a host (ClickHouse included) was driven with the Trino adapter at that host; an engine phlo-transform has no adapter for now fails with a message naming it
- phlo-dbt: without `DBT_QUERY_ENGINE_TYPE`, generated dbt profiles target the project's query engine (adapter, host and port from its capability) instead of always Trino; explicit `DBT_QUERY_*` settings still win
- phlo: `phlo services init --force` keeps the project's `services.enabled` / `services.disabled` lists instead of bringing removed default services back
- phlo: schema contracts, transform references and full refresh now read what each asset declares (`asset_type`, landed tables, `phlo/full_refresh`, see `phlo.capabilities.asset_roles`) instead of checking for dlt and dbt. Sling, Airbyte and Kafka sources and Phlo Transform models now get contracts and transform references; dbt declares full-refresh support, so dbt projects behave as before
- phlo-observe-plugin: pin the phlo-observer 0.2.3 image to its multi-arch index (linux/amd64 and linux/arm64), so the observer runs natively on Apple Silicon and arm64 Linux hosts
- phlo-traefik: `phlo services add traefik` no longer needs sign-in. The ingress depended on oauth2-proxy unconditionally, so it refused to start in a project without `--auth`
- phlo-oauth2-proxy: the sign-in middlewares are declared by the sign-in service, not by phlo-api, so protected routes no longer answer 404 when phlo-api is not running
- phlo-sling: the starter replication written by `phlo sling init` targets the `PHLO_POSTGRES` connection that exists (it named `POSTGRES`), and the MinIO and RustFS connections carry their bucket, which Sling requires
- phlo-lineage: `phlo lineage` commands run from the project folder find the project database through project settings and generated secrets; they read only the process environment and failed on a fresh project
- phlo-clickhouse: the health check asks `127.0.0.1`, not `localhost`. On Docker hosts where `localhost` resolves to IPv6 first the server was reported unhealthy forever and `phlo services start` failed
- phlo: the "host port already in use" error points at `env:` in `phlo.yaml`, not the legacy `.phlo/.env.local`
- docs: the package reference no longer lists a stale `defaults` extra (it missed phlo-alerting, phlo-oauth2-proxy and phlo-openbao); support status now comes from the generated page
- phlo-transform: the pinned engine no longer repeats DuckDB's error detail when its setup SQL fails, because that detail can quote credentials from the setup statements
- phlo-transform: a Trino password is passed to the engine in its environment, never on its command line
- phlo-transform: a `.phlo/bin` engine built for another operating system (a macOS build seen from a Linux container) no longer shadows the engine in the image
- phlo: services whose healthcheck runs an inline script (dagster-code, phlo-api, Dagster, the observer and others) turn healthy on Podman: such healthchecks are now rendered as `CMD-SHELL`, because Podman's Docker-compatible API splits exec-form arguments on whitespace
- phlo: `phlo services start` on Podman with docker-compose as its compose provider now says to start the Podman API socket instead of failing with a Docker API connection error
- phlo: when `phlo services start` timed out while inspecting the containers, it reported every service as "not created"; it now reports the last state it saw
- dev: the development workspace installs on arm64 Linux (pymdx, which has no aarch64 wheel, is skipped there; docs builds install it as a tool)
- tests: the backup archive digest test runs the shell digest under the C locale, as the helper container does, so it holds on macOS
- phlo: `phlo services preflight` and the production start load provider plugins first, so the backend readiness check no longer reports every adapter missing
- phlo-trino: backend readiness compares managed Trino grants like the other backends, and no longer needs `TRINO_ROLE`
- phlo: the static readiness stage no longer contacts the identity provider while loading plugins, so an unreachable JWKS is reported by the live stage instead of crashing the preflight
- phlo: backend readiness adapters (Postgres, MinIO, Nessie, Trino, Polaris) report a backend phlo has never synced grants to as `not_applicable` instead of drift, and no longer require container-only credential variables on the operator host
- phlo-nessie: the live Nessie check honours `NESSIE_HOST` instead of always calling localhost
- phlo-trino: guardrails and query audit settings under internal TLS rendered over the plain HTTP coordinator properties
- phlo-iceberg: retention `snapshots` windows and table maintenance now free object storage on Nessie tables, where snapshot expiry never found anything to remove and Trino refused with "GC is disabled"; files no branch, tag or in-window commit still reaches are deleted
- phlo, phlo-iceberg, phlo-trino: a `retention` `snapshots` window shorter than 7 days is honoured with a warning instead of refused, since it is the user's explicit choice; Trino lowers the Iceberg connector's `expire_snapshots_min_retention` for that expiry only. Other maintenance calls still refuse below the floor
- phlo-superset: re-encrypting stored connection secrets under a new key finds Superset 6's encrypted columns
- phlo-dagster: a step retried inside a run reports each retry as its own attempt. Every retry used to log "Hook failed: core.core_run_evidence ... replayed with different attempt or payload"
- phlo: an error of an immutable type (such as a failed Pandera contract) raised inside an asset is reported as itself, not as "TypeError: super(type, obj)"
- phlo-dlt: ingestion sources that yield Arrow tables or pandas DataFrames now load; DLT did not add its `_dlt_load_id` and `_dlt_id` columns to them, so every table store refused the merge
- phlo-iceberg, phlo-ducklake: accept dictionary-encoded columns, as DLT stages them, as their plain value type
- phlo, phlo-dagster: contract refresh before `phlo materialize` discovers capabilities once instead of once per table, refreshes only the ingestion tables a list of asset keys names, and no longer runs again in every step process; with 300 assets each step had spent about two and a half minutes on it
- phlo-clickhouse: read-only queries use standard outer-join semantics (`join_use_nulls`), so an unmatched joined column is NULL rather than the type's default, as on other engines.
- phlo: creating a source from Observatory works in a fresh lakehouse. The local development user may write source files into its own project, and the API mounts `workflows/ingestion`, `workflows/schemas` and `tests` writable (the rest of the project stays read-only)
- phlo-api: development mode runs the workspace phlo-pandera, so created source files are validated
- phlo-dlt: the REST API scaffold no longer fails when the project's `pyproject.toml` is read-only, and counts packages a `phlo[...]` extra already brings in
- phlo-sling: generated assets pass `update_key` (incremental replication failed to load without it), and incremental mode without one is refused before any file is written
- phlo-observatory: only the files a provider names are validated after creating a source, instead of every Python file under `workflows/`
- phlo: generated host overrides list each service's identity settings in one fixed order, so an upgrade from a release without `dagster-code` no longer fails with "Plan is stale or changed" when it re-renders the files in a new process
- phlo-otel: log export crashed on every record with OpenTelemetry 1.46 (`LogRecord` no longer takes `trace_id`); trace ids are now passed as a context, which every supported release accepts
- phlo-clickstack: an unset `CLICKSTACK_QUERY_USER` no longer sends an empty user name, which ClickStack rejected
- phlo: `phlo upgrade plan` no longer treats every generated service file of a pre-0.19.0 project as an operator edit; the installed release renders its files again, and the review compares against that
- phlo: a file rewritten by a step the upgrade plan names (such as `phlo minio migrate-image`, run with the target release) still matches the generated file it came from
- phlo: backup and restore leave tool caches (`.cache` directories) out, so a root-owned cache left by a 0.18 Dagster container no longer makes `phlo upgrade rollback` fail
- phlo-sling: workflows created from the Sources page or `phlo workflow create` defined a replication function without the run-context argument Sling passes, so every run failed with a `TypeError`.
- phlo: `phlo workflow check` no longer fails on workflows whose provider has no schema file (Sling, files).
- phlo-sling: a replication that names no destination (no `target_conn`, `object` or target override), which is what the Sources page writes, failed with "Sling replication requires a destination object". It is now staged and committed to the project's table store, like a replication with `pii` or `on_schema_change`.
- phlo: `phlo services` commands load on Windows again; the backup project lock uses msvcrt there instead of the POSIX-only fcntl

#### Security
- phlo-duckdb: the read-only path refuses two-part names that reach another attached database, such as the DuckLake catalogue
- phlo-catalog-plugin: the catalogue follows the lakehouse's sign-in: with `phlo services init --auth` (or any sign-in provider) it runs hardened, trusting the same identity provider, and stays open otherwise; `PHLO_CATALOG_AUTH_MODE` still sets it explicitly
- phlo-catalog-plugin: `phlo services init` generates `PHLO_CATALOG_INGEST_TOKEN` and `PHLO_CATALOG_PROXY_KEY` (both rotatable with `phlo secrets rotate`); the catalogue accepts pushes only with the token in hardened mode
- phlo-api: the `/api/v1/catalog` proxy no longer forwards the caller's credentials; it signs a 60-second token naming the caller and the action phlo allowed, so the catalogue records who changed what
- phlo: the data catalogue has its own RBAC actions, `data_catalog.read` and `data_catalog.edit`, instead of sharing Nessie's `catalog.read` and `catalog.manage`
- deps: bump filelock to 4.3.3, semver to 3.2.1, cross-spawn to 7.1.2, minimatch to 11.0.10 and ws to 8.23.1 to clear open advisories
- phlo-dlt: refuse REST API base URLs that carry credentials, query parameters or fragments when writing workflow files
- phlo-sling: write people's values into generated workflows as Python string literals and YAML instead of splicing them into code
- phlo-clickstack: the image's `api` and `worker` database accounts, whose passwords are published, are removed. Phlo reads through a read-only account with a generated password

## [phlo 0.17.0 + 38 packages] - 2026-09-22

## [phlo 0.19.0 + 39 packages] - 2026-11-15

### Added
- phlo: add phase-1 v1 identity, environments, services and events (#1040)
- phlo: add durable incident management endpoints (#1042)
- phlo: add phase-3 asset overview endpoints (#1044)
- phlo: add phase 4 jobs and runs API (#1045)
- phlo: add phase 5 query workspace (#1046)
- phlo: add phase 6 administration and audit (#1047)
- phlo: add branch workflows for unified API (#1048)
- phlo: finish Observatory cutover and signed staging promotion (#1049)
- phlo: add OIDC authentication with oauth2-proxy (#1050)
- phlo: replace legacy UI in Phlo (#1051)
- phlo: separate merge, maintenance and immutable release contracts (#1068)
- phlo: publish complete local file export sets (#1074)
- phlo: add shared service-file overrides across providers (#1076)
- phlo: enforce explicit write schema policies (#1075)
- phlo: replay-safe immutable history ingestion (#1077)
- phlo: build Phlo-owned images for GHCR publication (#1080)
- phlo: type phlo-api settings and guard direct PHLO_* reads (#1094)
- phlo: complete bounded remaining unified client contracts (#1112)
- phlo: align public vocabulary and enforce service topology (#1104)
- phlo: add validated history adoption (#1137)
- phlo: add shared role catalog and guided member setup (#1144)
- phlo: configure environments and persistent onboarding (#1145)
- phlo: provision isolated authenticated query preview (#1138)
- phlo: reviewed stack upgrades and installed acceptance scaffold (#1141)
- phlo: add feature readiness and isolate optional failures (#1142)
- phlo: run phlo-transform workspaces as Phlo assets (#961)
- phlo: update an existing agent draft pull request (#1167)
- phlo: let maintenance resolve dependency fixes (#1168)
- phlo: add lakehouse authoring and operational workflows (#1174)
- phlo: add a source-to-report reference lakehouse (#1179)
- phlo: enforce explicit event-time freshness promises (#1197)
- phlo: add dataset grain and aggregate reconciliation rules (#1198)
- phlo: carry bounded data intervals through Dagster and DLT (#1199)
- phlo: permit gate-backed 1.0 release claims in the support manifest (#1221)
- phlo: add v1 resources for read-only observatory capabilities (#1233)
- phlo: add v1 package install plan and apply resources (#1232)
- phlo: move phlo-mcp to /api/v1 and deprecate /api/observatory routes (#1236)
- phlo: use the full-colour gradient phlo mark (#1257)
- phlo-alerting: replace legacy UI in Phlo (#1051)
- phlo-api: add phase-1 v1 identity, environments, services and events (#1040)
- phlo-api: add durable incident management endpoints (#1042)
- phlo-api: add phase-3 asset overview endpoints (#1044)
- phlo-api: add phase 4 jobs and runs API (#1045)
- phlo-api: add phase 5 query workspace (#1046)
- phlo-api: add phase 6 administration and audit (#1047)
- phlo-api: add branch workflows for unified API (#1048)
- phlo-api: finish Observatory cutover and signed staging promotion (#1049)
- phlo-api: add OIDC authentication with oauth2-proxy (#1050)
- phlo-api: replace legacy UI in Phlo (#1051)
- phlo-api: build Phlo-owned images for GHCR publication (#1080)
- phlo-api: type phlo-api settings and guard direct PHLO_* reads (#1094)
- phlo-api: complete bounded remaining unified client contracts (#1112)
- phlo-api: align public vocabulary and enforce service topology (#1104)
- phlo-api: add shared role catalog and guided member setup (#1144)
- phlo-api: configure environments and persistent onboarding (#1145)
- phlo-api: provision isolated authenticated query preview (#1138)
- phlo-api: add feature readiness and isolate optional failures (#1142)
- phlo-api: run phlo-transform workspaces as Phlo assets (#961)
- phlo-api: add lakehouse authoring and operational workflows (#1174)
- phlo-api: add v1 resources for read-only observatory capabilities (#1233)
- phlo-api: add v1 package install plan and apply resources (#1232)
- phlo-api: move phlo-mcp to /api/v1 and deprecate /api/observatory routes (#1236)
- phlo-dagster: add durable incident management endpoints (#1042)
- phlo-dagster: add phase-3 asset overview endpoints (#1044)
- phlo-dagster: add OIDC authentication with oauth2-proxy (#1050)
- phlo-dagster: replace legacy UI in Phlo (#1051)
- phlo-dagster: add shared service-file overrides across providers (#1076)
- phlo-dagster: configure environments and persistent onboarding (#1145)
- phlo-dagster: run phlo-transform workspaces as Phlo assets (#961)
- phlo-dagster: add lakehouse authoring and operational workflows (#1174)
- phlo-dagster: carry bounded data intervals through Dagster and DLT (#1199)
- phlo-dbt: replace legacy UI in Phlo (#1051)
- phlo-dbt: run phlo-transform workspaces as Phlo assets (#961)
- phlo-delta: build Phlo-owned images for GHCR publication (#1080)
- phlo-dlt: replace legacy UI in Phlo (#1051)
- phlo-dlt: enforce explicit write schema policies (#1075)
- phlo-dlt: replay-safe immutable history ingestion (#1077)
- phlo-dlt: add lakehouse authoring and operational workflows (#1174)
- phlo-dlt: carry bounded data intervals through Dagster and DLT (#1199)
- phlo-grafana: separate merge, maintenance and immutable release contracts (#1068)
- phlo-iceberg: replace legacy UI in Phlo (#1051)
- phlo-iceberg: separate merge, maintenance and immutable release contracts (#1068)
- phlo-iceberg: enforce explicit write schema policies (#1075)
- phlo-iceberg: replay-safe immutable history ingestion (#1077)
- phlo-iceberg: add validated history adoption (#1137)
- phlo-kafka: enforce explicit write schema policies (#1075)
- phlo-mcp: configure environments and persistent onboarding (#1145)
- phlo-mcp: move phlo-mcp to /api/v1 and deprecate /api/observatory routes (#1236)
- phlo-minio: build Phlo-owned images for GHCR publication (#1080)
- phlo-minio: run phlo-transform workspaces as Phlo assets (#961)
- phlo-nessie: finish Observatory cutover and signed staging promotion (#1049)
- phlo-nessie: replace legacy UI in Phlo (#1051)
- phlo-oauth2-proxy: add OIDC authentication with oauth2-proxy (#1050)
- phlo-oauth2-proxy: configure environments and persistent onboarding (#1145)
- phlo-observatory: finish Observatory cutover and signed staging promotion (#1049)
- phlo-observatory: replace legacy UI in Phlo (#1051)
- phlo-observatory: complete bounded remaining unified client contracts (#1112)
- phlo-observatory: add shared role catalog and guided member setup (#1144)
- phlo-observatory: configure environments and persistent onboarding (#1145)
- phlo-observatory: add feature readiness and isolate optional failures (#1142)
- phlo-observatory: run phlo-transform workspaces as Phlo assets (#961)
- phlo-observatory: add lakehouse authoring and operational workflows (#1174)
- phlo-observatory: add v1 package install plan and apply resources (#1232)
- phlo-observatory: use the full-colour gradient phlo mark (#1257)
- phlo-pandera: enforce explicit event-time freshness promises (#1197)
- phlo-pandera: add dataset grain and aggregate reconciliation rules (#1198)
- phlo-polaris: replace legacy UI in Phlo (#1051)
- phlo-postgres: add phase 6 administration and audit (#1047)
- phlo-transform: run phlo-transform workspaces as Phlo assets (#961)
- phlo-transform: add lakehouse authoring and operational workflows (#1174)
- phlo-trino: add phase-3 asset overview endpoints (#1044)
- phlo-trino: add phase 5 query workspace (#1046)
- phlo-trino: finish Observatory cutover and signed staging promotion (#1049)
- phlo-trino: replace legacy UI in Phlo (#1051)
- phlo-trino: provision isolated authenticated query preview (#1138)
- phlo-trino: add lakehouse authoring and operational workflows (#1174)

### Changed
- phlo: remove unmounted Observatory routers and bound Trino queries (#1034)
- phlo: reduce core service and evidence complexity (#1056)
- phlo: reduce complexity in small Python functions (#1057)
- phlo: consolidate validation into four check buckets (#1072)
- phlo: reduce provider package complexity (#1079)
- phlo: defer command imports and cache plugin discovery (#1081)
- phlo: test then simplify five poorly covered complexity offenders (#1090)
- phlo: bring release and validation scripts under complexity 15 (#1092)
- phlo: read staged parquet once for all domain quality checks (#1095)
- phlo: type v1 deployment safety assertions (#1098)
- phlo: finish package-owned process settings migration (#1103)
- phlo: validate typed run evidence and provider boundaries (#1105)
- phlo: break core import cycles and enforce layering (#1096)
- phlo: bound validation and index reconciliation (#988) (#1107)
- phlo: split all issue 996 large functions into phases (#1106)
- phlo: parallelise coverage and integration checks (#1147)
- phlo: remove Dataset production compatibility aliases scheduled for 0.19.0 (#1216)
- phlo: remove deprecated Python names and plugin SDK types scheduled for 0.19.0 (#1223)
- phlo: remove counted compatibility paths scheduled for 0.19.0 (#1224)
- phlo: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo: deepen core and provider modules (round 1) (#1264)
- phlo: deepen assembly, artifacts and durable collections (round 2) (#1265)
- phlo: deepen startup, ingestion and result ownership (round 3) (#1266)
- phlo: deepen evidence, validation and replay ownership (round 4) (#1267)
- phlo: own maintenance, ingestion and discovery invariants (round 5) (#1268)
- phlo: deepen maintenance dispatch and schema provenance (round 6) (#1269)
- phlo: unify maintenance replay and scheduled compaction (round 7) (#1270)
- phlo-api: remove unmounted Observatory routers and bound Trino queries (#1034)
- phlo-api: reduce complexity in small Python functions (#1057)
- phlo-api: reduce provider package complexity (#1079)
- phlo-api: test then simplify five poorly covered complexity offenders (#1090)
- phlo-api: type v1 deployment safety assertions (#1098)
- phlo-api: finish package-owned process settings migration (#1103)
- phlo-api: validate typed run evidence and provider boundaries (#1105)
- phlo-api: break core import cycles and enforce layering (#1096)
- phlo-api: split all issue 996 large functions into phases (#1106)
- phlo-api: parallelise coverage and integration checks (#1147)
- phlo-api: remove Dataset production compatibility aliases scheduled for 0.19.0 (#1216)
- phlo-api: remove counted compatibility paths scheduled for 0.19.0 (#1224)
- phlo-api: deepen assembly, artifacts and durable collections (round 2) (#1265)
- phlo-api: deepen startup, ingestion and result ownership (round 3) (#1266)
- phlo-api: deepen evidence, validation and replay ownership (round 4) (#1267)
- phlo-api: own maintenance, ingestion and discovery invariants (round 5) (#1268)
- phlo-api: deepen maintenance dispatch and schema provenance (round 6) (#1269)
- phlo-api: unify maintenance replay and scheduled compaction (round 7) (#1270)
- phlo-clickhouse: validate typed run evidence and provider boundaries (#1105)
- phlo-core-plugins: remove deprecated Python names and plugin SDK types scheduled for 0.19.0 (#1223)
- phlo-dagster: reduce complexity in small Python functions (#1057)
- phlo-dagster: reduce provider package complexity (#1079)
- phlo-dagster: finish package-owned process settings migration (#1103)
- phlo-dagster: break core import cycles and enforce layering (#1096)
- phlo-dagster: split all issue 996 large functions into phases (#1106)
- phlo-dagster: remove deprecated Python names and plugin SDK types scheduled for 0.19.0 (#1223)
- phlo-dagster: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-dagster: deepen core and provider modules (round 1) (#1264)
- phlo-dagster: deepen assembly, artifacts and durable collections (round 2) (#1265)
- phlo-dagster: deepen evidence, validation and replay ownership (round 4) (#1267)
- phlo-dagster: deepen maintenance dispatch and schema provenance (round 6) (#1269)
- phlo-dagster: unify maintenance replay and scheduled compaction (round 7) (#1270)
- phlo-dbt: reduce complexity in small Python functions (#1057)
- phlo-dbt: reduce provider package complexity (#1079)
- phlo-dbt: finish package-owned process settings migration (#1103)
- phlo-dbt: break core import cycles and enforce layering (#1096)
- phlo-dbt: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-dbt: deepen core and provider modules (round 1) (#1264)
- phlo-dbt: deepen startup, ingestion and result ownership (round 3) (#1266)
- phlo-delta: test then simplify five poorly covered complexity offenders (#1090)
- phlo-delta: validate typed run evidence and provider boundaries (#1105)
- phlo-dlt: read staged parquet once for all domain quality checks (#1095)
- phlo-dlt: validate typed run evidence and provider boundaries (#1105)
- phlo-dlt: break core import cycles and enforce layering (#1096)
- phlo-dlt: bound validation and index reconciliation (#988) (#1107)
- phlo-dlt: remove deprecated Python names and plugin SDK types scheduled for 0.19.0 (#1223)
- phlo-dlt: deepen core and provider modules (round 1) (#1264)
- phlo-dlt: deepen startup, ingestion and result ownership (round 3) (#1266)
- phlo-dlt: deepen evidence, validation and replay ownership (round 4) (#1267)
- phlo-dlt: own maintenance, ingestion and discovery invariants (round 5) (#1268)
- phlo-iceberg: reduce provider package complexity (#1079)
- phlo-iceberg: test then simplify five poorly covered complexity offenders (#1090)
- phlo-iceberg: break core import cycles and enforce layering (#1096)
- phlo-iceberg: bound validation and index reconciliation (#988) (#1107)
- phlo-iceberg: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-iceberg: deepen core and provider modules (round 1) (#1264)
- phlo-kafka: own maintenance, ingestion and discovery invariants (round 5) (#1268)
- phlo-lineage: finish package-owned process settings migration (#1103)
- phlo-lineage: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-mcp: defer command imports and cache plugin discovery (#1081)
- phlo-mcp: finish package-owned process settings migration (#1103)
- phlo-mcp: split all issue 996 large functions into phases (#1106)
- phlo-mcp: remove counted compatibility paths scheduled for 0.19.0 (#1224)
- phlo-minio: parallelise coverage and integration checks (#1147)
- phlo-nessie: reduce provider package complexity (#1079)
- phlo-nessie: test then simplify five poorly covered complexity offenders (#1090)
- phlo-observatory: finish package-owned process settings migration (#1103)
- phlo-observe-plugin: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-openmetadata: reduce provider package complexity (#1079)
- phlo-openmetadata: finish package-owned process settings migration (#1103)
- phlo-openmetadata: break core import cycles and enforce layering (#1096)
- phlo-otel: finish package-owned process settings migration (#1103)
- phlo-otel: parallelise coverage and integration checks (#1147)
- phlo-pandera: reduce complexity in small Python functions (#1057)
- phlo-pandera: test then simplify five poorly covered complexity offenders (#1090)
- phlo-pandera: finish package-owned process settings migration (#1103)
- phlo-pandera: bound validation and index reconciliation (#988) (#1107)
- phlo-pandera: split all issue 996 large functions into phases (#1106)
- phlo-pandera: remove deprecated Python names and plugin SDK types scheduled for 0.19.0 (#1223)
- phlo-pandera: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-pandera: deepen core and provider modules (round 1) (#1264)
- phlo-pandera: deepen evidence, validation and replay ownership (round 4) (#1267)
- phlo-pandera: own maintenance, ingestion and discovery invariants (round 5) (#1268)
- phlo-pandera: deepen maintenance dispatch and schema provenance (round 6) (#1269)
- phlo-polaris: reduce provider package complexity (#1079)
- phlo-polaris: finish package-owned process settings migration (#1103)
- phlo-postgres: deepen maintenance dispatch and schema provenance (round 6) (#1269)
- phlo-sling: finish package-owned process settings migration (#1103)
- phlo-sling: validate typed run evidence and provider boundaries (#1105)
- phlo-sling: break core import cycles and enforce layering (#1096)
- phlo-superset: break core import cycles and enforce layering (#1096)
- phlo-transform: reduce repeated dbt and Dagster orchestration work (#1255)
- phlo-trino: reduce repeated dbt and Dagster orchestration work (#1255)

### Fixed
- phlo: audit frozen Python locks (#969)
- phlo: enable verified release recovery (#972)
- phlo: retry transient PyPI metadata failures (#973)
- phlo: regenerate support docs in release PRs (#974)
- phlo: keep transformer workspace clean (#975)
- phlo: resolve nightly integration test failures (#978)
- phlo: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo: record actor, reason and time on break-glass deny/revoke (#1026)
- phlo: replace forked Loki regex worker with a spawned interpreter (#1028)
- phlo: default Observatory auth on in production-like environments (#1025)
- phlo: enforce scoped authorization on every phlo-api mutation (#1023)
- phlo: bind generated ports to loopback and reject exposed MCP (#1031)
- phlo: redact credentials from logged URLs (#1041)
- phlo: restore release candidate evidence on main (#1043)
- phlo: repair post-merge release checks (#1052)
- phlo: restore schedule and automation host tools (#1054)
- phlo: restore signed review capability lookup (#1060)
- phlo: improve keyboard and screen reader accessibility (#1058)
- phlo: restore clean dependency audits on main (#1063)
- phlo: patch writer sharp vulnerability with scoped override (#1069)
- phlo: restrict image publication to explicit release staging (#1070)
- phlo: reuse authenticated queue validation on main automatically (#1071)
- phlo: publish merge deletes and append atomically (#1073)
- phlo: remove required-reviewer publication gate (#1083)
- phlo: publish images independently of Phlo releases (#1084)
- phlo: define deprecation removal deadlines and count legacy usage (#1082)
- phlo: roll out published images to existing and new lakehouses (#1085)
- phlo: give asset lineage a keyboard-accessible table (#1089)
- phlo: drop unpublished blueprints extra and gate extras on PyPI (#1091)
- phlo: present orchestrator pipelines as jobs (#1099)
- phlo: pin Dockerfile bases and enforce digest updates (#1100)
- phlo: require qualified OIDC publication and signed digests (#1102)
- phlo: share operation controls across replicas (#1108)
- phlo: remove credential defaults and harden runtime access (#1101)
- phlo: qualify remaining acceptance and scoped MCP reads (#1114)
- phlo: apply dependency triage trigger exception inline (#1116)
- phlo: patch MCP and remove host/day qualification gates (#1117)
- phlo: restore merge-triggered publication and repair staging (#1119)
- phlo: make ReleaseX merges publish qualified artifacts (#1121)
- phlo: resolve workflow lint and MCP advisory follow-up (#1136)
- phlo: harden startup and provider reliability (#1140)
- phlo: preserve provider schema and Dagster resource contracts (#1139)
- phlo: bind publication to the selected environment (#1143)
- phlo: patch aiohttp security advisories (#1153)
- phlo: load env files in nightly readiness checks (#1154)
- phlo: close reliability issue evidence gaps (#1156)
- phlo: stabilize upgrade plans and strengthen installed acceptance (#1157)
- phlo: isolate generated credentials and run WAP in its stack (#1158)
- phlo: upgrade certifi to 2026.10.19 (#1166)
- phlo: clear dependency advisories across all consumers (#1172)
- phlo: clear October 2026 advisories in root and observatory locks (#1176)
- phlo: integrate authoring and operational workflows (#1175)
- phlo: select stable releases for container rescans (#1178)
- phlo: publish patched container as 0.17.2 (#1173)
- phlo: refresh vulnerable dependency locks (#1195)
- phlo: resolve source-to-report release dependencies locally (#1201)
- phlo: prevent stale WAP audit approval with candidate-bound checks (#1202)
- phlo: wait for the dependency producer before triage refusal (#1204)
- phlo: publish complete advisory remediation PRs (#1207)
- phlo: upgrade msgpack to 1.2.4 for GHSA-j586-36cw-2gc2 (#1206)
- phlo: upgrade seroval to 1.7.3 for GHSA-9wx9-5pv9 and GHSA-f86p-h4j2 (#1208)
- phlo: advance patched container to immutable 0.17.3 (#1209)
- phlo: verify every first-party image signature before failing the rescan (#1212)
- phlo: wait for the lagging job list before judging full-queue evidence (#1218)
- phlo: journal each exact maintenance plan for the real principal (#1219)
- phlo: bind HTTP maintenance apply to the plan's token and ref (#1220)
- phlo: close SQLite connections in sensors, API and tests (#1225)
- phlo: remove three order- and timing-dependent test flakes (#1234)
- phlo: make the Docker socket path of the socket proxies configurable (#1241)
- phlo: support a TLS-terminating proxy in front of Traefik (#1246)
- phlo: keep client and cookie secrets across regeneration (#1243)
- phlo: log quality-check events through Phlo's structured logger (#1244)
- phlo: install pyiceberg-core for partition transform writes (#1242)
- phlo: skip settings lookups for nested GraphQL fields (#1240)
- phlo: run cron-scheduled assets without starting a sensor by hand (#1239)
- phlo: apply canonical subject role assignments to request principals (#1237)
- phlo: run project-owning containers as container root under rootless Docker (#1245)
- phlo: treat a vanished /proc stat as an exited process (#1248)
- phlo: tag daemon-launched runs with the default environment ref (#1247)
- phlo: make Observatory and API ingress hostnames configurable (#1238)
- phlo: read the job asset inventory through its repository (#1249)
- phlo: patch minimatch and unblock release validation (#1259)
- phlo: apply Debian security updates during image builds (#1263)
- phlo: recover containers after active worker loss (#1262)
- phlo: patch CVE-2026-78661 in image 0.17.4 (#1273)
- phlo: scan only changed first-party images on pull requests (#1274)
- phlo: handle planning errors and preserve retention diagnostics (#1271)
- phlo: keep pre-submission claim refusals retryable (#1272)
- phlo: make publication and orchestration recovery explicit (#1277)
- phlo: upgrade opentelemetry-api to 1.45.2 for GHSA-mf5v-w3w3-f6cg (#1283)
- phlo: preserve data and reconcile access (#1281)
- phlo: correct plugin and observability lifecycles (#1282)
- phlo: resolve WAP sensor registration, MinIO 0.17.4 publication and container waiver policy (#1280)
- phlo-airbyte: remove credential defaults and harden runtime access (#1101)
- phlo-alerting: correct plugin and observability lifecycles (#1282)
- phlo-alloy: remove credential defaults and harden runtime access (#1101)
- phlo-alloy: make the Docker socket path of the socket proxies configurable (#1241)
- phlo-api: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-api: replace forked Loki regex worker with a spawned interpreter (#1028)
- phlo-api: enforce scoped authorization on every phlo-api mutation (#1023)
- phlo-api: bind generated ports to loopback and reject exposed MCP (#1031)
- phlo-api: repair post-merge release checks (#1052)
- phlo-api: roll out published images to existing and new lakehouses (#1085)
- phlo-api: pin Dockerfile bases and enforce digest updates (#1100)
- phlo-api: share operation controls across replicas (#1108)
- phlo-api: remove credential defaults and harden runtime access (#1101)
- phlo-api: qualify remaining acceptance and scoped MCP reads (#1114)
- phlo-api: harden startup and provider reliability (#1140)
- phlo-api: bind publication to the selected environment (#1143)
- phlo-api: close reliability issue evidence gaps (#1156)
- phlo-api: integrate authoring and operational workflows (#1175)
- phlo-api: publish patched container as 0.17.2 (#1173)
- phlo-api: advance patched container to immutable 0.17.3 (#1209)
- phlo-api: journal each exact maintenance plan for the real principal (#1219)
- phlo-api: bind HTTP maintenance apply to the plan's token and ref (#1220)
- phlo-api: close SQLite connections in sensors, API and tests (#1225)
- phlo-api: support a TLS-terminating proxy in front of Traefik (#1246)
- phlo-api: apply canonical subject role assignments to request principals (#1237)
- phlo-api: make Observatory and API ingress hostnames configurable (#1238)
- phlo-api: read the job asset inventory through its repository (#1249)
- phlo-api: apply Debian security updates during image builds (#1263)
- phlo-api: patch CVE-2026-78661 in image 0.17.4 (#1273)
- phlo-api: handle planning errors and preserve retention diagnostics (#1271)
- phlo-api: keep pre-submission claim refusals retryable (#1272)
- phlo-api: make publication and orchestration recovery explicit (#1277)
- phlo-api: resolve WAP sensor registration, MinIO 0.17.4 publication and container waiver policy (#1280)
- phlo-dagster: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-dagster: repair post-merge release checks (#1052)
- phlo-dagster: define deprecation removal deadlines and count legacy usage (#1082)
- phlo-dagster: pin Dockerfile bases and enforce digest updates (#1100)
- phlo-dagster: remove credential defaults and harden runtime access (#1101)
- phlo-dagster: preserve provider schema and Dagster resource contracts (#1139)
- phlo-dagster: bind publication to the selected environment (#1143)
- phlo-dagster: prevent stale WAP audit approval with candidate-bound checks (#1202)
- phlo-dagster: close SQLite connections in sensors, API and tests (#1225)
- phlo-dagster: skip settings lookups for nested GraphQL fields (#1240)
- phlo-dagster: run cron-scheduled assets without starting a sensor by hand (#1239)
- phlo-dagster: run project-owning containers as container root under rootless Docker (#1245)
- phlo-dagster: tag daemon-launched runs with the default environment ref (#1247)
- phlo-dagster: recover containers after active worker loss (#1262)
- phlo-dagster: handle planning errors and preserve retention diagnostics (#1271)
- phlo-dagster: keep pre-submission claim refusals retryable (#1272)
- phlo-dagster: make publication and orchestration recovery explicit (#1277)
- phlo-dagster: resolve WAP sensor registration, MinIO 0.17.4 publication and container waiver policy (#1280)
- phlo-delta: roll out published images to existing and new lakehouses (#1085)
- phlo-delta: publish patched container as 0.17.2 (#1173)
- phlo-delta: advance patched container to immutable 0.17.3 (#1209)
- phlo-delta: patch CVE-2026-78661 in image 0.17.4 (#1273)
- phlo-delta: preserve data and reconcile access (#1281)
- phlo-dlt: publish merge deletes and append atomically (#1073)
- phlo-dlt: preserve provider schema and Dagster resource contracts (#1139)
- phlo-dlt: integrate authoring and operational workflows (#1175)
- phlo-dlt: remove three order- and timing-dependent test flakes (#1234)
- phlo-grafana: remove credential defaults and harden runtime access (#1101)
- phlo-hasura: remove credential defaults and harden runtime access (#1101)
- phlo-iceberg: restore release candidate evidence on main (#1043)
- phlo-iceberg: publish merge deletes and append atomically (#1073)
- phlo-iceberg: make ReleaseX merges publish qualified artifacts (#1121)
- phlo-iceberg: bind publication to the selected environment (#1143)
- phlo-iceberg: install pyiceberg-core for partition transform writes (#1242)
- phlo-lineage: resolve source-to-report release dependencies locally (#1201)
- phlo-lineage: correct plugin and observability lifecycles (#1282)
- phlo-loki: remove credential defaults and harden runtime access (#1101)
- phlo-mcp: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-mcp: bind generated ports to loopback and reject exposed MCP (#1031)
- phlo-mcp: define deprecation removal deadlines and count legacy usage (#1082)
- phlo-mcp: qualify remaining acceptance and scoped MCP reads (#1114)
- phlo-mcp: patch MCP and remove host/day qualification gates (#1117)
- phlo-minio: resolve nightly integration test failures (#978)
- phlo-minio: publish images independently of Phlo releases (#1084)
- phlo-minio: roll out published images to existing and new lakehouses (#1085)
- phlo-minio: remove credential defaults and harden runtime access (#1101)
- phlo-minio: publish patched container as 0.17.2 (#1173)
- phlo-minio: publish complete advisory remediation PRs (#1207)
- phlo-minio: advance patched container to immutable 0.17.3 (#1209)
- phlo-minio: patch CVE-2026-78661 in image 0.17.4 (#1273)
- phlo-minio: preserve data and reconcile access (#1281)
- phlo-nessie: remove credential defaults and harden runtime access (#1101)
- phlo-nessie: bind publication to the selected environment (#1143)
- phlo-oauth2-proxy: keep client and cookie secrets across regeneration (#1243)
- phlo-oauth2-proxy: make Observatory and API ingress hostnames configurable (#1238)
- phlo-observatory: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-observatory: default Observatory auth on in production-like environments (#1025)
- phlo-observatory: improve keyboard and screen reader accessibility (#1058)
- phlo-observatory: give asset lineage a keyboard-accessible table (#1089)
- phlo-observatory: present orchestrator pipelines as jobs (#1099)
- phlo-observatory: pin Dockerfile bases and enforce digest updates (#1100)
- phlo-observatory: stabilize upgrade plans and strengthen installed acceptance (#1157)
- phlo-observatory: clear dependency advisories across all consumers (#1172)
- phlo-observatory: clear October 2026 advisories in root and observatory locks (#1176)
- phlo-observatory: integrate authoring and operational workflows (#1175)
- phlo-observatory: upgrade seroval to 1.7.3 for GHSA-9wx9-5pv9 and GHSA-f86p-h4j2 (#1208)
- phlo-observatory: make Observatory and API ingress hostnames configurable (#1238)
- phlo-observatory: patch minimatch and unblock release validation (#1259)
- phlo-observe-plugin: remove credential defaults and harden runtime access (#1101)
- phlo-openmetadata: remove credential defaults and harden runtime access (#1101)
- phlo-pandera: log quality-check events through Phlo's structured logger (#1244)
- phlo-pgweb: remove credential defaults and harden runtime access (#1101)
- phlo-polaris: remove credential defaults and harden runtime access (#1101)
- phlo-polaris: bind publication to the selected environment (#1143)
- phlo-polaris: make publication and orchestration recovery explicit (#1277)
- phlo-postgres: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-postgres: share operation controls across replicas (#1108)
- phlo-postgres: remove credential defaults and harden runtime access (#1101)
- phlo-postgres: integrate authoring and operational workflows (#1175)
- phlo-postgrest: remove credential defaults and harden runtime access (#1101)
- phlo-postgrest: preserve data and reconcile access (#1281)
- phlo-prometheus: remove credential defaults and harden runtime access (#1101)
- phlo-rustfs: remove credential defaults and harden runtime access (#1101)
- phlo-superset: remove credential defaults and harden runtime access (#1101)
- phlo-traefik: remove credential defaults and harden runtime access (#1101)
- phlo-traefik: make the Docker socket path of the socket proxies configurable (#1241)
- phlo-traefik: support a TLS-terminating proxy in front of Traefik (#1246)
- phlo-transform: integrate authoring and operational workflows (#1175)
- phlo-trino: remove credential defaults and harden runtime access (#1101)
- phlo-trino: harden startup and provider reliability (#1140)
- phlo-trino: bind publication to the selected environment (#1143)
- phlo-trino: integrate authoring and operational workflows (#1175)
- phlo-trino: make publication and orchestration recovery explicit (#1277)

### Contributors
Thanks to our contributors for this release:
- @iamgp (618 commits)

## [phlo 0.18.0 + 38 packages] - 2026-10-16

### Added
- phlo: add phase-1 v1 identity, environments, services and events (#1040)
- phlo: add durable incident management endpoints (#1042)
- phlo: add phase-3 asset overview endpoints (#1044)
- phlo: add phase 4 jobs and runs API (#1045)
- phlo: add phase 5 query workspace (#1046)
- phlo: add phase 6 administration and audit (#1047)
- phlo: add branch workflows for unified API (#1048)
- phlo: finish Observatory cutover and signed staging promotion (#1049)
- phlo: add OIDC authentication with oauth2-proxy (#1050)
- phlo: replace legacy UI in Phlo (#1051)
- phlo: separate merge, maintenance and immutable release contracts (#1068)
- phlo: publish complete local file export sets (#1074)
- phlo: add shared service-file overrides across providers (#1076)
- phlo: enforce explicit write schema policies (#1075)
- phlo: replay-safe immutable history ingestion (#1077)
- phlo: build Phlo-owned images for GHCR publication (#1080)
- phlo: type phlo-api settings and guard direct PHLO_* reads (#1094)
- phlo: complete bounded remaining unified client contracts (#1112)
- phlo: align public vocabulary and enforce service topology (#1104)
- phlo-alerting: replace legacy UI in Phlo (#1051)
- phlo-api: add phase-1 v1 identity, environments, services and events (#1040)
- phlo-api: add durable incident management endpoints (#1042)
- phlo-api: add phase-3 asset overview endpoints (#1044)
- phlo-api: add phase 4 jobs and runs API (#1045)
- phlo-api: add phase 5 query workspace (#1046)
- phlo-api: add phase 6 administration and audit (#1047)
- phlo-api: add branch workflows for unified API (#1048)
- phlo-api: finish Observatory cutover and signed staging promotion (#1049)
- phlo-api: add OIDC authentication with oauth2-proxy (#1050)
- phlo-api: replace legacy UI in Phlo (#1051)
- phlo-api: build Phlo-owned images for GHCR publication (#1080)
- phlo-api: type phlo-api settings and guard direct PHLO_* reads (#1094)
- phlo-api: complete bounded remaining unified client contracts (#1112)
- phlo-api: align public vocabulary and enforce service topology (#1104)
- phlo-dagster: add durable incident management endpoints (#1042)
- phlo-dagster: add phase-3 asset overview endpoints (#1044)
- phlo-dagster: add OIDC authentication with oauth2-proxy (#1050)
- phlo-dagster: replace legacy UI in Phlo (#1051)
- phlo-dagster: add shared service-file overrides across providers (#1076)
- phlo-dbt: replace legacy UI in Phlo (#1051)
- phlo-delta: build Phlo-owned images for GHCR publication (#1080)
- phlo-dlt: replace legacy UI in Phlo (#1051)
- phlo-dlt: enforce explicit write schema policies (#1075)
- phlo-dlt: replay-safe immutable history ingestion (#1077)
- phlo-grafana: separate merge, maintenance and immutable release contracts (#1068)
- phlo-iceberg: replace legacy UI in Phlo (#1051)
- phlo-iceberg: separate merge, maintenance and immutable release contracts (#1068)
- phlo-iceberg: enforce explicit write schema policies (#1075)
- phlo-iceberg: replay-safe immutable history ingestion (#1077)
- phlo-kafka: enforce explicit write schema policies (#1075)
- phlo-minio: build Phlo-owned images for GHCR publication (#1080)
- phlo-nessie: finish Observatory cutover and signed staging promotion (#1049)
- phlo-nessie: replace legacy UI in Phlo (#1051)
- phlo-oauth2-proxy: add OIDC authentication with oauth2-proxy (#1050)
- phlo-observatory: finish Observatory cutover and signed staging promotion (#1049)
- phlo-observatory: replace legacy UI in Phlo (#1051)
- phlo-observatory: complete bounded remaining unified client contracts (#1112)
- phlo-polaris: replace legacy UI in Phlo (#1051)
- phlo-postgres: add phase 6 administration and audit (#1047)
- phlo-trino: add phase-3 asset overview endpoints (#1044)
- phlo-trino: add phase 5 query workspace (#1046)
- phlo-trino: finish Observatory cutover and signed staging promotion (#1049)
- phlo-trino: replace legacy UI in Phlo (#1051)

### Changed
- phlo: remove unmounted Observatory routers and bound Trino queries (#1034)
- phlo: reduce core service and evidence complexity (#1056)
- phlo: reduce complexity in small Python functions (#1057)
- phlo: consolidate validation into four check buckets (#1072)
- phlo: reduce provider package complexity (#1079)
- phlo: defer command imports and cache plugin discovery (#1081)
- phlo: test then simplify five poorly covered complexity offenders (#1090)
- phlo: bring release and validation scripts under complexity 15 (#1092)
- phlo: read staged parquet once for all domain quality checks (#1095)
- phlo: type v1 deployment safety assertions (#1098)
- phlo: finish package-owned process settings migration (#1103)
- phlo: validate typed run evidence and provider boundaries (#1105)
- phlo: break core import cycles and enforce layering (#1096)
- phlo: bound validation and index reconciliation (#988) (#1107)
- phlo: split all issue 996 large functions into phases (#1106)
- phlo-api: remove unmounted Observatory routers and bound Trino queries (#1034)
- phlo-api: reduce complexity in small Python functions (#1057)
- phlo-api: reduce provider package complexity (#1079)
- phlo-api: test then simplify five poorly covered complexity offenders (#1090)
- phlo-api: type v1 deployment safety assertions (#1098)
- phlo-api: finish package-owned process settings migration (#1103)
- phlo-api: validate typed run evidence and provider boundaries (#1105)
- phlo-api: break core import cycles and enforce layering (#1096)
- phlo-api: split all issue 996 large functions into phases (#1106)
- phlo-clickhouse: validate typed run evidence and provider boundaries (#1105)
- phlo-dagster: reduce complexity in small Python functions (#1057)
- phlo-dagster: reduce provider package complexity (#1079)
- phlo-dagster: finish package-owned process settings migration (#1103)
- phlo-dagster: break core import cycles and enforce layering (#1096)
- phlo-dagster: split all issue 996 large functions into phases (#1106)
- phlo-dbt: reduce complexity in small Python functions (#1057)
- phlo-dbt: reduce provider package complexity (#1079)
- phlo-dbt: finish package-owned process settings migration (#1103)
- phlo-dbt: break core import cycles and enforce layering (#1096)
- phlo-delta: test then simplify five poorly covered complexity offenders (#1090)
- phlo-delta: validate typed run evidence and provider boundaries (#1105)
- phlo-dlt: read staged parquet once for all domain quality checks (#1095)
- phlo-dlt: validate typed run evidence and provider boundaries (#1105)
- phlo-dlt: break core import cycles and enforce layering (#1096)
- phlo-dlt: bound validation and index reconciliation (#988) (#1107)
- phlo-iceberg: reduce provider package complexity (#1079)
- phlo-iceberg: test then simplify five poorly covered complexity offenders (#1090)
- phlo-iceberg: break core import cycles and enforce layering (#1096)
- phlo-iceberg: bound validation and index reconciliation (#988) (#1107)
- phlo-lineage: finish package-owned process settings migration (#1103)
- phlo-mcp: defer command imports and cache plugin discovery (#1081)
- phlo-mcp: finish package-owned process settings migration (#1103)
- phlo-mcp: split all issue 996 large functions into phases (#1106)
- phlo-nessie: reduce provider package complexity (#1079)
- phlo-nessie: test then simplify five poorly covered complexity offenders (#1090)
- phlo-observatory: finish package-owned process settings migration (#1103)
- phlo-openmetadata: reduce provider package complexity (#1079)
- phlo-openmetadata: finish package-owned process settings migration (#1103)
- phlo-openmetadata: break core import cycles and enforce layering (#1096)
- phlo-otel: finish package-owned process settings migration (#1103)
- phlo-pandera: reduce complexity in small Python functions (#1057)
- phlo-pandera: test then simplify five poorly covered complexity offenders (#1090)
- phlo-pandera: finish package-owned process settings migration (#1103)
- phlo-pandera: bound validation and index reconciliation (#988) (#1107)
- phlo-pandera: split all issue 996 large functions into phases (#1106)
- phlo-polaris: reduce provider package complexity (#1079)
- phlo-polaris: finish package-owned process settings migration (#1103)
- phlo-sling: finish package-owned process settings migration (#1103)
- phlo-sling: validate typed run evidence and provider boundaries (#1105)
- phlo-sling: break core import cycles and enforce layering (#1096)
- phlo-superset: break core import cycles and enforce layering (#1096)

### Fixed
- phlo: audit frozen Python locks (#969)
- phlo: enable verified release recovery (#972)
- phlo: retry transient PyPI metadata failures (#973)
- phlo: regenerate support docs in release PRs (#974)
- phlo: keep transformer workspace clean (#975)
- phlo: resolve nightly integration test failures (#978)
- phlo: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo: record actor, reason and time on break-glass deny/revoke (#1026)
- phlo: replace forked Loki regex worker with a spawned interpreter (#1028)
- phlo: default Observatory auth on in production-like environments (#1025)
- phlo: enforce scoped authorization on every phlo-api mutation (#1023)
- phlo: bind generated ports to loopback and reject exposed MCP (#1031)
- phlo: redact credentials from logged URLs (#1041)
- phlo: restore release candidate evidence on main (#1043)
- phlo: repair post-merge release checks (#1052)
- phlo: restore schedule and automation host tools (#1054)
- phlo: restore signed review capability lookup (#1060)
- phlo: improve keyboard and screen reader accessibility (#1058)
- phlo: restore clean dependency audits on main (#1063)
- phlo: patch writer sharp vulnerability with scoped override (#1069)
- phlo: restrict image publication to explicit release staging (#1070)
- phlo: reuse authenticated queue validation on main automatically (#1071)
- phlo: publish merge deletes and append atomically (#1073)
- phlo: remove required-reviewer publication gate (#1083)
- phlo: publish images independently of Phlo releases (#1084)
- phlo: define deprecation removal deadlines and count legacy usage (#1082)
- phlo: roll out published images to existing and new lakehouses (#1085)
- phlo: give asset lineage a keyboard-accessible table (#1089)
- phlo: drop unpublished blueprints extra and gate extras on PyPI (#1091)
- phlo: present orchestrator pipelines as jobs (#1099)
- phlo: pin Dockerfile bases and enforce digest updates (#1100)
- phlo: require qualified OIDC publication and signed digests (#1102)
- phlo: share operation controls across replicas (#1108)
- phlo: remove credential defaults and harden runtime access (#1101)
- phlo: qualify remaining acceptance and scoped MCP reads (#1114)
- phlo: apply dependency triage trigger exception inline (#1116)
- phlo: patch MCP and remove host/day qualification gates (#1117)
- phlo: restore merge-triggered publication and repair staging (#1119)
- phlo: make ReleaseX merges publish qualified artifacts (#1121)
- phlo-airbyte: remove credential defaults and harden runtime access (#1101)
- phlo-alloy: remove credential defaults and harden runtime access (#1101)
- phlo-api: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-api: replace forked Loki regex worker with a spawned interpreter (#1028)
- phlo-api: enforce scoped authorization on every phlo-api mutation (#1023)
- phlo-api: bind generated ports to loopback and reject exposed MCP (#1031)
- phlo-api: repair post-merge release checks (#1052)
- phlo-api: roll out published images to existing and new lakehouses (#1085)
- phlo-api: pin Dockerfile bases and enforce digest updates (#1100)
- phlo-api: share operation controls across replicas (#1108)
- phlo-api: remove credential defaults and harden runtime access (#1101)
- phlo-api: qualify remaining acceptance and scoped MCP reads (#1114)
- phlo-dagster: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-dagster: repair post-merge release checks (#1052)
- phlo-dagster: define deprecation removal deadlines and count legacy usage (#1082)
- phlo-dagster: pin Dockerfile bases and enforce digest updates (#1100)
- phlo-dagster: remove credential defaults and harden runtime access (#1101)
- phlo-delta: roll out published images to existing and new lakehouses (#1085)
- phlo-dlt: publish merge deletes and append atomically (#1073)
- phlo-grafana: remove credential defaults and harden runtime access (#1101)
- phlo-hasura: remove credential defaults and harden runtime access (#1101)
- phlo-iceberg: restore release candidate evidence on main (#1043)
- phlo-iceberg: publish merge deletes and append atomically (#1073)
- phlo-loki: remove credential defaults and harden runtime access (#1101)
- phlo-mcp: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-mcp: bind generated ports to loopback and reject exposed MCP (#1031)
- phlo-mcp: define deprecation removal deadlines and count legacy usage (#1082)
- phlo-mcp: qualify remaining acceptance and scoped MCP reads (#1114)
- phlo-mcp: patch MCP and remove host/day qualification gates (#1117)
- phlo-minio: resolve nightly integration test failures (#978)
- phlo-minio: publish images independently of Phlo releases (#1084)
- phlo-minio: roll out published images to existing and new lakehouses (#1085)
- phlo-minio: remove credential defaults and harden runtime access (#1101)
- phlo-nessie: remove credential defaults and harden runtime access (#1101)
- phlo-observatory: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-observatory: default Observatory auth on in production-like environments (#1025)
- phlo-observatory: improve keyboard and screen reader accessibility (#1058)
- phlo-observatory: give asset lineage a keyboard-accessible table (#1089)
- phlo-observatory: present orchestrator pipelines as jobs (#1099)
- phlo-observatory: pin Dockerfile bases and enforce digest updates (#1100)
- phlo-observe-plugin: remove credential defaults and harden runtime access (#1101)
- phlo-openmetadata: remove credential defaults and harden runtime access (#1101)
- phlo-pgweb: remove credential defaults and harden runtime access (#1101)
- phlo-polaris: remove credential defaults and harden runtime access (#1101)
- phlo-postgres: report route failures as typed HTTP errors, not 200 error dicts (#1024)
- phlo-postgres: share operation controls across replicas (#1108)
- phlo-postgres: remove credential defaults and harden runtime access (#1101)
- phlo-postgrest: remove credential defaults and harden runtime access (#1101)
- phlo-prometheus: remove credential defaults and harden runtime access (#1101)
- phlo-rustfs: remove credential defaults and harden runtime access (#1101)
- phlo-superset: remove credential defaults and harden runtime access (#1101)
- phlo-traefik: remove credential defaults and harden runtime access (#1101)
- phlo-trino: remove credential defaults and harden runtime access (#1101)

### Contributors
Thanks to our contributors for this release:
- @iamgp (295 commits)

### Added
- phlo: use upstream Prometheus and Trino (#687)
- phlo: cede vendor images upstream (#688)
- phlo: harden container image governance (#689)
- phlo: automate upstream image governance (#690)
- phlo: compare Renovate image candidates (#691)
- phlo: link exact durable run reports from Runs (#700)
- phlo: add offline support status (#703)
- phlo: bulk load publishing readiness (#704)
- phlo: route CLI through neutral provider contracts (#709)
- phlo: add Eve-based Phlo agent (#716)
- phlo: triage newly opened issues (#728)
- phlo: adopt transactional workspace preparation (#732)
- phlo: discover provider project templates (#739)
- phlo: lifecycle-manage paged run evidence (#740)
- phlo: ingestion guardrails and ergonomics from examples suite (#767)
- phlo: auto-connection targets for ClickHouse and Delta (#781)
- phlo: warn-severity check failures never block WAP promotion (#782)
- phlo: ship optional Delta Lake catalog for the dev stack (#783)
- phlo: derive arrow schemas and respect table namespaces (#786)
- phlo: add production lakehouse examples (#763)
- phlo: multi-project dbt federation with namespaced asset keys (#794)
- phlo: cross-provider validation of external asset references (#796)
- phlo: production readiness preflight and secure secret files (#810)
- phlo: scoped workload identities for API/Dagster control plane (#813)
- phlo: enforce distinct provider workload identity references (#814)
- phlo: compose provider-owned backend readiness evidence (#816)
- phlo: single severity/blocking contract (#817)
- phlo: route promotion blocking through the single severity contract (#818)
- phlo: compose deterministic run-evidence profiles (#819)
- phlo: register the blessed provider contributions (#820)
- phlo: expose guarded plan-first maintenance operations (#822)
- phlo: create verified backup sets (#823)
- phlo: restore verified sets to explicit targets (#825)
- phlo: prove supported deployment upgrade (Plan 013) (#826)
- phlo: Dataset API discovery with cursor-correct filters and facets (#886)
- phlo: package the Retail Files blueprint as phlo-retail-files (#851) (#907)
- phlo: stabilize guarded retry/cancel run-action contract (#845) (#887)
- phlo: URL-backed Dataset discovery with cursor paging (ref #840) (#891)
- phlo: guarded continuity action API (#848) (#888)
- phlo: guarded retry/cancel controls on Pipelines (#846) (#894)
- phlo: verify pipeline actions against durable evidence (#847) (#897)
- phlo: approved deprecation pass (#860) (#899)
- phlo: artifact-bound candidate mode for the release golden path (#834) (#890)
- phlo: continuity actions with plan-first guarded apply (#849) (#898)
- phlo: cut CLI, Governance, and Observatory over to the canonical Dataset authority (#843) (#900)
- phlo: gate promotion on repeated ADR-0050 evidence and explicit authorization (#835) (#901)
- phlo: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo: unify human and agent command contracts (#919)
- phlo: share lakehouse configuration with private overrides and secrets (#923)
- phlo: converge canonical RBAC onto postgres, minio, and nessie (#938)
- phlo: add candidate qualification status report, share golden-path harness (#939)
- phlo: share plan-token-journal contract with scheduled ops (#940)
- phlo: live security + journaled-maintenance evidence lane (#943)
- phlo: human-readable pretty drain over canonical events (#948)
- phlo: route maintenance findings with Jev (#952)
- phlo: move GitHub review automation to orbs (#956)
- phlo: replace Eve and Vercel with Amp automation (#964)
- phlo: build Phlo observability on phlo-observe (#962)
- phlo-airbyte: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-airbyte: build Phlo observability on phlo-observe (#962)
- phlo-alerting: build Phlo observability on phlo-observe (#962)
- phlo-alloy: cede vendor images upstream (#688)
- phlo-alloy: build Phlo observability on phlo-observe (#962)
- phlo-api: link exact durable run reports from Runs (#700)
- phlo-api: bulk load publishing readiness (#704)
- phlo-api: lifecycle-manage paged run evidence (#740)
- phlo-api: scoped workload identities for API/Dagster control plane (#813)
- phlo-api: Dataset API discovery with cursor-correct filters and facets (#886)
- phlo-api: stabilize guarded retry/cancel run-action contract (#845) (#887)
- phlo-api: guarded continuity action API (#848) (#888)
- phlo-api: cut CLI, Governance, and Observatory over to the canonical Dataset authority (#843) (#900)
- phlo-api: unify human and agent command contracts (#919)
- phlo-api: converge canonical RBAC onto postgres, minio, and nessie (#938)
- phlo-api: build Phlo observability on phlo-observe (#962)
- phlo-clickhouse: harden container image governance (#689)
- phlo-clickhouse: derive arrow schemas and respect table namespaces (#786)
- phlo-clickhouse: build Phlo observability on phlo-observe (#962)
- phlo-clickstack: cede vendor images upstream (#688)
- phlo-clickstack: build Phlo observability on phlo-observe (#962)
- phlo-core-plugins: build Phlo observability on phlo-observe (#962)
- phlo-dagster: harden container image governance (#689)
- phlo-dagster: ingestion guardrails and ergonomics from examples suite (#767)
- phlo-dagster: warn-severity check failures never block WAP promotion (#782)
- phlo-dagster: cross-provider validation of external asset references (#796)
- phlo-dagster: scoped workload identities for API/Dagster control plane (#813)
- phlo-dagster: route promotion blocking through the single severity contract (#818)
- phlo-dagster: compose deterministic run-evidence profiles (#819)
- phlo-dagster: register the blessed provider contributions (#820)
- phlo-dagster: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-dagster: unify human and agent command contracts (#919)
- phlo-dagster: share plan-token-journal contract with scheduled ops (#940)
- phlo-dagster: human-readable pretty drain over canonical events (#948)
- phlo-dagster: build Phlo observability on phlo-observe (#962)
- phlo-dbt: discover provider project templates (#739)
- phlo-dbt: multi-project dbt federation with namespaced asset keys (#794)
- phlo-dbt: cross-provider validation of external asset references (#796)
- phlo-dbt: register the blessed provider contributions (#820)
- phlo-dbt: approved deprecation pass (#860) (#899)
- phlo-dbt: build Phlo observability on phlo-observe (#962)
- phlo-delta: build Phlo observability on phlo-observe (#962)
- phlo-dlt: route CLI through neutral provider contracts (#709)
- phlo-dlt: discover provider project templates (#739)
- phlo-dlt: ingestion guardrails and ergonomics from examples suite (#767)
- phlo-dlt: warn-severity check failures never block WAP promotion (#782)
- phlo-dlt: register the blessed provider contributions (#820)
- phlo-dlt: approved deprecation pass (#860) (#899)
- phlo-dlt: build Phlo observability on phlo-observe (#962)
- phlo-grafana: cede vendor images upstream (#688)
- phlo-grafana: build Phlo observability on phlo-observe (#962)
- phlo-hasura: harden container image governance (#689)
- phlo-hasura: share lakehouse configuration with private overrides and secrets (#923)
- phlo-hasura: build Phlo observability on phlo-observe (#962)
- phlo-iceberg: register the blessed provider contributions (#820)
- phlo-iceberg: create verified backup sets (#823)
- phlo-iceberg: restore verified sets to explicit targets (#825)
- phlo-iceberg: prove supported deployment upgrade (Plan 013) (#826)
- phlo-iceberg: build Phlo observability on phlo-observe (#962)
- phlo-kafka: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-kafka: build Phlo observability on phlo-observe (#962)
- phlo-lineage: build Phlo observability on phlo-observe (#962)
- phlo-loki: cede vendor images upstream (#688)
- phlo-loki: build Phlo observability on phlo-observe (#962)
- phlo-mcp: discover provider project templates (#739)
- phlo-mcp: build Phlo observability on phlo-observe (#962)
- phlo-minio: cede vendor images upstream (#688)
- phlo-minio: compose provider-owned backend readiness evidence (#816)
- phlo-minio: create verified backup sets (#823)
- phlo-minio: restore verified sets to explicit targets (#825)
- phlo-minio: prove supported deployment upgrade (Plan 013) (#826)
- phlo-minio: converge canonical RBAC onto postgres, minio, and nessie (#938)
- phlo-minio: live security + journaled-maintenance evidence lane (#943)
- phlo-minio: build Phlo observability on phlo-observe (#962)
- phlo-nessie: cede vendor images upstream (#688)
- phlo-nessie: compose provider-owned backend readiness evidence (#816)
- phlo-nessie: register the blessed provider contributions (#820)
- phlo-nessie: create verified backup sets (#823)
- phlo-nessie: restore verified sets to explicit targets (#825)
- phlo-nessie: prove supported deployment upgrade (Plan 013) (#826)
- phlo-nessie: converge canonical RBAC onto postgres, minio, and nessie (#938)
- phlo-nessie: live security + journaled-maintenance evidence lane (#943)
- phlo-nessie: build Phlo observability on phlo-observe (#962)
- phlo-oauth2-proxy: cede vendor images upstream (#688)
- phlo-oauth2-proxy: build Phlo observability on phlo-observe (#962)
- phlo-observatory: link exact durable run reports from Runs (#700)
- phlo-observatory: bulk load publishing readiness (#704)
- phlo-observatory: production readiness preflight and secure secret files (#810)
- phlo-observatory: URL-backed Dataset discovery with cursor paging (ref #840) (#891)
- phlo-observatory: guarded retry/cancel controls on Pipelines (#846) (#894)
- phlo-observatory: verify pipeline actions against durable evidence (#847) (#897)
- phlo-observatory: continuity actions with plan-first guarded apply (#849) (#898)
- phlo-observatory: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-observatory: share lakehouse configuration with private overrides and secrets (#923)
- phlo-observatory: build Phlo observability on phlo-observe (#962)
- phlo-observatory-example: approved deprecation pass (#860) (#899)
- phlo-observatory-example: build Phlo observability on phlo-observe (#962)
- phlo-observe-plugin: human-readable pretty drain over canonical events (#948)
- phlo-observe-plugin: build Phlo observability on phlo-observe (#962)
- phlo-openmetadata: cede vendor images upstream (#688)
- phlo-openmetadata: build Phlo observability on phlo-observe (#962)
- phlo-otel: build Phlo observability on phlo-observe (#962)
- phlo-pandera: route CLI through neutral provider contracts (#709)
- phlo-pandera: register the blessed provider contributions (#820)
- phlo-pandera: build Phlo observability on phlo-observe (#962)
- phlo-pgweb: cede vendor images upstream (#688)
- phlo-pgweb: build Phlo observability on phlo-observe (#962)
- phlo-polaris: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-polaris: build Phlo observability on phlo-observe (#962)
- phlo-postgres: cede vendor images upstream (#688)
- phlo-postgres: harden container image governance (#689)
- phlo-postgres: compose provider-owned backend readiness evidence (#816)
- phlo-postgres: create verified backup sets (#823)
- phlo-postgres: restore verified sets to explicit targets (#825)
- phlo-postgres: prove supported deployment upgrade (Plan 013) (#826)
- phlo-postgres: cut CLI, Governance, and Observatory over to the canonical Dataset authority (#843) (#900)
- phlo-postgres: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-postgres: converge canonical RBAC onto postgres, minio, and nessie (#938)
- phlo-postgres: live security + journaled-maintenance evidence lane (#943)
- phlo-postgres: build Phlo observability on phlo-observe (#962)
- phlo-postgrest: cede vendor images upstream (#688)
- phlo-postgrest: build Phlo observability on phlo-observe (#962)
- phlo-prometheus: use upstream Prometheus and Trino (#687)
- phlo-prometheus: build Phlo observability on phlo-observe (#962)
- phlo-rustfs: harden container image governance (#689)
- phlo-rustfs: build Phlo observability on phlo-observe (#962)
- phlo-sling: discover provider project templates (#739)
- phlo-sling: auto-connection targets for ClickHouse and Delta (#781)
- phlo-sling: build Phlo observability on phlo-observe (#962)
- phlo-superset: cede vendor images upstream (#688)
- phlo-superset: build Phlo observability on phlo-observe (#962)
- phlo-testing: share lakehouse configuration with private overrides and secrets (#923)
- phlo-testing: build Phlo observability on phlo-observe (#962)
- phlo-traefik: harden container image governance (#689)
- phlo-traefik: build Phlo observability on phlo-observe (#962)
- phlo-trino: use upstream Prometheus and Trino (#687)
- phlo-trino: ship optional Delta Lake catalog for the dev stack (#783)
- phlo-trino: compose provider-owned backend readiness evidence (#816)
- phlo-trino: converge canonical RBAC onto postgres, minio, and nessie (#938)
- phlo-trino: build Phlo observability on phlo-observe (#962)

### Changed
- phlo: extract package install route (#707)
- phlo: Route bounded table previews through QueryEngine (#738)
- phlo: resolve provider connections through a neutral capability seam (#815)
- phlo: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-alloy: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-api: extract package install route (#707)
- phlo-api: Route bounded table previews through QueryEngine (#738)
- phlo-api: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-api: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-clickhouse: resolve provider connections through a neutral capability seam (#815)
- phlo-clickhouse: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-core-plugins: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-dagster: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-dagster: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-dbt: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-delta: resolve provider connections through a neutral capability seam (#815)
- phlo-dlt: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-grafana: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-iceberg: resolve provider connections through a neutral capability seam (#815)
- phlo-iceberg: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-mcp: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-minio: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-nessie: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-observatory: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-observatory-example: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-observe-plugin: canonical events, observer service, opt-in plugin + review fixes (#947)
- phlo-pandera: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-pgweb: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-postgres: resolve provider connections through a neutral capability seam (#815)
- phlo-postgres: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-prometheus: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-rustfs: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-sling: resolve provider connections through a neutral capability seam (#815)
- phlo-sling: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-testing: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-trino: Route bounded table previews through QueryEngine (#738)
- phlo-trino: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-trino: canonical events, observer service, opt-in plugin + review fixes (#947)

### Fixed
- phlo: reject request-controlled Loki upstream URLs (#646)
- phlo: fetch history for generated image change detection (#656)
- phlo: remediate all Python type diagnostics (#665)
- phlo: isolate DLT staging and Dagster materialization (#668)
- phlo: prevent quoted-empty MinIO OIDC configuration (#675)
- phlo: custom image runtime and release artifacts (#676)
- phlo: generated image scan report persistence (#677)
- phlo: scan generated images by architecture (#678)
- phlo: install uv before generated image scans (#679)
- phlo: remove Dagster Cargo build cache (#680)
- phlo: mount release state directories writable (#681)
- phlo: harden custom image release validation (#683)
- phlo: pin fixed xtext dependency (#684)
- phlo: resolve generated image build and scan failures
- phlo: correct xtext module path
- phlo: claim mutation idempotency keys before provider execution (#693)
- phlo: correlate WAP cleanup through logical run tags (#694)
- phlo: make settings durable and fail closed (#695)
- phlo: reconcile v1 support claims with committed evidence (#696)
- phlo: authenticate evidence-pack integrity with HMAC-SHA256 (#697)
- phlo: resolve table relations once per preview (#698)
- phlo: bound Loki regex filtering (#701)
- phlo: serialize audit rotation and mutation outcomes (#705)
- phlo: make durable JSON stores transactional (#706)
- phlo: bound observatory log tail reads (#708)
- phlo: stabilize Dagster runtime bootstrap (#713)
- phlo: isolate Dagster runtime filesystem ownership (#714)
- phlo: align release golden path with WAP policy (#715)
- phlo: enforce provider core compatibility epochs (#712)
- phlo: tighten issue triage comments (#730)
- phlo: unresolved idempotency claim expiry (#733)
- phlo: restore release-blocking dependency gate (#734)
- phlo: make WAP promotion recovery retry-safe (#736)
- phlo: add explicit run-evidence migrations (#737)
- phlo: fail closed on release identity (#742)
- phlo: synchronize provider version constants (#744)
- phlo: derive image test versions from support BOM (#745)
- phlo: sync packaged support manifest (#746)
- phlo: pass wheelhouse to generated image builds (#747)
- phlo: restrict tag trigger to generated releases (#749)
- phlo: compare sdist payloads canonically (#750)
- phlo: recognize ingest dlt workflows (#752)
- phlo: install pinned Alpine C++ compiler (#753)
- phlo: default generated Dagster selectors (#754)
- phlo: add launch run correlation tags (#755)
- phlo: resolve consumer Git dependencies (#756)
- phlo: complete WAP backfill lifecycles (#757)
- phlo: provision WAP query catalogs (#759)
- phlo: emit WAP quality check evidence (#760)
- phlo: preserve build results before docs (#761)
- phlo: terminalize failed Dagster runs (#762)
- phlo: preserve launch hashes across promotion retries (#764)
- phlo: run runtime image on glibc so sling binaries execute (#766)
- phlo: persist vacuous-pass WAP evidence for check-free runs (#769)
- phlo: engine-aware dbt profiles and foreign-engine preservation (#780)
- phlo: keep WARN-only check failures non-blocking end to end (#785)
- phlo: register PHLO_DELTA with sling's native file type (#784)
- phlo: normalize Dagster severity enums before warn comparison (#787)
- phlo: stop DBT_PROJECT_DIR from leaking into dbt parse (#788)
- phlo: resolve PHLO_DELTA to an s3 connection for s3 warehouses (#789)
- phlo: honor deduplication_method in merge paths (#791)
- phlo: repair main release and image publish pipelines (#792)
- phlo: authorize regulated schema and contract mutations (#797)
- phlo: surface workflow discovery failures (#798)
- phlo: validate domain quality before merge (#799)
- phlo: wait for Compose service readiness (#800)
- phlo: propagate native startup failures (#802)
- phlo: recover interrupted native starts (#803)
- phlo: synchronize the canonical inventory (#806)
- phlo: close PostgreSQL connections on failure (#808)
- phlo: initialize each database independently (#809)
- phlo: fail closed on production HTTP routes (#811)
- phlo: propagate authenticated mutations safely (#812)
- phlo: harden PR-stack review findings #810-#826 (#827)
- phlo: serialize durable claims and secure production Dagster (#828)
- phlo: build generated Dagster images from the project uv.lock (#821) (#884)
- phlo: update blueprint pins with release versions
- phlo: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo: accept successful one-shot setup services during readiness (#917)
- phlo: parse services list JSON envelope (#921)
- phlo: preserve failed publications and correlate run evidence (#920)
- phlo: support Windows and native startup (#922)
- phlo: Remove Compose version probe (#926)
- phlo: Windows import failure in journal_store (cross-platform file lock) (#929)
- phlo: ship dagster-postgres in lock-aware Dagster image builds (#931)
- phlo: seed repo root on sys.path for spawned journal children (#932)
- phlo: wait for GraphQL HTTP before WAP launches (#933)
- phlo: init render rollback and CI validation for stacked PRs (#937)
- phlo: pull minio images from quay.io after docker hub removal (#941)
- phlo: pre-create the nessie bind-mount source before start (#944)
- phlo: clear Python security audit (#951)
- phlo: parent reviews under automation host (#965)
- phlo: stop pinning distro packages in service images (#966)
- phlo: keep generated versions consistent (#967)
- phlo-airbyte: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-alerting: remediate all Python type diagnostics (#665)
- phlo-alerting: enforce provider core compatibility epochs (#712)
- phlo-alerting: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-alloy: harden custom image release validation (#683)
- phlo-alloy: resolve generated image build and scan failures
- phlo-alloy: enforce provider core compatibility epochs (#712)
- phlo-alloy: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-api: reject request-controlled Loki upstream URLs (#646)
- phlo-api: remediate all Python type diagnostics (#665)
- phlo-api: custom image runtime and release artifacts (#676)
- phlo-api: mount release state directories writable (#681)
- phlo-api: harden custom image release validation (#683)
- phlo-api: claim mutation idempotency keys before provider execution (#693)
- phlo-api: make settings durable and fail closed (#695)
- phlo-api: resolve table relations once per preview (#698)
- phlo-api: bound Loki regex filtering (#701)
- phlo-api: serialize audit rotation and mutation outcomes (#705)
- phlo-api: make durable JSON stores transactional (#706)
- phlo-api: bound observatory log tail reads (#708)
- phlo-api: enforce provider core compatibility epochs (#712)
- phlo-api: unresolved idempotency claim expiry (#733)
- phlo-api: resolve consumer Git dependencies (#756)
- phlo-api: terminalize failed Dagster runs (#762)
- phlo-api: repair main release and image publish pipelines (#792)
- phlo-api: synchronize the canonical inventory (#806)
- phlo-api: fail closed on production HTTP routes (#811)
- phlo-api: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-api: clear Python security audit (#951)
- phlo-api: stop pinning distro packages in service images (#966)
- phlo-clickhouse: remediate all Python type diagnostics (#665)
- phlo-clickhouse: enforce provider core compatibility epochs (#712)
- phlo-clickhouse: synchronize provider version constants (#744)
- phlo-clickhouse: honor deduplication_method in merge paths (#791)
- phlo-clickhouse: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-clickstack: remediate all Python type diagnostics (#665)
- phlo-clickstack: enforce provider core compatibility epochs (#712)
- phlo-clickstack: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-core-plugins: remediate all Python type diagnostics (#665)
- phlo-core-plugins: enforce provider core compatibility epochs (#712)
- phlo-core-plugins: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-dagster: remediate all Python type diagnostics (#665)
- phlo-dagster: isolate DLT staging and Dagster materialization (#668)
- phlo-dagster: custom image runtime and release artifacts (#676)
- phlo-dagster: remove Dagster Cargo build cache (#680)
- phlo-dagster: harden custom image release validation (#683)
- phlo-dagster: correlate WAP cleanup through logical run tags (#694)
- phlo-dagster: stabilize Dagster runtime bootstrap (#713)
- phlo-dagster: isolate Dagster runtime filesystem ownership (#714)
- phlo-dagster: enforce provider core compatibility epochs (#712)
- phlo-dagster: make WAP promotion recovery retry-safe (#736)
- phlo-dagster: add explicit run-evidence migrations (#737)
- phlo-dagster: install pinned Alpine C++ compiler (#753)
- phlo-dagster: default generated Dagster selectors (#754)
- phlo-dagster: add launch run correlation tags (#755)
- phlo-dagster: resolve consumer Git dependencies (#756)
- phlo-dagster: complete WAP backfill lifecycles (#757)
- phlo-dagster: terminalize failed Dagster runs (#762)
- phlo-dagster: preserve launch hashes across promotion retries (#764)
- phlo-dagster: run runtime image on glibc so sling binaries execute (#766)
- phlo-dagster: persist vacuous-pass WAP evidence for check-free runs (#769)
- phlo-dagster: keep WARN-only check failures non-blocking end to end (#785)
- phlo-dagster: normalize Dagster severity enums before warn comparison (#787)
- phlo-dagster: repair main release and image publish pipelines (#792)
- phlo-dagster: surface workflow discovery failures (#798)
- phlo-dagster: harden PR-stack review findings #810-#826 (#827)
- phlo-dagster: serialize durable claims and secure production Dagster (#828)
- phlo-dagster: build generated Dagster images from the project uv.lock (#821) (#884)
- phlo-dagster: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-dagster: preserve failed publications and correlate run evidence (#920)
- phlo-dagster: ship dagster-postgres in lock-aware Dagster image builds (#931)
- phlo-dagster: wait for GraphQL HTTP before WAP launches (#933)
- phlo-dagster: pull minio images from quay.io after docker hub removal (#941)
- phlo-dagster: stop pinning distro packages in service images (#966)
- phlo-dbt: remediate all Python type diagnostics (#665)
- phlo-dbt: enforce provider core compatibility epochs (#712)
- phlo-dbt: provision WAP query catalogs (#759)
- phlo-dbt: emit WAP quality check evidence (#760)
- phlo-dbt: preserve build results before docs (#761)
- phlo-dbt: engine-aware dbt profiles and foreign-engine preservation (#780)
- phlo-dbt: stop DBT_PROJECT_DIR from leaking into dbt parse (#788)
- phlo-dbt: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-delta: enforce provider core compatibility epochs (#712)
- phlo-delta: honor deduplication_method in merge paths (#791)
- phlo-delta: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-delta: pull minio images from quay.io after docker hub removal (#941)
- phlo-dlt: remediate all Python type diagnostics (#665)
- phlo-dlt: isolate DLT staging and Dagster materialization (#668)
- phlo-dlt: enforce provider core compatibility epochs (#712)
- phlo-dlt: honor deduplication_method in merge paths (#791)
- phlo-dlt: validate domain quality before merge (#799)
- phlo-dlt: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-dlt: preserve failed publications and correlate run evidence (#920)
- phlo-dlt: support Windows and native startup (#922)
- phlo-grafana: enforce provider core compatibility epochs (#712)
- phlo-grafana: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-hasura: remediate all Python type diagnostics (#665)
- phlo-hasura: enforce provider core compatibility epochs (#712)
- phlo-hasura: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-iceberg: remediate all Python type diagnostics (#665)
- phlo-iceberg: enforce provider core compatibility epochs (#712)
- phlo-iceberg: persist vacuous-pass WAP evidence for check-free runs (#769)
- phlo-iceberg: honor deduplication_method in merge paths (#791)
- phlo-iceberg: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-kafka: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-lineage: remediate all Python type diagnostics (#665)
- phlo-lineage: enforce provider core compatibility epochs (#712)
- phlo-lineage: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-loki: harden custom image release validation (#683)
- phlo-loki: resolve generated image build and scan failures
- phlo-loki: enforce provider core compatibility epochs (#712)
- phlo-loki: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-mcp: remediate all Python type diagnostics (#665)
- phlo-mcp: enforce provider core compatibility epochs (#712)
- phlo-mcp: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-minio: remediate all Python type diagnostics (#665)
- phlo-minio: enforce provider core compatibility epochs (#712)
- phlo-minio: synchronize provider version constants (#744)
- phlo-minio: authorize regulated schema and contract mutations (#797)
- phlo-minio: harden PR-stack review findings #810-#826 (#827)
- phlo-minio: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-nessie: remediate all Python type diagnostics (#665)
- phlo-nessie: enforce provider core compatibility epochs (#712)
- phlo-nessie: synchronize provider version constants (#744)
- phlo-nessie: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-nessie: preserve failed publications and correlate run evidence (#920)
- phlo-oauth2-proxy: harden custom image release validation (#683)
- phlo-oauth2-proxy: pin fixed xtext dependency (#684)
- phlo-oauth2-proxy: correct xtext module path
- phlo-oauth2-proxy: enforce provider core compatibility epochs (#712)
- phlo-oauth2-proxy: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-observatory: isolate DLT staging and Dagster materialization (#668)
- phlo-observatory: make settings durable and fail closed (#695)
- phlo-observatory: reconcile v1 support claims with committed evidence (#696)
- phlo-observatory: enforce provider core compatibility epochs (#712)
- phlo-observatory: restore release-blocking dependency gate (#734)
- phlo-observatory: repair main release and image publish pipelines (#792)
- phlo-observatory: propagate authenticated mutations safely (#812)
- phlo-observatory: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-observatory: stop pinning distro packages in service images (#966)
- phlo-observatory-example: enforce provider core compatibility epochs (#712)
- phlo-observatory-example: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-openmetadata: remediate all Python type diagnostics (#665)
- phlo-openmetadata: enforce provider core compatibility epochs (#712)
- phlo-openmetadata: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-otel: enforce provider core compatibility epochs (#712)
- phlo-otel: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-pandera: remediate all Python type diagnostics (#665)
- phlo-pandera: enforce provider core compatibility epochs (#712)
- phlo-pandera: synchronize provider version constants (#744)
- phlo-pandera: recognize ingest dlt workflows (#752)
- phlo-pandera: authorize regulated schema and contract mutations (#797)
- phlo-pandera: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-pgweb: enforce provider core compatibility epochs (#712)
- phlo-pgweb: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-polaris: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-postgres: remediate all Python type diagnostics (#665)
- phlo-postgres: make settings durable and fail closed (#695)
- phlo-postgres: make durable JSON stores transactional (#706)
- phlo-postgres: enforce provider core compatibility epochs (#712)
- phlo-postgres: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-postgrest: harden custom image release validation (#683)
- phlo-postgrest: enforce provider core compatibility epochs (#712)
- phlo-postgrest: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-prometheus: enforce provider core compatibility epochs (#712)
- phlo-prometheus: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-rustfs: enforce provider core compatibility epochs (#712)
- phlo-rustfs: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-sling: remediate all Python type diagnostics (#665)
- phlo-sling: enforce provider core compatibility epochs (#712)
- phlo-sling: register PHLO_DELTA with sling's native file type (#784)
- phlo-sling: resolve PHLO_DELTA to an s3 connection for s3 warehouses (#789)
- phlo-sling: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-superset: enforce provider core compatibility epochs (#712)
- phlo-superset: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-testing: remediate all Python type diagnostics (#665)
- phlo-testing: enforce provider core compatibility epochs (#712)
- phlo-testing: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-traefik: enforce provider core compatibility epochs (#712)
- phlo-traefik: prepare fresh workspace identities for release 0.15.1 (#914)
- phlo-trino: remediate all Python type diagnostics (#665)
- phlo-trino: enforce provider core compatibility epochs (#712)
- phlo-trino: prepare fresh workspace identities for release 0.15.1 (#914)

### Contributors
Thanks to our contributors for this release:
- @iamgp (830 commits)

## [phlo 0.16.2 + 37 packages] - 2026-09-09

### Fixed
- phlo: Windows import failure in journal_store (cross-platform file lock) (#929)
- phlo: ship dagster-postgres in lock-aware Dagster image builds (#931)
- phlo: seed repo root on sys.path for spawned journal children (#932)
- phlo: wait for GraphQL HTTP before WAP launches (#933)
- phlo: init render rollback and CI validation for stacked PRs (#937)
- phlo-dagster: ship dagster-postgres in lock-aware Dagster image builds (#931)
- phlo-dagster: wait for GraphQL HTTP before WAP launches (#933)

### Contributors
Thanks to our contributors for this release:
- @iamgp (7 commits)

## [phlo 0.16.1 + 37 packages] - 2026-09-09

### Fixed
- phlo: Remove Compose version probe (#926)

### Contributors
Thanks to our contributors for this release:
- @iamgp (1 commit)

## [phlo 0.16.0 + 37 packages] - 2026-09-09

### Added
- phlo: unify human and agent command contracts (#919)
- phlo: share lakehouse configuration with private overrides and secrets (#923)
- phlo-api: unify human and agent command contracts (#919)
- phlo-dagster: unify human and agent command contracts (#919)
- phlo-hasura: share lakehouse configuration with private overrides and secrets (#923)
- phlo-observatory: share lakehouse configuration with private overrides and secrets (#923)
- phlo-testing: share lakehouse configuration with private overrides and secrets (#923)

### Fixed
- phlo: accept successful one-shot setup services during readiness (#917)
- phlo: parse services list JSON envelope (#921)
- phlo: preserve failed publications and correlate run evidence (#920)
- phlo: support Windows and native startup (#922)
- phlo-dagster: preserve failed publications and correlate run evidence (#920)
- phlo-dlt: preserve failed publications and correlate run evidence (#920)
- phlo-dlt: support Windows and native startup (#922)
- phlo-nessie: preserve failed publications and correlate run evidence (#920)

### Contributors
Thanks to our contributors for this release:
- @iamgp (15 commits)

### Fixed

- Advance every published workspace package to a fresh version after the 0.15.0 publication preflight rejected reused 0.14.0 identities.
- Enable dependency-driven release bumps and reject reused workspace versions before merging a release.
- Preserve the existing PyPI artifact hash checks and the v0.15.0 tag.

# Changelog

## [phlo 0.15.0 + 18 packages] - 2026-09-06

### Added
- phlo: ingestion guardrails and ergonomics from examples suite (#767)
- phlo: auto-connection targets for ClickHouse and Delta (#781)
- phlo: warn-severity check failures never block WAP promotion (#782)
- phlo: ship optional Delta Lake catalog for the dev stack (#783)
- phlo: derive arrow schemas and respect table namespaces (#786)
- phlo: add production lakehouse examples (#763)
- phlo: multi-project dbt federation with namespaced asset keys (#794)
- phlo: cross-provider validation of external asset references (#796)
- phlo: production readiness preflight and secure secret files (#810)
- phlo: scoped workload identities for API/Dagster control plane (#813)
- phlo: enforce distinct provider workload identity references (#814)
- phlo: compose provider-owned backend readiness evidence (#816)
- phlo: single severity/blocking contract (#817)
- phlo: route promotion blocking through the single severity contract (#818)
- phlo: compose deterministic run-evidence profiles (#819)
- phlo: register the blessed provider contributions (#820)
- phlo: expose guarded plan-first maintenance operations (#822)
- phlo: create verified backup sets (#823)
- phlo: restore verified sets to explicit targets (#825)
- phlo: prove supported deployment upgrade (Plan 013) (#826)
- phlo: Dataset API discovery with cursor-correct filters and facets (#886)
- phlo: package the Retail Files blueprint as phlo-retail-files (#851) (#907)
- phlo: stabilize guarded retry/cancel run-action contract (#845) (#887)
- phlo: URL-backed Dataset discovery with cursor paging (ref #840) (#891)
- phlo: guarded continuity action API (#848) (#888)
- phlo: guarded retry/cancel controls on Pipelines (#846) (#894)
- phlo: verify pipeline actions against durable evidence (#847) (#897)
- phlo: approved deprecation pass (#860) (#899)
- phlo: artifact-bound candidate mode for the release golden path (#834) (#890)
- phlo: continuity actions with plan-first guarded apply (#849) (#898)
- phlo: cut CLI, Governance, and Observatory over to the canonical Dataset authority (#843) (#900)
- phlo: gate promotion on repeated ADR-0050 evidence and explicit authorization (#835) (#901)
- phlo: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-airbyte: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-api: scoped workload identities for API/Dagster control plane (#813)
- phlo-api: Dataset API discovery with cursor-correct filters and facets (#886)
- phlo-api: stabilize guarded retry/cancel run-action contract (#845) (#887)
- phlo-api: guarded continuity action API (#848) (#888)
- phlo-api: cut CLI, Governance, and Observatory over to the canonical Dataset authority (#843) (#900)
- phlo-clickhouse: derive arrow schemas and respect table namespaces (#786)
- phlo-dagster: ingestion guardrails and ergonomics from examples suite (#767)
- phlo-dagster: warn-severity check failures never block WAP promotion (#782)
- phlo-dagster: cross-provider validation of external asset references (#796)
- phlo-dagster: scoped workload identities for API/Dagster control plane (#813)
- phlo-dagster: route promotion blocking through the single severity contract (#818)
- phlo-dagster: compose deterministic run-evidence profiles (#819)
- phlo-dagster: register the blessed provider contributions (#820)
- phlo-dagster: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-dbt: multi-project dbt federation with namespaced asset keys (#794)
- phlo-dbt: cross-provider validation of external asset references (#796)
- phlo-dbt: register the blessed provider contributions (#820)
- phlo-dbt: approved deprecation pass (#860) (#899)
- phlo-dlt: ingestion guardrails and ergonomics from examples suite (#767)
- phlo-dlt: warn-severity check failures never block WAP promotion (#782)
- phlo-dlt: register the blessed provider contributions (#820)
- phlo-dlt: approved deprecation pass (#860) (#899)
- phlo-iceberg: register the blessed provider contributions (#820)
- phlo-iceberg: create verified backup sets (#823)
- phlo-iceberg: restore verified sets to explicit targets (#825)
- phlo-iceberg: prove supported deployment upgrade (Plan 013) (#826)
- phlo-kafka: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-minio: compose provider-owned backend readiness evidence (#816)
- phlo-minio: create verified backup sets (#823)
- phlo-minio: restore verified sets to explicit targets (#825)
- phlo-minio: prove supported deployment upgrade (Plan 013) (#826)
- phlo-nessie: compose provider-owned backend readiness evidence (#816)
- phlo-nessie: register the blessed provider contributions (#820)
- phlo-nessie: create verified backup sets (#823)
- phlo-nessie: restore verified sets to explicit targets (#825)
- phlo-nessie: prove supported deployment upgrade (Plan 013) (#826)
- phlo-observatory: production readiness preflight and secure secret files (#810)
- phlo-observatory: URL-backed Dataset discovery with cursor paging (ref #840) (#891)
- phlo-observatory: guarded retry/cancel controls on Pipelines (#846) (#894)
- phlo-observatory: verify pipeline actions against durable evidence (#847) (#897)
- phlo-observatory: continuity actions with plan-first guarded apply (#849) (#898)
- phlo-observatory: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-observatory-example: approved deprecation pass (#860) (#899)
- phlo-pandera: register the blessed provider contributions (#820)
- phlo-polaris: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-postgres: compose provider-owned backend readiness evidence (#816)
- phlo-postgres: create verified backup sets (#823)
- phlo-postgres: restore verified sets to explicit targets (#825)
- phlo-postgres: prove supported deployment upgrade (Plan 013) (#826)
- phlo-postgres: cut CLI, Governance, and Observatory over to the canonical Dataset authority (#843) (#900)
- phlo-postgres: add Polaris, Airbyte, and Kafka packages with shared WAP/checkpoint contracts (#903)
- phlo-sling: auto-connection targets for ClickHouse and Delta (#781)
- phlo-trino: ship optional Delta Lake catalog for the dev stack (#783)
- phlo-trino: compose provider-owned backend readiness evidence (#816)

### Changed
- phlo: resolve provider connections through a neutral capability seam (#815)
- phlo: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-api: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-clickhouse: resolve provider connections through a neutral capability seam (#815)
- phlo-clickhouse: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-dagster: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-delta: resolve provider connections through a neutral capability seam (#815)
- phlo-iceberg: resolve provider connections through a neutral capability seam (#815)
- phlo-minio: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-nessie: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-observatory: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-observatory-example: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-pandera: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-postgres: resolve provider connections through a neutral capability seam (#815)
- phlo-postgres: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-sling: resolve provider connections through a neutral capability seam (#815)
- phlo-sling: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)
- phlo-trino: supported-surface narrowing — five slices + version single-sourcing (#859) (#895)

### Fixed
- phlo: pass wheelhouse to generated image builds (#747)
- phlo: restrict tag trigger to generated releases (#749)
- phlo: compare sdist payloads canonically (#750)
- phlo: recognize ingest dlt workflows (#752)
- phlo: install pinned Alpine C++ compiler (#753)
- phlo: default generated Dagster selectors (#754)
- phlo: add launch run correlation tags (#755)
- phlo: resolve consumer Git dependencies (#756)
- phlo: complete WAP backfill lifecycles (#757)
- phlo: provision WAP query catalogs (#759)
- phlo: emit WAP quality check evidence (#760)
- phlo: preserve build results before docs (#761)
- phlo: terminalize failed Dagster runs (#762)
- phlo: preserve launch hashes across promotion retries (#764)
- phlo: run runtime image on glibc so sling binaries execute (#766)
- phlo: persist vacuous-pass WAP evidence for check-free runs (#769)
- phlo: engine-aware dbt profiles and foreign-engine preservation (#780)
- phlo: keep WARN-only check failures non-blocking end to end (#785)
- phlo: register PHLO_DELTA with sling's native file type (#784)
- phlo: normalize Dagster severity enums before warn comparison (#787)
- phlo: stop DBT_PROJECT_DIR from leaking into dbt parse (#788)
- phlo: resolve PHLO_DELTA to an s3 connection for s3 warehouses (#789)
- phlo: honor deduplication_method in merge paths (#791)
- phlo: repair main release and image publish pipelines (#792)
- phlo: authorize regulated schema and contract mutations (#797)
- phlo: surface workflow discovery failures (#798)
- phlo: validate domain quality before merge (#799)
- phlo: wait for Compose service readiness (#800)
- phlo: propagate native startup failures (#802)
- phlo: recover interrupted native starts (#803)
- phlo: synchronize the canonical inventory (#806)
- phlo: close PostgreSQL connections on failure (#808)
- phlo: initialize each database independently (#809)
- phlo: fail closed on production HTTP routes (#811)
- phlo: propagate authenticated mutations safely (#812)
- phlo: harden PR-stack review findings #810-#826 (#827)
- phlo: serialize durable claims and secure production Dagster (#828)
- phlo: build generated Dagster images from the project uv.lock (#821) (#884)
- phlo: update blueprint pins with release versions
- phlo-api: resolve consumer Git dependencies (#756)
- phlo-api: terminalize failed Dagster runs (#762)
- phlo-api: repair main release and image publish pipelines (#792)
- phlo-api: synchronize the canonical inventory (#806)
- phlo-api: fail closed on production HTTP routes (#811)
- phlo-clickhouse: honor deduplication_method in merge paths (#791)
- phlo-dagster: install pinned Alpine C++ compiler (#753)
- phlo-dagster: default generated Dagster selectors (#754)
- phlo-dagster: add launch run correlation tags (#755)
- phlo-dagster: resolve consumer Git dependencies (#756)
- phlo-dagster: complete WAP backfill lifecycles (#757)
- phlo-dagster: terminalize failed Dagster runs (#762)
- phlo-dagster: preserve launch hashes across promotion retries (#764)
- phlo-dagster: run runtime image on glibc so sling binaries execute (#766)
- phlo-dagster: persist vacuous-pass WAP evidence for check-free runs (#769)
- phlo-dagster: keep WARN-only check failures non-blocking end to end (#785)
- phlo-dagster: normalize Dagster severity enums before warn comparison (#787)
- phlo-dagster: repair main release and image publish pipelines (#792)
- phlo-dagster: surface workflow discovery failures (#798)
- phlo-dagster: harden PR-stack review findings #810-#826 (#827)
- phlo-dagster: serialize durable claims and secure production Dagster (#828)
- phlo-dagster: build generated Dagster images from the project uv.lock (#821) (#884)
- phlo-dbt: provision WAP query catalogs (#759)
- phlo-dbt: emit WAP quality check evidence (#760)
- phlo-dbt: preserve build results before docs (#761)
- phlo-dbt: engine-aware dbt profiles and foreign-engine preservation (#780)
- phlo-dbt: stop DBT_PROJECT_DIR from leaking into dbt parse (#788)
- phlo-delta: honor deduplication_method in merge paths (#791)
- phlo-dlt: honor deduplication_method in merge paths (#791)
- phlo-dlt: validate domain quality before merge (#799)
- phlo-iceberg: persist vacuous-pass WAP evidence for check-free runs (#769)
- phlo-iceberg: honor deduplication_method in merge paths (#791)
- phlo-minio: authorize regulated schema and contract mutations (#797)
- phlo-minio: harden PR-stack review findings #810-#826 (#827)
- phlo-observatory: repair main release and image publish pipelines (#792)
- phlo-observatory: propagate authenticated mutations safely (#812)
- phlo-pandera: recognize ingest dlt workflows (#752)
- phlo-pandera: authorize regulated schema and contract mutations (#797)
- phlo-sling: register PHLO_DELTA with sling's native file type (#784)
- phlo-sling: resolve PHLO_DELTA to an s3 connection for s3 warehouses (#789)

### Contributors
Thanks to our contributors for this release:
- @iamgp (233 commits)

## [Unreleased]

### Deprecated
- phlo: deprecate the `phlo_quality` third name for the quality decorator (#837 SP9-DECISION-04): calling through `phlo.quality.phlo_quality` / `phlo.phlo_quality` now emits a `DeprecationWarning` while delegating unchanged to the blessed Pandera decorator; use `phlo.quality.pandera` and migrate with `phlo migrate decorators-2026-05` (#860)
- phlo: deprecate the operations adapter quartet (#837 row 10 / S-10): instantiating `SyncToAsyncIngesterAdapter`, `AsyncToSyncIngesterAdapter`, `SyncToAsyncTransformerAdapter`, or `AsyncToSyncTransformerAdapter` now emits a `DeprecationWarning`; implement the target contract directly — no shim will be provided, removal after the deprecation cycle (#860)
- phlo: deprecate the legacy `transformation` plugin SDK family (#837 SP9-DECISION-01, row 7): subclassing `TransformationPlugin` now emits a `DeprecationWarning`; build asset-provider plugins for new integrations. The family stays discoverable, scaffoldable, and importable as community tier (`legacy_verified`) (#860)
- phlo: deprecate the dormant flow/transform authoring decorators (#837 rows 1–4): `@phlo.backfill` (B-30), `@phlo.schedule` (B-31), and `@phlo.transform.sql` (B-34) now emit a `DeprecationWarning` at decoration time and will be removed in an upcoming release; the execution implication taught for `@phlo.publish`/`@phlo.observe`/`@phlo.contract`/`@phlo.access` is deprecated — the governance-metadata path stays supported, and orchestration requires explicit asset/provider definitions (#860)
- phlo: deprecate the `phlo.ingestion` compatibility alias (B-37, #837 row 6): calls through `phlo.ingestion(...)`, `phlo.phlo_ingestion(...)`, and `phlo.ingestion.get_ingestion_assets()` now emit a `DeprecationWarning`; migrate with `phlo migrate decorators-2026-05` (#860)

## [phlo 0.14.0 + 34 packages] - 2026-08-21

### Added
- phlo: use upstream Prometheus and Trino (#687)
- phlo: cede vendor images upstream (#688)
- phlo: harden container image governance (#689)
- phlo: automate upstream image governance (#690)
- phlo: compare Renovate image candidates (#691)
- phlo: link exact durable run reports from Runs (#700)
- phlo: add offline support status (#703)
- phlo: bulk load publishing readiness (#704)
- phlo: route CLI through neutral provider contracts (#709)
- phlo: add Eve-based Phlo agent (#716)
- phlo: triage newly opened issues (#728)
- phlo: adopt transactional workspace preparation (#732)
- phlo: discover provider project templates (#739)
- phlo: lifecycle-manage paged run evidence (#740)
- phlo-alloy: cede vendor images upstream (#688)
- phlo-api: link exact durable run reports from Runs (#700)
- phlo-api: bulk load publishing readiness (#704)
- phlo-api: lifecycle-manage paged run evidence (#740)
- phlo-clickhouse: harden container image governance (#689)
- phlo-clickstack: cede vendor images upstream (#688)
- phlo-dagster: harden container image governance (#689)
- phlo-dbt: discover provider project templates (#739)
- phlo-dlt: route CLI through neutral provider contracts (#709)
- phlo-dlt: discover provider project templates (#739)
- phlo-grafana: cede vendor images upstream (#688)
- phlo-hasura: harden container image governance (#689)
- phlo-loki: cede vendor images upstream (#688)
- phlo-mcp: discover provider project templates (#739)
- phlo-minio: cede vendor images upstream (#688)
- phlo-nessie: cede vendor images upstream (#688)
- phlo-oauth2-proxy: cede vendor images upstream (#688)
- phlo-observatory: link exact durable run reports from Runs (#700)
- phlo-observatory: bulk load publishing readiness (#704)
- phlo-openmetadata: cede vendor images upstream (#688)
- phlo-pandera: route CLI through neutral provider contracts (#709)
- phlo-pgweb: cede vendor images upstream (#688)
- phlo-postgres: cede vendor images upstream (#688)
- phlo-postgres: harden container image governance (#689)
- phlo-postgrest: cede vendor images upstream (#688)
- phlo-prometheus: use upstream Prometheus and Trino (#687)
- phlo-rustfs: harden container image governance (#689)
- phlo-sling: discover provider project templates (#739)
- phlo-superset: cede vendor images upstream (#688)
- phlo-traefik: harden container image governance (#689)
- phlo-trino: use upstream Prometheus and Trino (#687)

### Changed
- phlo: extract package install route (#707)
- phlo: Route bounded table previews through QueryEngine (#738)
- phlo-api: extract package install route (#707)
- phlo-api: Route bounded table previews through QueryEngine (#738)
- phlo-trino: Route bounded table previews through QueryEngine (#738)

### Fixed
- phlo: reject request-controlled Loki upstream URLs (#646)
- phlo: fetch history for generated image change detection (#656)
- phlo: remediate all Python type diagnostics (#665)
- phlo: isolate DLT staging and Dagster materialization (#668)
- phlo: prevent quoted-empty MinIO OIDC configuration (#675)
- phlo: custom image runtime and release artifacts (#676)
- phlo: generated image scan report persistence (#677)
- phlo: scan generated images by architecture (#678)
- phlo: install uv before generated image scans (#679)
- phlo: remove Dagster Cargo build cache (#680)
- phlo: mount release state directories writable (#681)
- phlo: harden custom image release validation (#683)
- phlo: pin fixed xtext dependency (#684)
- phlo: resolve generated image build and scan failures
- phlo: correct xtext module path
- phlo: claim mutation idempotency keys before provider execution (#693)
- phlo: correlate WAP cleanup through logical run tags (#694)
- phlo: make settings durable and fail closed (#695)
- phlo: reconcile v1 support claims with committed evidence (#696)
- phlo: authenticate evidence-pack integrity with HMAC-SHA256 (#697)
- phlo: resolve table relations once per preview (#698)
- phlo: bound Loki regex filtering (#701)
- phlo: serialize audit rotation and mutation outcomes (#705)
- phlo: make durable JSON stores transactional (#706)
- phlo: bound observatory log tail reads (#708)
- phlo: stabilize Dagster runtime bootstrap (#713)
- phlo: isolate Dagster runtime filesystem ownership (#714)
- phlo: align release golden path with WAP policy (#715)
- phlo: enforce provider core compatibility epochs (#712)
- phlo: tighten issue triage comments (#730)
- phlo: unresolved idempotency claim expiry (#733)
- phlo: restore release-blocking dependency gate (#734)
- phlo: make WAP promotion recovery retry-safe (#736)
- phlo: add explicit run-evidence migrations (#737)
- phlo: fail closed on release identity (#742)
- phlo: synchronize provider version constants (#744)
- phlo: derive image test versions from support BOM (#745)
- phlo: sync packaged support manifest (#746)
- phlo-alerting: remediate all Python type diagnostics (#665)
- phlo-alerting: enforce provider core compatibility epochs (#712)
- phlo-alloy: harden custom image release validation (#683)
- phlo-alloy: resolve generated image build and scan failures
- phlo-alloy: enforce provider core compatibility epochs (#712)
- phlo-api: reject request-controlled Loki upstream URLs (#646)
- phlo-api: remediate all Python type diagnostics (#665)
- phlo-api: custom image runtime and release artifacts (#676)
- phlo-api: mount release state directories writable (#681)
- phlo-api: harden custom image release validation (#683)
- phlo-api: claim mutation idempotency keys before provider execution (#693)
- phlo-api: make settings durable and fail closed (#695)
- phlo-api: resolve table relations once per preview (#698)
- phlo-api: bound Loki regex filtering (#701)
- phlo-api: serialize audit rotation and mutation outcomes (#705)
- phlo-api: make durable JSON stores transactional (#706)
- phlo-api: bound observatory log tail reads (#708)
- phlo-api: enforce provider core compatibility epochs (#712)
- phlo-api: unresolved idempotency claim expiry (#733)
- phlo-clickhouse: remediate all Python type diagnostics (#665)
- phlo-clickhouse: enforce provider core compatibility epochs (#712)
- phlo-clickhouse: synchronize provider version constants (#744)
- phlo-clickstack: remediate all Python type diagnostics (#665)
- phlo-clickstack: enforce provider core compatibility epochs (#712)
- phlo-core-plugins: remediate all Python type diagnostics (#665)
- phlo-core-plugins: enforce provider core compatibility epochs (#712)
- phlo-dagster: remediate all Python type diagnostics (#665)
- phlo-dagster: isolate DLT staging and Dagster materialization (#668)
- phlo-dagster: custom image runtime and release artifacts (#676)
- phlo-dagster: remove Dagster Cargo build cache (#680)
- phlo-dagster: harden custom image release validation (#683)
- phlo-dagster: correlate WAP cleanup through logical run tags (#694)
- phlo-dagster: stabilize Dagster runtime bootstrap (#713)
- phlo-dagster: isolate Dagster runtime filesystem ownership (#714)
- phlo-dagster: enforce provider core compatibility epochs (#712)
- phlo-dagster: make WAP promotion recovery retry-safe (#736)
- phlo-dagster: add explicit run-evidence migrations (#737)
- phlo-dbt: remediate all Python type diagnostics (#665)
- phlo-dbt: enforce provider core compatibility epochs (#712)
- phlo-delta: enforce provider core compatibility epochs (#712)
- phlo-dlt: remediate all Python type diagnostics (#665)
- phlo-dlt: isolate DLT staging and Dagster materialization (#668)
- phlo-dlt: enforce provider core compatibility epochs (#712)
- phlo-grafana: enforce provider core compatibility epochs (#712)
- phlo-hasura: remediate all Python type diagnostics (#665)
- phlo-hasura: enforce provider core compatibility epochs (#712)
- phlo-iceberg: remediate all Python type diagnostics (#665)
- phlo-iceberg: enforce provider core compatibility epochs (#712)
- phlo-lineage: remediate all Python type diagnostics (#665)
- phlo-lineage: enforce provider core compatibility epochs (#712)
- phlo-loki: harden custom image release validation (#683)
- phlo-loki: resolve generated image build and scan failures
- phlo-loki: enforce provider core compatibility epochs (#712)
- phlo-mcp: remediate all Python type diagnostics (#665)
- phlo-mcp: enforce provider core compatibility epochs (#712)
- phlo-minio: remediate all Python type diagnostics (#665)
- phlo-minio: enforce provider core compatibility epochs (#712)
- phlo-minio: synchronize provider version constants (#744)
- phlo-nessie: remediate all Python type diagnostics (#665)
- phlo-nessie: enforce provider core compatibility epochs (#712)
- phlo-nessie: synchronize provider version constants (#744)
- phlo-oauth2-proxy: harden custom image release validation (#683)
- phlo-oauth2-proxy: pin fixed xtext dependency (#684)
- phlo-oauth2-proxy: correct xtext module path
- phlo-oauth2-proxy: enforce provider core compatibility epochs (#712)
- phlo-observatory: isolate DLT staging and Dagster materialization (#668)
- phlo-observatory: make settings durable and fail closed (#695)
- phlo-observatory: reconcile v1 support claims with committed evidence (#696)
- phlo-observatory: enforce provider core compatibility epochs (#712)
- phlo-observatory: restore release-blocking dependency gate (#734)
- phlo-observatory-example: enforce provider core compatibility epochs (#712)
- phlo-openmetadata: remediate all Python type diagnostics (#665)
- phlo-openmetadata: enforce provider core compatibility epochs (#712)
- phlo-otel: enforce provider core compatibility epochs (#712)
- phlo-pandera: remediate all Python type diagnostics (#665)
- phlo-pandera: enforce provider core compatibility epochs (#712)
- phlo-pandera: synchronize provider version constants (#744)
- phlo-pgweb: enforce provider core compatibility epochs (#712)
- phlo-postgres: remediate all Python type diagnostics (#665)
- phlo-postgres: make settings durable and fail closed (#695)
- phlo-postgres: make durable JSON stores transactional (#706)
- phlo-postgres: enforce provider core compatibility epochs (#712)
- phlo-postgrest: harden custom image release validation (#683)
- phlo-postgrest: enforce provider core compatibility epochs (#712)
- phlo-prometheus: enforce provider core compatibility epochs (#712)
- phlo-rustfs: enforce provider core compatibility epochs (#712)
- phlo-sling: remediate all Python type diagnostics (#665)
- phlo-sling: enforce provider core compatibility epochs (#712)
- phlo-superset: enforce provider core compatibility epochs (#712)
- phlo-testing: remediate all Python type diagnostics (#665)
- phlo-testing: enforce provider core compatibility epochs (#712)
- phlo-traefik: enforce provider core compatibility epochs (#712)
- phlo-trino: remediate all Python type diagnostics (#665)
- phlo-trino: enforce provider core compatibility epochs (#712)

### Contributors
Thanks to our contributors for this release:
- @iamgp (226 commits)

## [phlo 0.12.1 + 1 packages] - 2026-07-09

### Fixed
- phlo: discover nested dbt transform projects (#572)
- phlo-dbt: discover nested dbt transform projects (#572)

### Contributors
Thanks to our contributors for this release:
- @iamgp (2 commits)

## [phlo 0.12.0 + 33 packages] - 2026-07-09

### Added
- phlo: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo: add WAP lifecycle sensors for automated write-audit-publish (#266)
- phlo: add policy-driven table maintenance sensor (#267)
- phlo: add column-level lineage tracking with dbt manifest parser (#268)
- phlo: add schema registry for data contract enforcement (#269)
- phlo: retry logic, connection pooling, real branch diff (#273)
- phlo: capability-native integration hardening (#276)
- phlo: complete capability-boundary decoupling (#277)
- phlo: add observability backend capability (#278)
- phlo: add phlo-delta package for Delta Lake table storage (#280)
- phlo: add OTEL observability plugin (#282)
- phlo: broaden OTEL observability coverage (#283)
- phlo: extend otel readiness (#284)
- phlo: add clickstack observability package (#285)
- phlo: add phlo-clickhouse package for ClickHouse data plane (#287)
- phlo: add phlo-rustfs package for RustFS S3-compatible storage (#288)
- phlo: add phlo-sling package for database replication (#289)
- phlo: add authorization policy backend capability (#290)
- phlo: add authentication provider capability (#291)
- phlo: add RBAC sync controller and authz CLI (#292)
- phlo: add services ports command (#293)
- phlo: add local Traefik reverse proxy (#294)
- phlo: add package CLI wrappers for service containers (#295)
- phlo: add deterministic capability selection (#296)
- phlo: pymdx driven docs (#327)
- phlo: harden service discovery and add quickstart smoke (#451)
- phlo: expand regulated surface coverage (#466)
- phlo: add evidence, signatures, and governance operations (#467)
- phlo: add phlo MCP trace inspection tools (#468)
- phlo: add podman container backend
- phlo: add phlo doctor diagnostics
- phlo: polish workflow authoring path (#469)
- phlo: add project template gallery (#472)
- phlo: expand observatory v2 capability UI (#473)
- phlo: add package-driven workflow wizard (#503)
- phlo: add lakehouse helper utilities (#509)
- phlo: complete Observatory v2 runtime flows (#510)
- phlo: add provider-neutral decorator APIs (#512)
- phlo: add flow authoring decorators (#513)
- phlo: derive governance surface from declarations (#522)
- phlo: deepen observatory lakehouse experience (#527)
- phlo: decouple agent workflow capabilities (#531)
- phlo: add Iceberg 1.11 compatibility checks
- phlo: add agent observability operation context
- phlo: add logical relation references (#543)
- phlo: add dialect-aware synthetic key helper (#544)
- phlo: add typed workflow settings (#546)
- phlo: add partitioned SQL ingestion helper (#549)
- phlo: bridge dbt lineage into Python assets (#550)
- phlo: add Trino DataFrame read helpers (#551)
- phlo: improve workflow author ergonomics (#552)
- phlo: make logs command package-selectable (#553)
- phlo: add WAP reports and Observatory evidence (#558)
- phlo-alerting: complete capability-boundary decoupling (#277)
- phlo-alerting: expand regulated surface coverage (#466)
- phlo-api: complete capability-boundary decoupling (#277)
- phlo-api: add observability backend capability (#278)
- phlo-api: add clickstack observability package (#285)
- phlo-api: add authorization policy backend capability (#290)
- phlo-api: add authentication provider capability (#291)
- phlo-api: add RBAC sync controller and authz CLI (#292)
- phlo-api: add local Traefik reverse proxy (#294)
- phlo-api: add deterministic capability selection (#296)
- phlo-api: expand regulated surface coverage (#466)
- phlo-api: add phlo MCP trace inspection tools (#468)
- phlo-api: expand observatory v2 capability UI (#473)
- phlo-api: add package-driven workflow wizard (#503)
- phlo-api: complete Observatory v2 runtime flows (#510)
- phlo-api: deepen observatory lakehouse experience (#527)
- phlo-api: decouple agent workflow capabilities (#531)
- phlo-api: add Iceberg 1.11 compatibility checks
- phlo-api: add agent observability operation context
- phlo-api: add WAP reports and Observatory evidence (#558)
- phlo-clickhouse: add phlo-clickhouse package for ClickHouse data plane (#287)
- phlo-clickhouse: add local Traefik reverse proxy (#294)
- phlo-clickhouse: expand regulated surface coverage (#466)
- phlo-clickhouse: add podman container backend
- phlo-clickhouse: complete Observatory v2 runtime flows (#510)
- phlo-clickstack: add clickstack observability package (#285)
- phlo-clickstack: expand regulated surface coverage (#466)
- phlo-clickstack: add phlo MCP trace inspection tools (#468)
- phlo-clickstack: add podman container backend
- phlo-core-plugins: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-dagster: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-dagster: add WAP lifecycle sensors for automated write-audit-publish (#266)
- phlo-dagster: add policy-driven table maintenance sensor (#267)
- phlo-dagster: capability-native integration hardening (#276)
- phlo-dagster: complete capability-boundary decoupling (#277)
- phlo-dagster: broaden OTEL observability coverage (#283)
- phlo-dagster: add local Traefik reverse proxy (#294)
- phlo-dagster: add deterministic capability selection (#296)
- phlo-dagster: expand regulated surface coverage (#466)
- phlo-dagster: add phlo MCP trace inspection tools (#468)
- phlo-dagster: add package-driven workflow wizard (#503)
- phlo-dagster: decouple agent workflow capabilities (#531)
- phlo-dagster: add WAP reports and Observatory evidence (#558)
- phlo-dbt: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-dbt: capability-native integration hardening (#276)
- phlo-dbt: broaden OTEL observability coverage (#283)
- phlo-dbt: expand regulated surface coverage (#466)
- phlo-dbt: expand observatory v2 capability UI (#473)
- phlo-dbt: add package-driven workflow wizard (#503)
- phlo-dbt: add lakehouse helper utilities (#509)
- phlo-dbt: improve workflow author ergonomics (#552)
- phlo-delta: add phlo-delta package for Delta Lake table storage (#280)
- phlo-delta: add OTEL observability plugin (#282)
- phlo-delta: add clickstack observability package (#285)
- phlo-delta: add package CLI wrappers for service containers (#295)
- phlo-delta: expand observatory v2 capability UI (#473)
- phlo-delta: add lakehouse helper utilities (#509)
- phlo-dlt: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-dlt: capability-native integration hardening (#276)
- phlo-dlt: broaden OTEL observability coverage (#283)
- phlo-dlt: add clickstack observability package (#285)
- phlo-dlt: add deterministic capability selection (#296)
- phlo-dlt: expand regulated surface coverage (#466)
- phlo-dlt: polish workflow authoring path (#469)
- phlo-dlt: add package-driven workflow wizard (#503)
- phlo-dlt: add provider-neutral decorator APIs (#512)
- phlo-dlt: decouple agent workflow capabilities (#531)
- phlo-dlt: add partitioned SQL ingestion helper (#549)
- phlo-dlt: improve workflow author ergonomics (#552)
- phlo-grafana: add observability backend capability (#278)
- phlo-hasura: complete capability-boundary decoupling (#277)
- phlo-iceberg: capability-native integration hardening (#276)
- phlo-iceberg: add OTEL observability plugin (#282)
- phlo-iceberg: expand observatory v2 capability UI (#473)
- phlo-iceberg: add lakehouse helper utilities (#509)
- phlo-iceberg: add Iceberg 1.11 compatibility checks
- phlo-lineage: add column-level lineage tracking with dbt manifest parser (#268)
- phlo-lineage: complete capability-boundary decoupling (#277)
- phlo-lineage: expand regulated surface coverage (#466)
- phlo-loki: complete capability-boundary decoupling (#277)
- phlo-loki: add observability backend capability (#278)
- phlo-mcp: add phlo MCP trace inspection tools (#468)
- phlo-mcp: decouple agent workflow capabilities (#531)
- phlo-mcp: add agent observability operation context
- phlo-minio: add phlo-sling package for database replication (#289)
- phlo-minio: add authorization policy backend capability (#290)
- phlo-minio: add local Traefik reverse proxy (#294)
- phlo-minio: add package CLI wrappers for service containers (#295)
- phlo-minio: expand regulated surface coverage (#466)
- phlo-minio: add podman container backend
- phlo-nessie: add WAP lifecycle sensors for automated write-audit-publish (#266)
- phlo-nessie: retry logic, connection pooling, real branch diff (#273)
- phlo-nessie: capability-native integration hardening (#276)
- phlo-nessie: complete capability-boundary decoupling (#277)
- phlo-nessie: add local Traefik reverse proxy (#294)
- phlo-nessie: expand regulated surface coverage (#466)
- phlo-nessie: add Iceberg 1.11 compatibility checks
- phlo-oauth2-proxy: expand regulated surface coverage (#466)
- phlo-observatory: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-observatory: complete capability-boundary decoupling (#277)
- phlo-observatory: add observability backend capability (#278)
- phlo-observatory: expand observatory v2 capability UI (#473)
- phlo-observatory: add package-driven workflow wizard (#503)
- phlo-observatory: complete Observatory v2 runtime flows (#510)
- phlo-observatory: deepen observatory lakehouse experience (#527)
- phlo-observatory: add WAP reports and Observatory evidence (#558)
- phlo-observatory-example: complete capability-boundary decoupling (#277)
- phlo-openmetadata: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-openmetadata: complete capability-boundary decoupling (#277)
- phlo-openmetadata: expand regulated surface coverage (#466)
- phlo-openmetadata: add package-driven workflow wizard (#503)
- phlo-otel: add OTEL observability plugin (#282)
- phlo-otel: broaden OTEL observability coverage (#283)
- phlo-otel: extend otel readiness (#284)
- phlo-otel: add package CLI wrappers for service containers (#295)
- phlo-pandera: add transformation_providers plugin type and plugin architecture docs (#265)
- phlo-pandera: complete capability-boundary decoupling (#277)
- phlo-pandera: broaden OTEL observability coverage (#283)
- phlo-pandera: expand regulated surface coverage (#466)
- phlo-pandera: polish workflow authoring path (#469)
- phlo-pandera: expand observatory v2 capability UI (#473)
- phlo-pandera: add package-driven workflow wizard (#503)
- phlo-pandera: add lakehouse helper utilities (#509)
- phlo-pandera: add provider-neutral decorator APIs (#512)
- phlo-postgres: retry logic, connection pooling, real branch diff (#273)
- phlo-postgres: capability-native integration hardening (#276)
- phlo-postgres: add package CLI wrappers for service containers (#295)
- phlo-postgres: expand regulated surface coverage (#466)
- phlo-postgres: add podman container backend
- phlo-prometheus: add observability backend capability (#278)
- phlo-rustfs: add phlo-rustfs package for RustFS S3-compatible storage (#288)
- phlo-rustfs: add phlo-sling package for database replication (#289)
- phlo-rustfs: add authorization policy backend capability (#290)
- phlo-rustfs: complete Observatory v2 runtime flows (#510)
- phlo-sling: add phlo-sling package for database replication (#289)
- phlo-sling: expand regulated surface coverage (#466)
- phlo-sling: add package-driven workflow wizard (#503)
- phlo-sling: add lakehouse helper utilities (#509)
- phlo-sling: add provider-neutral decorator APIs (#512)
- phlo-sling: decouple agent workflow capabilities (#531)
- phlo-testing: capability-native integration hardening (#276)
- phlo-testing: complete capability-boundary decoupling (#277)
- phlo-testing: expand observatory v2 capability UI (#473)
- phlo-traefik: add local Traefik reverse proxy (#294)
- phlo-trino: capability-native integration hardening (#276)
- phlo-trino: complete capability-boundary decoupling (#277)
- phlo-trino: broaden OTEL observability coverage (#283)
- phlo-trino: add local Traefik reverse proxy (#294)
- phlo-trino: add package CLI wrappers for service containers (#295)
- phlo-trino: expand regulated surface coverage (#466)
- phlo-trino: add podman container backend
- phlo-trino: add Iceberg 1.11 compatibility checks
- phlo-trino: add Trino DataFrame read helpers (#551)
- phlo-trino: improve workflow author ergonomics (#552)

### Changed
- phlo: remove mock data, fix hardcoded ports, cursor-based alerting (#270)
- phlo: deduplicate manifest logic, add compile/run/test CLI commands (#271)
- phlo: remove remaining package boundary leaks (#279)
- phlo: remove phlo-metrics package (#286)
- phlo: code quality improvements batch (#369)
- phlo: extract shared dependency expansion logic (#430)
- phlo: hook and service test helpers (#434)
- phlo: unify yaml service plugins and test doubles (#443)
- phlo: consolidate plugin discovery cleanup paths (#444)
- phlo: deepen service package manifest resolution (#501)
- phlo: deepen services lifecycle planning (#498)
- phlo: deepen capability catalog registration (#502)
- phlo: deepen table store capability semantics (#500)
- phlo: deepen Observatory v2 read models (#499)
- phlo: centralize schema migration planning (#524)
- phlo: centralize plugin lifecycle registry (#526)
- phlo: centralize capability family registry (#525)
- phlo: collapse plugin boilerplate (#557)
- phlo: canonicalise observatory surfaces (#560)
- phlo-alerting: collapse plugin boilerplate (#557)
- phlo-alloy: code quality improvements batch (#369)
- phlo-alloy: collapse plugin boilerplate (#557)
- phlo-api: remove remaining package boundary leaks (#279)
- phlo-api: remove phlo-metrics package (#286)
- phlo-api: unify yaml service plugins and test doubles (#443)
- phlo-api: deepen Observatory v2 read models (#499)
- phlo-api: centralize plugin lifecycle registry (#526)
- phlo-api: centralize capability family registry (#525)
- phlo-api: collapse plugin boilerplate (#557)
- phlo-api: canonicalise observatory surfaces (#560)
- phlo-clickhouse: unify yaml service plugins and test doubles (#443)
- phlo-clickhouse: collapse plugin boilerplate (#557)
- phlo-clickstack: code quality improvements batch (#369)
- phlo-clickstack: collapse plugin boilerplate (#557)
- phlo-dagster: remove mock data, fix hardcoded ports, cursor-based alerting (#270)
- phlo-dagster: unify yaml service plugins and test doubles (#443)
- phlo-dagster: centralize capability family registry (#525)
- phlo-dagster: collapse plugin boilerplate (#557)
- phlo-dbt: deduplicate manifest logic, add compile/run/test CLI commands (#271)
- phlo-dbt: collapse plugin boilerplate (#557)
- phlo-delta: deepen table store capability semantics (#500)
- phlo-delta: centralize schema migration planning (#524)
- phlo-dlt: centralize plugin lifecycle registry (#526)
- phlo-dlt: collapse plugin boilerplate (#557)
- phlo-grafana: code quality improvements batch (#369)
- phlo-grafana: collapse plugin boilerplate (#557)
- phlo-hasura: unify yaml service plugins and test doubles (#443)
- phlo-hasura: collapse plugin boilerplate (#557)
- phlo-iceberg: remove remaining package boundary leaks (#279)
- phlo-iceberg: deepen table store capability semantics (#500)
- phlo-iceberg: centralize schema migration planning (#524)
- phlo-lineage: collapse plugin boilerplate (#557)
- phlo-loki: code quality improvements batch (#369)
- phlo-loki: collapse plugin boilerplate (#557)
- phlo-mcp: centralize capability family registry (#525)
- phlo-mcp: canonicalise observatory surfaces (#560)
- phlo-minio: unify yaml service plugins and test doubles (#443)
- phlo-minio: collapse plugin boilerplate (#557)
- phlo-nessie: remove remaining package boundary leaks (#279)
- phlo-nessie: code quality improvements batch (#369)
- phlo-nessie: collapse plugin boilerplate (#557)
- phlo-oauth2-proxy: collapse plugin boilerplate (#557)
- phlo-observatory: unify yaml service plugins and test doubles (#443)
- phlo-observatory: collapse plugin boilerplate (#557)
- phlo-observatory: canonicalise observatory surfaces (#560)
- phlo-openmetadata: remove remaining package boundary leaks (#279)
- phlo-openmetadata: code quality improvements batch (#369)
- phlo-openmetadata: centralize capability family registry (#525)
- phlo-openmetadata: collapse plugin boilerplate (#557)
- phlo-otel: remove phlo-metrics package (#286)
- phlo-pandera: centralize plugin lifecycle registry (#526)
- phlo-pandera: centralize capability family registry (#525)
- phlo-pandera: collapse plugin boilerplate (#557)
- phlo-postgres: code quality improvements batch (#369)
- phlo-postgres: collapse plugin boilerplate (#557)
- phlo-postgrest: remove remaining package boundary leaks (#279)
- phlo-postgrest: unify yaml service plugins and test doubles (#443)
- phlo-postgrest: collapse plugin boilerplate (#557)
- phlo-prometheus: unify yaml service plugins and test doubles (#443)
- phlo-prometheus: collapse plugin boilerplate (#557)
- phlo-rustfs: unify yaml service plugins and test doubles (#443)
- phlo-rustfs: collapse plugin boilerplate (#557)
- phlo-sling: collapse plugin boilerplate (#557)
- phlo-superset: remove remaining package boundary leaks (#279)
- phlo-superset: unify yaml service plugins and test doubles (#443)
- phlo-superset: collapse plugin boilerplate (#557)
- phlo-testing: remove phlo-metrics package (#286)
- phlo-testing: unify yaml service plugins and test doubles (#443)
- phlo-testing: collapse plugin boilerplate (#557)
- phlo-traefik: code quality improvements batch (#369)
- phlo-traefik: collapse plugin boilerplate (#557)
- phlo-trino: remove remaining package boundary leaks (#279)
- phlo-trino: code quality improvements batch (#369)
- phlo-trino: extract shared dependency expansion logic (#430)
- phlo-trino: collapse plugin boilerplate (#557)

### Fixed
- phlo: skip release-please if tag already exists
- phlo: fix cache, add partition transforms, deduplicate catalog properties (#272)
- phlo: remove stale package-specific artifacts (#275)
- phlo: stabilize workshop integration runtime (#297)
- phlo: unify release publish automation (#298)
- phlo: grant oidc to publish workflow callers (#299)
- phlo: default Delta S3 endpoint to localhost (#302)
- phlo: pin ReleaseX v1.0.5 for releases
- phlo: install uv for release automation
- phlo: add manual publish path for releases
- phlo: restore phlo release line and publish via ReleaseX
- phlo: publish releases with PyPI token
- phlo: clean up main release and dagster CI
- phlo: persist release auth for tagging
- phlo: only tag merged release commits
- phlo: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo: adopt ReleaseX release_set mode
- phlo: skip release-pr on non-releasable commits
- phlo: fetch tags for release publish
- phlo: sync phlo version to v0.7.5
- phlo: publish only phlo artifacts from release workflow
- phlo: build package-local dist artifacts for release publish
- phlo: honor configured schema migrator defaults in schema-migrate (#318)
- phlo: restore dbt CLI lineage import (#320)
- phlo: dbt lineage import discovery cycle (#323)
- phlo: make release publish rerun-safe
- phlo: add manual release publish trigger
- phlo: accept bare version in manual release trigger
- phlo: gather remaining release artifacts into root dist
- phlo: simplify release publish and disable docs workflow
- phlo: keep docs
- phlo: clean deploy gh-pages, preserve cairn, move pymdx to dev deps
- phlo: inject basePath into next.config for GitHub Pages
- phlo: resolve pandera mutation, null column loop, hardcoded version, plugin registration (#357)
- phlo: security hardening — SQL injection, timing attacks, path traversal, stub reverts (#358)
- phlo: dev mode production guard, command injection, hardcoded creds, auth logging, CLI fixes (#359)
- phlo: correctness fixes, dead code removal, and security hardening (#360)
- phlo: security hardening and config correctness (#362)
- phlo: CLI and plugin system correctness fixes (#361)
- phlo: correct 4 CLI correctness issues from batch #347 (#364)
- phlo: normalize tags dict in HookFilter.__post_init__ (#365)
- phlo: prevent info leak from exception cause chain (#366)
- phlo: proxy auth signing and project root resolution (#367)
- phlo: restrict CORS to configured origins (#427)
- phlo: resolve 10 audit findings across security batch (#431)
- phlo: address CLI test fragility, add utils tests, add Prettier hook (#432)
- phlo: harden plugin discovery imports (#435)
- phlo: lazy-load observatory settings dependency (#437)
- phlo: review regressions in Trino governance and pytest collection (#448)
- phlo: cairn CI races and artifact gaps (#449)
- phlo: address P1/P2 audit findings (#450)
- phlo: reject unsupported canonical deny policies (#459)
- phlo: correct PostgREST view RLS docs mismatch (#463)
- phlo: escape angle brackets in docstrings for MDX compatibility
- phlo: align scaffolding and service defaults (#474)
- phlo: unblock data engineering blog walkthrough
- phlo: prepare seamless workshop beta (#480)
- phlo: publish minio volume beta (#481)
- phlo: smooth workshop inspection commands
- phlo: smooth first workshop materialization
- phlo: harden service lifecycle and plugin boundaries (#484)
- phlo: polish CLI output and structured logging (#486)
- phlo: polish CLI feedback and runtime readiness (#487)
- phlo: harden docker-backed service fixes (#492)
- phlo: improve observatory react health (#505)
- phlo: repair nightly integration suite (#506)
- phlo: harden setup onboarding flow (#529)
- phlo: diagnose duplicate dagster assets (#545)
- phlo: include node properties in package data (#554)
- phlo: align package-owned port defaults (#555)
- phlo: discover project assets consistently (#556)
- phlo: harden CLI and API errors, stabilise live integrations (#561)
- phlo: resolve package service hosts (#571)
- phlo-alloy: stabilize workshop integration runtime (#297)
- phlo-api: stabilize workshop integration runtime (#297)
- phlo-api: restrict CORS to configured origins (#427)
- phlo-api: resolve 10 audit findings across security batch (#431)
- phlo-api: harden service lifecycle and plugin boundaries (#484)
- phlo-api: harden docker-backed service fixes (#492)
- phlo-api: align package-owned port defaults (#555)
- phlo-api: harden CLI and API errors, stabilise live integrations (#561)
- phlo-clickhouse: polish CLI output and structured logging (#486)
- phlo-clickhouse: harden CLI and API errors, stabilise live integrations (#561)
- phlo-clickhouse: resolve package service hosts (#571)
- phlo-clickstack: stabilize workshop integration runtime (#297)
- phlo-clickstack: harden service lifecycle and plugin boundaries (#484)
- phlo-clickstack: polish CLI output and structured logging (#486)
- phlo-clickstack: harden docker-backed service fixes (#492)
- phlo-clickstack: harden CLI and API errors, stabilise live integrations (#561)
- phlo-core-plugins: address P1/P2 audit findings (#450)
- phlo-dagster: remove stale package-specific artifacts (#275)
- phlo-dagster: stabilize workshop integration runtime (#297)
- phlo-dagster: clean up main release and dagster CI
- phlo-dagster: unblock data engineering blog walkthrough
- phlo-dagster: prepare seamless workshop beta (#480)
- phlo-dagster: smooth workshop inspection commands
- phlo-dagster: harden service lifecycle and plugin boundaries (#484)
- phlo-dagster: polish CLI output and structured logging (#486)
- phlo-dagster: polish CLI feedback and runtime readiness (#487)
- phlo-dagster: harden setup onboarding flow (#529)
- phlo-dagster: diagnose duplicate dagster assets (#545)
- phlo-dagster: align package-owned port defaults (#555)
- phlo-dagster: discover project assets consistently (#556)
- phlo-dbt: remove stale package-specific artifacts (#275)
- phlo-dbt: stabilize workshop integration runtime (#297)
- phlo-dbt: restore dbt CLI lineage import (#320)
- phlo-dbt: dbt lineage import discovery cycle (#323)
- phlo-dbt: security hardening — SQL injection, timing attacks, path traversal, stub reverts (#358)
- phlo-dbt: dev mode production guard, command injection, hardcoded creds, auth logging, CLI fixes (#359)
- phlo-dbt: polish CLI output and structured logging (#486)
- phlo-dbt: polish CLI feedback and runtime readiness (#487)
- phlo-dbt: discover project assets consistently (#556)
- phlo-dbt: resolve package service hosts (#571)
- phlo-delta: default Delta S3 endpoint to localhost (#302)
- phlo-delta: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-delta: repair nightly integration suite (#506)
- phlo-delta: harden CLI and API errors, stabilise live integrations (#561)
- phlo-dlt: stabilize workshop integration runtime (#297)
- phlo-dlt: resolve pandera mutation, null column loop, hardcoded version, plugin registration (#357)
- phlo-dlt: align scaffolding and service defaults (#474)
- phlo-dlt: unblock data engineering blog walkthrough
- phlo-dlt: harden service lifecycle and plugin boundaries (#484)
- phlo-dlt: polish CLI output and structured logging (#486)
- phlo-dlt: polish CLI feedback and runtime readiness (#487)
- phlo-dlt: harden CLI and API errors, stabilise live integrations (#561)
- phlo-grafana: harden service lifecycle and plugin boundaries (#484)
- phlo-hasura: remove stale package-specific artifacts (#275)
- phlo-hasura: stabilize workshop integration runtime (#297)
- phlo-hasura: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-hasura: resolve 10 audit findings across security batch (#431)
- phlo-hasura: harden service lifecycle and plugin boundaries (#484)
- phlo-hasura: polish CLI output and structured logging (#486)
- phlo-hasura: resolve package service hosts (#571)
- phlo-iceberg: fix cache, add partition transforms, deduplicate catalog properties (#272)
- phlo-iceberg: stabilize workshop integration runtime (#297)
- phlo-iceberg: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-iceberg: smooth first workshop materialization
- phlo-iceberg: repair nightly integration suite (#506)
- phlo-iceberg: harden CLI and API errors, stabilise live integrations (#561)
- phlo-lineage: remove stale package-specific artifacts (#275)
- phlo-lineage: stabilize workshop integration runtime (#297)
- phlo-lineage: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-lineage: restore dbt CLI lineage import (#320)
- phlo-lineage: smooth workshop inspection commands
- phlo-lineage: polish CLI output and structured logging (#486)
- phlo-lineage: harden CLI and API errors, stabilise live integrations (#561)
- phlo-loki: harden service lifecycle and plugin boundaries (#484)
- phlo-minio: stabilize workshop integration runtime (#297)
- phlo-minio: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-minio: align scaffolding and service defaults (#474)
- phlo-minio: unblock data engineering blog walkthrough
- phlo-minio: publish minio volume beta (#481)
- phlo-minio: harden service lifecycle and plugin boundaries (#484)
- phlo-minio: polish CLI output and structured logging (#486)
- phlo-minio: align package-owned port defaults (#555)
- phlo-minio: harden CLI and API errors, stabilise live integrations (#561)
- phlo-nessie: stabilize workshop integration runtime (#297)
- phlo-nessie: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-nessie: align scaffolding and service defaults (#474)
- phlo-nessie: unblock data engineering blog walkthrough
- phlo-nessie: smooth workshop inspection commands
- phlo-nessie: harden service lifecycle and plugin boundaries (#484)
- phlo-nessie: polish CLI output and structured logging (#486)
- phlo-nessie: align package-owned port defaults (#555)
- phlo-nessie: harden CLI and API errors, stabilise live integrations (#561)
- phlo-nessie: resolve package service hosts (#571)
- phlo-observatory: remove stale package-specific artifacts (#275)
- phlo-observatory: stabilize workshop integration runtime (#297)
- phlo-observatory: harden service lifecycle and plugin boundaries (#484)
- phlo-observatory: harden docker-backed service fixes (#492)
- phlo-observatory: improve observatory react health (#505)
- phlo-observatory: align package-owned port defaults (#555)
- phlo-observatory: harden CLI and API errors, stabilise live integrations (#561)
- phlo-openmetadata: stabilize workshop integration runtime (#297)
- phlo-openmetadata: review regressions in Trino governance and pytest collection (#448)
- phlo-openmetadata: polish CLI output and structured logging (#486)
- phlo-openmetadata: resolve package service hosts (#571)
- phlo-pandera: remove stale package-specific artifacts (#275)
- phlo-pandera: stabilize workshop integration runtime (#297)
- phlo-pandera: correctness fixes, dead code removal, and security hardening (#360)
- phlo-pandera: align scaffolding and service defaults (#474)
- phlo-pandera: unblock data engineering blog walkthrough
- phlo-pandera: harden service lifecycle and plugin boundaries (#484)
- phlo-pandera: polish CLI output and structured logging (#486)
- phlo-pandera: polish CLI feedback and runtime readiness (#487)
- phlo-pandera: repair nightly integration suite (#506)
- phlo-pandera: harden CLI and API errors, stabilise live integrations (#561)
- phlo-postgres: stabilize workshop integration runtime (#297)
- phlo-postgres: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-postgres: align scaffolding and service defaults (#474)
- phlo-postgres: polish CLI output and structured logging (#486)
- phlo-postgres: polish CLI feedback and runtime readiness (#487)
- phlo-postgres: align package-owned port defaults (#555)
- phlo-postgrest: remove stale package-specific artifacts (#275)
- phlo-postgrest: stabilize workshop integration runtime (#297)
- phlo-postgrest: resolve 10 audit findings across security batch (#431)
- phlo-postgrest: correct PostgREST view RLS docs mismatch (#463)
- phlo-postgrest: harden service lifecycle and plugin boundaries (#484)
- phlo-postgrest: polish CLI output and structured logging (#486)
- phlo-postgrest: harden docker-backed service fixes (#492)
- phlo-postgrest: resolve package service hosts (#571)
- phlo-prometheus: harden service lifecycle and plugin boundaries (#484)
- phlo-rustfs: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-sling: stabilize workshop integration runtime (#297)
- phlo-sling: polish CLI output and structured logging (#486)
- phlo-superset: remove stale package-specific artifacts (#275)
- phlo-superset: stabilize workshop integration runtime (#297)
- phlo-superset: resolve 10 audit findings across security batch (#431)
- phlo-superset: harden service lifecycle and plugin boundaries (#484)
- phlo-testing: remove stale package-specific artifacts (#275)
- phlo-testing: resolve 10 audit findings across security batch (#431)
- phlo-trino: remove stale package-specific artifacts (#275)
- phlo-trino: stabilize workshop integration runtime (#297)
- phlo-trino: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-trino: review regressions in Trino governance and pytest collection (#448)
- phlo-trino: align scaffolding and service defaults (#474)
- phlo-trino: harden service lifecycle and plugin boundaries (#484)
- phlo-trino: polish CLI output and structured logging (#486)
- phlo-trino: polish CLI feedback and runtime readiness (#487)
- phlo-trino: repair nightly integration suite (#506)
- phlo-trino: include node properties in package data (#554)
- phlo-trino: align package-owned port defaults (#555)
- phlo-trino: harden CLI and API errors, stabilise live integrations (#561)

### Contributors
Thanks to our contributors for this release:
- @iamgp (873 commits)

## [phlo 0.11.0 + 12 packages] - 2026-06-11

### Added
- phlo: derive governance surface from declarations (#522)
- phlo: deepen observatory lakehouse experience (#527)
- phlo: decouple agent workflow capabilities (#531)
- phlo: add Iceberg 1.11 compatibility checks
- phlo: add agent observability operation context
- phlo: add logical relation references (#543)
- phlo: add dialect-aware synthetic key helper (#544)
- phlo: add typed workflow settings (#546)
- phlo: add partitioned SQL ingestion helper (#549)
- phlo: bridge dbt lineage into Python assets (#550)
- phlo: add Trino DataFrame read helpers (#551)
- phlo: improve workflow author ergonomics (#552)
- phlo: make logs command package-selectable (#553)
- phlo-api: deepen observatory lakehouse experience (#527)
- phlo-api: decouple agent workflow capabilities (#531)
- phlo-api: add Iceberg 1.11 compatibility checks
- phlo-api: add agent observability operation context
- phlo-dagster: decouple agent workflow capabilities (#531)
- phlo-dbt: improve workflow author ergonomics (#552)
- phlo-dlt: decouple agent workflow capabilities (#531)
- phlo-dlt: add partitioned SQL ingestion helper (#549)
- phlo-dlt: improve workflow author ergonomics (#552)
- phlo-iceberg: add Iceberg 1.11 compatibility checks
- phlo-mcp: decouple agent workflow capabilities (#531)
- phlo-mcp: add agent observability operation context
- phlo-nessie: add Iceberg 1.11 compatibility checks
- phlo-observatory: deepen observatory lakehouse experience (#527)
- phlo-sling: decouple agent workflow capabilities (#531)
- phlo-trino: add Iceberg 1.11 compatibility checks
- phlo-trino: add Trino DataFrame read helpers (#551)
- phlo-trino: improve workflow author ergonomics (#552)

### Changed
- phlo: centralize schema migration planning (#524)
- phlo: centralize plugin lifecycle registry (#526)
- phlo: centralize capability family registry (#525)
- phlo-api: centralize plugin lifecycle registry (#526)
- phlo-api: centralize capability family registry (#525)
- phlo-dagster: centralize capability family registry (#525)
- phlo-dlt: centralize plugin lifecycle registry (#526)
- phlo-iceberg: centralize schema migration planning (#524)
- phlo-mcp: centralize capability family registry (#525)

### Fixed
- phlo: harden setup onboarding flow (#529)
- phlo: diagnose duplicate dagster assets (#545)
- phlo: include node properties in package data (#554)
- phlo: align package-owned port defaults (#555)
- phlo: discover project assets consistently (#556)
- phlo-api: align package-owned port defaults (#555)
- phlo-dagster: harden setup onboarding flow (#529)
- phlo-dagster: diagnose duplicate dagster assets (#545)
- phlo-dagster: align package-owned port defaults (#555)
- phlo-dagster: discover project assets consistently (#556)
- phlo-dbt: discover project assets consistently (#556)
- phlo-minio: align package-owned port defaults (#555)
- phlo-nessie: align package-owned port defaults (#555)
- phlo-observatory: align package-owned port defaults (#555)
- phlo-postgres: align package-owned port defaults (#555)
- phlo-trino: include node properties in package data (#554)
- phlo-trino: align package-owned port defaults (#555)

### Contributors
Thanks to our contributors for this release:
- @iamgp (74 commits)

## Unreleased

### Added
- phlo, phlo-api, phlo-dagster, phlo-dlt, phlo-mcp, phlo-sling: complete agent-first CLI and MCP operate loop with scoped mutations, authoring tools, introspection, JSON envelopes, audit logs, pagination, and live Dagster operations.

## [phlo 0.10.0 + 7 packages] - 2026-05-18

### Added
- phlo: complete Observatory v2 runtime flows (#510)
- phlo: add provider-neutral decorator APIs (#512)
- phlo: add flow authoring decorators (#513)
- phlo-api: complete Observatory v2 runtime flows (#510)
- phlo-clickhouse: complete Observatory v2 runtime flows (#510)
- phlo-dlt: add provider-neutral decorator APIs (#512)
- phlo-observatory: complete Observatory v2 runtime flows (#510)
- phlo-pandera: add provider-neutral decorator APIs (#512)
- phlo-rustfs: complete Observatory v2 runtime flows (#510)
- phlo-sling: add provider-neutral decorator APIs (#512)

### Contributors
Thanks to our contributors for this release:
- @iamgp (10 commits)

## [phlo 0.9.0 + 11 packages] - 2026-05-16

### Added
- phlo: add package-driven workflow wizard (#503)
- phlo: add lakehouse helper utilities (#509)
- phlo-api: add package-driven workflow wizard (#503)
- phlo-dagster: add package-driven workflow wizard (#503)
- phlo-dbt: add package-driven workflow wizard (#503)
- phlo-dbt: add lakehouse helper utilities (#509)
- phlo-delta: add lakehouse helper utilities (#509)
- phlo-dlt: add package-driven workflow wizard (#503)
- phlo-iceberg: add lakehouse helper utilities (#509)
- phlo-observatory: add package-driven workflow wizard (#503)
- phlo-openmetadata: add package-driven workflow wizard (#503)
- phlo-pandera: add package-driven workflow wizard (#503)
- phlo-pandera: add lakehouse helper utilities (#509)
- phlo-sling: add package-driven workflow wizard (#503)
- phlo-sling: add lakehouse helper utilities (#509)

### Changed
- phlo: deepen service package manifest resolution (#501)
- phlo: deepen services lifecycle planning (#498)
- phlo: deepen capability catalog registration (#502)
- phlo: deepen table store capability semantics (#500)
- phlo: deepen Observatory v2 read models (#499)
- phlo-api: deepen Observatory v2 read models (#499)
- phlo-delta: deepen table store capability semantics (#500)
- phlo-iceberg: deepen table store capability semantics (#500)

### Fixed
- phlo: improve observatory react health (#505)
- phlo: repair nightly integration suite (#506)
- phlo-delta: repair nightly integration suite (#506)
- phlo-iceberg: repair nightly integration suite (#506)
- phlo-observatory: improve observatory react health (#505)
- phlo-pandera: repair nightly integration suite (#506)
- phlo-trino: repair nightly integration suite (#506)

### Contributors
Thanks to our contributors for this release:
- @iamgp (32 commits)

## [phlo 0.8.3 + 21 packages] - 2026-05-05

### Fixed
- phlo: harden service lifecycle and plugin boundaries (#484)
- phlo: polish CLI output and structured logging (#486)
- phlo: polish CLI feedback and runtime readiness (#487)
- phlo: harden docker-backed service fixes (#492)
- phlo-api: harden service lifecycle and plugin boundaries (#484)
- phlo-api: harden docker-backed service fixes (#492)
- phlo-clickhouse: polish CLI output and structured logging (#486)
- phlo-clickstack: harden service lifecycle and plugin boundaries (#484)
- phlo-clickstack: polish CLI output and structured logging (#486)
- phlo-clickstack: harden docker-backed service fixes (#492)
- phlo-dagster: harden service lifecycle and plugin boundaries (#484)
- phlo-dagster: polish CLI output and structured logging (#486)
- phlo-dagster: polish CLI feedback and runtime readiness (#487)
- phlo-dbt: polish CLI output and structured logging (#486)
- phlo-dbt: polish CLI feedback and runtime readiness (#487)
- phlo-dlt: harden service lifecycle and plugin boundaries (#484)
- phlo-dlt: polish CLI output and structured logging (#486)
- phlo-dlt: polish CLI feedback and runtime readiness (#487)
- phlo-grafana: harden service lifecycle and plugin boundaries (#484)
- phlo-hasura: harden service lifecycle and plugin boundaries (#484)
- phlo-hasura: polish CLI output and structured logging (#486)
- phlo-lineage: polish CLI output and structured logging (#486)
- phlo-loki: harden service lifecycle and plugin boundaries (#484)
- phlo-minio: harden service lifecycle and plugin boundaries (#484)
- phlo-minio: polish CLI output and structured logging (#486)
- phlo-nessie: harden service lifecycle and plugin boundaries (#484)
- phlo-nessie: polish CLI output and structured logging (#486)
- phlo-observatory: harden service lifecycle and plugin boundaries (#484)
- phlo-observatory: harden docker-backed service fixes (#492)
- phlo-openmetadata: polish CLI output and structured logging (#486)
- phlo-pandera: harden service lifecycle and plugin boundaries (#484)
- phlo-pandera: polish CLI output and structured logging (#486)
- phlo-pandera: polish CLI feedback and runtime readiness (#487)
- phlo-postgres: polish CLI output and structured logging (#486)
- phlo-postgres: polish CLI feedback and runtime readiness (#487)
- phlo-postgrest: harden service lifecycle and plugin boundaries (#484)
- phlo-postgrest: polish CLI output and structured logging (#486)
- phlo-postgrest: harden docker-backed service fixes (#492)
- phlo-prometheus: harden service lifecycle and plugin boundaries (#484)
- phlo-sling: polish CLI output and structured logging (#486)
- phlo-superset: harden service lifecycle and plugin boundaries (#484)
- phlo-trino: harden service lifecycle and plugin boundaries (#484)
- phlo-trino: polish CLI output and structured logging (#486)
- phlo-trino: polish CLI feedback and runtime readiness (#487)

### Contributors
Thanks to our contributors for this release:
- @iamgp (48 commits)

## [phlo 0.8.2 + 7 packages] - 2026-05-03

### Fixed
- phlo-dagster: smooth first workshop materialization
- phlo-dlt: smooth first workshop materialization
- phlo: smooth first workshop materialization
- phlo-iceberg: smooth first workshop materialization
- phlo-lineage: smooth first workshop materialization
- phlo-minio: smooth first workshop materialization
- phlo-nessie: smooth first workshop materialization
- phlo-pandera: smooth first workshop materialization

### Contributors
Thanks to our contributors for this release:
- @iamgp (2 commits)

## [phlo 0.8.0 + 25 packages] - 2026-05-03

### Added
- phlo: pymdx driven docs (#327)
- phlo: harden service discovery and add quickstart smoke (#451)
- phlo: expand regulated surface coverage (#466)
- phlo: add evidence, signatures, and governance operations (#467)
- phlo: add phlo MCP trace inspection tools (#468)
- phlo: add podman container backend
- phlo: add phlo doctor diagnostics
- phlo: polish workflow authoring path (#469)
- phlo: add project template gallery (#472)
- phlo: expand observatory v2 capability UI (#473)
- phlo-alerting: expand regulated surface coverage (#466)
- phlo-api: expand regulated surface coverage (#466)
- phlo-api: add phlo MCP trace inspection tools (#468)
- phlo-api: expand observatory v2 capability UI (#473)
- phlo-clickhouse: expand regulated surface coverage (#466)
- phlo-clickhouse: add podman container backend
- phlo-clickstack: expand regulated surface coverage (#466)
- phlo-clickstack: add phlo MCP trace inspection tools (#468)
- phlo-clickstack: add podman container backend
- phlo-dagster: expand regulated surface coverage (#466)
- phlo-dagster: add phlo MCP trace inspection tools (#468)
- phlo-dbt: expand regulated surface coverage (#466)
- phlo-dbt: expand observatory v2 capability UI (#473)
- phlo-delta: expand observatory v2 capability UI (#473)
- phlo-dlt: expand regulated surface coverage (#466)
- phlo-dlt: polish workflow authoring path (#469)
- phlo-iceberg: expand observatory v2 capability UI (#473)
- phlo-lineage: expand regulated surface coverage (#466)
- phlo-mcp: add phlo MCP trace inspection tools (#468)
- phlo-minio: expand regulated surface coverage (#466)
- phlo-minio: add podman container backend
- phlo-nessie: expand regulated surface coverage (#466)
- phlo-oauth2-proxy: expand regulated surface coverage (#466)
- phlo-observatory: expand observatory v2 capability UI (#473)
- phlo-openmetadata: expand regulated surface coverage (#466)
- phlo-pandera: expand regulated surface coverage (#466)
- phlo-pandera: polish workflow authoring path (#469)
- phlo-pandera: expand observatory v2 capability UI (#473)
- phlo-postgres: expand regulated surface coverage (#466)
- phlo-postgres: add podman container backend
- phlo-sling: expand regulated surface coverage (#466)
- phlo-testing: expand observatory v2 capability UI (#473)
- phlo-trino: expand regulated surface coverage (#466)
- phlo-trino: add podman container backend

### Changed
- phlo: code quality improvements batch (#369)
- phlo: extract shared dependency expansion logic (#430)
- phlo: hook and service test helpers (#434)
- phlo: unify yaml service plugins and test doubles (#443)
- phlo: consolidate plugin discovery cleanup paths (#444)
- phlo-api: unify yaml service plugins and test doubles (#443)
- phlo-clickhouse: unify yaml service plugins and test doubles (#443)
- phlo-clickstack: code quality improvements batch (#369)
- phlo-dagster: unify yaml service plugins and test doubles (#443)
- phlo-hasura: unify yaml service plugins and test doubles (#443)
- phlo-minio: unify yaml service plugins and test doubles (#443)
- phlo-nessie: code quality improvements batch (#369)
- phlo-observatory: unify yaml service plugins and test doubles (#443)
- phlo-openmetadata: code quality improvements batch (#369)
- phlo-postgres: code quality improvements batch (#369)
- phlo-postgrest: unify yaml service plugins and test doubles (#443)
- phlo-superset: unify yaml service plugins and test doubles (#443)
- phlo-testing: unify yaml service plugins and test doubles (#443)
- phlo-trino: code quality improvements batch (#369)
- phlo-trino: extract shared dependency expansion logic (#430)

### Fixed
- phlo: add manual release publish trigger
- phlo: accept bare version in manual release trigger
- phlo: gather remaining release artifacts into root dist
- phlo: simplify release publish and disable docs workflow
- phlo: keep docs
- phlo: clean deploy gh-pages, preserve cairn, move pymdx to dev deps
- phlo: inject basePath into next.config for GitHub Pages
- phlo: resolve pandera mutation, null column loop, hardcoded version, plugin registration (#357)
- phlo: security hardening — SQL injection, timing attacks, path traversal, stub reverts (#358)
- phlo: dev mode production guard, command injection, hardcoded creds, auth logging, CLI fixes (#359)
- phlo: correctness fixes, dead code removal, and security hardening (#360)
- phlo: security hardening and config correctness (#362)
- phlo: CLI and plugin system correctness fixes (#361)
- phlo: correct 4 CLI correctness issues from batch #347 (#364)
- phlo: normalize tags dict in HookFilter.__post_init__ (#365)
- phlo: prevent info leak from exception cause chain (#366)
- phlo: proxy auth signing and project root resolution (#367)
- phlo: restrict CORS to configured origins (#427)
- phlo: resolve 10 audit findings across security batch (#431)
- phlo: address CLI test fragility, add utils tests, add Prettier hook (#432)
- phlo: harden plugin discovery imports (#435)
- phlo: lazy-load observatory settings dependency (#437)
- phlo: review regressions in Trino governance and pytest collection (#448)
- phlo: cairn CI races and artifact gaps (#449)
- phlo: address P1/P2 audit findings (#450)
- phlo: reject unsupported canonical deny policies (#459)
- phlo: correct PostgREST view RLS docs mismatch (#463)
- phlo: escape angle brackets in docstrings for MDX compatibility
- phlo: align scaffolding and service defaults (#474)
- phlo-api: restrict CORS to configured origins (#427)
- phlo-api: resolve 10 audit findings across security batch (#431)
- phlo-core-plugins: address P1/P2 audit findings (#450)
- phlo-dbt: security hardening — SQL injection, timing attacks, path traversal, stub reverts (#358)
- phlo-dbt: dev mode production guard, command injection, hardcoded creds, auth logging, CLI fixes (#359)
- phlo-dlt: resolve pandera mutation, null column loop, hardcoded version, plugin registration (#357)
- phlo-dlt: align scaffolding and service defaults (#474)
- phlo-hasura: resolve 10 audit findings across security batch (#431)
- phlo-minio: align scaffolding and service defaults (#474)
- phlo-nessie: align scaffolding and service defaults (#474)
- phlo-openmetadata: review regressions in Trino governance and pytest collection (#448)
- phlo-pandera: correctness fixes, dead code removal, and security hardening (#360)
- phlo-pandera: align scaffolding and service defaults (#474)
- phlo-postgres: align scaffolding and service defaults (#474)
- phlo-postgrest: resolve 10 audit findings across security batch (#431)
- phlo-postgrest: correct PostgREST view RLS docs mismatch (#463)
- phlo-superset: resolve 10 audit findings across security batch (#431)
- phlo-testing: resolve 10 audit findings across security batch (#431)
- phlo-trino: review regressions in Trino governance and pytest collection (#448)
- phlo-trino: align scaffolding and service defaults (#474)

### Contributors
Thanks to our contributors for this release:
- @iamgp (139 commits)

## [phlo 0.7.10] - 2026-03-31

### Fixed
- phlo: make release publish rerun-safe

### Contributors
Thanks to our contributors for this release:
- @iamgp (1 commit)

## [phlo 0.7.9 + 1 packages] - 2026-03-30

### Fixed
- phlo: dbt lineage import discovery cycle (#323)
- phlo-dbt: dbt lineage import discovery cycle (#323)

### Contributors
Thanks to our contributors for this release:
- @iamgp (5 commits)

## [phlo 0.7.8 + 2 packages] - 2026-03-28

### Fixed
- phlo: build package-local dist artifacts for release publish
- phlo: honor configured schema migrator defaults in schema-migrate (#318)
- phlo: restore dbt CLI lineage import (#320)
- phlo-dbt: restore dbt CLI lineage import (#320)
- phlo-lineage: restore dbt CLI lineage import (#320)

### Contributors
Thanks to our contributors for this release:
- @iamgp (5 commits)

## [phlo 0.7.7] - 2026-03-28

### Fixed
- phlo: publish only phlo artifacts from release workflow

### Contributors
Thanks to our contributors for this release:
- @iamgp (1 commit)

## [phlo 0.7.6] - 2026-03-28

### Fixed
- phlo: fetch tags for release publish
- phlo: sync phlo version to v0.7.5

### Contributors
Thanks to our contributors for this release:
- @iamgp (2 commits)

## [phlo 0.7.4] - 2026-03-28

### Fixed
- phlo: skip release-pr on non-releasable commits

### Contributors
Thanks to our contributors for this release:
- @iamgp (2 commits)

## [phlo 0.7.3 + 9 packages] - 2026-03-28

### Fixed
- phlo: only tag merged release commits
- phlo: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo: adopt ReleaseX release_set mode
- phlo-delta: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-hasura: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-iceberg: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-lineage: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-minio: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-nessie: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-postgres: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-rustfs: centralize Docker hostname resolution for host-side CLI portability (#308)
- phlo-trino: centralize Docker hostname resolution for host-side CLI portability (#308)

### Contributors
Thanks to our contributors for this release:
- @iamgp (13 commits)

## [phlo 0.7.2, phlo-alerting 0.2.3, phlo-alloy 0.2.3, phlo-api 0.2.3, phlo-clickhouse 0.2.3, phlo-clickstack 0.2.3, phlo-core-plugins 0.2.3, phlo-dagster 0.2.3, phlo-dbt 0.2.3, phlo-delta 0.2.3, phlo-dlt 0.2.3, phlo-grafana 0.2.3, phlo-hasura 0.2.3, phlo-iceberg 0.2.3, phlo-lineage 0.2.3, phlo-loki 0.2.3, phlo-minio 0.2.3, phlo-nessie 0.2.3, phlo-observatory 0.2.3, phlo-observatory-example 0.2.3, phlo-openmetadata 0.2.3, phlo-otel 0.2.3, phlo-pandera 0.2.3, phlo-pgweb 0.2.3, phlo-postgres 0.2.3, phlo-postgrest 0.2.3, phlo-prometheus 0.2.3, phlo-rustfs 0.2.3, phlo-sling 0.2.3, phlo-superset 0.2.3, phlo-testing 0.2.3, phlo-traefik 0.2.3, phlo-trino 0.2.3] - 2026-03-27

### Fixed
- phlo: publish releases with PyPI token

### Contributors
Thanks to our contributors for this release:
- 🎉 @iamgp — first contribution!

## [phlo 0.7.1, phlo-alerting 0.2.2, phlo-alloy 0.2.2, phlo-api 0.2.2, phlo-clickhouse 0.2.2, phlo-clickstack 0.2.2, phlo-core-plugins 0.2.2, phlo-dagster 0.2.2, phlo-dbt 0.2.2, phlo-delta 0.2.2, phlo-dlt 0.2.2, phlo-grafana 0.2.2, phlo-hasura 0.2.2, phlo-iceberg 0.2.2, phlo-lineage 0.2.2, phlo-loki 0.2.2, phlo-minio 0.2.2, phlo-nessie 0.2.2, phlo-observatory 0.2.2, phlo-observatory-example 0.2.2, phlo-openmetadata 0.2.2, phlo-otel 0.2.2, phlo-pandera 0.2.2, phlo-pgweb 0.2.2, phlo-postgres 0.2.2, phlo-postgrest 0.2.2, phlo-prometheus 0.2.2, phlo-rustfs 0.2.2, phlo-sling 0.2.2, phlo-superset 0.2.2, phlo-testing 0.2.2, phlo-traefik 0.2.2, phlo-trino 0.2.2] - 2026-03-27

### Fixed
- phlo: default Delta S3 endpoint to localhost (#302)
- phlo: pin ReleaseX v1.0.5 for releases
- phlo: install uv for release automation
- phlo: add manual publish path for releases
- phlo: restore phlo release line and publish via ReleaseX
- phlo-delta: default Delta S3 endpoint to localhost (#302)

### Contributors
Thanks to our contributors for this release:
- 🎉 @iamgp — first contribution!

## [phlo 0.1.1, phlo-alerting 0.2.1, phlo-alloy 0.2.1, phlo-api 0.2.1, phlo-clickhouse 0.2.1, phlo-clickstack 0.2.1, phlo-core-plugins 0.2.1, phlo-dagster 0.2.1, phlo-dbt 0.2.1, phlo-delta 0.2.1, phlo-dlt 0.2.1, phlo-grafana 0.2.1, phlo-hasura 0.2.1, phlo-iceberg 0.2.1, phlo-lineage 0.2.1, phlo-loki 0.2.1, phlo-minio 0.2.1, phlo-nessie 0.2.1, phlo-observatory 0.2.1, phlo-observatory-example 0.2.1, phlo-openmetadata 0.2.1, phlo-otel 0.2.1, phlo-pandera 0.2.1, phlo-pgweb 0.2.1, phlo-postgres 0.2.1, phlo-postgrest 0.2.1, phlo-prometheus 0.2.1, phlo-rustfs 0.2.1, phlo-sling 0.2.1, phlo-superset 0.2.1, phlo-testing 0.2.1, phlo-traefik 0.2.1, phlo-trino 0.2.1] - 2026-03-27

### Fixed
- phlo: default Delta S3 endpoint to localhost (#302)
- phlo: pin ReleaseX v1.0.5 for releases
- phlo: install uv for release automation
- phlo-delta: default Delta S3 endpoint to localhost (#302)

### Contributors
Thanks to our contributors for this release:
- 🎉 @iamgp — first contribution!

## [0.7.0](https://github.com/phlohouse/phlo/compare/v0.6.0...v0.7.0) (2026-03-16)


### Features

* add authentication provider capability ([#291](https://github.com/phlohouse/phlo/issues/291)) ([978fbdb](https://github.com/phlohouse/phlo/commit/978fbdb20c9cd04d234dada1c5b47d979f740d04))
* add authorization policy backend capability ([#290](https://github.com/phlohouse/phlo/issues/290)) ([2a55298](https://github.com/phlohouse/phlo/commit/2a55298b77a41ba5e3ff25c700ccce37584eb195))
* add clickstack observability package ([#285](https://github.com/phlohouse/phlo/issues/285)) ([7b610b1](https://github.com/phlohouse/phlo/commit/7b610b15e14c2b8450394d4a3a06978e0f35c6b8))
* add column-level lineage tracking with dbt manifest parser ([#268](https://github.com/phlohouse/phlo/issues/268)) ([641a19f](https://github.com/phlohouse/phlo/commit/641a19f390eb8a5c52f8f0ff6f869f6af5ab6336))
* add deterministic capability selection ([#296](https://github.com/phlohouse/phlo/issues/296)) ([6391b60](https://github.com/phlohouse/phlo/commit/6391b600bbfbf5f24e7841efa0d43c7f769a9ba0))
* add local Traefik reverse proxy ([#294](https://github.com/phlohouse/phlo/issues/294)) ([069bd23](https://github.com/phlohouse/phlo/commit/069bd237fd31506ed9935dfeb14e91988caac80c))
* add observability backend capability ([#278](https://github.com/phlohouse/phlo/issues/278)) ([c241268](https://github.com/phlohouse/phlo/commit/c24126828e6a178e327a1d939393dcf12ef0c9c9))
* add OTEL observability plugin ([#282](https://github.com/phlohouse/phlo/issues/282)) ([e394b84](https://github.com/phlohouse/phlo/commit/e394b84136ab4ce3b47ab6ba219354e9715b67ff))
* add package CLI wrappers for service containers ([#295](https://github.com/phlohouse/phlo/issues/295)) ([2ed0bf5](https://github.com/phlohouse/phlo/commit/2ed0bf5ad126e8e2fbf51f9982ac1c2f75481242))
* add phlo-clickhouse package for ClickHouse data plane ([#287](https://github.com/phlohouse/phlo/issues/287)) ([88ce96e](https://github.com/phlohouse/phlo/commit/88ce96e64eb16102f73613cc55a8291c954b65d8))
* add phlo-delta package for Delta Lake table storage ([#280](https://github.com/phlohouse/phlo/issues/280)) ([5c5e9de](https://github.com/phlohouse/phlo/commit/5c5e9defe206b64cb580d87d30cba6b51099843b))
* add phlo-rustfs package for RustFS S3-compatible storage ([#288](https://github.com/phlohouse/phlo/issues/288)) ([1de1089](https://github.com/phlohouse/phlo/commit/1de1089b625997097af8587417e76e43dd93ef61))
* add phlo-sling package for database replication ([#289](https://github.com/phlohouse/phlo/issues/289)) ([61b1733](https://github.com/phlohouse/phlo/commit/61b173387d1cf07cde677c55c3ddbdf2e033d067))
* add policy-driven table maintenance sensor ([#267](https://github.com/phlohouse/phlo/issues/267)) ([67b245f](https://github.com/phlohouse/phlo/commit/67b245f3c5990924abc16605de32508f731d2920))
* add RBAC sync controller and authz CLI ([#292](https://github.com/phlohouse/phlo/issues/292)) ([ea1b39b](https://github.com/phlohouse/phlo/commit/ea1b39b3d51824a84d250b9426f41a7fa2ccf32e))
* add schema registry for data contract enforcement ([#269](https://github.com/phlohouse/phlo/issues/269)) ([b180cb6](https://github.com/phlohouse/phlo/commit/b180cb6eaa6c2dfc207480f8f2b5aab7d57166a8))
* add services ports command ([#293](https://github.com/phlohouse/phlo/issues/293)) ([64143fd](https://github.com/phlohouse/phlo/commit/64143fd647214f06f4d41f06ff210eb5407d106f))
* add transformation_providers plugin type and plugin architecture docs ([#265](https://github.com/phlohouse/phlo/issues/265)) ([915bf83](https://github.com/phlohouse/phlo/commit/915bf83ea440bd9d001487955bbfc615aa6b90fb))
* add WAP lifecycle sensors for automated write-audit-publish ([#266](https://github.com/phlohouse/phlo/issues/266)) ([4656510](https://github.com/phlohouse/phlo/commit/46565106f1be736af8b7ac082875ce83348d04ff))
* broaden OTEL observability coverage ([#283](https://github.com/phlohouse/phlo/issues/283)) ([ba13754](https://github.com/phlohouse/phlo/commit/ba137542668151e904c07fee59011784d7383b1f))
* capability-native integration hardening ([#276](https://github.com/phlohouse/phlo/issues/276)) ([1380e9a](https://github.com/phlohouse/phlo/commit/1380e9a1c612d6dbf6c2410ecfe49d2ef91576e7))
* complete capability-boundary decoupling ([#277](https://github.com/phlohouse/phlo/issues/277)) ([f902df0](https://github.com/phlohouse/phlo/commit/f902df0759cb426b909d6f6b291ab860bd8fe8c3))
* extend otel readiness ([#284](https://github.com/phlohouse/phlo/issues/284)) ([f6dd31c](https://github.com/phlohouse/phlo/commit/f6dd31ccdad15c600de838531f966c4185b4eeb6))
* **phlo-nessie, phlo-postgres:** retry logic, connection pooling, real branch diff ([#273](https://github.com/phlohouse/phlo/issues/273)) ([1b82ba1](https://github.com/phlohouse/phlo/commit/1b82ba1b0122fa98cc877724d4d6ba0f426f4dd9))


### Bug Fixes

* grant oidc to publish workflow callers ([#299](https://github.com/phlohouse/phlo/issues/299)) ([dc99747](https://github.com/phlohouse/phlo/commit/dc99747b3916e56ffe639ff179db919c211f0dbb))
* **phlo-iceberg:** fix cache, add partition transforms, deduplicate catalog properties ([#272](https://github.com/phlohouse/phlo/issues/272)) ([1a9e3df](https://github.com/phlohouse/phlo/commit/1a9e3dfe44a1ea96ff3de85b86f313b991cdb446))
* remove stale package-specific artifacts ([#275](https://github.com/phlohouse/phlo/issues/275)) ([7df8aa1](https://github.com/phlohouse/phlo/commit/7df8aa1bbbba5aec84bdf606fcae6e50c80f6d61))
* skip release-please if tag already exists ([1780edc](https://github.com/phlohouse/phlo/commit/1780edcd65c8eda41a39a9903b6d824afa3fb3f9))
* stabilize workshop integration runtime ([#297](https://github.com/phlohouse/phlo/issues/297)) ([3b73d93](https://github.com/phlohouse/phlo/commit/3b73d93be94481fbe94a9010f60fb22716c40e4a))
* unify release publish automation ([#298](https://github.com/phlohouse/phlo/issues/298)) ([2532f0e](https://github.com/phlohouse/phlo/commit/2532f0e1aa6cf049792f3ce82f92ebb8d48b859e))


### Documentation

* update ([c6b5252](https://github.com/phlohouse/phlo/commit/c6b52526f9687b412402bcba76448a4671299122))

## [0.6.0](https://github.com/phlohouse/phlo/compare/v0.5.0...v0.6.0) (2026-03-01)


### Features

* add core async operation and hook primitives ([#262](https://github.com/phlohouse/phlo/issues/262)) ([85f06a1](https://github.com/phlohouse/phlo/commit/85f06a1a9da783c3bc7363b3c99a6092dd1a5b0d))
* add decorator contract metadata for schema contracts ([#259](https://github.com/phlohouse/phlo/issues/259)) ([92eb1bc](https://github.com/phlohouse/phlo/commit/92eb1bce35ec4f6c12a5b9af14337d2c0691f483))
* add Phlo-native contracts for schema migration scaffolding ([#258](https://github.com/phlohouse/phlo/issues/258)) ([5c539ad](https://github.com/phlohouse/phlo/commit/5c539adf4cc2503b6cbe930699e5fa10d5ff9086))
* **discovery:** emit discovery observability lifecycle signals ([#234](https://github.com/phlohouse/phlo/issues/234)) ([#247](https://github.com/phlohouse/phlo/issues/247)) ([6747f71](https://github.com/phlohouse/phlo/commit/6747f7107e5dc46b6156f8d65994308673799f1e))
* expand TableStore protocol and add governance primitives ([#252](https://github.com/phlohouse/phlo/issues/252)) ([23d361d](https://github.com/phlohouse/phlo/commit/23d361d3fcd83debf9964e76f2025065869fb1e9))
* implement data migration CLI and contract-based scaffolding ([#261](https://github.com/phlohouse/phlo/issues/261)) ([18ea5c5](https://github.com/phlohouse/phlo/commit/18ea5c551adfe21e1b652e4a27cc6b8142b6e416))
* schema migration core primitives, providers, and CLI ([#253](https://github.com/phlohouse/phlo/issues/253)) ([c57bd3c](https://github.com/phlohouse/phlo/commit/c57bd3c7fcc28f19e9423bd4abcf7a2fb6b3a652))


### Bug Fixes

* add service discovery cache refresh/invalidation API ([#218](https://github.com/phlohouse/phlo/issues/218)) ([3c9a03c](https://github.com/phlohouse/phlo/commit/3c9a03c7c974eac14b0fba43b4746c7e4878560d))
* **ci:** skip release-please on release commits ([f94a710](https://github.com/phlohouse/phlo/commit/f94a7109c4cde86975a0d52f5ba019bb0a76b820))
* **cli:** improve services list error ux ([#216](https://github.com/phlohouse/phlo/issues/216)) ([d1ce2a6](https://github.com/phlohouse/phlo/commit/d1ce2a640daab0a5bb1bebc0fc49fcd40906ba12))
* honor plugins_auto_discover precedence ([#207](https://github.com/phlohouse/phlo/issues/207)) ([#220](https://github.com/phlohouse/phlo/issues/220)) ([f2e426b](https://github.com/phlohouse/phlo/commit/f2e426bf8f0f91db47c69cd443c24a7c2b68f64b))
* **plugins:** enforce safe teardown cleanup for [#232](https://github.com/phlohouse/phlo/issues/232) ([#240](https://github.com/phlohouse/phlo/issues/240)) ([a1bff6c](https://github.com/phlohouse/phlo/commit/a1bff6cdcd81fb5209f6d68e1e335038e2893167))
* **plugins:** invoke lifecycle hooks in discovery flow ([#206](https://github.com/phlohouse/phlo/issues/206)) ([#221](https://github.com/phlohouse/phlo/issues/221)) ([7bc5763](https://github.com/phlohouse/phlo/commit/7bc57632b556fede92eb3a3e32b2b67ded25f26e))
* **services:** clear disabled state when re-adding service ([#205](https://github.com/phlohouse/phlo/issues/205)) ([#217](https://github.com/phlohouse/phlo/issues/217)) ([fda2d67](https://github.com/phlohouse/phlo/commit/fda2d672a07e23daccbf053d904937f1235bf944))
* **services:** fail fast on invalid --profile in start ([#219](https://github.com/phlohouse/phlo/issues/219)) ([b57ea51](https://github.com/phlohouse/phlo/commit/b57ea513f30655041cb557f886a9260120038356))
* **services:** normalize enabled/disabled config lists ([#231](https://github.com/phlohouse/phlo/issues/231)) ([#242](https://github.com/phlohouse/phlo/issues/242)) ([257a8fb](https://github.com/phlohouse/phlo/commit/257a8fb44c86def344c1df7d6e7578abd8420373))
* stabilize dev package loading and logging compatibility ([594b8f7](https://github.com/phlohouse/phlo/commit/594b8f7d97cd7f16b6d3452c9eb53a311a3bb6b2))


### Performance Improvements

* add discovery and registry micro-benchmarks ([#237](https://github.com/phlohouse/phlo/issues/237)) ([#249](https://github.com/phlohouse/phlo/issues/249)) ([c843767](https://github.com/phlohouse/phlo/commit/c843767bc683b1564718b668962c251e28428874))


### Documentation

* **blog:** add data engineering fundamentals series ([#251](https://github.com/phlohouse/phlo/issues/251)) ([f7c9fda](https://github.com/phlohouse/phlo/commit/f7c9fda8e7a46094ea11f0a4c56bafef1c4ebef4))
* retire legacy blog and add data migration docs ([#263](https://github.com/phlohouse/phlo/issues/263)) ([53ff747](https://github.com/phlohouse/phlo/commit/53ff747bc969d581d8f8388f2c665adc72230284))
* sync core behavior docs for services and discovery ([#227](https://github.com/phlohouse/phlo/issues/227)) ([#241](https://github.com/phlohouse/phlo/issues/241)) ([e2a2e4d](https://github.com/phlohouse/phlo/commit/e2a2e4d9b59be391b8f5e26712b14c4a35bd0001))

## [0.5.0](https://github.com/phlohouse/phlo/compare/v0.4.0...v0.5.0) (2026-02-18)


### ⚠ BREAKING CHANGES

* CascadeError, CascadeConfigError, etc. renamed to PhloError, PhloConfigError
* Remove phlo contracts module in favor of dbt native governance
    - Delete src/phlo/contracts/ directory
    - Delete phlo contract CLI command
    - Delete contracts tests
    - Rely on dbt contracts, freshness, and tests for governance
* Complete removal of DuckLake architecture

### Features

* add --dev mode to phlo services CLI and glucose-platform example ([5a7af3d](https://github.com/phlohouse/phlo/commit/5a7af3d241588602d09b6952a230bd89c7a060ce))
* add audit documentation files ([#23](https://github.com/phlohouse/phlo/issues/23)) ([714ff32](https://github.com/phlohouse/phlo/commit/714ff323f8982119397fb7935f0434f9a64b30a6))
* add automatic dbt transform discovery to framework ([d2e25c3](https://github.com/phlohouse/phlo/commit/d2e25c3908666c8f6dbce8c8e106a413ce927461))
* add CASCADE_HOST_PLATFORM for macOS Docker executor stability ([ef8e8bf](https://github.com/phlohouse/phlo/commit/ef8e8bff620e435e97d51aac483460c38053b8cd))
* add configurable merge strategies ([ecbf06c](https://github.com/phlohouse/phlo/commit/ecbf06c1a721968e32aeaf9cdcf869ea18132547))
* add docker services management and fix materialize command ([c2f2066](https://github.com/phlohouse/phlo/commit/c2f206604996c1dc7a53f0b2eb53668085d8f33e))
* add GitHub data ingestion and improve asset naming ([8107b9d](https://github.com/phlohouse/phlo/commit/8107b9df9ad3823a3c995379380145423c3dfb6e))
* add github-stats phlo example ([d95db6a](https://github.com/phlohouse/phlo/commit/d95db6a4399310cc92a2c9dc6bbd3febd7792d15))
* add hook bus and update plugins to use them ([#111](https://github.com/phlohouse/phlo/issues/111)) ([e40d438](https://github.com/phlohouse/phlo/commit/e40d438f76318e3cf012aabead9828797b776568))
* add infrastructure configuration to phlo.yaml ([85bba8c](https://github.com/phlohouse/phlo/commit/85bba8c48b2e2dc8df4f0993032113fdb638d863))
* add Nessie branching support and auto dbt compile ([4ed09b8](https://github.com/phlohouse/phlo/commit/4ed09b8790e719edcd27e071c6f4751fc03d95d9))
* add NessieResource and auto-init branches on startup ([319c14b](https://github.com/phlohouse/phlo/commit/319c14bf533e31107e1529255a471cbe2d6b48a5))
* add OpenMetadata data catalog integration ([#18](https://github.com/phlohouse/phlo/issues/18)) ([b3ee351](https://github.com/phlohouse/phlo/commit/b3ee3518490289a3ce967f7e9887d466f4acf960))
* add Pandera validation for ingestion and fact tables ([#19](https://github.com/phlohouse/phlo/issues/19)) ([de15213](https://github.com/phlohouse/phlo/commit/de1521386ea0a6dccd22dc2f35cec40720a712ef))
* add PhloSchema base class and dbt model Pandera generation ([dbef335](https://github.com/phlohouse/phlo/commit/dbef33549b7d8d35f37f64893778ce644bf2167b))
* add proper kind icons for assets in Dagster UI ([b4da599](https://github.com/phlohouse/phlo/commit/b4da5999fb2d42f0708118714eb4ecd75f0c625a))
* add Pydantic validation for asset outputs ([#7](https://github.com/phlohouse/phlo/issues/7)) ([bb16d99](https://github.com/phlohouse/phlo/commit/bb16d99b28b559a5a3a8388818ad08ef70a322e2))
* add sqruff linting tool ([#24](https://github.com/phlohouse/phlo/issues/24)) ([8e1f88f](https://github.com/phlohouse/phlo/commit/8e1f88f572bf557e32eeda701f0f4dfd75903b67))
* add Trino driver to Superset image ([96d18c4](https://github.com/phlohouse/phlo/commit/96d18c454d5cb07cc8d523a555c1a3ce238c812b))
* added a dedicated image for the hub UI  ([#3](https://github.com/phlohouse/phlo/issues/3)) ([5a4458f](https://github.com/phlohouse/phlo/commit/5a4458fd0b9b4aaaa391ac6c879003892db16c00))
* advanced reconciliation checks ([#128](https://github.com/phlohouse/phlo/issues/128)) ([7f998c0](https://github.com/phlohouse/phlo/commit/7f998c0b512cf583cb27dce9586b68431854faee))
* airbyte service ([681093b](https://github.com/phlohouse/phlo/commit/681093b128aaaafe022464558355f9c03e92ec7c))
* **api:** implement API layer automation per spec 007 ([95c1f99](https://github.com/phlohouse/phlo/commit/95c1f99a720f7fceee0551cffc5c977e847df79a))
* auto-configure services for plug-and-play installation ([#119](https://github.com/phlohouse/phlo/issues/119)) ([d553c9a](https://github.com/phlohouse/phlo/commit/d553c9a010641a35b26886734ba325eb01477048))
* auto-publish dbt marts to Postgres for BI ([d495e8c](https://github.com/phlohouse/phlo/commit/d495e8c7017c72e9f85f91f18fef1b12ce6600b3))
* blog posts ([42742c2](https://github.com/phlohouse/phlo/commit/42742c29d60e815bfe1e5f56cee9973f94bb1655))
* **catalog:** implement OpenMetadata integration per spec 009 ([1cbd8ac](https://github.com/phlohouse/phlo/commit/1cbd8ac0fc651b26525054dd4655558d55466921))
* centralized configuration management (AUDIT.md tasks 11-13) ([#6](https://github.com/phlohouse/phlo/issues/6)) ([2058b4e](https://github.com/phlohouse/phlo/commit/2058b4ec51e69b94989b3dff8bd19d2cc90b9cb1))
* CLI hardening: services refactor + scaffold without TODOs ([#70](https://github.com/phlohouse/phlo/issues/70)) ([006c272](https://github.com/phlohouse/phlo/commit/006c272d3d115cb2ed0db80d2ab590c1871b5a5e))
* **cli:** add restart command and fix --profile flag behavior ([#96](https://github.com/phlohouse/phlo/issues/96)) ([dcdea71](https://github.com/phlohouse/phlo/commit/dcdea714341a8c9afa3fa15abe4bacfae38017e6))
* **cli:** generate pandera schemas from dlt inference (phlo-nwk.3.5) ([#78](https://github.com/phlohouse/phlo/issues/78)) ([27f6b92](https://github.com/phlohouse/phlo/commit/27f6b92efcc8010a71d880d6d29a997a2272b0f4))
* **cli:** implement CLI commands per spec 002 ([58633d0](https://github.com/phlohouse/phlo/commit/58633d00e1873ddd51e4ff6ebded1bbe63839a46))
* **cli:** implement schema catalog and data contracts per specs 004 and 010 ([a650563](https://github.com/phlohouse/phlo/commit/a65056366524c06b867b5da321160497b449fa98))
* **cli:** scaffold publishing.yaml ([#72](https://github.com/phlohouse/phlo/issues/72)) ([3481ea2](https://github.com/phlohouse/phlo/commit/3481ea2c9664b26c4630d4880afa855c0b16f930))
* correct grouping + move compiled SQL to metadata ([#66](https://github.com/phlohouse/phlo/issues/66)) ([49751f8](https://github.com/phlohouse/phlo/commit/49751f8e5abf3f19a256aa3f09c869b8ff755c8b))
* datahub ([4b73c88](https://github.com/phlohouse/phlo/commit/4b73c88ae2d1fe203ed2ccf554d2bc11944dd5d4))
* datahub ([5690b40](https://github.com/phlohouse/phlo/commit/5690b4022cf32ecdae3b0db7213b30aa2717536c))
* docs ([d5c7d11](https://github.com/phlohouse/phlo/commit/d5c7d1129496a57566faaa5c98f7cdbf8e537322))
* docs ([00ca3fb](https://github.com/phlohouse/phlo/commit/00ca3fbf763a4b6b86ab45b6e6e8f97256b6fc57))
* DuckDB connection pooling and error handling conventions (AUDIT.md tasks 15-16) ([#8](https://github.com/phlohouse/phlo/issues/8)) ([52e68e8](https://github.com/phlohouse/phlo/commit/52e68e86530768b1cf63518d3e65ea28e1653457))
* great expectations ([943f40e](https://github.com/phlohouse/phlo/commit/943f40e946b6b3815f688add521178e3873296b5))
* hub ([#1](https://github.com/phlohouse/phlo/issues/1)) ([085f49a](https://github.com/phlohouse/phlo/commit/085f49ac25bc41beb9b000450b99e6e1569d94c7))
* **iceberg,trino:** add table maintenance and caching ([#118](https://github.com/phlohouse/phlo/issues/118)) ([8eab4e6](https://github.com/phlohouse/phlo/commit/8eab4e64499070d3886cf135821ab2676473ab5c))
* **iceberg:** add maintenance observability ([#127](https://github.com/phlohouse/phlo/issues/127)) ([de4d0e2](https://github.com/phlohouse/phlo/commit/de4d0e204317d55a272e1378eef8d2ae4c8faa77))
* implement daily partitioning for glucose data (AUDIT.md task 24) ([#11](https://github.com/phlohouse/phlo/issues/11)) ([9f15937](https://github.com/phlohouse/phlo/commit/9f159373590576fd44843a604e90d884374677a6))
* implement idempotent ingestion with merge/upsert at raw layer ([#17](https://github.com/phlohouse/phlo/issues/17)) ([55a5d3e](https://github.com/phlohouse/phlo/commit/55a5d3e42c3dd39d91efba29d9eb8855988a9e1c))
* implement plug-and-play capability model across packages ([#201](https://github.com/phlohouse/phlo/issues/201)) ([4b4cab0](https://github.com/phlohouse/phlo/commit/4b4cab03d0b737507f7c1abec08bfcd94b0a1c10))
* **ingestion:** add strict_validation config and remove deprecated code ([#87](https://github.com/phlohouse/phlo/issues/87)) ([0188d12](https://github.com/phlohouse/phlo/commit/0188d12deceb037f15cfd9864f88b48564383403))
* **ingestion:** auto-inject metadata columns into ingested data ([564f99a](https://github.com/phlohouse/phlo/commit/564f99a9f84473d37a1624f76a753328ee8e4d80))
* initial refactor ([#20](https://github.com/phlohouse/phlo/issues/20)) ([992fa9e](https://github.com/phlohouse/phlo/commit/992fa9e1b517d9fe2dea17c81034aac072003618))
* introduce capability primitives and orchestrator adapters ([#150](https://github.com/phlohouse/phlo/issues/150)) ([d04c8c7](https://github.com/phlohouse/phlo/commit/d04c8c7e3685b0067c19a20fe5ce5aa3c22f1fb7))
* introduce golden-path e2e workflow test ([#132](https://github.com/phlohouse/phlo/issues/132)) ([ab165b4](https://github.com/phlohouse/phlo/commit/ab165b46d581f01cce235cbbf9fd644e02297a3c))
* limit datetime coercion ([#60](https://github.com/phlohouse/phlo/issues/60)) ([e043490](https://github.com/phlohouse/phlo/commit/e043490c735d563444d10cf34748e2b20a668b9c))
* **logging:** logging improvements ([#149](https://github.com/phlohouse/phlo/issues/149)) ([b35400d](https://github.com/phlohouse/phlo/commit/b35400dcf6e69fafc46fd82309aed0d426b482ea))
* logo ([18e045a](https://github.com/phlohouse/phlo/commit/18e045a65359c2415476d779e857cda58d37ff3d))
* make check ([#133](https://github.com/phlohouse/phlo/issues/133)) ([86ddbf7](https://github.com/phlohouse/phlo/commit/86ddbf797b7a036b2b9a17355329373e658572d3))
* marquez ([6fd0511](https://github.com/phlohouse/phlo/commit/6fd0511d0413b2594acfd19d33444cb3e9a125c2))
* migrate from basedpyright to ty typechecker ([#120](https://github.com/phlohouse/phlo/issues/120)) ([2451b24](https://github.com/phlohouse/phlo/commit/2451b24d9a3ccb8d00de1c9ec883b2434a5d4893))
* migrate to asset-based Dagster architecture with Airbyte integration ([44f8014](https://github.com/phlohouse/phlo/commit/44f8014cded475584b2c9948fe15935ac33f1aad))
* move dbt project under workflows ([#146](https://github.com/phlohouse/phlo/issues/146)) ([abe886d](https://github.com/phlohouse/phlo/commit/abe886db31525ce5cb8de9083ad759841081c077))
* nightscout airbyte ([02ccfd6](https://github.com/phlohouse/phlo/commit/02ccfd65b3911254c771731ef9ad92434ac7c82f))
* **observability:** implement metrics, alerting, and lineage per spec 005 ([de3f44f](https://github.com/phlohouse/phlo/commit/de3f44fb16d82ea061e029844d11c7e29866af09))
* Observatory as core with plugin DX improvements ([#99](https://github.com/phlohouse/phlo/issues/99)) ([d881b73](https://github.com/phlohouse/phlo/commit/d881b7300c41df076fe4070db0f2c14a384ea484))
* observatory extensions ([#161](https://github.com/phlohouse/phlo/issues/161)) ([638d83f](https://github.com/phlohouse/phlo/commit/638d83f8bf0868ca5f05ac64fd6718497332d2b2))
* observatory UI redesign (shadcn Lyra preset) ([#79](https://github.com/phlohouse/phlo/issues/79)) ([dc6d469](https://github.com/phlohouse/phlo/commit/dc6d469ee86e917e8ecc156f9be3fa82c2c9f4cf))
* **observatory:** add authentication and real-time polling ([#91](https://github.com/phlohouse/phlo/issues/91)) ([8a9bb8f](https://github.com/phlohouse/phlo/commit/8a9bb8f6aa88eb852f3810b90b00fa9bb7ca0001))
* **observatory:** add Loki log querying server functions ([#94](https://github.com/phlohouse/phlo/issues/94)) ([b38d02a](https://github.com/phlohouse/phlo/commit/b38d02a1e75e4d9bb724c6f4c9b976ef92448d96))
* **observatory:** add responsive layout for mobile and tablet ([#90](https://github.com/phlohouse/phlo/issues/90)) ([ad81680](https://github.com/phlohouse/phlo/commit/ad81680cb82ad033ff4ba9381fab6ab678645e85))
* **observatory:** add saved queries and bookmarks ([#88](https://github.com/phlohouse/phlo/issues/88)) ([319280d](https://github.com/phlohouse/phlo/commit/319280d0e10e9cd0ccbf0a7b4255f9dad74f86f1))
* **observatory:** add server-side metadata caching ([#84](https://github.com/phlohouse/phlo/issues/84)) ([0caed77](https://github.com/phlohouse/phlo/commit/0caed77f4bd94459d6ec46be230d78f7bb75c335))
* **observatory:** add structured logging with Pino ([#93](https://github.com/phlohouse/phlo/issues/93)) ([b82534d](https://github.com/phlohouse/phlo/commit/b82534d55b646544d00679ed23a7e3ebe322019c))
* **observatory:** add visual diff view between pipeline stages ([#86](https://github.com/phlohouse/phlo/issues/86)) ([ad53974](https://github.com/phlohouse/phlo/commit/ad53974567e311a3580f4bd2b0011cc6be604b84))
* **observatory:** enhance command palette with table/column search ([#83](https://github.com/phlohouse/phlo/issues/83)) ([c12366f](https://github.com/phlohouse/phlo/commit/c12366f51c439ef33c4730752f41f6e060084a76))
* **observatory:** implement quality endpoints ([#74](https://github.com/phlohouse/phlo/issues/74)) ([0a19668](https://github.com/phlohouse/phlo/commit/0a1966868d531e33f7b9dfd79d0e1100e98cef1e))
* **observatory:** Initial Implementation ([#52](https://github.com/phlohouse/phlo/issues/52)) ([5f54eaf](https://github.com/phlohouse/phlo/commit/5f54eaf1702bb6116f98aca481da3adcb33afe21))
* **observatory:** inline contributing rows with pagination ([#82](https://github.com/phlohouse/phlo/issues/82)) ([3b8e2c5](https://github.com/phlohouse/phlo/commit/3b8e2c5d6397f13b6df47aa3ed78cf22e7f2e403))
* **observatory:** make Data Explorer branch-aware (phlo-nwk.1.2) ([#77](https://github.com/phlohouse/phlo/issues/77)) ([487d241](https://github.com/phlohouse/phlo/commit/487d241cbe69372bb7e67af01cfddabb462816d5))
* **observatory:** quality center drilldown ([#75](https://github.com/phlohouse/phlo/issues/75)) ([bfe1c16](https://github.com/phlohouse/phlo/commit/bfe1c163bcef7b9a74645414b4a9aeef9d465e30))
* **observatory:** settings and query guardrails ([#81](https://github.com/phlohouse/phlo/issues/81)) ([0fef4e5](https://github.com/phlohouse/phlo/commit/0fef4e530a91b7a1ec359e53952e5d2256ec611d))
* **observatory:** virtualized table browser with search and keyboard nav ([#85](https://github.com/phlohouse/phlo/issues/85)) ([e109015](https://github.com/phlohouse/phlo/commit/e109015b74ce8176aef235bf7e5392d0465a5e2c))
* openmetadata dbt ([41cc345](https://github.com/phlohouse/phlo/commit/41cc3450e9ecc9be83e23892c564d2e90d700104))
* partition-scoped checks + failure sampling ([#63](https://github.com/phlohouse/phlo/issues/63)) ([78b7eaf](https://github.com/phlohouse/phlo/commit/78b7eaff8e55e4c1bb2df8c7f2b7f3ef8f548b20))
* PatternCheck and Github helpers ([7668dae](https://github.com/phlohouse/phlo/commit/7668dae67aae6d548f00ff8e866141a1ff46e1d2))
* **phlo-930:** Unified Plugin System with Registry ([#98](https://github.com/phlohouse/phlo/issues/98)) ([86b2ec8](https://github.com/phlohouse/phlo/commit/86b2ec83cfdca9b986ef754ee8d5710f88235164))
* **plugins:** activate plugin system with CLI and example package per spec 006 ([a519d4a](https://github.com/phlohouse/phlo/commit/a519d4ae1b919c4c7bd3362973ac0e4e271b25fc))
* publish to postgres ([fb8337b](https://github.com/phlohouse/phlo/commit/fb8337bed3fb437c65e911f5a3702339aa98e0ab))
* **quality:** add reconciliation checks for cross-table validation ([#89](https://github.com/phlohouse/phlo/issues/89)) ([372fbe8](https://github.com/phlohouse/phlo/commit/372fbe877cf3582fe8db95e54c91220bd1aa8475))
* **quality:** check naming + metadata contract ([#57](https://github.com/phlohouse/phlo/issues/57)) ([c0a5f9a](https://github.com/phlohouse/phlo/commit/c0a5f9ab7007b4b66883ec68833f36c4cb96bbcd))
* **quality:** emit pandera and dbt asset checks ([#73](https://github.com/phlohouse/phlo/issues/73)) ([39185fb](https://github.com/phlohouse/phlo/commit/39185fb64f50205ec3332caab2afc23fb96fc5d4))
* **quality:** implement [@phlo](https://github.com/phlo).quality decorator per spec 003 ([94a919d](https://github.com/phlohouse/phlo/commit/94a919da88c6e5be8b544789fe14ea9d1d319f47))
* refactor to dlt and partitions ([#12](https://github.com/phlohouse/phlo/issues/12)) ([d5872a6](https://github.com/phlohouse/phlo/commit/d5872a6a709031377d31ebd6ada55b239ce822e2))
* register phlo-api service plugin ([#121](https://github.com/phlohouse/phlo/issues/121)) ([a80cd05](https://github.com/phlohouse/phlo/commit/a80cd0557188fada1df9ec28abc24df373d919e8))
* **schemas:** add Trino-to-Pandas type mapping utilities ([a451ddb](https://github.com/phlohouse/phlo/commit/a451ddbdde1746e6b6a25a9f629c01e9b6953468))
* **security:** add enterprise security configuration options ([#117](https://github.com/phlohouse/phlo/issues/117)) ([113e7a3](https://github.com/phlohouse/phlo/commit/113e7a3091f5be87faa5818251b65ae39f15b2c4))
* standardise env config and add env export ([#130](https://github.com/phlohouse/phlo/issues/130)) ([1161154](https://github.com/phlohouse/phlo/commit/1161154f7a414aa6facd0bbfeeb5ffe3d2cdbb68))
* TanStack Table migration ([#80](https://github.com/phlohouse/phlo/issues/80)) ([6065af0](https://github.com/phlohouse/phlo/commit/6065af0aafee550b47dd47161b1959db9307bebe))
* **testing:** implement testing infrastructure per spec 001 ([a0caba9](https://github.com/phlohouse/phlo/commit/a0caba9a195439972f5ce921ccec900903531141))
* **test:** integration tests ([#126](https://github.com/phlohouse/phlo/issues/126)) ([8fde907](https://github.com/phlohouse/phlo/commit/8fde907f3f02655e93ac82bdc56f7cccf41cb148))
* trino password ([dbdad69](https://github.com/phlohouse/phlo/commit/dbdad692ba913530b2ff59924717e7544b1becac))
* updates ([7ac003f](https://github.com/phlohouse/phlo/commit/7ac003f5d36648c8f002352b13779327c23aaab1))
* updates ([8410e7f](https://github.com/phlohouse/phlo/commit/8410e7ffb775572e08a63f4c788b958603a04cc1))
* **validate:** warn when partition_date is declared but unused ([0b14e81](https://github.com/phlohouse/phlo/commit/0b14e815f803673c7c8e17affb78727686ef8890))
* warn vs blocking severity policy ([#62](https://github.com/phlohouse/phlo/issues/62)) ([f2080c7](https://github.com/phlohouse/phlo/commit/f2080c71ca90d7e4ee39173a1cc5656ad6ad10dc))


### Bug Fixes

* add automatic schema evolution for new columns in merge_to_table ([29c8ae4](https://github.com/phlohouse/phlo/commit/29c8ae486c059699d8ad3002947a644e8e744bfb))
* add column reordering before schema casting in merge_to_table ([4b3f9ca](https://github.com/phlohouse/phlo/commit/4b3f9caf90375141173913ba97120de7dd43e6b2))
* add contents:read permission for checkout ([1083cac](https://github.com/phlohouse/phlo/commit/1083cac5847490896a39f948bd3a265cabe6fb7a))
* add per-file ignores and skip dbt-dependent tests in CI ([b7bb360](https://github.com/phlohouse/phlo/commit/b7bb3603f1a4e9b4cc0f1ea1054adf3b80acafe3))
* asset checks ([46b1f1f](https://github.com/phlohouse/phlo/commit/46b1f1f41d525895f1b6a529e21c811a1e9814f1))
* correct DLT usage pattern in workflow development guide ([#16](https://github.com/phlohouse/phlo/issues/16)) ([d690c23](https://github.com/phlohouse/phlo/commit/d690c23674b12a520abced719e93f10b9642c410))
* correct merge_config parameter in ingestion workflows ([e059452](https://github.com/phlohouse/phlo/commit/e059452bc2a9f233d2b4757bb6bdec3cd2c00b57))
* correct readme.md case to README.md in pyproject.toml ([bf6968d](https://github.com/phlohouse/phlo/commit/bf6968d4d751bf1e061ecdbbbddc6e36748972f1))
* dbt transforms for glucose-platform example ([ecbf499](https://github.com/phlohouse/phlo/commit/ecbf49939e366af3d344d1c9c6a7872c662e5b18))
* **dbt:** ensure translator description is always string ([#56](https://github.com/phlohouse/phlo/issues/56)) ([80e8000](https://github.com/phlohouse/phlo/commit/80e80005e3808335104b4ec736afbb2d6a6348a0))
* **deps:** update dependency bcrypt to &gt;=4.3.0,&lt;4.4.0 ([#38](https://github.com/phlohouse/phlo/issues/38)) ([790895a](https://github.com/phlohouse/phlo/commit/790895afeec99eb9f416dd70ffa9f6c5896dc7a3))
* **deps:** update dependency bcrypt to v5 ([#50](https://github.com/phlohouse/phlo/issues/50)) ([759f8ff](https://github.com/phlohouse/phlo/commit/759f8ff956c63fd6642b6514b9f1665cdd2556ce))
* **deps:** update observatory-js ([#115](https://github.com/phlohouse/phlo/issues/115)) ([f0d7bd1](https://github.com/phlohouse/phlo/commit/f0d7bd156382db63b60fa2ffcf5e979ca90e081e))
* **deps:** update observatory-js ([#154](https://github.com/phlohouse/phlo/issues/154)) ([d9bb1cf](https://github.com/phlohouse/phlo/commit/d9bb1cff10827253e2af1e7f2276cd27be6287bd))
* docker exec working directory and volume mount configuration ([09b9f5c](https://github.com/phlohouse/phlo/commit/09b9f5c995650ef7de279c51664c342780ec41ed))
* Docker restart resilience and subprocess crashes ([#2](https://github.com/phlohouse/phlo/issues/2)) ([e4c5c92](https://github.com/phlohouse/phlo/commit/e4c5c926030581c5f4aa5276bc4c28309ea25fab))
* fix exports and remove print() ([#67](https://github.com/phlohouse/phlo/issues/67)) ([9a6f6f5](https://github.com/phlohouse/phlo/commit/9a6f6f5d3568688362132cc8de412ff5b9eb3838))
* fixes ([a7ac3e2](https://github.com/phlohouse/phlo/commit/a7ac3e216927d97d07caf3c21203d925fbf58733))
* glucose demo ([ae5a9b9](https://github.com/phlohouse/phlo/commit/ae5a9b9ee3e5fe36384047db020d99521877e36e))
* handle ValueError in arrow table casting ([812262c](https://github.com/phlohouse/phlo/commit/812262c00669440c1f39f848d1c28dc990bcf4ef))
* harden runtime service and CLI reliability ([#184](https://github.com/phlohouse/phlo/issues/184)) ([9677ef6](https://github.com/phlohouse/phlo/commit/9677ef651f9e7383d69df0e44b414fed3f08f95c))
* **iceberg:** stabilize integration endpoint resolution ([#189](https://github.com/phlohouse/phlo/issues/189)) ([c74d826](https://github.com/phlohouse/phlo/commit/c74d8264f4706b842088bc92f17120c147e14ae3))
* ignore test_quality.py in CI (imports non-existent module) ([9a832b2](https://github.com/phlohouse/phlo/commit/9a832b23f1a53fc97230fc7e48049abf4935c1af))
* import DbtCliResource at module level for type resolution ([ec27f73](https://github.com/phlohouse/phlo/commit/ec27f733be03fe6c3b7129955de871244a1e18fc))
* improve Nessie sensors and apply ruff formatting ([1b69ce2](https://github.com/phlohouse/phlo/commit/1b69ce2ddb2795977e64495d7336d175b25e5fa0))
* linting and type checking issues ([#9](https://github.com/phlohouse/phlo/issues/9)) ([0fc5d3f](https://github.com/phlohouse/phlo/commit/0fc5d3ffa283fc07d680c6988e231d0c0a6eb54e))
* make sure dbt compile is run ([7c81740](https://github.com/phlohouse/phlo/commit/7c81740cf7be172f72c1a5d00a171e4ecdeedba8))
* mark more tests as integration and format code ([836e107](https://github.com/phlohouse/phlo/commit/836e10733ee3924fc2e047e9ca8b90bdc1f7038f))
* **metrics:** replace placeholder runtime collector logic ([#190](https://github.com/phlohouse/phlo/issues/190)) ([32b5278](https://github.com/phlohouse/phlo/commit/32b5278dbff4910f510cd00206e8f3aa59969d03))
* **observatory:** add QueryClientProvider for SSR ([#92](https://github.com/phlohouse/phlo/issues/92)) ([69e6582](https://github.com/phlohouse/phlo/commit/69e65821f081063857bcad6475a0f1e0fc879325))
* **observatory:** cache plugin registry responses ([00f862b](https://github.com/phlohouse/phlo/commit/00f862b6d201b8fe83c5e3754d14028c0257d62d))
* **observatory:** harden service discovery and plugins fallback ([52858a1](https://github.com/phlohouse/phlo/commit/52858a14f3ae7ede4d03f35568307363a5eeab2e))
* openlineage ([9defd1d](https://github.com/phlohouse/phlo/commit/9defd1d8cda769234fc1ee00bff1e9865e4928fc))
* openmetadata trino ([ad8b506](https://github.com/phlohouse/phlo/commit/ad8b5065d692d318749d0fbe3f85c69d966d55b5))
* ports and datasource ([6bb90ac](https://github.com/phlohouse/phlo/commit/6bb90ac523535d574656fbc924c4ca9eede0e390))
* postgres publish for marts and schema alignment ([4c21a79](https://github.com/phlohouse/phlo/commit/4c21a7914443a28a3e4285f5a2704ca583777907))
* quality/test behavior and observatory settings typing ([#179](https://github.com/phlohouse/phlo/issues/179)) ([4fbe108](https://github.com/phlohouse/phlo/commit/4fbe1087fb908dbbebd87c0980a3eab291afbf66))
* remove GitHub models from glucose-platform example ([06a2c17](https://github.com/phlohouse/phlo/commit/06a2c17b1e7262d83c853a1058f9a8a75e3ff629))
* remove type hint from dbt_assets to avoid annotation resolution ([b0f75eb](https://github.com/phlohouse/phlo/commit/b0f75ebc6ba59f4ed2598008670e92ffbed3537d))
* repair 12 failing unit tests ([198fa1d](https://github.com/phlohouse/phlo/commit/198fa1dbcdbab898a5e269d701eac4704ec9c4ff))
* resolve Generator type annotation error in dbt discovery ([24b54a3](https://github.com/phlohouse/phlo/commit/24b54a3e399e1457cff37ff6f5faa82663458431))
* resolve lint errors for CI ([ed4dc9e](https://github.com/phlohouse/phlo/commit/ed4dc9e5b80f0e2e288af4097791b04148b99287))
* resolve type-check and sql-lint errors ([088d6f0](https://github.com/phlohouse/phlo/commit/088d6f00b5edaaa8c957dff123ace17ebacbf7d8))
* stabilize release + runnable lakehouse/docs flow ([#171](https://github.com/phlohouse/phlo/issues/171)) ([a63b8bd](https://github.com/phlohouse/phlo/commit/a63b8bdac4629714397253679a3a0ce1523a345a))
* superset ([c322959](https://github.com/phlohouse/phlo/commit/c32295918ca05f6d40ff8951ee59b07bdb05d86a))
* superset setup ([adb9877](https://github.com/phlohouse/phlo/commit/adb98773666a7c960988a099e939638f957a5bca))
* suppress pyiceberg Pydantic v2.12 deprecation warnings ([#131](https://github.com/phlohouse/phlo/issues/131)) ([7095974](https://github.com/phlohouse/phlo/commit/7095974f540edd029f838cd0fb2aafd40a86072a))
* update pyiceberg expression import from IsIn to In ([6dfbc2e](https://github.com/phlohouse/phlo/commit/6dfbc2e12dda798f369e0f2a2ea4ea7f1132f60b))
* use versioning prerelease for alpha releases ([7a007dc](https://github.com/phlohouse/phlo/commit/7a007dc1ff4c195e8b8b3945e8be46204e97b57d))


### Documentation

* add badges, update install to use uv/PyPI ([48bfd3c](https://github.com/phlohouse/phlo/commit/48bfd3c781764bed7917f651877a2ba57d29d83f))
* add comprehensive audit compliance review ([#27](https://github.com/phlohouse/phlo/issues/27)) ([0288819](https://github.com/phlohouse/phlo/commit/0288819f5d4503f66b635639eaa5d145b6d31616))
* add comprehensive documentation for all components ([442ff81](https://github.com/phlohouse/phlo/commit/442ff81d3322925829ea177dea0d5d98d15cb61c))
* add comprehensive plan for making Cascade an installable package ([#29](https://github.com/phlohouse/phlo/issues/29)) ([79bffc0](https://github.com/phlohouse/phlo/commit/79bffc0b6db394ba6bcc663dc189012bf6feff5e))
* add comprehensive PRD for FastAPI to PostgREST migration ([#28](https://github.com/phlohouse/phlo/issues/28)) ([78847e5](https://github.com/phlohouse/phlo/commit/78847e5b82b1994aef4bb0530c051604cd21fcd3))
* add docs ([#199](https://github.com/phlohouse/phlo/issues/199)) ([ae70feb](https://github.com/phlohouse/phlo/commit/ae70feb812080524b92473daf133c1e8c925aa69))
* add google-style docstrings for root tests ([#198](https://github.com/phlohouse/phlo/issues/198)) ([89f2827](https://github.com/phlohouse/phlo/commit/89f2827c640094bbc53332841b27e17de1d9d21a))
* address AUDIT.md tasks 17-22 ([#10](https://github.com/phlohouse/phlo/issues/10)) ([1bfcd4c](https://github.com/phlohouse/phlo/commit/1bfcd4cca03318a5804244f8f72596f25a99baea))
* **adr:** add retrospective decisions ([#76](https://github.com/phlohouse/phlo/issues/76)) ([7443662](https://github.com/phlohouse/phlo/commit/744366221251080b5cc86add90c4069ce27c7f7a))
* align docs with current CLI and plugin entry points ([#195](https://github.com/phlohouse/phlo/issues/195)) ([e9e460d](https://github.com/phlohouse/phlo/commit/e9e460d9abcf5f1cc8cd29da64d046e8c5d33cb3))
* **blog:** humanise writing style across blog series ([#178](https://github.com/phlohouse/phlo/issues/178)) ([59498c0](https://github.com/phlohouse/phlo/commit/59498c0a4548882bf526d1994ba0be3d8cf112e6))
* **blog:** updates ([#163](https://github.com/phlohouse/phlo/issues/163)) ([4b4f54f](https://github.com/phlohouse/phlo/commit/4b4f54f1f6688ed7c6f93defa5418f31cfc3f7c0))
* clean quickstart and blog structure updates ([#187](https://github.com/phlohouse/phlo/issues/187)) ([9b1814f](https://github.com/phlohouse/phlo/commit/9b1814f259c0099a4ad7ceda45764dc173137059))
* clean up and reorganize documentation ([ace7660](https://github.com/phlohouse/phlo/commit/ace76603c3c2a164577814a6cf17eec347e7cd2f))
* comprehensive usability audit with recommendations ([#22](https://github.com/phlohouse/phlo/issues/22)) ([c9c7d10](https://github.com/phlohouse/phlo/commit/c9c7d105091a30e92d6bd46b20b494e1bc2a1146))
* create comprehensive quality checks catalog ([#155](https://github.com/phlohouse/phlo/issues/155)) ([0782207](https://github.com/phlohouse/phlo/commit/078220744a0c9ab7087b545aa0a49297227743ab))
* document dbt-to-Pandera schema generation feature ([#156](https://github.com/phlohouse/phlo/issues/156)) ([33fcdda](https://github.com/phlohouse/phlo/commit/33fcdda4f9edd4bcd295e112c3b8231eda0eecb7))
* **examples:** add complete test examples using phlo.testing fixtures ([6b68652](https://github.com/phlohouse/phlo/commit/6b68652247838d282b00e81d5416f63fda5a085b))
* fix weather example to use DLT and add documentation index ([#15](https://github.com/phlohouse/phlo/issues/15)) ([2a9a179](https://github.com/phlohouse/phlo/commit/2a9a17909ce02fa17579494e07cac53ae3ae1d3f))
* fold in work-style, git safety, build/test, and tools guidance ([99110ac](https://github.com/phlohouse/phlo/commit/99110acb280a879460182995a373859cc9dda40f))
* refactor README to follow best practices ([#25](https://github.com/phlohouse/phlo/issues/25)) ([4a7b4d5](https://github.com/phlohouse/phlo/commit/4a7b4d58ac89ed69e9a918d951b242c86f059fa9))
* refresh AGENTS guidance ([#144](https://github.com/phlohouse/phlo/issues/144)) ([05b8684](https://github.com/phlohouse/phlo/commit/05b8684b4f56c2516af73a4311f08d1194ff85c1))
* remove license badge ([9e02626](https://github.com/phlohouse/phlo/commit/9e0262616c5b3166fedc843055706041e80cdd83))
* reorganize documentation into logical directory structure ([#26](https://github.com/phlohouse/phlo/issues/26)) ([b921510](https://github.com/phlohouse/phlo/commit/b921510919d6c4d054a4f8bdc616275246c92575))
* simplify README and move planning docs to specs/ ([9b46f4a](https://github.com/phlohouse/phlo/commit/9b46f4a41862902d86e125853cb7aa90174cbaa2))
* standardise google-style docstrings across codebase ([#197](https://github.com/phlohouse/phlo/issues/197)) ([fb362d3](https://github.com/phlohouse/phlo/commit/fb362d3207293e81961fa7ed815b4e30d2c3653b))
* update all documentation ([#129](https://github.com/phlohouse/phlo/issues/129)) ([b47f54e](https://github.com/phlohouse/phlo/commit/b47f54ed40c46045bcb0895a4f1f182c089d6862))
* update blog posts with correct Nessie branching and WAP pattern ([c1b4e2c](https://github.com/phlohouse/phlo/commit/c1b4e2c24953a9cb1d9a836aebbe44a948547a09))
* update blog posts with current examples ([#33](https://github.com/phlohouse/phlo/issues/33)) ([bca1f9d](https://github.com/phlohouse/phlo/commit/bca1f9d3f0cd48da3a65cce96fc79a0ba47a7a38))
* update documentation for pip installation and plugin system ([#108](https://github.com/phlohouse/phlo/issues/108)) ([ad47b1b](https://github.com/phlohouse/phlo/commit/ad47b1bee1d2b667550482def013126f7a051b57))


### Code Refactoring

* ([#13](https://github.com/phlohouse/phlo/issues/13)) ([163af69](https://github.com/phlohouse/phlo/commit/163af694f4d4e3727e54440fe37111e8a28db363))

## [0.4.0](https://github.com/phlohouse/phlo/compare/v0.3.2...v0.4.0) (2026-02-16)


### ⚠ BREAKING CHANGES

* CascadeError, CascadeConfigError, etc. renamed to PhloError, PhloConfigError
* Remove phlo contracts module in favor of dbt native governance
    - Delete src/phlo/contracts/ directory
    - Delete phlo contract CLI command
    - Delete contracts tests
    - Rely on dbt contracts, freshness, and tests for governance
* Complete removal of DuckLake architecture

### Features

* add --dev mode to phlo services CLI and glucose-platform example ([5a7af3d](https://github.com/phlohouse/phlo/commit/5a7af3d241588602d09b6952a230bd89c7a060ce))
* add audit documentation files ([#23](https://github.com/phlohouse/phlo/issues/23)) ([714ff32](https://github.com/phlohouse/phlo/commit/714ff323f8982119397fb7935f0434f9a64b30a6))
* add automatic dbt transform discovery to framework ([d2e25c3](https://github.com/phlohouse/phlo/commit/d2e25c3908666c8f6dbce8c8e106a413ce927461))
* add CASCADE_HOST_PLATFORM for macOS Docker executor stability ([ef8e8bf](https://github.com/phlohouse/phlo/commit/ef8e8bff620e435e97d51aac483460c38053b8cd))
* add configurable merge strategies ([ecbf06c](https://github.com/phlohouse/phlo/commit/ecbf06c1a721968e32aeaf9cdcf869ea18132547))
* add docker services management and fix materialize command ([c2f2066](https://github.com/phlohouse/phlo/commit/c2f206604996c1dc7a53f0b2eb53668085d8f33e))
* add GitHub data ingestion and improve asset naming ([8107b9d](https://github.com/phlohouse/phlo/commit/8107b9df9ad3823a3c995379380145423c3dfb6e))
* add github-stats phlo example ([d95db6a](https://github.com/phlohouse/phlo/commit/d95db6a4399310cc92a2c9dc6bbd3febd7792d15))
* add hook bus and update plugins to use them ([#111](https://github.com/phlohouse/phlo/issues/111)) ([e40d438](https://github.com/phlohouse/phlo/commit/e40d438f76318e3cf012aabead9828797b776568))
* add infrastructure configuration to phlo.yaml ([85bba8c](https://github.com/phlohouse/phlo/commit/85bba8c48b2e2dc8df4f0993032113fdb638d863))
* add Nessie branching support and auto dbt compile ([4ed09b8](https://github.com/phlohouse/phlo/commit/4ed09b8790e719edcd27e071c6f4751fc03d95d9))
* add NessieResource and auto-init branches on startup ([319c14b](https://github.com/phlohouse/phlo/commit/319c14bf533e31107e1529255a471cbe2d6b48a5))
* add OpenMetadata data catalog integration ([#18](https://github.com/phlohouse/phlo/issues/18)) ([b3ee351](https://github.com/phlohouse/phlo/commit/b3ee3518490289a3ce967f7e9887d466f4acf960))
* add Pandera validation for ingestion and fact tables ([#19](https://github.com/phlohouse/phlo/issues/19)) ([de15213](https://github.com/phlohouse/phlo/commit/de1521386ea0a6dccd22dc2f35cec40720a712ef))
* add PhloSchema base class and dbt model Pandera generation ([dbef335](https://github.com/phlohouse/phlo/commit/dbef33549b7d8d35f37f64893778ce644bf2167b))
* add proper kind icons for assets in Dagster UI ([b4da599](https://github.com/phlohouse/phlo/commit/b4da5999fb2d42f0708118714eb4ecd75f0c625a))
* add Pydantic validation for asset outputs ([#7](https://github.com/phlohouse/phlo/issues/7)) ([bb16d99](https://github.com/phlohouse/phlo/commit/bb16d99b28b559a5a3a8388818ad08ef70a322e2))
* add sqruff linting tool ([#24](https://github.com/phlohouse/phlo/issues/24)) ([8e1f88f](https://github.com/phlohouse/phlo/commit/8e1f88f572bf557e32eeda701f0f4dfd75903b67))
* add Trino driver to Superset image ([96d18c4](https://github.com/phlohouse/phlo/commit/96d18c454d5cb07cc8d523a555c1a3ce238c812b))
* added a dedicated image for the hub UI  ([#3](https://github.com/phlohouse/phlo/issues/3)) ([5a4458f](https://github.com/phlohouse/phlo/commit/5a4458fd0b9b4aaaa391ac6c879003892db16c00))
* advanced reconciliation checks ([#128](https://github.com/phlohouse/phlo/issues/128)) ([7f998c0](https://github.com/phlohouse/phlo/commit/7f998c0b512cf583cb27dce9586b68431854faee))
* airbyte service ([681093b](https://github.com/phlohouse/phlo/commit/681093b128aaaafe022464558355f9c03e92ec7c))
* **api:** implement API layer automation per spec 007 ([95c1f99](https://github.com/phlohouse/phlo/commit/95c1f99a720f7fceee0551cffc5c977e847df79a))
* auto-configure services for plug-and-play installation ([#119](https://github.com/phlohouse/phlo/issues/119)) ([d553c9a](https://github.com/phlohouse/phlo/commit/d553c9a010641a35b26886734ba325eb01477048))
* auto-publish dbt marts to Postgres for BI ([d495e8c](https://github.com/phlohouse/phlo/commit/d495e8c7017c72e9f85f91f18fef1b12ce6600b3))
* blog posts ([42742c2](https://github.com/phlohouse/phlo/commit/42742c29d60e815bfe1e5f56cee9973f94bb1655))
* **catalog:** implement OpenMetadata integration per spec 009 ([1cbd8ac](https://github.com/phlohouse/phlo/commit/1cbd8ac0fc651b26525054dd4655558d55466921))
* centralized configuration management (AUDIT.md tasks 11-13) ([#6](https://github.com/phlohouse/phlo/issues/6)) ([2058b4e](https://github.com/phlohouse/phlo/commit/2058b4ec51e69b94989b3dff8bd19d2cc90b9cb1))
* CLI hardening: services refactor + scaffold without TODOs ([#70](https://github.com/phlohouse/phlo/issues/70)) ([006c272](https://github.com/phlohouse/phlo/commit/006c272d3d115cb2ed0db80d2ab590c1871b5a5e))
* **cli:** add restart command and fix --profile flag behavior ([#96](https://github.com/phlohouse/phlo/issues/96)) ([dcdea71](https://github.com/phlohouse/phlo/commit/dcdea714341a8c9afa3fa15abe4bacfae38017e6))
* **cli:** generate pandera schemas from dlt inference (phlo-nwk.3.5) ([#78](https://github.com/phlohouse/phlo/issues/78)) ([27f6b92](https://github.com/phlohouse/phlo/commit/27f6b92efcc8010a71d880d6d29a997a2272b0f4))
* **cli:** implement CLI commands per spec 002 ([58633d0](https://github.com/phlohouse/phlo/commit/58633d00e1873ddd51e4ff6ebded1bbe63839a46))
* **cli:** implement schema catalog and data contracts per specs 004 and 010 ([a650563](https://github.com/phlohouse/phlo/commit/a65056366524c06b867b5da321160497b449fa98))
* **cli:** scaffold publishing.yaml ([#72](https://github.com/phlohouse/phlo/issues/72)) ([3481ea2](https://github.com/phlohouse/phlo/commit/3481ea2c9664b26c4630d4880afa855c0b16f930))
* correct grouping + move compiled SQL to metadata ([#66](https://github.com/phlohouse/phlo/issues/66)) ([49751f8](https://github.com/phlohouse/phlo/commit/49751f8e5abf3f19a256aa3f09c869b8ff755c8b))
* datahub ([4b73c88](https://github.com/phlohouse/phlo/commit/4b73c88ae2d1fe203ed2ccf554d2bc11944dd5d4))
* datahub ([5690b40](https://github.com/phlohouse/phlo/commit/5690b4022cf32ecdae3b0db7213b30aa2717536c))
* docs ([d5c7d11](https://github.com/phlohouse/phlo/commit/d5c7d1129496a57566faaa5c98f7cdbf8e537322))
* docs ([00ca3fb](https://github.com/phlohouse/phlo/commit/00ca3fbf763a4b6b86ab45b6e6e8f97256b6fc57))
* DuckDB connection pooling and error handling conventions (AUDIT.md tasks 15-16) ([#8](https://github.com/phlohouse/phlo/issues/8)) ([52e68e8](https://github.com/phlohouse/phlo/commit/52e68e86530768b1cf63518d3e65ea28e1653457))
* great expectations ([943f40e](https://github.com/phlohouse/phlo/commit/943f40e946b6b3815f688add521178e3873296b5))
* hub ([#1](https://github.com/phlohouse/phlo/issues/1)) ([085f49a](https://github.com/phlohouse/phlo/commit/085f49ac25bc41beb9b000450b99e6e1569d94c7))
* **iceberg,trino:** add table maintenance and caching ([#118](https://github.com/phlohouse/phlo/issues/118)) ([8eab4e6](https://github.com/phlohouse/phlo/commit/8eab4e64499070d3886cf135821ab2676473ab5c))
* **iceberg:** add maintenance observability ([#127](https://github.com/phlohouse/phlo/issues/127)) ([de4d0e2](https://github.com/phlohouse/phlo/commit/de4d0e204317d55a272e1378eef8d2ae4c8faa77))
* implement daily partitioning for glucose data (AUDIT.md task 24) ([#11](https://github.com/phlohouse/phlo/issues/11)) ([9f15937](https://github.com/phlohouse/phlo/commit/9f159373590576fd44843a604e90d884374677a6))
* implement idempotent ingestion with merge/upsert at raw layer ([#17](https://github.com/phlohouse/phlo/issues/17)) ([55a5d3e](https://github.com/phlohouse/phlo/commit/55a5d3e42c3dd39d91efba29d9eb8855988a9e1c))
* **ingestion:** add strict_validation config and remove deprecated code ([#87](https://github.com/phlohouse/phlo/issues/87)) ([0188d12](https://github.com/phlohouse/phlo/commit/0188d12deceb037f15cfd9864f88b48564383403))
* **ingestion:** auto-inject metadata columns into ingested data ([564f99a](https://github.com/phlohouse/phlo/commit/564f99a9f84473d37a1624f76a753328ee8e4d80))
* initial refactor ([#20](https://github.com/phlohouse/phlo/issues/20)) ([992fa9e](https://github.com/phlohouse/phlo/commit/992fa9e1b517d9fe2dea17c81034aac072003618))
* introduce capability primitives and orchestrator adapters ([#150](https://github.com/phlohouse/phlo/issues/150)) ([d04c8c7](https://github.com/phlohouse/phlo/commit/d04c8c7e3685b0067c19a20fe5ce5aa3c22f1fb7))
* introduce golden-path e2e workflow test ([#132](https://github.com/phlohouse/phlo/issues/132)) ([ab165b4](https://github.com/phlohouse/phlo/commit/ab165b46d581f01cce235cbbf9fd644e02297a3c))
* limit datetime coercion ([#60](https://github.com/phlohouse/phlo/issues/60)) ([e043490](https://github.com/phlohouse/phlo/commit/e043490c735d563444d10cf34748e2b20a668b9c))
* **logging:** logging improvements ([#149](https://github.com/phlohouse/phlo/issues/149)) ([b35400d](https://github.com/phlohouse/phlo/commit/b35400dcf6e69fafc46fd82309aed0d426b482ea))
* logo ([18e045a](https://github.com/phlohouse/phlo/commit/18e045a65359c2415476d779e857cda58d37ff3d))
* make check ([#133](https://github.com/phlohouse/phlo/issues/133)) ([86ddbf7](https://github.com/phlohouse/phlo/commit/86ddbf797b7a036b2b9a17355329373e658572d3))
* marquez ([6fd0511](https://github.com/phlohouse/phlo/commit/6fd0511d0413b2594acfd19d33444cb3e9a125c2))
* migrate from basedpyright to ty typechecker ([#120](https://github.com/phlohouse/phlo/issues/120)) ([2451b24](https://github.com/phlohouse/phlo/commit/2451b24d9a3ccb8d00de1c9ec883b2434a5d4893))
* migrate to asset-based Dagster architecture with Airbyte integration ([44f8014](https://github.com/phlohouse/phlo/commit/44f8014cded475584b2c9948fe15935ac33f1aad))
* move dbt project under workflows ([#146](https://github.com/phlohouse/phlo/issues/146)) ([abe886d](https://github.com/phlohouse/phlo/commit/abe886db31525ce5cb8de9083ad759841081c077))
* nightscout airbyte ([02ccfd6](https://github.com/phlohouse/phlo/commit/02ccfd65b3911254c771731ef9ad92434ac7c82f))
* **observability:** implement metrics, alerting, and lineage per spec 005 ([de3f44f](https://github.com/phlohouse/phlo/commit/de3f44fb16d82ea061e029844d11c7e29866af09))
* Observatory as core with plugin DX improvements ([#99](https://github.com/phlohouse/phlo/issues/99)) ([d881b73](https://github.com/phlohouse/phlo/commit/d881b7300c41df076fe4070db0f2c14a384ea484))
* observatory extensions ([#161](https://github.com/phlohouse/phlo/issues/161)) ([638d83f](https://github.com/phlohouse/phlo/commit/638d83f8bf0868ca5f05ac64fd6718497332d2b2))
* observatory UI redesign (shadcn Lyra preset) ([#79](https://github.com/phlohouse/phlo/issues/79)) ([dc6d469](https://github.com/phlohouse/phlo/commit/dc6d469ee86e917e8ecc156f9be3fa82c2c9f4cf))
* **observatory:** add authentication and real-time polling ([#91](https://github.com/phlohouse/phlo/issues/91)) ([8a9bb8f](https://github.com/phlohouse/phlo/commit/8a9bb8f6aa88eb852f3810b90b00fa9bb7ca0001))
* **observatory:** add Loki log querying server functions ([#94](https://github.com/phlohouse/phlo/issues/94)) ([b38d02a](https://github.com/phlohouse/phlo/commit/b38d02a1e75e4d9bb724c6f4c9b976ef92448d96))
* **observatory:** add responsive layout for mobile and tablet ([#90](https://github.com/phlohouse/phlo/issues/90)) ([ad81680](https://github.com/phlohouse/phlo/commit/ad81680cb82ad033ff4ba9381fab6ab678645e85))
* **observatory:** add saved queries and bookmarks ([#88](https://github.com/phlohouse/phlo/issues/88)) ([319280d](https://github.com/phlohouse/phlo/commit/319280d0e10e9cd0ccbf0a7b4255f9dad74f86f1))
* **observatory:** add server-side metadata caching ([#84](https://github.com/phlohouse/phlo/issues/84)) ([0caed77](https://github.com/phlohouse/phlo/commit/0caed77f4bd94459d6ec46be230d78f7bb75c335))
* **observatory:** add structured logging with Pino ([#93](https://github.com/phlohouse/phlo/issues/93)) ([b82534d](https://github.com/phlohouse/phlo/commit/b82534d55b646544d00679ed23a7e3ebe322019c))
* **observatory:** add visual diff view between pipeline stages ([#86](https://github.com/phlohouse/phlo/issues/86)) ([ad53974](https://github.com/phlohouse/phlo/commit/ad53974567e311a3580f4bd2b0011cc6be604b84))
* **observatory:** enhance command palette with table/column search ([#83](https://github.com/phlohouse/phlo/issues/83)) ([c12366f](https://github.com/phlohouse/phlo/commit/c12366f51c439ef33c4730752f41f6e060084a76))
* **observatory:** implement quality endpoints ([#74](https://github.com/phlohouse/phlo/issues/74)) ([0a19668](https://github.com/phlohouse/phlo/commit/0a1966868d531e33f7b9dfd79d0e1100e98cef1e))
* **observatory:** Initial Implementation ([#52](https://github.com/phlohouse/phlo/issues/52)) ([5f54eaf](https://github.com/phlohouse/phlo/commit/5f54eaf1702bb6116f98aca481da3adcb33afe21))
* **observatory:** inline contributing rows with pagination ([#82](https://github.com/phlohouse/phlo/issues/82)) ([3b8e2c5](https://github.com/phlohouse/phlo/commit/3b8e2c5d6397f13b6df47aa3ed78cf22e7f2e403))
* **observatory:** make Data Explorer branch-aware (phlo-nwk.1.2) ([#77](https://github.com/phlohouse/phlo/issues/77)) ([487d241](https://github.com/phlohouse/phlo/commit/487d241cbe69372bb7e67af01cfddabb462816d5))
* **observatory:** quality center drilldown ([#75](https://github.com/phlohouse/phlo/issues/75)) ([bfe1c16](https://github.com/phlohouse/phlo/commit/bfe1c163bcef7b9a74645414b4a9aeef9d465e30))
* **observatory:** settings and query guardrails ([#81](https://github.com/phlohouse/phlo/issues/81)) ([0fef4e5](https://github.com/phlohouse/phlo/commit/0fef4e530a91b7a1ec359e53952e5d2256ec611d))
* **observatory:** virtualized table browser with search and keyboard nav ([#85](https://github.com/phlohouse/phlo/issues/85)) ([e109015](https://github.com/phlohouse/phlo/commit/e109015b74ce8176aef235bf7e5392d0465a5e2c))
* openmetadata dbt ([41cc345](https://github.com/phlohouse/phlo/commit/41cc3450e9ecc9be83e23892c564d2e90d700104))
* partition-scoped checks + failure sampling ([#63](https://github.com/phlohouse/phlo/issues/63)) ([78b7eaf](https://github.com/phlohouse/phlo/commit/78b7eaff8e55e4c1bb2df8c7f2b7f3ef8f548b20))
* PatternCheck and Github helpers ([7668dae](https://github.com/phlohouse/phlo/commit/7668dae67aae6d548f00ff8e866141a1ff46e1d2))
* **phlo-930:** Unified Plugin System with Registry ([#98](https://github.com/phlohouse/phlo/issues/98)) ([86b2ec8](https://github.com/phlohouse/phlo/commit/86b2ec83cfdca9b986ef754ee8d5710f88235164))
* **plugins:** activate plugin system with CLI and example package per spec 006 ([a519d4a](https://github.com/phlohouse/phlo/commit/a519d4ae1b919c4c7bd3362973ac0e4e271b25fc))
* publish to postgres ([fb8337b](https://github.com/phlohouse/phlo/commit/fb8337bed3fb437c65e911f5a3702339aa98e0ab))
* **quality:** add reconciliation checks for cross-table validation ([#89](https://github.com/phlohouse/phlo/issues/89)) ([372fbe8](https://github.com/phlohouse/phlo/commit/372fbe877cf3582fe8db95e54c91220bd1aa8475))
* **quality:** check naming + metadata contract ([#57](https://github.com/phlohouse/phlo/issues/57)) ([c0a5f9a](https://github.com/phlohouse/phlo/commit/c0a5f9ab7007b4b66883ec68833f36c4cb96bbcd))
* **quality:** emit pandera and dbt asset checks ([#73](https://github.com/phlohouse/phlo/issues/73)) ([39185fb](https://github.com/phlohouse/phlo/commit/39185fb64f50205ec3332caab2afc23fb96fc5d4))
* **quality:** implement [@phlo](https://github.com/phlo).quality decorator per spec 003 ([94a919d](https://github.com/phlohouse/phlo/commit/94a919da88c6e5be8b544789fe14ea9d1d319f47))
* refactor to dlt and partitions ([#12](https://github.com/phlohouse/phlo/issues/12)) ([d5872a6](https://github.com/phlohouse/phlo/commit/d5872a6a709031377d31ebd6ada55b239ce822e2))
* register phlo-api service plugin ([#121](https://github.com/phlohouse/phlo/issues/121)) ([a80cd05](https://github.com/phlohouse/phlo/commit/a80cd0557188fada1df9ec28abc24df373d919e8))
* **schemas:** add Trino-to-Pandas type mapping utilities ([a451ddb](https://github.com/phlohouse/phlo/commit/a451ddbdde1746e6b6a25a9f629c01e9b6953468))
* **security:** add enterprise security configuration options ([#117](https://github.com/phlohouse/phlo/issues/117)) ([113e7a3](https://github.com/phlohouse/phlo/commit/113e7a3091f5be87faa5818251b65ae39f15b2c4))
* standardise env config and add env export ([#130](https://github.com/phlohouse/phlo/issues/130)) ([1161154](https://github.com/phlohouse/phlo/commit/1161154f7a414aa6facd0bbfeeb5ffe3d2cdbb68))
* TanStack Table migration ([#80](https://github.com/phlohouse/phlo/issues/80)) ([6065af0](https://github.com/phlohouse/phlo/commit/6065af0aafee550b47dd47161b1959db9307bebe))
* **testing:** implement testing infrastructure per spec 001 ([a0caba9](https://github.com/phlohouse/phlo/commit/a0caba9a195439972f5ce921ccec900903531141))
* **test:** integration tests ([#126](https://github.com/phlohouse/phlo/issues/126)) ([8fde907](https://github.com/phlohouse/phlo/commit/8fde907f3f02655e93ac82bdc56f7cccf41cb148))
* trino password ([dbdad69](https://github.com/phlohouse/phlo/commit/dbdad692ba913530b2ff59924717e7544b1becac))
* updates ([7ac003f](https://github.com/phlohouse/phlo/commit/7ac003f5d36648c8f002352b13779327c23aaab1))
* updates ([8410e7f](https://github.com/phlohouse/phlo/commit/8410e7ffb775572e08a63f4c788b958603a04cc1))
* **validate:** warn when partition_date is declared but unused ([0b14e81](https://github.com/phlohouse/phlo/commit/0b14e815f803673c7c8e17affb78727686ef8890))
* warn vs blocking severity policy ([#62](https://github.com/phlohouse/phlo/issues/62)) ([f2080c7](https://github.com/phlohouse/phlo/commit/f2080c71ca90d7e4ee39173a1cc5656ad6ad10dc))


### Bug Fixes

* add automatic schema evolution for new columns in merge_to_table ([29c8ae4](https://github.com/phlohouse/phlo/commit/29c8ae486c059699d8ad3002947a644e8e744bfb))
* add column reordering before schema casting in merge_to_table ([4b3f9ca](https://github.com/phlohouse/phlo/commit/4b3f9caf90375141173913ba97120de7dd43e6b2))
* add contents:read permission for checkout ([1083cac](https://github.com/phlohouse/phlo/commit/1083cac5847490896a39f948bd3a265cabe6fb7a))
* add per-file ignores and skip dbt-dependent tests in CI ([b7bb360](https://github.com/phlohouse/phlo/commit/b7bb3603f1a4e9b4cc0f1ea1054adf3b80acafe3))
* asset checks ([46b1f1f](https://github.com/phlohouse/phlo/commit/46b1f1f41d525895f1b6a529e21c811a1e9814f1))
* correct DLT usage pattern in workflow development guide ([#16](https://github.com/phlohouse/phlo/issues/16)) ([d690c23](https://github.com/phlohouse/phlo/commit/d690c23674b12a520abced719e93f10b9642c410))
* correct merge_config parameter in ingestion workflows ([e059452](https://github.com/phlohouse/phlo/commit/e059452bc2a9f233d2b4757bb6bdec3cd2c00b57))
* correct readme.md case to README.md in pyproject.toml ([bf6968d](https://github.com/phlohouse/phlo/commit/bf6968d4d751bf1e061ecdbbbddc6e36748972f1))
* dbt transforms for glucose-platform example ([ecbf499](https://github.com/phlohouse/phlo/commit/ecbf49939e366af3d344d1c9c6a7872c662e5b18))
* **dbt:** ensure translator description is always string ([#56](https://github.com/phlohouse/phlo/issues/56)) ([80e8000](https://github.com/phlohouse/phlo/commit/80e80005e3808335104b4ec736afbb2d6a6348a0))
* **deps:** update dependency bcrypt to &gt;=4.3.0,&lt;4.4.0 ([#38](https://github.com/phlohouse/phlo/issues/38)) ([790895a](https://github.com/phlohouse/phlo/commit/790895afeec99eb9f416dd70ffa9f6c5896dc7a3))
* **deps:** update dependency bcrypt to v5 ([#50](https://github.com/phlohouse/phlo/issues/50)) ([759f8ff](https://github.com/phlohouse/phlo/commit/759f8ff956c63fd6642b6514b9f1665cdd2556ce))
* **deps:** update observatory-js ([#115](https://github.com/phlohouse/phlo/issues/115)) ([f0d7bd1](https://github.com/phlohouse/phlo/commit/f0d7bd156382db63b60fa2ffcf5e979ca90e081e))
* **deps:** update observatory-js ([#154](https://github.com/phlohouse/phlo/issues/154)) ([d9bb1cf](https://github.com/phlohouse/phlo/commit/d9bb1cff10827253e2af1e7f2276cd27be6287bd))
* docker exec working directory and volume mount configuration ([09b9f5c](https://github.com/phlohouse/phlo/commit/09b9f5c995650ef7de279c51664c342780ec41ed))
* Docker restart resilience and subprocess crashes ([#2](https://github.com/phlohouse/phlo/issues/2)) ([e4c5c92](https://github.com/phlohouse/phlo/commit/e4c5c926030581c5f4aa5276bc4c28309ea25fab))
* fix exports and remove print() ([#67](https://github.com/phlohouse/phlo/issues/67)) ([9a6f6f5](https://github.com/phlohouse/phlo/commit/9a6f6f5d3568688362132cc8de412ff5b9eb3838))
* fixes ([a7ac3e2](https://github.com/phlohouse/phlo/commit/a7ac3e216927d97d07caf3c21203d925fbf58733))
* glucose demo ([ae5a9b9](https://github.com/phlohouse/phlo/commit/ae5a9b9ee3e5fe36384047db020d99521877e36e))
* handle ValueError in arrow table casting ([812262c](https://github.com/phlohouse/phlo/commit/812262c00669440c1f39f848d1c28dc990bcf4ef))
* harden runtime service and CLI reliability ([#184](https://github.com/phlohouse/phlo/issues/184)) ([9677ef6](https://github.com/phlohouse/phlo/commit/9677ef651f9e7383d69df0e44b414fed3f08f95c))
* **iceberg:** stabilize integration endpoint resolution ([#189](https://github.com/phlohouse/phlo/issues/189)) ([c74d826](https://github.com/phlohouse/phlo/commit/c74d8264f4706b842088bc92f17120c147e14ae3))
* ignore test_quality.py in CI (imports non-existent module) ([9a832b2](https://github.com/phlohouse/phlo/commit/9a832b23f1a53fc97230fc7e48049abf4935c1af))
* import DbtCliResource at module level for type resolution ([ec27f73](https://github.com/phlohouse/phlo/commit/ec27f733be03fe6c3b7129955de871244a1e18fc))
* improve Nessie sensors and apply ruff formatting ([1b69ce2](https://github.com/phlohouse/phlo/commit/1b69ce2ddb2795977e64495d7336d175b25e5fa0))
* linting and type checking issues ([#9](https://github.com/phlohouse/phlo/issues/9)) ([0fc5d3f](https://github.com/phlohouse/phlo/commit/0fc5d3ffa283fc07d680c6988e231d0c0a6eb54e))
* make sure dbt compile is run ([7c81740](https://github.com/phlohouse/phlo/commit/7c81740cf7be172f72c1a5d00a171e4ecdeedba8))
* mark more tests as integration and format code ([836e107](https://github.com/phlohouse/phlo/commit/836e10733ee3924fc2e047e9ca8b90bdc1f7038f))
* **metrics:** replace placeholder runtime collector logic ([#190](https://github.com/phlohouse/phlo/issues/190)) ([32b5278](https://github.com/phlohouse/phlo/commit/32b5278dbff4910f510cd00206e8f3aa59969d03))
* **observatory:** add QueryClientProvider for SSR ([#92](https://github.com/phlohouse/phlo/issues/92)) ([69e6582](https://github.com/phlohouse/phlo/commit/69e65821f081063857bcad6475a0f1e0fc879325))
* **observatory:** cache plugin registry responses ([00f862b](https://github.com/phlohouse/phlo/commit/00f862b6d201b8fe83c5e3754d14028c0257d62d))
* **observatory:** harden service discovery and plugins fallback ([52858a1](https://github.com/phlohouse/phlo/commit/52858a14f3ae7ede4d03f35568307363a5eeab2e))
* openlineage ([9defd1d](https://github.com/phlohouse/phlo/commit/9defd1d8cda769234fc1ee00bff1e9865e4928fc))
* openmetadata trino ([ad8b506](https://github.com/phlohouse/phlo/commit/ad8b5065d692d318749d0fbe3f85c69d966d55b5))
* ports and datasource ([6bb90ac](https://github.com/phlohouse/phlo/commit/6bb90ac523535d574656fbc924c4ca9eede0e390))
* postgres publish for marts and schema alignment ([4c21a79](https://github.com/phlohouse/phlo/commit/4c21a7914443a28a3e4285f5a2704ca583777907))
* quality/test behavior and observatory settings typing ([#179](https://github.com/phlohouse/phlo/issues/179)) ([4fbe108](https://github.com/phlohouse/phlo/commit/4fbe1087fb908dbbebd87c0980a3eab291afbf66))
* remove GitHub models from glucose-platform example ([06a2c17](https://github.com/phlohouse/phlo/commit/06a2c17b1e7262d83c853a1058f9a8a75e3ff629))
* remove type hint from dbt_assets to avoid annotation resolution ([b0f75eb](https://github.com/phlohouse/phlo/commit/b0f75ebc6ba59f4ed2598008670e92ffbed3537d))
* repair 12 failing unit tests ([198fa1d](https://github.com/phlohouse/phlo/commit/198fa1dbcdbab898a5e269d701eac4704ec9c4ff))
* resolve Generator type annotation error in dbt discovery ([24b54a3](https://github.com/phlohouse/phlo/commit/24b54a3e399e1457cff37ff6f5faa82663458431))
* resolve lint errors for CI ([ed4dc9e](https://github.com/phlohouse/phlo/commit/ed4dc9e5b80f0e2e288af4097791b04148b99287))
* resolve type-check and sql-lint errors ([088d6f0](https://github.com/phlohouse/phlo/commit/088d6f00b5edaaa8c957dff123ace17ebacbf7d8))
* stabilize release + runnable lakehouse/docs flow ([#171](https://github.com/phlohouse/phlo/issues/171)) ([a63b8bd](https://github.com/phlohouse/phlo/commit/a63b8bdac4629714397253679a3a0ce1523a345a))
* superset ([c322959](https://github.com/phlohouse/phlo/commit/c32295918ca05f6d40ff8951ee59b07bdb05d86a))
* superset setup ([adb9877](https://github.com/phlohouse/phlo/commit/adb98773666a7c960988a099e939638f957a5bca))
* suppress pyiceberg Pydantic v2.12 deprecation warnings ([#131](https://github.com/phlohouse/phlo/issues/131)) ([7095974](https://github.com/phlohouse/phlo/commit/7095974f540edd029f838cd0fb2aafd40a86072a))
* update pyiceberg expression import from IsIn to In ([6dfbc2e](https://github.com/phlohouse/phlo/commit/6dfbc2e12dda798f369e0f2a2ea4ea7f1132f60b))
* use versioning prerelease for alpha releases ([7a007dc](https://github.com/phlohouse/phlo/commit/7a007dc1ff4c195e8b8b3945e8be46204e97b57d))


### Documentation

* add badges, update install to use uv/PyPI ([48bfd3c](https://github.com/phlohouse/phlo/commit/48bfd3c781764bed7917f651877a2ba57d29d83f))
* add comprehensive audit compliance review ([#27](https://github.com/phlohouse/phlo/issues/27)) ([0288819](https://github.com/phlohouse/phlo/commit/0288819f5d4503f66b635639eaa5d145b6d31616))
* add comprehensive documentation for all components ([442ff81](https://github.com/phlohouse/phlo/commit/442ff81d3322925829ea177dea0d5d98d15cb61c))
* add comprehensive plan for making Cascade an installable package ([#29](https://github.com/phlohouse/phlo/issues/29)) ([79bffc0](https://github.com/phlohouse/phlo/commit/79bffc0b6db394ba6bcc663dc189012bf6feff5e))
* add comprehensive PRD for FastAPI to PostgREST migration ([#28](https://github.com/phlohouse/phlo/issues/28)) ([78847e5](https://github.com/phlohouse/phlo/commit/78847e5b82b1994aef4bb0530c051604cd21fcd3))
* address AUDIT.md tasks 17-22 ([#10](https://github.com/phlohouse/phlo/issues/10)) ([1bfcd4c](https://github.com/phlohouse/phlo/commit/1bfcd4cca03318a5804244f8f72596f25a99baea))
* **adr:** add retrospective decisions ([#76](https://github.com/phlohouse/phlo/issues/76)) ([7443662](https://github.com/phlohouse/phlo/commit/744366221251080b5cc86add90c4069ce27c7f7a))
* **blog:** humanise writing style across blog series ([#178](https://github.com/phlohouse/phlo/issues/178)) ([59498c0](https://github.com/phlohouse/phlo/commit/59498c0a4548882bf526d1994ba0be3d8cf112e6))
* **blog:** updates ([#163](https://github.com/phlohouse/phlo/issues/163)) ([4b4f54f](https://github.com/phlohouse/phlo/commit/4b4f54f1f6688ed7c6f93defa5418f31cfc3f7c0))
* clean quickstart and blog structure updates ([#187](https://github.com/phlohouse/phlo/issues/187)) ([9b1814f](https://github.com/phlohouse/phlo/commit/9b1814f259c0099a4ad7ceda45764dc173137059))
* clean up and reorganize documentation ([ace7660](https://github.com/phlohouse/phlo/commit/ace76603c3c2a164577814a6cf17eec347e7cd2f))
* comprehensive usability audit with recommendations ([#22](https://github.com/phlohouse/phlo/issues/22)) ([c9c7d10](https://github.com/phlohouse/phlo/commit/c9c7d105091a30e92d6bd46b20b494e1bc2a1146))
* create comprehensive quality checks catalog ([#155](https://github.com/phlohouse/phlo/issues/155)) ([0782207](https://github.com/phlohouse/phlo/commit/078220744a0c9ab7087b545aa0a49297227743ab))
* document dbt-to-Pandera schema generation feature ([#156](https://github.com/phlohouse/phlo/issues/156)) ([33fcdda](https://github.com/phlohouse/phlo/commit/33fcdda4f9edd4bcd295e112c3b8231eda0eecb7))
* **examples:** add complete test examples using phlo.testing fixtures ([6b68652](https://github.com/phlohouse/phlo/commit/6b68652247838d282b00e81d5416f63fda5a085b))
* fix weather example to use DLT and add documentation index ([#15](https://github.com/phlohouse/phlo/issues/15)) ([2a9a179](https://github.com/phlohouse/phlo/commit/2a9a17909ce02fa17579494e07cac53ae3ae1d3f))
* fold in work-style, git safety, build/test, and tools guidance ([99110ac](https://github.com/phlohouse/phlo/commit/99110acb280a879460182995a373859cc9dda40f))
* refactor README to follow best practices ([#25](https://github.com/phlohouse/phlo/issues/25)) ([4a7b4d5](https://github.com/phlohouse/phlo/commit/4a7b4d58ac89ed69e9a918d951b242c86f059fa9))
* refresh AGENTS guidance ([#144](https://github.com/phlohouse/phlo/issues/144)) ([05b8684](https://github.com/phlohouse/phlo/commit/05b8684b4f56c2516af73a4311f08d1194ff85c1))
* remove license badge ([9e02626](https://github.com/phlohouse/phlo/commit/9e0262616c5b3166fedc843055706041e80cdd83))
* reorganize documentation into logical directory structure ([#26](https://github.com/phlohouse/phlo/issues/26)) ([b921510](https://github.com/phlohouse/phlo/commit/b921510919d6c4d054a4f8bdc616275246c92575))
* simplify README and move planning docs to specs/ ([9b46f4a](https://github.com/phlohouse/phlo/commit/9b46f4a41862902d86e125853cb7aa90174cbaa2))
* update all documentation ([#129](https://github.com/phlohouse/phlo/issues/129)) ([b47f54e](https://github.com/phlohouse/phlo/commit/b47f54ed40c46045bcb0895a4f1f182c089d6862))
* update blog posts with correct Nessie branching and WAP pattern ([c1b4e2c](https://github.com/phlohouse/phlo/commit/c1b4e2c24953a9cb1d9a836aebbe44a948547a09))
* update blog posts with current examples ([#33](https://github.com/phlohouse/phlo/issues/33)) ([bca1f9d](https://github.com/phlohouse/phlo/commit/bca1f9d3f0cd48da3a65cce96fc79a0ba47a7a38))
* update documentation for pip installation and plugin system ([#108](https://github.com/phlohouse/phlo/issues/108)) ([ad47b1b](https://github.com/phlohouse/phlo/commit/ad47b1bee1d2b667550482def013126f7a051b57))


### Code Refactoring

* ([#13](https://github.com/phlohouse/phlo/issues/13)) ([163af69](https://github.com/phlohouse/phlo/commit/163af694f4d4e3727e54440fe37111e8a28db363))

## [0.3.0](https://github.com/iamgp/phlo/compare/v0.2.0...v0.3.0) (2026-01-02)


### ⚠ BREAKING CHANGES

* CascadeError, CascadeConfigError, etc. renamed to PhloError, PhloConfigError
* Remove phlo contracts module in favor of dbt native governance
    - Delete src/phlo/contracts/ directory
    - Delete phlo contract CLI command
    - Delete contracts tests
    - Rely on dbt contracts, freshness, and tests for governance
* Complete removal of DuckLake architecture

### Features

* add --dev mode to phlo services CLI and glucose-platform example ([13aa604](https://github.com/iamgp/phlo/commit/13aa6044163d29b94dd226f82329c643a98c82ff))
* add audit documentation files ([#23](https://github.com/iamgp/phlo/issues/23)) ([572a330](https://github.com/iamgp/phlo/commit/572a33062f35d141fed2e7c35fb11f8c3bb25dce))
* add automatic dbt transform discovery to framework ([e434202](https://github.com/iamgp/phlo/commit/e434202469004a7ad99cb24d0cd56f84901bd5ea))
* add CASCADE_HOST_PLATFORM for macOS Docker executor stability ([fe593cb](https://github.com/iamgp/phlo/commit/fe593cbb053cde6da7fd545caa436cfc71225bb5))
* add configurable merge strategies ([744df8c](https://github.com/iamgp/phlo/commit/744df8c1ca8d85b96fe25a88f9bc95023b6187b8))
* add docker services management and fix materialize command ([9f6d759](https://github.com/iamgp/phlo/commit/9f6d75967fdfd398bfd081deeb285b381047abdc))
* add GitHub data ingestion and improve asset naming ([14d619c](https://github.com/iamgp/phlo/commit/14d619c93a4861ec5e7ec76043ba019a3cf7b020))
* add github-stats phlo example ([1f75381](https://github.com/iamgp/phlo/commit/1f75381aadad996e5dfd95b44b1460b09a7b9005))
* add hook bus and update plugins to use them ([#111](https://github.com/iamgp/phlo/issues/111)) ([fa06867](https://github.com/iamgp/phlo/commit/fa06867ac91a2a59dbacb03bcfb531df5c38bae1))
* add infrastructure configuration to phlo.yaml ([6e0554c](https://github.com/iamgp/phlo/commit/6e0554c82818a9b09b58444f38fc16ff6a50cfbc))
* add Nessie branching support and auto dbt compile ([a732815](https://github.com/iamgp/phlo/commit/a732815345e245181510fb9a60cf1205b2289142))
* add NessieResource and auto-init branches on startup ([13b619c](https://github.com/iamgp/phlo/commit/13b619c282343fd3f4c2249ba1f215e56fa9104d))
* add OpenMetadata data catalog integration ([#18](https://github.com/iamgp/phlo/issues/18)) ([9102516](https://github.com/iamgp/phlo/commit/91025169bcc314003943f2b3e146c2bcf8d84e1a))
* add Pandera validation for ingestion and fact tables ([#19](https://github.com/iamgp/phlo/issues/19)) ([117f8bb](https://github.com/iamgp/phlo/commit/117f8bb6276a30c8dedeba47e256c1c909497f34))
* add PhloSchema base class and dbt model Pandera generation ([d8bbc0c](https://github.com/iamgp/phlo/commit/d8bbc0c1e1cd749c46045c45e8c90a5e540414bf))
* add proper kind icons for assets in Dagster UI ([83aad98](https://github.com/iamgp/phlo/commit/83aad9816fda7ded2571d5341f3605d920b43fbf))
* add Pydantic validation for asset outputs ([#7](https://github.com/iamgp/phlo/issues/7)) ([768f6a3](https://github.com/iamgp/phlo/commit/768f6a36ac2d8e7137b526bd91bd82dc4a3f22e6))
* add sqruff linting tool ([#24](https://github.com/iamgp/phlo/issues/24)) ([5f594e7](https://github.com/iamgp/phlo/commit/5f594e7eb6f2be2a3ea2e4e3c90248a73609bacc))
* add Trino driver to Superset image ([d23a842](https://github.com/iamgp/phlo/commit/d23a842df3f1c35f20b6ce6367154e84533ffc21))
* added a dedicated image for the hub UI  ([#3](https://github.com/iamgp/phlo/issues/3)) ([2a372e7](https://github.com/iamgp/phlo/commit/2a372e731222348877e24c8b641dd2474ac1aac4))
* advanced reconciliation checks ([#128](https://github.com/iamgp/phlo/issues/128)) ([6c044cb](https://github.com/iamgp/phlo/commit/6c044cb0cc68406c5ffba0aac43c2b97f5973eb9))
* airbyte service ([7720cc2](https://github.com/iamgp/phlo/commit/7720cc286c2b839bb815b3b794d52c2ff3696825))
* **api:** implement API layer automation per spec 007 ([40e46e8](https://github.com/iamgp/phlo/commit/40e46e8a704dd0a9f4f00d8a2b0059bec88503e4))
* auto-configure services for plug-and-play installation ([#119](https://github.com/iamgp/phlo/issues/119)) ([28d81c4](https://github.com/iamgp/phlo/commit/28d81c42939570e2ab82063558eff4b9cc492ebd))
* auto-publish dbt marts to Postgres for BI ([33e7ae8](https://github.com/iamgp/phlo/commit/33e7ae8c7870e6a39486f285434653e6e661c69b))
* blog posts ([3e00288](https://github.com/iamgp/phlo/commit/3e002884c9ff1bf19870544fe8ea0a867b1868d3))
* **catalog:** implement OpenMetadata integration per spec 009 ([f3f0f08](https://github.com/iamgp/phlo/commit/f3f0f08560c1b912f608830a6b8765f0af5ba550))
* centralized configuration management (AUDIT.md tasks 11-13) ([#6](https://github.com/iamgp/phlo/issues/6)) ([41bcd5e](https://github.com/iamgp/phlo/commit/41bcd5edbce9fe2187761814fd747a5b4e1b30a5))
* CLI hardening: services refactor + scaffold without TODOs ([#70](https://github.com/iamgp/phlo/issues/70)) ([a8a2544](https://github.com/iamgp/phlo/commit/a8a2544f5a45d565def97785c7c03ed95c18ef90))
* **cli:** add restart command and fix --profile flag behavior ([#96](https://github.com/iamgp/phlo/issues/96)) ([43deeab](https://github.com/iamgp/phlo/commit/43deeabfea471c36ea7b2400958500e290c32666))
* **cli:** generate pandera schemas from dlt inference (phlo-nwk.3.5) ([#78](https://github.com/iamgp/phlo/issues/78)) ([3207aa0](https://github.com/iamgp/phlo/commit/3207aa0bad4603c919323f5fe2cbe001387a1507))
* **cli:** implement CLI commands per spec 002 ([cf761db](https://github.com/iamgp/phlo/commit/cf761db2e5f5af9d5f0e1c9833c42d7911e2884a))
* **cli:** implement schema catalog and data contracts per specs 004 and 010 ([573c230](https://github.com/iamgp/phlo/commit/573c230ba67f769bbec7103da8e825e8f7676181))
* **cli:** scaffold publishing.yaml ([#72](https://github.com/iamgp/phlo/issues/72)) ([7e6712a](https://github.com/iamgp/phlo/commit/7e6712aecab87a13941577036dda80ff60bfd10c))
* correct grouping + move compiled SQL to metadata ([#66](https://github.com/iamgp/phlo/issues/66)) ([5380e08](https://github.com/iamgp/phlo/commit/5380e08c80160450edc0e56d02dde8031dad8993))
* datahub ([285a9a4](https://github.com/iamgp/phlo/commit/285a9a49ff42dbc5c08e5487500fd280413f3be7))
* datahub ([5678ba9](https://github.com/iamgp/phlo/commit/5678ba909a1c0c0e366def6d4204e603ea057a8e))
* docs ([a9e0d55](https://github.com/iamgp/phlo/commit/a9e0d5547d033e45d9fbbe71329faf12d6ca9a63))
* docs ([2ec7e2b](https://github.com/iamgp/phlo/commit/2ec7e2b9cdcfb9bb7f15a175be6ab698bb3bcb07))
* DuckDB connection pooling and error handling conventions (AUDIT.md tasks 15-16) ([#8](https://github.com/iamgp/phlo/issues/8)) ([9c632ce](https://github.com/iamgp/phlo/commit/9c632ce08f8e0842298549d928dfc3816bcf324e))
* great expectations ([01aab6c](https://github.com/iamgp/phlo/commit/01aab6c273581c84a62fba932dc1fc923cdee542))
* hub ([#1](https://github.com/iamgp/phlo/issues/1)) ([25f5046](https://github.com/iamgp/phlo/commit/25f5046c5e47785a12ffb402d1df23061005735a))
* **iceberg,trino:** add table maintenance and caching ([#118](https://github.com/iamgp/phlo/issues/118)) ([99ca691](https://github.com/iamgp/phlo/commit/99ca6910df66ba6d4d0307f0ebf08c52b391f4c1))
* **iceberg:** add maintenance observability ([#127](https://github.com/iamgp/phlo/issues/127)) ([cc04def](https://github.com/iamgp/phlo/commit/cc04defd9727ba805bf5373cb0a3d07a52ad262a))
* implement daily partitioning for glucose data (AUDIT.md task 24) ([#11](https://github.com/iamgp/phlo/issues/11)) ([32c00c9](https://github.com/iamgp/phlo/commit/32c00c9cee45b34681a316f6f214df2876fce3ef))
* implement idempotent ingestion with merge/upsert at raw layer ([#17](https://github.com/iamgp/phlo/issues/17)) ([0a286d7](https://github.com/iamgp/phlo/commit/0a286d7bb2ce0dac54bcceeaa8a9ca16cba5dc85))
* **ingestion:** add strict_validation config and remove deprecated code ([#87](https://github.com/iamgp/phlo/issues/87)) ([d8f8688](https://github.com/iamgp/phlo/commit/d8f86886b8848e883f6fb1c0c1ec73380fca608c))
* **ingestion:** auto-inject metadata columns into ingested data ([8d968fb](https://github.com/iamgp/phlo/commit/8d968fb01e52898171f3f75b5f16dcb10b0038d0))
* initial refactor ([#20](https://github.com/iamgp/phlo/issues/20)) ([95439ab](https://github.com/iamgp/phlo/commit/95439ab8993808e36c34a3b105af20373eabf73b))
* introduce golden-path e2e workflow test ([#132](https://github.com/iamgp/phlo/issues/132)) ([481d3ab](https://github.com/iamgp/phlo/commit/481d3ab344724195ea8fbc3ea9c51240f8ac7494))
* limit datetime coercion ([#60](https://github.com/iamgp/phlo/issues/60)) ([829c89c](https://github.com/iamgp/phlo/commit/829c89c09741ce3f746382802874f5e573a66e17))
* logo ([7d1cd7a](https://github.com/iamgp/phlo/commit/7d1cd7af17e716a3556e9dc4c576df110e0df682))
* make check ([#133](https://github.com/iamgp/phlo/issues/133)) ([561e4a6](https://github.com/iamgp/phlo/commit/561e4a6a16f03c412131324990960fcf388b5f29))
* marquez ([14ac65f](https://github.com/iamgp/phlo/commit/14ac65f2aa4496315d0fc854fefde2409a13e24e))
* migrate from basedpyright to ty typechecker ([#120](https://github.com/iamgp/phlo/issues/120)) ([0ad792b](https://github.com/iamgp/phlo/commit/0ad792b6151863975b660d6a05e729bd947e480b))
* migrate to asset-based Dagster architecture with Airbyte integration ([d4f86ba](https://github.com/iamgp/phlo/commit/d4f86baaf07d6f91ead60ef167dbc6feeacde1e9))
* nightscout airbyte ([b27c985](https://github.com/iamgp/phlo/commit/b27c98510ce4ce2c594aab1458916646ec27cdc7))
* **observability:** implement metrics, alerting, and lineage per spec 005 ([e93832b](https://github.com/iamgp/phlo/commit/e93832b047db8b884510ec2ce80d339dd8961674))
* Observatory as core with plugin DX improvements ([#99](https://github.com/iamgp/phlo/issues/99)) ([2e16b79](https://github.com/iamgp/phlo/commit/2e16b795c859ac50de6387d174038eab609c7e71))
* observatory UI redesign (shadcn Lyra preset) ([#79](https://github.com/iamgp/phlo/issues/79)) ([8b08640](https://github.com/iamgp/phlo/commit/8b08640c47a52b0de56aa0e68ca65bee224e3c30))
* **observatory:** add authentication and real-time polling ([#91](https://github.com/iamgp/phlo/issues/91)) ([881f1f4](https://github.com/iamgp/phlo/commit/881f1f43a07fad62eced97c66fcd39c31e38b458))
* **observatory:** add Loki log querying server functions ([#94](https://github.com/iamgp/phlo/issues/94)) ([b22feac](https://github.com/iamgp/phlo/commit/b22feac5a74f39586b0d1525db78298b49d3d2f0))
* **observatory:** add responsive layout for mobile and tablet ([#90](https://github.com/iamgp/phlo/issues/90)) ([c8e0260](https://github.com/iamgp/phlo/commit/c8e0260822adda35d0d49d3195e6d45d8eeffabf))
* **observatory:** add saved queries and bookmarks ([#88](https://github.com/iamgp/phlo/issues/88)) ([923ded3](https://github.com/iamgp/phlo/commit/923ded39094596385119c44bcba73ee2b9447af0))
* **observatory:** add server-side metadata caching ([#84](https://github.com/iamgp/phlo/issues/84)) ([38bb34a](https://github.com/iamgp/phlo/commit/38bb34a0b41dbb3634bbe0b0e54dd5b7c5945af0))
* **observatory:** add structured logging with Pino ([#93](https://github.com/iamgp/phlo/issues/93)) ([732ffb6](https://github.com/iamgp/phlo/commit/732ffb602f27942cd50516bcf84b387399bdb58d))
* **observatory:** add visual diff view between pipeline stages ([#86](https://github.com/iamgp/phlo/issues/86)) ([b247100](https://github.com/iamgp/phlo/commit/b2471006d2c7e29084f8053c20a207910e236dcd))
* **observatory:** enhance command palette with table/column search ([#83](https://github.com/iamgp/phlo/issues/83)) ([7ef7427](https://github.com/iamgp/phlo/commit/7ef7427598f40baf31270378ebcf5b0d9688e74e))
* **observatory:** implement quality endpoints ([#74](https://github.com/iamgp/phlo/issues/74)) ([1ea089b](https://github.com/iamgp/phlo/commit/1ea089bec199335503eb98adeeb4a41fc2d2314f))
* **observatory:** Initial Implementation ([#52](https://github.com/iamgp/phlo/issues/52)) ([68938f9](https://github.com/iamgp/phlo/commit/68938f94ce1ef13c3df12e918b80707fe2a767da))
* **observatory:** inline contributing rows with pagination ([#82](https://github.com/iamgp/phlo/issues/82)) ([1ee3b4b](https://github.com/iamgp/phlo/commit/1ee3b4bdc174f6bc12dec7c13ab9cf87d8c401f6))
* **observatory:** make Data Explorer branch-aware (phlo-nwk.1.2) ([#77](https://github.com/iamgp/phlo/issues/77)) ([547cf1b](https://github.com/iamgp/phlo/commit/547cf1bb075e2517c70ad921ecf822337232c64d))
* **observatory:** quality center drilldown ([#75](https://github.com/iamgp/phlo/issues/75)) ([455cf35](https://github.com/iamgp/phlo/commit/455cf352d522ed4c677fc2884161c0564d055d63))
* **observatory:** settings and query guardrails ([#81](https://github.com/iamgp/phlo/issues/81)) ([1d02f5e](https://github.com/iamgp/phlo/commit/1d02f5e2d36ed33d5e44ea6f896ab7c1183f941e))
* **observatory:** virtualized table browser with search and keyboard nav ([#85](https://github.com/iamgp/phlo/issues/85)) ([bb7b70d](https://github.com/iamgp/phlo/commit/bb7b70d1e64c382b949b268944e159f7204794ae))
* openmetadata dbt ([e3b512f](https://github.com/iamgp/phlo/commit/e3b512fdf4d7d76d1311fc3aecaf3d8456bd485a))
* partition-scoped checks + failure sampling ([#63](https://github.com/iamgp/phlo/issues/63)) ([de99226](https://github.com/iamgp/phlo/commit/de99226f56630d971a0bf9d463ad751babd32c82))
* PatternCheck and Github helpers ([eefd84c](https://github.com/iamgp/phlo/commit/eefd84c10387fe2d7c3776c4b271e22ed233aebb))
* **phlo-930:** Unified Plugin System with Registry ([#98](https://github.com/iamgp/phlo/issues/98)) ([6210bd0](https://github.com/iamgp/phlo/commit/6210bd050facfb647d4a5c450c17a40ae06935e0))
* **plugins:** activate plugin system with CLI and example package per spec 006 ([d0313c9](https://github.com/iamgp/phlo/commit/d0313c94d8bc998324a647f95c76cf315bb8fbeb))
* publish to postgres ([1bfdea0](https://github.com/iamgp/phlo/commit/1bfdea01e7fa6c64bc2724b5f46e0a22d5d1bc56))
* **quality:** add reconciliation checks for cross-table validation ([#89](https://github.com/iamgp/phlo/issues/89)) ([ff748e7](https://github.com/iamgp/phlo/commit/ff748e774ccbceb6596bc554fdd679be9232ef55))
* **quality:** check naming + metadata contract ([#57](https://github.com/iamgp/phlo/issues/57)) ([622dbb5](https://github.com/iamgp/phlo/commit/622dbb532eb44809c76dbad52fe6fa6dd5ad7854))
* **quality:** emit pandera and dbt asset checks ([#73](https://github.com/iamgp/phlo/issues/73)) ([65cf271](https://github.com/iamgp/phlo/commit/65cf271ceed9884662ae50fa8d5f6976faacc443))
* **quality:** implement [@phlo](https://github.com/phlo).quality decorator per spec 003 ([d7d6d0f](https://github.com/iamgp/phlo/commit/d7d6d0fd9f3e7070a664de8d04de01517db0cacd))
* refactor to dlt and partitions ([#12](https://github.com/iamgp/phlo/issues/12)) ([31bda62](https://github.com/iamgp/phlo/commit/31bda62c3a40cd83e4debfb10a67352dd4751ff1))
* register phlo-api service plugin ([#121](https://github.com/iamgp/phlo/issues/121)) ([6c8695a](https://github.com/iamgp/phlo/commit/6c8695af873b3140c1d91250183f545e0e2e3171))
* **schemas:** add Trino-to-Pandas type mapping utilities ([4ddf133](https://github.com/iamgp/phlo/commit/4ddf133b7618e153531bb24ff5f6b80fe4c81976))
* **security:** add enterprise security configuration options ([#117](https://github.com/iamgp/phlo/issues/117)) ([3e0d4aa](https://github.com/iamgp/phlo/commit/3e0d4aafd0ee181cfdc81553daf7010dafe94054))
* standardise env config and add env export ([#130](https://github.com/iamgp/phlo/issues/130)) ([fba3e0d](https://github.com/iamgp/phlo/commit/fba3e0d08bfd8ca850b89dbae70de06563176150))
* TanStack Table migration ([#80](https://github.com/iamgp/phlo/issues/80)) ([478f927](https://github.com/iamgp/phlo/commit/478f9279ff608122ffa3aa814f8e73ff6f920da9))
* **testing:** implement testing infrastructure per spec 001 ([0eb39bb](https://github.com/iamgp/phlo/commit/0eb39bb8f463cfcb7239d3bbde9ef4173aeccf88))
* **test:** integration tests ([#126](https://github.com/iamgp/phlo/issues/126)) ([6e096ee](https://github.com/iamgp/phlo/commit/6e096eef96c88e1cbd6d6d0ec92be4d7cc53f643))
* trino password ([7b8ced7](https://github.com/iamgp/phlo/commit/7b8ced783d9f4b23f8f45fbbc1439ab6129dbe07))
* updates ([3be569b](https://github.com/iamgp/phlo/commit/3be569be19d154d277e43af36e4fc7fb80b7dc63))
* updates ([d1ff4ab](https://github.com/iamgp/phlo/commit/d1ff4ab3877a2e57e99a8c271913bfa8519b48b0))
* **validate:** warn when partition_date is declared but unused ([e07909e](https://github.com/iamgp/phlo/commit/e07909e3fe64bf6e063a343d55365e08d28b6b72))
* warn vs blocking severity policy ([#62](https://github.com/iamgp/phlo/issues/62)) ([6287e18](https://github.com/iamgp/phlo/commit/6287e18f81e53e682069e984a06b8a654b3f02b1))


### Bug Fixes

* add automatic schema evolution for new columns in merge_to_table ([f710ab7](https://github.com/iamgp/phlo/commit/f710ab73de917f9ee851e68e3429af9b62efcc2a))
* add column reordering before schema casting in merge_to_table ([f86e038](https://github.com/iamgp/phlo/commit/f86e0387c134836078a4628f2055e925a34eb6c4))
* add contents:read permission for checkout ([380298c](https://github.com/iamgp/phlo/commit/380298c27fbef4cf0d7d5312cb486035a7810907))
* add per-file ignores and skip dbt-dependent tests in CI ([72dd686](https://github.com/iamgp/phlo/commit/72dd6863ea0e50b0354a70ee3b7bfef31f18879f))
* asset checks ([4c3ea07](https://github.com/iamgp/phlo/commit/4c3ea078ed8ca1873c3b3c8ca8822b8bbfa70980))
* correct DLT usage pattern in workflow development guide ([#16](https://github.com/iamgp/phlo/issues/16)) ([7ddbed2](https://github.com/iamgp/phlo/commit/7ddbed2119d3f1ee5e4bfdfca7968054ef46d5ae))
* correct merge_config parameter in ingestion workflows ([bf8f1d6](https://github.com/iamgp/phlo/commit/bf8f1d6fe0514d09071228b58fe45c7ebe090b8e))
* correct readme.md case to README.md in pyproject.toml ([e9cacf0](https://github.com/iamgp/phlo/commit/e9cacf0e36ec2010f8378e59c6a169973bc44b24))
* dbt transforms for glucose-platform example ([813757f](https://github.com/iamgp/phlo/commit/813757f1f2f1de870c891374d0f5d6b336827003))
* **dbt:** ensure translator description is always string ([#56](https://github.com/iamgp/phlo/issues/56)) ([3af8e8f](https://github.com/iamgp/phlo/commit/3af8e8f0e4d2b990a1b5147d04e0258134a7bd5e))
* **deps:** update dependency bcrypt to &gt;=4.3.0,&lt;4.4.0 ([#38](https://github.com/iamgp/phlo/issues/38)) ([76904a3](https://github.com/iamgp/phlo/commit/76904a32c811bafe3e3a80d4c61b47b880d01923))
* **deps:** update dependency bcrypt to v5 ([#50](https://github.com/iamgp/phlo/issues/50)) ([59bb919](https://github.com/iamgp/phlo/commit/59bb91963c2a185b413d5cb94f5a74129020b56e))
* docker exec working directory and volume mount configuration ([80e9f28](https://github.com/iamgp/phlo/commit/80e9f28477a7a228883d57d8c9f16a3b8b615f27))
* Docker restart resilience and subprocess crashes ([#2](https://github.com/iamgp/phlo/issues/2)) ([dce5e5b](https://github.com/iamgp/phlo/commit/dce5e5b9f3aea56c7988ed534c5537843b5a2603))
* fix exports and remove print() ([#67](https://github.com/iamgp/phlo/issues/67)) ([dd8712a](https://github.com/iamgp/phlo/commit/dd8712a32e5578b5993267437b9d97722b555d6c))
* fixes ([e6600ec](https://github.com/iamgp/phlo/commit/e6600ec37f1a80ef12042ca38de015ddf65e1b6c))
* glucose demo ([d3007c2](https://github.com/iamgp/phlo/commit/d3007c21d9d0cabd6e64ca13e09185a9762685af))
* handle ValueError in arrow table casting ([4e7ed11](https://github.com/iamgp/phlo/commit/4e7ed1114e94eb7a020d0914c60bb1ff53b2de62))
* ignore test_quality.py in CI (imports non-existent module) ([e75bad7](https://github.com/iamgp/phlo/commit/e75bad7f8c4e44ceed562f9b77b8e34e716f082b))
* import DbtCliResource at module level for type resolution ([5d20b3d](https://github.com/iamgp/phlo/commit/5d20b3ddceffc5289101be81f835c2fb71ddc6f1))
* improve Nessie sensors and apply ruff formatting ([294bb6d](https://github.com/iamgp/phlo/commit/294bb6d96ef57b3b3eab2ecde1a504b0a6fd78c9))
* linting and type checking issues ([#9](https://github.com/iamgp/phlo/issues/9)) ([d315523](https://github.com/iamgp/phlo/commit/d315523382d365fabc9b40fceb4f8b8b3a195368))
* make sure dbt compile is run ([af4d087](https://github.com/iamgp/phlo/commit/af4d0870286f90f488aa0076f344615cc98d5715))
* mark more tests as integration and format code ([38692b9](https://github.com/iamgp/phlo/commit/38692b988636e0008bf04cf2252e49e0ce759ea1))
* **observatory:** add QueryClientProvider for SSR ([#92](https://github.com/iamgp/phlo/issues/92)) ([a55cbd9](https://github.com/iamgp/phlo/commit/a55cbd96883da1008366c2dc78de8838350c3452))
* openlineage ([76cffbc](https://github.com/iamgp/phlo/commit/76cffbc0a0fba70efab6c87c8abbbe4923a52754))
* openmetadata trino ([38a8fe1](https://github.com/iamgp/phlo/commit/38a8fe1d7d3912c08e5727f55503fbff97c5a96a))
* ports and datasource ([ca45491](https://github.com/iamgp/phlo/commit/ca45491845bcc5bcab1fc72800f8b3f9d6d6b7a5))
* postgres publish for marts and schema alignment ([f4965f4](https://github.com/iamgp/phlo/commit/f4965f4a4482fc21670dc985772b124aaa9c2950))
* remove GitHub models from glucose-platform example ([820d8aa](https://github.com/iamgp/phlo/commit/820d8aac7693483c8bc53f544f896333d983514e))
* remove type hint from dbt_assets to avoid annotation resolution ([e594d84](https://github.com/iamgp/phlo/commit/e594d847c5d77498d2712cf73d45c3cf7828a18f))
* repair 12 failing unit tests ([cfdbd29](https://github.com/iamgp/phlo/commit/cfdbd2907fe95182cd59103a827e5727ababe3ec))
* resolve Generator type annotation error in dbt discovery ([93d6a33](https://github.com/iamgp/phlo/commit/93d6a33a97fdf19e711ffedf73cf1257b8cade98))
* resolve lint errors for CI ([92464e9](https://github.com/iamgp/phlo/commit/92464e9dc2f46e7b88bd16d0b5bcf777a318dfc7))
* resolve type-check and sql-lint errors ([f89e922](https://github.com/iamgp/phlo/commit/f89e92280368b21a8366ba8dc5386afa32ea4fae))
* superset ([c85199f](https://github.com/iamgp/phlo/commit/c85199f05713182affb896f64e5bcbc042331478))
* superset setup ([9ee5ba6](https://github.com/iamgp/phlo/commit/9ee5ba67f0becd1c77ee2a1fbfe8707598d5748f))
* suppress pyiceberg Pydantic v2.12 deprecation warnings ([#131](https://github.com/iamgp/phlo/issues/131)) ([5e68e28](https://github.com/iamgp/phlo/commit/5e68e282d44ee5157c44ddf8b1737598c5c2c7d4))
* update pyiceberg expression import from IsIn to In ([425ad96](https://github.com/iamgp/phlo/commit/425ad963ae6e8cd4e8603c865510ca7860c206cd))
* use versioning prerelease for alpha releases ([12f42c0](https://github.com/iamgp/phlo/commit/12f42c0248be75bd7613cddb810bf9b497083d21))


### Documentation

* add badges, update install to use uv/PyPI ([4ca62ed](https://github.com/iamgp/phlo/commit/4ca62ed025deeaaf0588a6a4a1f58ddb11feb53e))
* add comprehensive audit compliance review ([#27](https://github.com/iamgp/phlo/issues/27)) ([3ee5972](https://github.com/iamgp/phlo/commit/3ee5972ea0f7c76f4cbf6a28dd58d0746194c60e))
* add comprehensive documentation for all components ([9159480](https://github.com/iamgp/phlo/commit/915948098cb5e25213dd0e989bf5199e4477ec64))
* add comprehensive plan for making Cascade an installable package ([#29](https://github.com/iamgp/phlo/issues/29)) ([06dd402](https://github.com/iamgp/phlo/commit/06dd4027bb824142e58ec9c69ed47a7bc3313e85))
* add comprehensive PRD for FastAPI to PostgREST migration ([#28](https://github.com/iamgp/phlo/issues/28)) ([70f4113](https://github.com/iamgp/phlo/commit/70f4113a49ea9d82792c717c282abc83d9a69da8))
* address AUDIT.md tasks 17-22 ([#10](https://github.com/iamgp/phlo/issues/10)) ([c3c7f16](https://github.com/iamgp/phlo/commit/c3c7f1604583a7415483c7c05b9354ea7657fdea))
* **adr:** add retrospective decisions ([#76](https://github.com/iamgp/phlo/issues/76)) ([1290a32](https://github.com/iamgp/phlo/commit/1290a3223843b388502cb8ae9e4ae9eab2d7d8a4))
* clean up and reorganize documentation ([e5bb0f0](https://github.com/iamgp/phlo/commit/e5bb0f040786c7b2ddb4b1e07899262b7afc4ad5))
* comprehensive usability audit with recommendations ([#22](https://github.com/iamgp/phlo/issues/22)) ([d0fa942](https://github.com/iamgp/phlo/commit/d0fa942ab11b435fff74f0207780743fad89fa70))
* **examples:** add complete test examples using phlo.testing fixtures ([db86e99](https://github.com/iamgp/phlo/commit/db86e99531edcf8c635d281d433fb1209865b120))
* fix weather example to use DLT and add documentation index ([#15](https://github.com/iamgp/phlo/issues/15)) ([de1bcc2](https://github.com/iamgp/phlo/commit/de1bcc2d0ccd4299f21039ec3d9932bbfc4bdd88))
* refactor README to follow best practices ([#25](https://github.com/iamgp/phlo/issues/25)) ([0b49d77](https://github.com/iamgp/phlo/commit/0b49d77f65f41fc717541dd11b34805b5fe14b7e))
* remove license badge ([a1ce339](https://github.com/iamgp/phlo/commit/a1ce339b54e93ec04a6b27e5a5e3f5e1a4f50f07))
* reorganize documentation into logical directory structure ([#26](https://github.com/iamgp/phlo/issues/26)) ([51e82d9](https://github.com/iamgp/phlo/commit/51e82d966ec0d237bd2f9c4295e22f955f53787b))
* simplify README and move planning docs to specs/ ([1354039](https://github.com/iamgp/phlo/commit/13540395cf2d2ef1c2469c06f88334c22226a35f))
* update all documentation ([#129](https://github.com/iamgp/phlo/issues/129)) ([19be8f0](https://github.com/iamgp/phlo/commit/19be8f0eb033743dae7586f50f9a263f700b246c))
* update blog posts with correct Nessie branching and WAP pattern ([59f7b95](https://github.com/iamgp/phlo/commit/59f7b955f16a28c1cfac2b02b32823bc6f05cbe1))
* update blog posts with current examples ([#33](https://github.com/iamgp/phlo/issues/33)) ([1b5ac3f](https://github.com/iamgp/phlo/commit/1b5ac3f95222c7b8583129bc66d08ffdf28657bb))
* update documentation for pip installation and plugin system ([#108](https://github.com/iamgp/phlo/issues/108)) ([6728346](https://github.com/iamgp/phlo/commit/6728346fd74da8b32ac2d071ed4fc53030bfabfd))


### Code Refactoring

* ([#13](https://github.com/iamgp/phlo/issues/13)) ([e58b896](https://github.com/iamgp/phlo/commit/e58b896cd53448bd90a45411563251a395ed4e3e))

## [0.1.0-alpha.2](https://github.com/iamgp/phlo/compare/v0.1.0-alpha.2...v0.1.0-alpha.2) (2025-12-26)


### ⚠ BREAKING CHANGES

* CascadeError, CascadeConfigError, etc. renamed to PhloError, PhloConfigError
* Remove phlo contracts module in favor of dbt native governance
    - Delete src/phlo/contracts/ directory
    - Delete phlo contract CLI command
    - Delete contracts tests
    - Rely on dbt contracts, freshness, and tests for governance
* Complete removal of DuckLake architecture

### Features

* add --dev mode to phlo services CLI and glucose-platform example ([13aa604](https://github.com/iamgp/phlo/commit/13aa6044163d29b94dd226f82329c643a98c82ff))
* add audit documentation files ([#23](https://github.com/iamgp/phlo/issues/23)) ([572a330](https://github.com/iamgp/phlo/commit/572a33062f35d141fed2e7c35fb11f8c3bb25dce))
* add automatic dbt transform discovery to framework ([e434202](https://github.com/iamgp/phlo/commit/e434202469004a7ad99cb24d0cd56f84901bd5ea))
* add CASCADE_HOST_PLATFORM for macOS Docker executor stability ([fe593cb](https://github.com/iamgp/phlo/commit/fe593cbb053cde6da7fd545caa436cfc71225bb5))
* add configurable merge strategies ([744df8c](https://github.com/iamgp/phlo/commit/744df8c1ca8d85b96fe25a88f9bc95023b6187b8))
* add docker services management and fix materialize command ([9f6d759](https://github.com/iamgp/phlo/commit/9f6d75967fdfd398bfd081deeb285b381047abdc))
* add GitHub data ingestion and improve asset naming ([14d619c](https://github.com/iamgp/phlo/commit/14d619c93a4861ec5e7ec76043ba019a3cf7b020))
* add github-stats phlo example ([1f75381](https://github.com/iamgp/phlo/commit/1f75381aadad996e5dfd95b44b1460b09a7b9005))
* add infrastructure configuration to phlo.yaml ([6e0554c](https://github.com/iamgp/phlo/commit/6e0554c82818a9b09b58444f38fc16ff6a50cfbc))
* add Nessie branching support and auto dbt compile ([a732815](https://github.com/iamgp/phlo/commit/a732815345e245181510fb9a60cf1205b2289142))
* add NessieResource and auto-init branches on startup ([13b619c](https://github.com/iamgp/phlo/commit/13b619c282343fd3f4c2249ba1f215e56fa9104d))
* add OpenMetadata data catalog integration ([#18](https://github.com/iamgp/phlo/issues/18)) ([9102516](https://github.com/iamgp/phlo/commit/91025169bcc314003943f2b3e146c2bcf8d84e1a))
* add Pandera validation for ingestion and fact tables ([#19](https://github.com/iamgp/phlo/issues/19)) ([117f8bb](https://github.com/iamgp/phlo/commit/117f8bb6276a30c8dedeba47e256c1c909497f34))
* add PhloSchema base class and dbt model Pandera generation ([d8bbc0c](https://github.com/iamgp/phlo/commit/d8bbc0c1e1cd749c46045c45e8c90a5e540414bf))
* add proper kind icons for assets in Dagster UI ([83aad98](https://github.com/iamgp/phlo/commit/83aad9816fda7ded2571d5341f3605d920b43fbf))
* add Pydantic validation for asset outputs ([#7](https://github.com/iamgp/phlo/issues/7)) ([768f6a3](https://github.com/iamgp/phlo/commit/768f6a36ac2d8e7137b526bd91bd82dc4a3f22e6))
* add sqruff linting tool ([#24](https://github.com/iamgp/phlo/issues/24)) ([5f594e7](https://github.com/iamgp/phlo/commit/5f594e7eb6f2be2a3ea2e4e3c90248a73609bacc))
* add Trino driver to Superset image ([d23a842](https://github.com/iamgp/phlo/commit/d23a842df3f1c35f20b6ce6367154e84533ffc21))
* added a dedicated image for the hub UI  ([#3](https://github.com/iamgp/phlo/issues/3)) ([2a372e7](https://github.com/iamgp/phlo/commit/2a372e731222348877e24c8b641dd2474ac1aac4))
* airbyte service ([7720cc2](https://github.com/iamgp/phlo/commit/7720cc286c2b839bb815b3b794d52c2ff3696825))
* **api:** implement API layer automation per spec 007 ([40e46e8](https://github.com/iamgp/phlo/commit/40e46e8a704dd0a9f4f00d8a2b0059bec88503e4))
* auto-publish dbt marts to Postgres for BI ([33e7ae8](https://github.com/iamgp/phlo/commit/33e7ae8c7870e6a39486f285434653e6e661c69b))
* blog posts ([3e00288](https://github.com/iamgp/phlo/commit/3e002884c9ff1bf19870544fe8ea0a867b1868d3))
* **catalog:** implement OpenMetadata integration per spec 009 ([f3f0f08](https://github.com/iamgp/phlo/commit/f3f0f08560c1b912f608830a6b8765f0af5ba550))
* centralized configuration management (AUDIT.md tasks 11-13) ([#6](https://github.com/iamgp/phlo/issues/6)) ([41bcd5e](https://github.com/iamgp/phlo/commit/41bcd5edbce9fe2187761814fd747a5b4e1b30a5))
* CLI hardening: services refactor + scaffold without TODOs ([#70](https://github.com/iamgp/phlo/issues/70)) ([a8a2544](https://github.com/iamgp/phlo/commit/a8a2544f5a45d565def97785c7c03ed95c18ef90))
* **cli:** add restart command and fix --profile flag behavior ([#96](https://github.com/iamgp/phlo/issues/96)) ([43deeab](https://github.com/iamgp/phlo/commit/43deeabfea471c36ea7b2400958500e290c32666))
* **cli:** generate pandera schemas from dlt inference (phlo-nwk.3.5) ([#78](https://github.com/iamgp/phlo/issues/78)) ([3207aa0](https://github.com/iamgp/phlo/commit/3207aa0bad4603c919323f5fe2cbe001387a1507))
* **cli:** implement CLI commands per spec 002 ([cf761db](https://github.com/iamgp/phlo/commit/cf761db2e5f5af9d5f0e1c9833c42d7911e2884a))
* **cli:** implement schema catalog and data contracts per specs 004 and 010 ([573c230](https://github.com/iamgp/phlo/commit/573c230ba67f769bbec7103da8e825e8f7676181))
* **cli:** scaffold publishing.yaml ([#72](https://github.com/iamgp/phlo/issues/72)) ([7e6712a](https://github.com/iamgp/phlo/commit/7e6712aecab87a13941577036dda80ff60bfd10c))
* correct grouping + move compiled SQL to metadata ([#66](https://github.com/iamgp/phlo/issues/66)) ([5380e08](https://github.com/iamgp/phlo/commit/5380e08c80160450edc0e56d02dde8031dad8993))
* datahub ([285a9a4](https://github.com/iamgp/phlo/commit/285a9a49ff42dbc5c08e5487500fd280413f3be7))
* datahub ([5678ba9](https://github.com/iamgp/phlo/commit/5678ba909a1c0c0e366def6d4204e603ea057a8e))
* docs ([a9e0d55](https://github.com/iamgp/phlo/commit/a9e0d5547d033e45d9fbbe71329faf12d6ca9a63))
* docs ([2ec7e2b](https://github.com/iamgp/phlo/commit/2ec7e2b9cdcfb9bb7f15a175be6ab698bb3bcb07))
* DuckDB connection pooling and error handling conventions (AUDIT.md tasks 15-16) ([#8](https://github.com/iamgp/phlo/issues/8)) ([9c632ce](https://github.com/iamgp/phlo/commit/9c632ce08f8e0842298549d928dfc3816bcf324e))
* great expectations ([01aab6c](https://github.com/iamgp/phlo/commit/01aab6c273581c84a62fba932dc1fc923cdee542))
* hub ([#1](https://github.com/iamgp/phlo/issues/1)) ([25f5046](https://github.com/iamgp/phlo/commit/25f5046c5e47785a12ffb402d1df23061005735a))
* implement daily partitioning for glucose data (AUDIT.md task 24) ([#11](https://github.com/iamgp/phlo/issues/11)) ([32c00c9](https://github.com/iamgp/phlo/commit/32c00c9cee45b34681a316f6f214df2876fce3ef))
* implement idempotent ingestion with merge/upsert at raw layer ([#17](https://github.com/iamgp/phlo/issues/17)) ([0a286d7](https://github.com/iamgp/phlo/commit/0a286d7bb2ce0dac54bcceeaa8a9ca16cba5dc85))
* **ingestion:** add strict_validation config and remove deprecated code ([#87](https://github.com/iamgp/phlo/issues/87)) ([d8f8688](https://github.com/iamgp/phlo/commit/d8f86886b8848e883f6fb1c0c1ec73380fca608c))
* **ingestion:** auto-inject metadata columns into ingested data ([8d968fb](https://github.com/iamgp/phlo/commit/8d968fb01e52898171f3f75b5f16dcb10b0038d0))
* initial refactor ([#20](https://github.com/iamgp/phlo/issues/20)) ([95439ab](https://github.com/iamgp/phlo/commit/95439ab8993808e36c34a3b105af20373eabf73b))
* limit datetime coercion ([#60](https://github.com/iamgp/phlo/issues/60)) ([829c89c](https://github.com/iamgp/phlo/commit/829c89c09741ce3f746382802874f5e573a66e17))
* logo ([7d1cd7a](https://github.com/iamgp/phlo/commit/7d1cd7af17e716a3556e9dc4c576df110e0df682))
* marquez ([14ac65f](https://github.com/iamgp/phlo/commit/14ac65f2aa4496315d0fc854fefde2409a13e24e))
* migrate to asset-based Dagster architecture with Airbyte integration ([d4f86ba](https://github.com/iamgp/phlo/commit/d4f86baaf07d6f91ead60ef167dbc6feeacde1e9))
* nightscout airbyte ([b27c985](https://github.com/iamgp/phlo/commit/b27c98510ce4ce2c594aab1458916646ec27cdc7))
* **observability:** implement metrics, alerting, and lineage per spec 005 ([e93832b](https://github.com/iamgp/phlo/commit/e93832b047db8b884510ec2ce80d339dd8961674))
* Observatory as core with plugin DX improvements ([#99](https://github.com/iamgp/phlo/issues/99)) ([2e16b79](https://github.com/iamgp/phlo/commit/2e16b795c859ac50de6387d174038eab609c7e71))
* observatory UI redesign (shadcn Lyra preset) ([#79](https://github.com/iamgp/phlo/issues/79)) ([8b08640](https://github.com/iamgp/phlo/commit/8b08640c47a52b0de56aa0e68ca65bee224e3c30))
* **observatory:** add authentication and real-time polling ([#91](https://github.com/iamgp/phlo/issues/91)) ([881f1f4](https://github.com/iamgp/phlo/commit/881f1f43a07fad62eced97c66fcd39c31e38b458))
* **observatory:** add Loki log querying server functions ([#94](https://github.com/iamgp/phlo/issues/94)) ([b22feac](https://github.com/iamgp/phlo/commit/b22feac5a74f39586b0d1525db78298b49d3d2f0))
* **observatory:** add responsive layout for mobile and tablet ([#90](https://github.com/iamgp/phlo/issues/90)) ([c8e0260](https://github.com/iamgp/phlo/commit/c8e0260822adda35d0d49d3195e6d45d8eeffabf))
* **observatory:** add saved queries and bookmarks ([#88](https://github.com/iamgp/phlo/issues/88)) ([923ded3](https://github.com/iamgp/phlo/commit/923ded39094596385119c44bcba73ee2b9447af0))
* **observatory:** add server-side metadata caching ([#84](https://github.com/iamgp/phlo/issues/84)) ([38bb34a](https://github.com/iamgp/phlo/commit/38bb34a0b41dbb3634bbe0b0e54dd5b7c5945af0))
* **observatory:** add structured logging with Pino ([#93](https://github.com/iamgp/phlo/issues/93)) ([732ffb6](https://github.com/iamgp/phlo/commit/732ffb602f27942cd50516bcf84b387399bdb58d))
* **observatory:** add visual diff view between pipeline stages ([#86](https://github.com/iamgp/phlo/issues/86)) ([b247100](https://github.com/iamgp/phlo/commit/b2471006d2c7e29084f8053c20a207910e236dcd))
* **observatory:** enhance command palette with table/column search ([#83](https://github.com/iamgp/phlo/issues/83)) ([7ef7427](https://github.com/iamgp/phlo/commit/7ef7427598f40baf31270378ebcf5b0d9688e74e))
* **observatory:** implement quality endpoints ([#74](https://github.com/iamgp/phlo/issues/74)) ([1ea089b](https://github.com/iamgp/phlo/commit/1ea089bec199335503eb98adeeb4a41fc2d2314f))
* **observatory:** Initial Implementation ([#52](https://github.com/iamgp/phlo/issues/52)) ([68938f9](https://github.com/iamgp/phlo/commit/68938f94ce1ef13c3df12e918b80707fe2a767da))
* **observatory:** inline contributing rows with pagination ([#82](https://github.com/iamgp/phlo/issues/82)) ([1ee3b4b](https://github.com/iamgp/phlo/commit/1ee3b4bdc174f6bc12dec7c13ab9cf87d8c401f6))
* **observatory:** make Data Explorer branch-aware (phlo-nwk.1.2) ([#77](https://github.com/iamgp/phlo/issues/77)) ([547cf1b](https://github.com/iamgp/phlo/commit/547cf1bb075e2517c70ad921ecf822337232c64d))
* **observatory:** quality center drilldown ([#75](https://github.com/iamgp/phlo/issues/75)) ([455cf35](https://github.com/iamgp/phlo/commit/455cf352d522ed4c677fc2884161c0564d055d63))
* **observatory:** settings and query guardrails ([#81](https://github.com/iamgp/phlo/issues/81)) ([1d02f5e](https://github.com/iamgp/phlo/commit/1d02f5e2d36ed33d5e44ea6f896ab7c1183f941e))
* **observatory:** virtualized table browser with search and keyboard nav ([#85](https://github.com/iamgp/phlo/issues/85)) ([bb7b70d](https://github.com/iamgp/phlo/commit/bb7b70d1e64c382b949b268944e159f7204794ae))
* openmetadata dbt ([e3b512f](https://github.com/iamgp/phlo/commit/e3b512fdf4d7d76d1311fc3aecaf3d8456bd485a))
* partition-scoped checks + failure sampling ([#63](https://github.com/iamgp/phlo/issues/63)) ([de99226](https://github.com/iamgp/phlo/commit/de99226f56630d971a0bf9d463ad751babd32c82))
* PatternCheck and Github helpers ([eefd84c](https://github.com/iamgp/phlo/commit/eefd84c10387fe2d7c3776c4b271e22ed233aebb))
* **phlo-930:** Unified Plugin System with Registry ([#98](https://github.com/iamgp/phlo/issues/98)) ([6210bd0](https://github.com/iamgp/phlo/commit/6210bd050facfb647d4a5c450c17a40ae06935e0))
* **plugins:** activate plugin system with CLI and example package per spec 006 ([d0313c9](https://github.com/iamgp/phlo/commit/d0313c94d8bc998324a647f95c76cf315bb8fbeb))
* publish to postgres ([1bfdea0](https://github.com/iamgp/phlo/commit/1bfdea01e7fa6c64bc2724b5f46e0a22d5d1bc56))
* **quality:** add reconciliation checks for cross-table validation ([#89](https://github.com/iamgp/phlo/issues/89)) ([ff748e7](https://github.com/iamgp/phlo/commit/ff748e774ccbceb6596bc554fdd679be9232ef55))
* **quality:** check naming + metadata contract ([#57](https://github.com/iamgp/phlo/issues/57)) ([622dbb5](https://github.com/iamgp/phlo/commit/622dbb532eb44809c76dbad52fe6fa6dd5ad7854))
* **quality:** emit pandera and dbt asset checks ([#73](https://github.com/iamgp/phlo/issues/73)) ([65cf271](https://github.com/iamgp/phlo/commit/65cf271ceed9884662ae50fa8d5f6976faacc443))
* **quality:** implement [@phlo](https://github.com/phlo).quality decorator per spec 003 ([d7d6d0f](https://github.com/iamgp/phlo/commit/d7d6d0fd9f3e7070a664de8d04de01517db0cacd))
* refactor to dlt and partitions ([#12](https://github.com/iamgp/phlo/issues/12)) ([31bda62](https://github.com/iamgp/phlo/commit/31bda62c3a40cd83e4debfb10a67352dd4751ff1))
* **schemas:** add Trino-to-Pandas type mapping utilities ([4ddf133](https://github.com/iamgp/phlo/commit/4ddf133b7618e153531bb24ff5f6b80fe4c81976))
* TanStack Table migration ([#80](https://github.com/iamgp/phlo/issues/80)) ([478f927](https://github.com/iamgp/phlo/commit/478f9279ff608122ffa3aa814f8e73ff6f920da9))
* **testing:** implement testing infrastructure per spec 001 ([0eb39bb](https://github.com/iamgp/phlo/commit/0eb39bb8f463cfcb7239d3bbde9ef4173aeccf88))
* trino password ([7b8ced7](https://github.com/iamgp/phlo/commit/7b8ced783d9f4b23f8f45fbbc1439ab6129dbe07))
* updates ([3be569b](https://github.com/iamgp/phlo/commit/3be569be19d154d277e43af36e4fc7fb80b7dc63))
* updates ([d1ff4ab](https://github.com/iamgp/phlo/commit/d1ff4ab3877a2e57e99a8c271913bfa8519b48b0))
* **validate:** warn when partition_date is declared but unused ([e07909e](https://github.com/iamgp/phlo/commit/e07909e3fe64bf6e063a343d55365e08d28b6b72))
* warn vs blocking severity policy ([#62](https://github.com/iamgp/phlo/issues/62)) ([6287e18](https://github.com/iamgp/phlo/commit/6287e18f81e53e682069e984a06b8a654b3f02b1))


### Bug Fixes

* add automatic schema evolution for new columns in merge_to_table ([f710ab7](https://github.com/iamgp/phlo/commit/f710ab73de917f9ee851e68e3429af9b62efcc2a))
* add column reordering before schema casting in merge_to_table ([f86e038](https://github.com/iamgp/phlo/commit/f86e0387c134836078a4628f2055e925a34eb6c4))
* add contents:read permission for checkout ([380298c](https://github.com/iamgp/phlo/commit/380298c27fbef4cf0d7d5312cb486035a7810907))
* add per-file ignores and skip dbt-dependent tests in CI ([72dd686](https://github.com/iamgp/phlo/commit/72dd6863ea0e50b0354a70ee3b7bfef31f18879f))
* asset checks ([4c3ea07](https://github.com/iamgp/phlo/commit/4c3ea078ed8ca1873c3b3c8ca8822b8bbfa70980))
* correct DLT usage pattern in workflow development guide ([#16](https://github.com/iamgp/phlo/issues/16)) ([7ddbed2](https://github.com/iamgp/phlo/commit/7ddbed2119d3f1ee5e4bfdfca7968054ef46d5ae))
* correct merge_config parameter in ingestion workflows ([bf8f1d6](https://github.com/iamgp/phlo/commit/bf8f1d6fe0514d09071228b58fe45c7ebe090b8e))
* correct readme.md case to README.md in pyproject.toml ([e9cacf0](https://github.com/iamgp/phlo/commit/e9cacf0e36ec2010f8378e59c6a169973bc44b24))
* dbt transforms for glucose-platform example ([813757f](https://github.com/iamgp/phlo/commit/813757f1f2f1de870c891374d0f5d6b336827003))
* **dbt:** ensure translator description is always string ([#56](https://github.com/iamgp/phlo/issues/56)) ([3af8e8f](https://github.com/iamgp/phlo/commit/3af8e8f0e4d2b990a1b5147d04e0258134a7bd5e))
* **deps:** update dependency bcrypt to &gt;=4.3.0,&lt;4.4.0 ([#38](https://github.com/iamgp/phlo/issues/38)) ([76904a3](https://github.com/iamgp/phlo/commit/76904a32c811bafe3e3a80d4c61b47b880d01923))
* **deps:** update dependency bcrypt to v5 ([#50](https://github.com/iamgp/phlo/issues/50)) ([59bb919](https://github.com/iamgp/phlo/commit/59bb91963c2a185b413d5cb94f5a74129020b56e))
* docker exec working directory and volume mount configuration ([80e9f28](https://github.com/iamgp/phlo/commit/80e9f28477a7a228883d57d8c9f16a3b8b615f27))
* Docker restart resilience and subprocess crashes ([#2](https://github.com/iamgp/phlo/issues/2)) ([dce5e5b](https://github.com/iamgp/phlo/commit/dce5e5b9f3aea56c7988ed534c5537843b5a2603))
* fix exports and remove print() ([#67](https://github.com/iamgp/phlo/issues/67)) ([dd8712a](https://github.com/iamgp/phlo/commit/dd8712a32e5578b5993267437b9d97722b555d6c))
* fixes ([e6600ec](https://github.com/iamgp/phlo/commit/e6600ec37f1a80ef12042ca38de015ddf65e1b6c))
* glucose demo ([d3007c2](https://github.com/iamgp/phlo/commit/d3007c21d9d0cabd6e64ca13e09185a9762685af))
* handle ValueError in arrow table casting ([4e7ed11](https://github.com/iamgp/phlo/commit/4e7ed1114e94eb7a020d0914c60bb1ff53b2de62))
* ignore test_quality.py in CI (imports non-existent module) ([e75bad7](https://github.com/iamgp/phlo/commit/e75bad7f8c4e44ceed562f9b77b8e34e716f082b))
* import DbtCliResource at module level for type resolution ([5d20b3d](https://github.com/iamgp/phlo/commit/5d20b3ddceffc5289101be81f835c2fb71ddc6f1))
* improve Nessie sensors and apply ruff formatting ([294bb6d](https://github.com/iamgp/phlo/commit/294bb6d96ef57b3b3eab2ecde1a504b0a6fd78c9))
* linting and type checking issues ([#9](https://github.com/iamgp/phlo/issues/9)) ([d315523](https://github.com/iamgp/phlo/commit/d315523382d365fabc9b40fceb4f8b8b3a195368))
* make sure dbt compile is run ([af4d087](https://github.com/iamgp/phlo/commit/af4d0870286f90f488aa0076f344615cc98d5715))
* mark more tests as integration and format code ([38692b9](https://github.com/iamgp/phlo/commit/38692b988636e0008bf04cf2252e49e0ce759ea1))
* **observatory:** add QueryClientProvider for SSR ([#92](https://github.com/iamgp/phlo/issues/92)) ([a55cbd9](https://github.com/iamgp/phlo/commit/a55cbd96883da1008366c2dc78de8838350c3452))
* openlineage ([76cffbc](https://github.com/iamgp/phlo/commit/76cffbc0a0fba70efab6c87c8abbbe4923a52754))
* openmetadata trino ([38a8fe1](https://github.com/iamgp/phlo/commit/38a8fe1d7d3912c08e5727f55503fbff97c5a96a))
* ports and datasource ([ca45491](https://github.com/iamgp/phlo/commit/ca45491845bcc5bcab1fc72800f8b3f9d6d6b7a5))
* postgres publish for marts and schema alignment ([f4965f4](https://github.com/iamgp/phlo/commit/f4965f4a4482fc21670dc985772b124aaa9c2950))
* remove GitHub models from glucose-platform example ([820d8aa](https://github.com/iamgp/phlo/commit/820d8aac7693483c8bc53f544f896333d983514e))
* remove type hint from dbt_assets to avoid annotation resolution ([e594d84](https://github.com/iamgp/phlo/commit/e594d847c5d77498d2712cf73d45c3cf7828a18f))
* repair 12 failing unit tests ([cfdbd29](https://github.com/iamgp/phlo/commit/cfdbd2907fe95182cd59103a827e5727ababe3ec))
* resolve Generator type annotation error in dbt discovery ([93d6a33](https://github.com/iamgp/phlo/commit/93d6a33a97fdf19e711ffedf73cf1257b8cade98))
* resolve lint errors for CI ([92464e9](https://github.com/iamgp/phlo/commit/92464e9dc2f46e7b88bd16d0b5bcf777a318dfc7))
* resolve type-check and sql-lint errors ([f89e922](https://github.com/iamgp/phlo/commit/f89e92280368b21a8366ba8dc5386afa32ea4fae))
* superset ([c85199f](https://github.com/iamgp/phlo/commit/c85199f05713182affb896f64e5bcbc042331478))
* superset setup ([9ee5ba6](https://github.com/iamgp/phlo/commit/9ee5ba67f0becd1c77ee2a1fbfe8707598d5748f))
* update pyiceberg expression import from IsIn to In ([425ad96](https://github.com/iamgp/phlo/commit/425ad963ae6e8cd4e8603c865510ca7860c206cd))
* use versioning prerelease for alpha releases ([12f42c0](https://github.com/iamgp/phlo/commit/12f42c0248be75bd7613cddb810bf9b497083d21))


### Documentation

* add badges, update install to use uv/PyPI ([4ca62ed](https://github.com/iamgp/phlo/commit/4ca62ed025deeaaf0588a6a4a1f58ddb11feb53e))
* add comprehensive audit compliance review ([#27](https://github.com/iamgp/phlo/issues/27)) ([3ee5972](https://github.com/iamgp/phlo/commit/3ee5972ea0f7c76f4cbf6a28dd58d0746194c60e))
* add comprehensive documentation for all components ([9159480](https://github.com/iamgp/phlo/commit/915948098cb5e25213dd0e989bf5199e4477ec64))
* add comprehensive plan for making Cascade an installable package ([#29](https://github.com/iamgp/phlo/issues/29)) ([06dd402](https://github.com/iamgp/phlo/commit/06dd4027bb824142e58ec9c69ed47a7bc3313e85))
* add comprehensive PRD for FastAPI to PostgREST migration ([#28](https://github.com/iamgp/phlo/issues/28)) ([70f4113](https://github.com/iamgp/phlo/commit/70f4113a49ea9d82792c717c282abc83d9a69da8))
* address AUDIT.md tasks 17-22 ([#10](https://github.com/iamgp/phlo/issues/10)) ([c3c7f16](https://github.com/iamgp/phlo/commit/c3c7f1604583a7415483c7c05b9354ea7657fdea))
* **adr:** add retrospective decisions ([#76](https://github.com/iamgp/phlo/issues/76)) ([1290a32](https://github.com/iamgp/phlo/commit/1290a3223843b388502cb8ae9e4ae9eab2d7d8a4))
* clean up and reorganize documentation ([e5bb0f0](https://github.com/iamgp/phlo/commit/e5bb0f040786c7b2ddb4b1e07899262b7afc4ad5))
* comprehensive usability audit with recommendations ([#22](https://github.com/iamgp/phlo/issues/22)) ([d0fa942](https://github.com/iamgp/phlo/commit/d0fa942ab11b435fff74f0207780743fad89fa70))
* **examples:** add complete test examples using phlo.testing fixtures ([db86e99](https://github.com/iamgp/phlo/commit/db86e99531edcf8c635d281d433fb1209865b120))
* fix weather example to use DLT and add documentation index ([#15](https://github.com/iamgp/phlo/issues/15)) ([de1bcc2](https://github.com/iamgp/phlo/commit/de1bcc2d0ccd4299f21039ec3d9932bbfc4bdd88))
* refactor README to follow best practices ([#25](https://github.com/iamgp/phlo/issues/25)) ([0b49d77](https://github.com/iamgp/phlo/commit/0b49d77f65f41fc717541dd11b34805b5fe14b7e))
* remove license badge ([a1ce339](https://github.com/iamgp/phlo/commit/a1ce339b54e93ec04a6b27e5a5e3f5e1a4f50f07))
* reorganize documentation into logical directory structure ([#26](https://github.com/iamgp/phlo/issues/26)) ([51e82d9](https://github.com/iamgp/phlo/commit/51e82d966ec0d237bd2f9c4295e22f955f53787b))
* simplify README and move planning docs to specs/ ([1354039](https://github.com/iamgp/phlo/commit/13540395cf2d2ef1c2469c06f88334c22226a35f))
* update blog posts with correct Nessie branching and WAP pattern ([59f7b95](https://github.com/iamgp/phlo/commit/59f7b955f16a28c1cfac2b02b32823bc6f05cbe1))
* update blog posts with current examples ([#33](https://github.com/iamgp/phlo/issues/33)) ([1b5ac3f](https://github.com/iamgp/phlo/commit/1b5ac3f95222c7b8583129bc66d08ffdf28657bb))


### Code Refactoring

* ([#13](https://github.com/iamgp/phlo/issues/13)) ([e58b896](https://github.com/iamgp/phlo/commit/e58b896cd53448bd90a45411563251a395ed4e3e))

## [0.1.0-alpha.1](https://github.com/iamgp/phlo/compare/v0.1.0-alpha.1...v0.1.0-alpha.1) (2025-12-26)


### ⚠ BREAKING CHANGES

* CascadeError, CascadeConfigError, etc. renamed to PhloError, PhloConfigError

### Features

* CLI hardening: services refactor + scaffold without TODOs ([#70](https://github.com/iamgp/phlo/issues/70)) ([a8a2544](https://github.com/iamgp/phlo/commit/a8a2544f5a45d565def97785c7c03ed95c18ef90))
* **cli:** add restart command and fix --profile flag behavior ([#96](https://github.com/iamgp/phlo/issues/96)) ([43deeab](https://github.com/iamgp/phlo/commit/43deeabfea471c36ea7b2400958500e290c32666))
* **cli:** generate pandera schemas from dlt inference (phlo-nwk.3.5) ([#78](https://github.com/iamgp/phlo/issues/78)) ([3207aa0](https://github.com/iamgp/phlo/commit/3207aa0bad4603c919323f5fe2cbe001387a1507))
* **cli:** scaffold publishing.yaml ([#72](https://github.com/iamgp/phlo/issues/72)) ([7e6712a](https://github.com/iamgp/phlo/commit/7e6712aecab87a13941577036dda80ff60bfd10c))
* correct grouping + move compiled SQL to metadata ([#66](https://github.com/iamgp/phlo/issues/66)) ([5380e08](https://github.com/iamgp/phlo/commit/5380e08c80160450edc0e56d02dde8031dad8993))
* **ingestion:** add strict_validation config and remove deprecated code ([#87](https://github.com/iamgp/phlo/issues/87)) ([d8f8688](https://github.com/iamgp/phlo/commit/d8f86886b8848e883f6fb1c0c1ec73380fca608c))
* limit datetime coercion ([#60](https://github.com/iamgp/phlo/issues/60)) ([829c89c](https://github.com/iamgp/phlo/commit/829c89c09741ce3f746382802874f5e573a66e17))
* Observatory as core with plugin DX improvements ([#99](https://github.com/iamgp/phlo/issues/99)) ([2e16b79](https://github.com/iamgp/phlo/commit/2e16b795c859ac50de6387d174038eab609c7e71))
* observatory UI redesign (shadcn Lyra preset) ([#79](https://github.com/iamgp/phlo/issues/79)) ([8b08640](https://github.com/iamgp/phlo/commit/8b08640c47a52b0de56aa0e68ca65bee224e3c30))
* **observatory:** add authentication and real-time polling ([#91](https://github.com/iamgp/phlo/issues/91)) ([881f1f4](https://github.com/iamgp/phlo/commit/881f1f43a07fad62eced97c66fcd39c31e38b458))
* **observatory:** add Loki log querying server functions ([#94](https://github.com/iamgp/phlo/issues/94)) ([b22feac](https://github.com/iamgp/phlo/commit/b22feac5a74f39586b0d1525db78298b49d3d2f0))
* **observatory:** add responsive layout for mobile and tablet ([#90](https://github.com/iamgp/phlo/issues/90)) ([c8e0260](https://github.com/iamgp/phlo/commit/c8e0260822adda35d0d49d3195e6d45d8eeffabf))
* **observatory:** add saved queries and bookmarks ([#88](https://github.com/iamgp/phlo/issues/88)) ([923ded3](https://github.com/iamgp/phlo/commit/923ded39094596385119c44bcba73ee2b9447af0))
* **observatory:** add server-side metadata caching ([#84](https://github.com/iamgp/phlo/issues/84)) ([38bb34a](https://github.com/iamgp/phlo/commit/38bb34a0b41dbb3634bbe0b0e54dd5b7c5945af0))
* **observatory:** add structured logging with Pino ([#93](https://github.com/iamgp/phlo/issues/93)) ([732ffb6](https://github.com/iamgp/phlo/commit/732ffb602f27942cd50516bcf84b387399bdb58d))
* **observatory:** add visual diff view between pipeline stages ([#86](https://github.com/iamgp/phlo/issues/86)) ([b247100](https://github.com/iamgp/phlo/commit/b2471006d2c7e29084f8053c20a207910e236dcd))
* **observatory:** enhance command palette with table/column search ([#83](https://github.com/iamgp/phlo/issues/83)) ([7ef7427](https://github.com/iamgp/phlo/commit/7ef7427598f40baf31270378ebcf5b0d9688e74e))
* **observatory:** implement quality endpoints ([#74](https://github.com/iamgp/phlo/issues/74)) ([1ea089b](https://github.com/iamgp/phlo/commit/1ea089bec199335503eb98adeeb4a41fc2d2314f))
* **observatory:** Initial Implementation ([#52](https://github.com/iamgp/phlo/issues/52)) ([68938f9](https://github.com/iamgp/phlo/commit/68938f94ce1ef13c3df12e918b80707fe2a767da))
* **observatory:** inline contributing rows with pagination ([#82](https://github.com/iamgp/phlo/issues/82)) ([1ee3b4b](https://github.com/iamgp/phlo/commit/1ee3b4bdc174f6bc12dec7c13ab9cf87d8c401f6))
* **observatory:** make Data Explorer branch-aware (phlo-nwk.1.2) ([#77](https://github.com/iamgp/phlo/issues/77)) ([547cf1b](https://github.com/iamgp/phlo/commit/547cf1bb075e2517c70ad921ecf822337232c64d))
* **observatory:** quality center drilldown ([#75](https://github.com/iamgp/phlo/issues/75)) ([455cf35](https://github.com/iamgp/phlo/commit/455cf352d522ed4c677fc2884161c0564d055d63))
* **observatory:** settings and query guardrails ([#81](https://github.com/iamgp/phlo/issues/81)) ([1d02f5e](https://github.com/iamgp/phlo/commit/1d02f5e2d36ed33d5e44ea6f896ab7c1183f941e))
* **observatory:** virtualized table browser with search and keyboard nav ([#85](https://github.com/iamgp/phlo/issues/85)) ([bb7b70d](https://github.com/iamgp/phlo/commit/bb7b70d1e64c382b949b268944e159f7204794ae))
* partition-scoped checks + failure sampling ([#63](https://github.com/iamgp/phlo/issues/63)) ([de99226](https://github.com/iamgp/phlo/commit/de99226f56630d971a0bf9d463ad751babd32c82))
* **phlo-930:** Unified Plugin System with Registry ([#98](https://github.com/iamgp/phlo/issues/98)) ([6210bd0](https://github.com/iamgp/phlo/commit/6210bd050facfb647d4a5c450c17a40ae06935e0))
* **quality:** add reconciliation checks for cross-table validation ([#89](https://github.com/iamgp/phlo/issues/89)) ([ff748e7](https://github.com/iamgp/phlo/commit/ff748e774ccbceb6596bc554fdd679be9232ef55))
* **quality:** check naming + metadata contract ([#57](https://github.com/iamgp/phlo/issues/57)) ([622dbb5](https://github.com/iamgp/phlo/commit/622dbb532eb44809c76dbad52fe6fa6dd5ad7854))
* **quality:** emit pandera and dbt asset checks ([#73](https://github.com/iamgp/phlo/issues/73)) ([65cf271](https://github.com/iamgp/phlo/commit/65cf271ceed9884662ae50fa8d5f6976faacc443))
* TanStack Table migration ([#80](https://github.com/iamgp/phlo/issues/80)) ([478f927](https://github.com/iamgp/phlo/commit/478f9279ff608122ffa3aa814f8e73ff6f920da9))
* warn vs blocking severity policy ([#62](https://github.com/iamgp/phlo/issues/62)) ([6287e18](https://github.com/iamgp/phlo/commit/6287e18f81e53e682069e984a06b8a654b3f02b1))


### Bug Fixes

* add contents:read permission for checkout ([380298c](https://github.com/iamgp/phlo/commit/380298c27fbef4cf0d7d5312cb486035a7810907))
* **dbt:** ensure translator description is always string ([#56](https://github.com/iamgp/phlo/issues/56)) ([3af8e8f](https://github.com/iamgp/phlo/commit/3af8e8f0e4d2b990a1b5147d04e0258134a7bd5e))
* **deps:** update dependency bcrypt to v5 ([#50](https://github.com/iamgp/phlo/issues/50)) ([59bb919](https://github.com/iamgp/phlo/commit/59bb91963c2a185b413d5cb94f5a74129020b56e))
* fix exports and remove print() ([#67](https://github.com/iamgp/phlo/issues/67)) ([dd8712a](https://github.com/iamgp/phlo/commit/dd8712a32e5578b5993267437b9d97722b555d6c))
* **observatory:** add QueryClientProvider for SSR ([#92](https://github.com/iamgp/phlo/issues/92)) ([a55cbd9](https://github.com/iamgp/phlo/commit/a55cbd96883da1008366c2dc78de8838350c3452))


### Documentation

* **adr:** add retrospective decisions ([#76](https://github.com/iamgp/phlo/issues/76)) ([1290a32](https://github.com/iamgp/phlo/commit/1290a3223843b388502cb8ae9e4ae9eab2d7d8a4))

## [0.1.0-alpha.1](https://github.com/iamgp/phlo/compare/v0.1.0-alpha.0...v0.1.0-alpha.1) (2025-12-07)

### ⚠ BREAKING CHANGES

- Remove phlo contracts module in favor of dbt native governance
  - Delete src/phlo/contracts/ directory
  - Delete phlo contract CLI command
  - Delete contracts tests
  - Rely on dbt contracts, freshness, and tests for governance
- Complete removal of DuckLake architecture

### Features

- add --dev mode to phlo services CLI and glucose-platform example ([13aa604](https://github.com/iamgp/phlo/commit/13aa6044163d29b94dd226f82329c643a98c82ff))
- add audit documentation files ([#23](https://github.com/iamgp/phlo/issues/23)) ([572a330](https://github.com/iamgp/phlo/commit/572a33062f35d141fed2e7c35fb11f8c3bb25dce))
- add automatic dbt transform discovery to framework ([e434202](https://github.com/iamgp/phlo/commit/e434202469004a7ad99cb24d0cd56f84901bd5ea))
- add CASCADE_HOST_PLATFORM for macOS Docker executor stability ([fe593cb](https://github.com/iamgp/phlo/commit/fe593cbb053cde6da7fd545caa436cfc71225bb5))
- add configurable merge strategies ([744df8c](https://github.com/iamgp/phlo/commit/744df8c1ca8d85b96fe25a88f9bc95023b6187b8))
- add docker services management and fix materialize command ([9f6d759](https://github.com/iamgp/phlo/commit/9f6d75967fdfd398bfd081deeb285b381047abdc))
- add GitHub data ingestion and improve asset naming ([14d619c](https://github.com/iamgp/phlo/commit/14d619c93a4861ec5e7ec76043ba019a3cf7b020))
- add github-stats phlo example ([1f75381](https://github.com/iamgp/phlo/commit/1f75381aadad996e5dfd95b44b1460b09a7b9005))
- add infrastructure configuration to phlo.yaml ([6e0554c](https://github.com/iamgp/phlo/commit/6e0554c82818a9b09b58444f38fc16ff6a50cfbc))
- add Nessie branching support and auto dbt compile ([a732815](https://github.com/iamgp/phlo/commit/a732815345e245181510fb9a60cf1205b2289142))
- add NessieResource and auto-init branches on startup ([13b619c](https://github.com/iamgp/phlo/commit/13b619c282343fd3f4c2249ba1f215e56fa9104d))
- add OpenMetadata data catalog integration ([#18](https://github.com/iamgp/phlo/issues/18)) ([9102516](https://github.com/iamgp/phlo/commit/91025169bcc314003943f2b3e146c2bcf8d84e1a))
- add Pandera validation for ingestion and fact tables ([#19](https://github.com/iamgp/phlo/issues/19)) ([117f8bb](https://github.com/iamgp/phlo/commit/117f8bb6276a30c8dedeba47e256c1c909497f34))
- add PhloSchema base class and dbt model Pandera generation ([d8bbc0c](https://github.com/iamgp/phlo/commit/d8bbc0c1e1cd749c46045c45e8c90a5e540414bf))
- add proper kind icons for assets in Dagster UI ([83aad98](https://github.com/iamgp/phlo/commit/83aad9816fda7ded2571d5341f3605d920b43fbf))
- add Pydantic validation for asset outputs ([#7](https://github.com/iamgp/phlo/issues/7)) ([768f6a3](https://github.com/iamgp/phlo/commit/768f6a36ac2d8e7137b526bd91bd82dc4a3f22e6))
- add sqruff linting tool ([#24](https://github.com/iamgp/phlo/issues/24)) ([5f594e7](https://github.com/iamgp/phlo/commit/5f594e7eb6f2be2a3ea2e4e3c90248a73609bacc))
- add Trino driver to Superset image ([d23a842](https://github.com/iamgp/phlo/commit/d23a842df3f1c35f20b6ce6367154e84533ffc21))
- added a dedicated image for the hub UI ([#3](https://github.com/iamgp/phlo/issues/3)) ([2a372e7](https://github.com/iamgp/phlo/commit/2a372e731222348877e24c8b641dd2474ac1aac4))
- airbyte service ([7720cc2](https://github.com/iamgp/phlo/commit/7720cc286c2b839bb815b3b794d52c2ff3696825))
- **api:** implement API layer automation per spec 007 ([40e46e8](https://github.com/iamgp/phlo/commit/40e46e8a704dd0a9f4f00d8a2b0059bec88503e4))
- auto-publish dbt marts to Postgres for BI ([33e7ae8](https://github.com/iamgp/phlo/commit/33e7ae8c7870e6a39486f285434653e6e661c69b))
- blog posts ([3e00288](https://github.com/iamgp/phlo/commit/3e002884c9ff1bf19870544fe8ea0a867b1868d3))
- **catalog:** implement OpenMetadata integration per spec 009 ([f3f0f08](https://github.com/iamgp/phlo/commit/f3f0f08560c1b912f608830a6b8765f0af5ba550))
- centralized configuration management (AUDIT.md tasks 11-13) ([#6](https://github.com/iamgp/phlo/issues/6)) ([41bcd5e](https://github.com/iamgp/phlo/commit/41bcd5edbce9fe2187761814fd747a5b4e1b30a5))
- **cli:** implement CLI commands per spec 002 ([cf761db](https://github.com/iamgp/phlo/commit/cf761db2e5f5af9d5f0e1c9833c42d7911e2884a))
- **cli:** implement schema catalog and data contracts per specs 004 and 010 ([573c230](https://github.com/iamgp/phlo/commit/573c230ba67f769bbec7103da8e825e8f7676181))
- datahub ([285a9a4](https://github.com/iamgp/phlo/commit/285a9a49ff42dbc5c08e5487500fd280413f3be7))
- datahub ([5678ba9](https://github.com/iamgp/phlo/commit/5678ba909a1c0c0e366def6d4204e603ea057a8e))
- docs ([a9e0d55](https://github.com/iamgp/phlo/commit/a9e0d5547d033e45d9fbbe71329faf12d6ca9a63))
- docs ([2ec7e2b](https://github.com/iamgp/phlo/commit/2ec7e2b9cdcfb9bb7f15a175be6ab698bb3bcb07))
- DuckDB connection pooling and error handling conventions (AUDIT.md tasks 15-16) ([#8](https://github.com/iamgp/phlo/issues/8)) ([9c632ce](https://github.com/iamgp/phlo/commit/9c632ce08f8e0842298549d928dfc3816bcf324e))
- great expectations ([01aab6c](https://github.com/iamgp/phlo/commit/01aab6c273581c84a62fba932dc1fc923cdee542))
- hub ([#1](https://github.com/iamgp/phlo/issues/1)) ([25f5046](https://github.com/iamgp/phlo/commit/25f5046c5e47785a12ffb402d1df23061005735a))
- implement daily partitioning for glucose data (AUDIT.md task 24) ([#11](https://github.com/iamgp/phlo/issues/11)) ([32c00c9](https://github.com/iamgp/phlo/commit/32c00c9cee45b34681a316f6f214df2876fce3ef))
- implement idempotent ingestion with merge/upsert at raw layer ([#17](https://github.com/iamgp/phlo/issues/17)) ([0a286d7](https://github.com/iamgp/phlo/commit/0a286d7bb2ce0dac54bcceeaa8a9ca16cba5dc85))
- **ingestion:** auto-inject metadata columns into ingested data ([8d968fb](https://github.com/iamgp/phlo/commit/8d968fb01e52898171f3f75b5f16dcb10b0038d0))
- initial refactor ([#20](https://github.com/iamgp/phlo/issues/20)) ([95439ab](https://github.com/iamgp/phlo/commit/95439ab8993808e36c34a3b105af20373eabf73b))
- logo ([7d1cd7a](https://github.com/iamgp/phlo/commit/7d1cd7af17e716a3556e9dc4c576df110e0df682))
- marquez ([14ac65f](https://github.com/iamgp/phlo/commit/14ac65f2aa4496315d0fc854fefde2409a13e24e))
- migrate to asset-based Dagster architecture with Airbyte integration ([d4f86ba](https://github.com/iamgp/phlo/commit/d4f86baaf07d6f91ead60ef167dbc6feeacde1e9))
- nightscout airbyte ([b27c985](https://github.com/iamgp/phlo/commit/b27c98510ce4ce2c594aab1458916646ec27cdc7))
- **observability:** implement metrics, alerting, and lineage per spec 005 ([e93832b](https://github.com/iamgp/phlo/commit/e93832b047db8b884510ec2ce80d339dd8961674))
- openmetadata dbt ([e3b512f](https://github.com/iamgp/phlo/commit/e3b512fdf4d7d76d1311fc3aecaf3d8456bd485a))
- PatternCheck and Github helpers ([eefd84c](https://github.com/iamgp/phlo/commit/eefd84c10387fe2d7c3776c4b271e22ed233aebb))
- **plugins:** activate plugin system with CLI and example package per spec 006 ([d0313c9](https://github.com/iamgp/phlo/commit/d0313c94d8bc998324a647f95c76cf315bb8fbeb))
- publish to postgres ([1bfdea0](https://github.com/iamgp/phlo/commit/1bfdea01e7fa6c64bc2724b5f46e0a22d5d1bc56))
- **quality:** implement [@phlo](https://github.com/phlo).quality decorator per spec 003 ([d7d6d0f](https://github.com/iamgp/phlo/commit/d7d6d0fd9f3e7070a664de8d04de01517db0cacd))
- refactor to dlt and partitions ([#12](https://github.com/iamgp/phlo/issues/12)) ([31bda62](https://github.com/iamgp/phlo/commit/31bda62c3a40cd83e4debfb10a67352dd4751ff1))
- **schemas:** add Trino-to-Pandas type mapping utilities ([4ddf133](https://github.com/iamgp/phlo/commit/4ddf133b7618e153531bb24ff5f6b80fe4c81976))
- **testing:** implement testing infrastructure per spec 001 ([0eb39bb](https://github.com/iamgp/phlo/commit/0eb39bb8f463cfcb7239d3bbde9ef4173aeccf88))
- trino password ([7b8ced7](https://github.com/iamgp/phlo/commit/7b8ced783d9f4b23f8f45fbbc1439ab6129dbe07))
- updates ([3be569b](https://github.com/iamgp/phlo/commit/3be569be19d154d277e43af36e4fc7fb80b7dc63))
- updates ([d1ff4ab](https://github.com/iamgp/phlo/commit/d1ff4ab3877a2e57e99a8c271913bfa8519b48b0))
- **validate:** warn when partition_date is declared but unused ([e07909e](https://github.com/iamgp/phlo/commit/e07909e3fe64bf6e063a343d55365e08d28b6b72))

### Bug Fixes

- add automatic schema evolution for new columns in merge_to_table ([f710ab7](https://github.com/iamgp/phlo/commit/f710ab73de917f9ee851e68e3429af9b62efcc2a))
- add column reordering before schema casting in merge_to_table ([f86e038](https://github.com/iamgp/phlo/commit/f86e0387c134836078a4628f2055e925a34eb6c4))
- add per-file ignores and skip dbt-dependent tests in CI ([72dd686](https://github.com/iamgp/phlo/commit/72dd6863ea0e50b0354a70ee3b7bfef31f18879f))
- asset checks ([4c3ea07](https://github.com/iamgp/phlo/commit/4c3ea078ed8ca1873c3b3c8ca8822b8bbfa70980))
- correct DLT usage pattern in workflow development guide ([#16](https://github.com/iamgp/phlo/issues/16)) ([7ddbed2](https://github.com/iamgp/phlo/commit/7ddbed2119d3f1ee5e4bfdfca7968054ef46d5ae))
- correct merge_config parameter in ingestion workflows ([bf8f1d6](https://github.com/iamgp/phlo/commit/bf8f1d6fe0514d09071228b58fe45c7ebe090b8e))
- correct readme.md case to README.md in pyproject.toml ([e9cacf0](https://github.com/iamgp/phlo/commit/e9cacf0e36ec2010f8378e59c6a169973bc44b24))
- dbt transforms for glucose-platform example ([813757f](https://github.com/iamgp/phlo/commit/813757f1f2f1de870c891374d0f5d6b336827003))
- **deps:** update dependency bcrypt to &gt;=4.3.0,&lt;4.4.0 ([#38](https://github.com/iamgp/phlo/issues/38)) ([76904a3](https://github.com/iamgp/phlo/commit/76904a32c811bafe3e3a80d4c61b47b880d01923))
- docker exec working directory and volume mount configuration ([80e9f28](https://github.com/iamgp/phlo/commit/80e9f28477a7a228883d57d8c9f16a3b8b615f27))
- Docker restart resilience and subprocess crashes ([#2](https://github.com/iamgp/phlo/issues/2)) ([dce5e5b](https://github.com/iamgp/phlo/commit/dce5e5b9f3aea56c7988ed534c5537843b5a2603))
- fixes ([e6600ec](https://github.com/iamgp/phlo/commit/e6600ec37f1a80ef12042ca38de015ddf65e1b6c))
- glucose demo ([d3007c2](https://github.com/iamgp/phlo/commit/d3007c21d9d0cabd6e64ca13e09185a9762685af))
- handle ValueError in arrow table casting ([4e7ed11](https://github.com/iamgp/phlo/commit/4e7ed1114e94eb7a020d0914c60bb1ff53b2de62))
- ignore test_quality.py in CI (imports non-existent module) ([e75bad7](https://github.com/iamgp/phlo/commit/e75bad7f8c4e44ceed562f9b77b8e34e716f082b))
- import DbtCliResource at module level for type resolution ([5d20b3d](https://github.com/iamgp/phlo/commit/5d20b3ddceffc5289101be81f835c2fb71ddc6f1))
- improve Nessie sensors and apply ruff formatting ([294bb6d](https://github.com/iamgp/phlo/commit/294bb6d96ef57b3b3eab2ecde1a504b0a6fd78c9))
- linting and type checking issues ([#9](https://github.com/iamgp/phlo/issues/9)) ([d315523](https://github.com/iamgp/phlo/commit/d315523382d365fabc9b40fceb4f8b8b3a195368))
- make sure dbt compile is run ([af4d087](https://github.com/iamgp/phlo/commit/af4d0870286f90f488aa0076f344615cc98d5715))
- mark more tests as integration and format code ([38692b9](https://github.com/iamgp/phlo/commit/38692b988636e0008bf04cf2252e49e0ce759ea1))
- openlineage ([76cffbc](https://github.com/iamgp/phlo/commit/76cffbc0a0fba70efab6c87c8abbbe4923a52754))
- openmetadata trino ([38a8fe1](https://github.com/iamgp/phlo/commit/38a8fe1d7d3912c08e5727f55503fbff97c5a96a))
- ports and datasource ([ca45491](https://github.com/iamgp/phlo/commit/ca45491845bcc5bcab1fc72800f8b3f9d6d6b7a5))
- postgres publish for marts and schema alignment ([f4965f4](https://github.com/iamgp/phlo/commit/f4965f4a4482fc21670dc985772b124aaa9c2950))
- remove GitHub models from glucose-platform example ([820d8aa](https://github.com/iamgp/phlo/commit/820d8aac7693483c8bc53f544f896333d983514e))
- remove type hint from dbt_assets to avoid annotation resolution ([e594d84](https://github.com/iamgp/phlo/commit/e594d847c5d77498d2712cf73d45c3cf7828a18f))
- repair 12 failing unit tests ([cfdbd29](https://github.com/iamgp/phlo/commit/cfdbd2907fe95182cd59103a827e5727ababe3ec))
- resolve Generator type annotation error in dbt discovery ([93d6a33](https://github.com/iamgp/phlo/commit/93d6a33a97fdf19e711ffedf73cf1257b8cade98))
- resolve lint errors for CI ([92464e9](https://github.com/iamgp/phlo/commit/92464e9dc2f46e7b88bd16d0b5bcf777a318dfc7))
- resolve type-check and sql-lint errors ([f89e922](https://github.com/iamgp/phlo/commit/f89e92280368b21a8366ba8dc5386afa32ea4fae))
- superset ([c85199f](https://github.com/iamgp/phlo/commit/c85199f05713182affb896f64e5bcbc042331478))
- superset setup ([9ee5ba6](https://github.com/iamgp/phlo/commit/9ee5ba67f0becd1c77ee2a1fbfe8707598d5748f))
- update pyiceberg expression import from IsIn to In ([425ad96](https://github.com/iamgp/phlo/commit/425ad963ae6e8cd4e8603c865510ca7860c206cd))
- use versioning prerelease for alpha releases ([12f42c0](https://github.com/iamgp/phlo/commit/12f42c0248be75bd7613cddb810bf9b497083d21))

### Documentation

- add badges, update install to use uv/PyPI ([4ca62ed](https://github.com/iamgp/phlo/commit/4ca62ed025deeaaf0588a6a4a1f58ddb11feb53e))
- add comprehensive audit compliance review ([#27](https://github.com/iamgp/phlo/issues/27)) ([3ee5972](https://github.com/iamgp/phlo/commit/3ee5972ea0f7c76f4cbf6a28dd58d0746194c60e))
- add comprehensive documentation for all components ([9159480](https://github.com/iamgp/phlo/commit/915948098cb5e25213dd0e989bf5199e4477ec64))
- add comprehensive plan for making Cascade an installable package ([#29](https://github.com/iamgp/phlo/issues/29)) ([06dd402](https://github.com/iamgp/phlo/commit/06dd4027bb824142e58ec9c69ed47a7bc3313e85))
- add comprehensive PRD for FastAPI to PostgREST migration ([#28](https://github.com/iamgp/phlo/issues/28)) ([70f4113](https://github.com/iamgp/phlo/commit/70f4113a49ea9d82792c717c282abc83d9a69da8))
- address AUDIT.md tasks 17-22 ([#10](https://github.com/iamgp/phlo/issues/10)) ([c3c7f16](https://github.com/iamgp/phlo/commit/c3c7f1604583a7415483c7c05b9354ea7657fdea))
- clean up and reorganize documentation ([e5bb0f0](https://github.com/iamgp/phlo/commit/e5bb0f040786c7b2ddb4b1e07899262b7afc4ad5))
- comprehensive usability audit with recommendations ([#22](https://github.com/iamgp/phlo/issues/22)) ([d0fa942](https://github.com/iamgp/phlo/commit/d0fa942ab11b435fff74f0207780743fad89fa70))
- **examples:** add complete test examples using phlo_testing fixtures ([db86e99](https://github.com/iamgp/phlo/commit/db86e99531edcf8c635d281d433fb1209865b120))
- fix weather example to use DLT and add documentation index ([#15](https://github.com/iamgp/phlo/issues/15)) ([de1bcc2](https://github.com/iamgp/phlo/commit/de1bcc2d0ccd4299f21039ec3d9932bbfc4bdd88))
- refactor README to follow best practices ([#25](https://github.com/iamgp/phlo/issues/25)) ([0b49d77](https://github.com/iamgp/phlo/commit/0b49d77f65f41fc717541dd11b34805b5fe14b7e))
- remove license badge ([a1ce339](https://github.com/iamgp/phlo/commit/a1ce339b54e93ec04a6b27e5a5e3f5e1a4f50f07))
- reorganize documentation into logical directory structure ([#26](https://github.com/iamgp/phlo/issues/26)) ([51e82d9](https://github.com/iamgp/phlo/commit/51e82d966ec0d237bd2f9c4295e22f955f53787b))
- simplify README and move planning docs to specs/ ([1354039](https://github.com/iamgp/phlo/commit/13540395cf2d2ef1c2469c06f88334c22226a35f))
- update blog posts with correct Nessie branching and WAP pattern ([59f7b95](https://github.com/iamgp/phlo/commit/59f7b955f16a28c1cfac2b02b32823bc6f05cbe1))
- update blog posts with current examples ([#33](https://github.com/iamgp/phlo/issues/33)) ([1b5ac3f](https://github.com/iamgp/phlo/commit/1b5ac3f95222c7b8583129bc66d08ffdf28657bb))

### Code Refactoring

- ([#13](https://github.com/iamgp/phlo/issues/13)) ([e58b896](https://github.com/iamgp/phlo/commit/e58b896cd53448bd90a45411563251a395ed4e3e))
