# phlo agent skills

These repository-local skills guide agents through phlo-specific workflows.
Invoke a skill by name, or let an agent select it from its description.
Run commands from the repository root unless the skill names another directory.

| Skill | Use it for |
| --- | --- |
| [phlo-testing-observatory](phlo-testing-observatory/SKILL.md) | Browser behaviour, visual evidence, and real-lakehouse acceptance |
| [phlo-assessing-plugin-impact](phlo-assessing-plugin-impact/SKILL.md) | Core and provider contract changes, deprecations, and removals |
| [phlo-accepting-packages](phlo-accepting-packages/SKILL.md) | Installed-wheel, generated-project, and staged-candidate acceptance |
| [phlo-verifying-releases](phlo-verifying-releases/SKILL.md) | Read-only verification of qualification and published artifacts |
| [phlo-measuring-performance](phlo-measuring-performance/SKILL.md) | Reproducible latency, work-count, and memory comparisons |
| [phlo-refactoring-docs](phlo-refactoring-docs/SKILL.md) | Source-verified documentation rewrites without losing facts |
| [phlo-auditing-tests](phlo-auditing-tests/SKILL.md) | Test quality, regression coverage, and evidence-backed consolidation |
| [phlo-reviewing-github-events](phlo-reviewing-github-events/SKILL.md) | Pull request review, issue triage, and `@phlo-agent` requests |
| [phlo-upstream-sync](phlo-upstream-sync/SKILL.md) | Dependency advisories and upstream compatibility in scheduled maintenance |
| [phlo-repo-health](phlo-repo-health/SKILL.md) | Grounded repository drift findings in scheduled maintenance |
| [phlo-repair-main](phlo-repair-main/SKILL.md) | A fix when the slow checks break on `main`; it merges by itself, or stays a draft when it touches a test |

The [contribution guide](../../.github/CONTRIBUTING.md),
[engineering map](../../docs/contributing/engineering-map.md), and
[verification matrix](../../docs/contributing/verification-matrix.md) remain
authoritative. Skills select and apply those contracts, rather than replace them.
Loading a skill grants no permission to publish, deploy, change shared settings,
or mutate an existing deployment.

The last four run in the [agent workflows](../../docs/contributing/agent-automation.md).

## Inspiration

These are phlo-specific adaptations of workflow ideas from
[OpenClaw's skills](https://github.com/openclaw/openclaw/tree/main/.agents/skills):
`control-ui-e2e`, `plugin-sdk-impact`, `release-openclaw-plugin-testing`,
`verify-release`, `openclaw-performance`, `openclaw-refactor-docs`, and
`test-audit`, respectively.
They reuse phlo's own scripts and contracts, without OpenClaw's runtime,
maintainer permissions, remote runners, or publication machinery.
