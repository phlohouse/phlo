### Added
- phlo-observatory: the Passwords and keys page shows what each password is for, how old it is and what reads it, and lets an admin swap, add, remove and encrypt them
- phlo-observatory: an invitation is a link, and the person who gets it joins on a page of its own
- phlo: `phlo secrets list --details` says what each secret is for, when it changed and what reads it
- phlo: `phlo secrets set` and `phlo secrets unset` take `--apply`, which restarts what reads the secret and puts the old value back when a service does not start
- phlo-api: `/api/v1/admin/roles` says who has each role in `roles.yaml`, which sign-in groups have it, and whether you can give roles to people

### Changed
- phlo-observatory: People and access shows in plain words what each person and role can do, and moved to `/people`
- phlo: `phlo secrets rotate` restarts only the services that read the changed secrets and those that run the project's code
- phlo: `phlo secrets rotate` works while another service is broken, unless that service holds the secret
- phlo-api: a new invitation replaces an older one for the same email address

### Fixed
- phlo-api: someone who was invited can accept, before they have any role
- phlo-api: checking what you may do counts the roles that come from your sign-in groups
- phlo: a rule about a built-in role that `roles.yaml` does not list no longer makes every role in that file stop working
- phlo-observatory: Upgrades no longer offers a change while the helper is not running
- phlo: `phlo migrate stack --undo` is offered only when the move can be undone
