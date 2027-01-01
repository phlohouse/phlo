# phlo agent skills

The [agent workflows](../../docs/contributing/agent-automation.md) load these skills by
name. Run commands from the repository root.

| Skill | Use it for |
| --- | --- |
| [phlo-reviewing-github-events](phlo-reviewing-github-events/SKILL.md) | Pull request review, issue triage, and `@phlo-agent` requests |
| [phlo-upstream-sync](phlo-upstream-sync/SKILL.md) | Dependency advisories and upstream compatibility in scheduled maintenance |
| [phlo-repo-health](phlo-repo-health/SKILL.md) | Grounded repository drift findings in scheduled maintenance |
| [phlo-repair-main](phlo-repair-main/SKILL.md) | A fix when the slow checks break on `main`; it merges by itself, or stays a draft when it touches a test |

Guidance for everyone who changes phlo belongs in [AGENTS.md](../../AGENTS.md) and the
[contribution guide](../../.github/CONTRIBUTING.md), not in a skill. Loading a skill grants
no permission to publish, deploy, change shared settings, or change an existing deployment.
