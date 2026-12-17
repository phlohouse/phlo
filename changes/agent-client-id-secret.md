### Fixed
- repo: the agent workflows accept the OpenCode client ID as a repository
  variable or secret named `OPENCODE_CLIENT_ID`; a client ID saved as a secret
  was ignored, so every run skipped itself
- repo: agent review comments no longer repeat the hidden review marker when
  the model copies it from its previous comment
