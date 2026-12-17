---
name: phlo-repo-health
description: Audit Phlo main for grounded maintenance findings and deliver at most one issue or draft pull request. Use in a scheduled maintenance run after phlo-upstream-sync.
---

# Repository health

Run this only when the advisory pass in `phlo-upstream-sync` published nothing.
Read `AGENTS.md` and the guidance it links. You have the checkout of current
`main` and a shell for focused checks. Cite only checks you actually ran.

Inspect these areas:

1. Published documentation that contradicts current source, CLI help, schemas,
   package metadata, or tests.
2. Examples and starters that use removed APIs or no longer validate.
3. Repeated required-CI failures with a concrete cause in this repository.
4. Missing regression coverage for an observed, reproducible defect.
5. Repository conventions that have drifted from their documented contract.

Every finding must cite the concrete file and the contradicting source or
executed check. Prove absence by enumerating the relevant surface. Look for
existing issues and pull requests before proposing anything
(`https://api.github.com/repos/phlohouse/phlo/issues?state=open` is public).

Deliver at most one result, as described in `phlo-upstream-sync` under
"Deliver the result":

- A mechanical documentation fix whose whole content follows from inspected
  source: edit the files and write a `pull_request` result.
- Code changes, generated files, or anything that needs a product decision:
  write an `issue` result with context, evidence, expected outcome, and
  acceptance criteria. Do not code it.

If nothing grounded is warranted, write a `none` result. Never create work to
fill the run.
