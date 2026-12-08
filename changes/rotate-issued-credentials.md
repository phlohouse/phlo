### Added
- phlo-polaris: `phlo secrets rotate` resets the writer and reader principals through Polaris's management API and saves them to `.phlo/polaris-principals.json`
- phlo-api: the generated Query page preview Trino's passwords are derived from a new generated `PHLO_V1_PREVIEW_PASSWORD_KEY`, which `phlo secrets rotate` rotates (password files and server hashes re-derived before the restart, then checked)
