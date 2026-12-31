### Changed
- phlo-api: in the steps of `/api/v1/action-requests`, `secrets` is now a list of fields, each with a name, a label, a kind, whether it is required and help. It was a list of names, and `optional` is gone

### Fixed
- phlo-api: a request to turn alerts on in Observatory no longer asks for "Values", which it never needed. Undoing one stops the alerts in Observatory, and leaves an address that alerts also go to
- phlo-observatory: when Flo or another agent asks for something that takes a password, an address or a key, the card names each thing and says what it is
