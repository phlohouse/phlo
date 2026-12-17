### Security
- phlo: an access_policies allow-list may have `tables: []`, holding its users at no table access, so revoking a user's last table no longer drops them back to read access on every table; `phlo services init` and `phlo doctor --security` warn about query_auth read users that no allow-list names while others are limited
