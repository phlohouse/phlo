### Fixed
- phlo: `phlo services init`, `services add` and `phlo upgrade` no longer rewrite
  `.phlo/authorization/policies.yaml` when they grant the local development
  identity new rights; the grants are appended and the user's comments and
  layout are kept
