# Agent automation

Two GitHub Actions workflows run a coding agent on this repository:
[opencode](https://opencode.ai) with DeepSeek V4.1 Flash from an OpenCode Go
plan (`opencode-go/deepseek-v4.1-flash`).

| Workflow | Starts on | Delivers |
| --- | --- | --- |
| `agent-review.yml` | A pull request is opened, reopened or marked ready; an issue is opened; a maintainer comments `@phlo-agent <request>` | One review comment per pull request; one triage comment and labels per issue; a reply, and a title or description change when asked |
| `agent-maintenance.yml` | Mondays 07:30 UTC, or a manual run with scope `all` or `security` | At most one draft pull request on an `agent/*` branch, or one issue |
| `agent-maintenance.yml`, scope `repair` | The slow checks on `main` fail in a job that passed or did not run the time before, or the daily rebuild of the release pull request fails | At most one pull request on an `agent/repair-*` branch, which runs the slow checks and then merges, or stays a draft |

The agent's instructions are the skills in `.agents/skills/`:
`phlo-reviewing-github-events`, `phlo-upstream-sync`, `phlo-repo-health` and
`phlo-repair-main`.
Any tool that reads `AGENTS.md` and `.agents/skills/` can run them locally.

## Trust boundary

The agent never holds a GitHub token, and cannot request a GitHub OIDC token
either: its step blanks the request variables. It works in a checkout without
credentials and writes its result under `.artifacts/agent/`. In review runs
every script, config and action comes from a separate checkout of the default
branch; the pull request checkout is only read. After it
finishes, `scripts/agent_github.py` checks that result and makes the GitHub
writes:

- Review runs can only read the checkout and write `comment.md` and
  `result.json` (`.github/agent/review.json`). They cannot run commands or
  fetch pages, and never run pull request code.
- Triage labels come from a fixed set, at most one per family. Only a
  maintainer's `@phlo-agent` request can change a pull request's title or
  description.
- Maintenance runs can edit files, run commands and fetch pages, but not push
  (`.github/agent/maintenance.json`). Because the agent can change anything in
  its checkout, nothing from that checkout runs afterwards: the agent runs in
  its own process session that is killed when it ends, its job has no write
  permission, and it hands over only `result.json` and a patch of its changes.
  A separate publish job applies that patch to a clean checkout and runs the
  default branch's `scripts/agent_github.py`, which refuses changes under
  `.github/`, `.agents/`, `.devcontainer/` and `security/`, more than 50
  files, and a new draft while an `agent/*` draft is still open. A repair and
  the weekly draft do not wait for each other.
- A repair reads the failed jobs' logs and the titles of the merges from files
  that an earlier step wrote. It merges by itself once its slow checks and the
  required ones pass, but only when the publish job's `scripts/repair_guard.py`
  finds that it cannot have removed or weakened a test. That allows product code,
  documentation, lock files, new Python test files that only import, name
  constants and define functions, and new tests in existing ones. None of these
  tests may run code while pytest collects them. A changed or deleted test, anything that tests or checks use, tool
  settings and comments that silence a check make it a draft that says why, and
  a person decides. To hold any other repair, turn it into a draft.
- Comments only start a run when they begin with `@phlo-agent` and come from
  an owner, member or collaborator. Pull requests from forks are skipped.

## Setup

1. In the OpenCode console, on the workspace that has the Go subscription,
   set up GitHub Actions sign-in for `phlohouse/phlo` and copy the client ID it
   shows. Save it as the repository variable (or secret) `OPENCODE_CLIENT_ID`. Each job
   exchanges its GitHub OIDC token for a short-lived OpenCode key
   (`.github/actions/opencode-sign-in`), so no OpenCode key is stored. Both
   workflows skip cleanly until the variable or secret exists.
2. For posts as `phlo-agent`, and for maintenance drafts (pushes made with the
   workflow token do not start CI), add the GitHub App's ID as the repository
   variable `PHLO_AGENT_APP_ID` and a private key as the secret
   `PHLO_AGENT_PRIVATE_KEY`. The App needs Contents, Issues and Pull requests
   write access. Without it, reviews post as `github-actions[bot]` and
   maintenance can only open issues.

OpenCode Go limits usage per model over 5 hours, a week and a month. Review
runs start when a pull request opens, not on each push, so a pull request costs
one run unless a maintainer asks for another.
