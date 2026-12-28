### Added
- phlo-reports: a new package for reports: pages of text, charts and tables, written as Markdown and SQL in `reports/`. Add it with `phlo services add reports`. phlo rebuilds a report after its tables load
- phlo: `reports/<name>.yml` says who may open or change a report, when it is built, and where it is sent. Until the author shares a report, only the author and administrators can open it
- phlo: `get_report_renderers` lets a package draw reports in its own format
- observatory: a Reports page, to read, write, preview and share reports, and to download one as a PDF. **Make a report** below a query's answer starts one
- phlo-api: `/api/v1/reports`. Agents can read what a report says, and ask a person to let them save, build or delete one

### Changed
- observatory: the report page for a run has moved from `/reports` to `/runs/report`

### Fixed
- phlo: adding or removing a tool that is only a package, such as phlo-transform or phlo-reports, now reaches the images and the API of a project in containers. Before, it took `phlo services init --force`
- phlo: an image that a package adds to is built again when what goes into it changes, or when phlo is updated
