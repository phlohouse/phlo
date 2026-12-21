### Fixed
- repo: agent maintenance no longer fails after the agent finishes: collecting
  its changes named the git-ignored `.artifacts` folder, which `git add`
  rejects; the agent may also use scratch files under `/tmp`
