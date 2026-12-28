### Added
- phlo: `phlo share on` gives the Observatory of a project without containers a private HTTPS address in
  your Tailscale network, and signs people in by their Tailscale name. `access/roles.yaml` says what each
  person may do, and anyone without a role gets no access. `phlo share status` shows who has access and
  `phlo share off` closes the address. It is off until you turn it on.
- phlo: packages can add other private networks with `get_private_networks`.

### Changed
- phlo-api: a project without containers no longer reads a caller's address from `X-Forwarded-For`.
