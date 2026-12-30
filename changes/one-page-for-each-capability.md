### Added
- phlo: another catalogue than Nessie can keep the branches of tables, and Observatory then has the same Branches page for it, with what that catalogue can do
- phlo: a package can bring a page to Observatory at an address and in a menu area of its choice, and add to the Branches page
- phlo-observatory: Checked first is a page of its own under Runs, in projects that check runs before they go live

### Changed
- phlo-observatory: Branches is there only when the project's catalogue keeps branches, and Staging only when one environment feeds another
- phlo-api: everyone who is signed in gets the pages that packages bring, not only administrators
- phlo-observatory: Query, Notebooks, Reports, Models and Changes are there only when something installed can fill them, and so are the buttons and links that lead to them
- phlo-observatory: Tools says where Reports opens, and its button no longer says Add a source

### Removed
- phlo-observatory: the settings that turned Query, Notebooks, Reports and Models off. What is installed decides

### Fixed
- phlo-observatory-example: the example page opens in Observatory
