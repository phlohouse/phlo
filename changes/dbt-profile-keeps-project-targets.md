### Fixed

- phlo-dbt: regenerating `profiles.yml` now replaces only phlo's own target output and default target. Targets and profiles a project adds, such as one for another warehouse, are kept, and a profile phlo did not write that is not valid YAML is refused rather than overwritten (#1541).
