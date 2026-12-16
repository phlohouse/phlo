### Added
- phlo-dagster: runs published through Write-Audit-Publish land on a Nessie commit that records who triggered them (`commitMeta.authors`: the signed-in user, the host user of `phlo materialize`, the schedule or sensor) and what ran (`commitMeta.properties`: run ID, job, asset selection, phlo and code version, approver). The target still moves by strict fast-forward, onto a merge commit whose content is exactly the audited source (#1571)
- phlo-nessie: `NessieResource.merge_branch(commit_meta=...)` records authors and properties; `published_source_hash` maps a publication commit back to its source
- phlo-api: signed branch merges record the person who merged, their signature, reviewer and incident on the merge commit
