# phlo-github

GitHub Issues for phlo. People make an issue in one of your repositories from a problem in Observatory, or when they need something new. The API and phlo's MCP server can do it too.

## Install

```bash
uv run phlo services add github
uv run phlo secrets set GITHUB_ISSUES_TOKEN
```

The token needs one permission, **Issues: Read and write**, on the repositories that issues may go to. [Make issues from phlo](../../docs/guides/make-issues.md) says how to make it.

## Settings

Set these under `env:` in `phlo.yaml`. All are optional.

| Setting | Default | Meaning |
| --- | --- | --- |
| `GITHUB_ISSUES_REPOSITORIES` | every repository that the token reaches | Repositories that people can choose, such as `acme/shop-data`, separated by commas |
| `GITHUB_ISSUES_API_URL` | `https://api.github.com` | For GitHub Enterprise, such as `https://github.example.com/api/v3` |
| `GITHUB_ISSUES_TIMEOUT_SECONDS` | `20` | Seconds to wait for an answer |

The token is a secret, so it does not go in `phlo.yaml`.

## Entry points

| Group | Name | What it gives |
| --- | --- | --- |
| `phlo.plugins.resources` | `github` | The `issue_tracker` capability |
