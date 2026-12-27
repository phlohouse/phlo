### Added
- phlo-observatory: the Upgrades page shows what is new in phlo before an upgrade: its release notes since the installed version, for the tools that the project has
- phlo: `phlo upgrade plan` shows the same release notes, and works in a project without containers, where it lists the newer packages
- phlo: `phlo upgrade packages` takes the token of a plan, and then installs exactly the packages that the plan showed

### Changed
- phlo-observatory: in a project without containers, the Upgrades page looks for newer packages first, and upgrades to those that it showed
