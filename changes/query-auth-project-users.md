### Added

- phlo: `query_auth.users` in `phlo.yaml` adds query users that are not services (people, BI tools, downstream consumers), each with `read` or `write` access and its own generated password secret (`QUERY_USER_<USER>_PASSWORD` unless named). They sign in like service identities, the engine declares their passwords so `phlo services init` and `phlo services start` generate them, and `phlo secrets rotate` rotates them (#1534).
