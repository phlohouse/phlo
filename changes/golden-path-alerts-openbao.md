### Added
- release: the golden path now moves the running stack's secrets into a real OpenBao server and recreates the stack from them, then delivers a `phlo alerts test` alert and a failed WAP check alert from the Dagster daemon to a webhook configured by one `alerts:` setting; the support manifest's evidence for phlo-openbao and phlo-alerting points at these demonstrations
