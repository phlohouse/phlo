# phlo-jira

Jira for phlo. People make an issue in one of your Jira projects from a problem in Observatory, or when they need something new. The API and phlo's MCP server can do it too. It works with Jira Cloud and Jira Data Center.

## Install

```bash
uv run phlo services add jira
uv run phlo secrets set JIRA_API_TOKEN
```

```yaml
# phlo.yaml
env:
  JIRA_URL: https://acme.atlassian.net
  JIRA_EMAIL: phlo@acme.example   # leave it out for Data Center
```

[Make issues from phlo](../../docs/guides/make-issues.md) says how to make the token.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `JIRA_URL` | none | Address of your Jira. Required |
| `JIRA_EMAIL` | none | Account that the token belongs to. Leave it out for Data Center |
| `JIRA_PROJECTS` | every project that the account sees | Keys of the projects that people can choose, such as `DATA`, separated by commas |
| `JIRA_ISSUE_TYPE` | `Task` | Type of the issues that phlo makes |
| `JIRA_TIMEOUT_SECONDS` | `20` | Seconds to wait for an answer |

The token is a secret, so it does not go in `phlo.yaml`.

## Entry points

| Group | Name | What it gives |
| --- | --- | --- |
| `phlo.plugins.resources` | `jira` | The `issue_tracker` capability |
