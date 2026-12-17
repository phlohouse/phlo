### Removed
- repo: remove the Amp project plugin (`.amp/`), the Cloudflare GitHub writer
  (`apps/phlo-github-writer`), the Amp workspace scripts (`.agents/setup`,
  `.agents/resume`) and their CI lane

### Added
- repo: add a dev container (`.devcontainer/`) with Python, uv, Node.js and
  Docker; local check evidence now goes in the ignored `.artifacts/` folder
