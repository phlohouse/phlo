### Added
- phlo: `phlo share on` gives the Observatory of a project without containers a private HTTPS address in
  your Tailscale network, and signs people in by their Tailscale name. `access/roles.yaml` says what each
  person may do, and someone without a role gets nothing. `phlo share status` shows who may come in and
  `phlo share off` closes the address. It is off until you turn it on.
- phlo: packages can add another private network with `get_private_networks`.

### Changed
- phlo-api: a project without containers no longer takes the address of a caller from `X-Forwarded-For`.
