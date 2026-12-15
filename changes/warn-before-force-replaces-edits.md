### Changed

- phlo: `phlo services init --force` and `phlo services add`/`remove` no longer drop hand edits to generated files without a word. They list each edited file and the lines that changed, name the `phlo.yaml` setting that controls a line when the service declares one (service definitions gain `file_settings`; Trino declares its guardrails, TLS and sign-in lines), point at a file override otherwise, and keep the edited copy in `.phlo/replaced-edits/<time>/` (#1538).
