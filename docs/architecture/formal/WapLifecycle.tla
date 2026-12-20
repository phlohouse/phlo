----------------------------- MODULE WapLifecycle -----------------------------
\* Formal model of Write-Audit-Publish (WAP) promotion, human approval holds,
\* candidate-bound check integrity, and branch cleanup safety
\* (packages/phlo-dagster/src/phlo_dagster/wap_sensors.py & src/phlo/wap_approval.py).

EXTENDS Naturals

CONSTANTS
    Hashes,             \* Set of candidate commit hashes (e.g. {"h1", "h2"})
    ApprovalRequired    \* BOOLEAN: whether human approval is required before publish

VARIABLES
    candidateHash,      \* Current candidate branch hash
    targetHash,         \* Current main/target branch hash ("h0" initially)
    auditedHash,        \* Hash attested by passing candidate-bound checks ("NONE" or in Hashes)
    approvalDecision,   \* Function [Hashes -> {"NONE", "APPROVED", "REJECTED"}] (write-once)
    mergeState,         \* "IDLE" | "MERGE_STARTED" | "MERGED" | "FAILED"
    branchExists        \* BOOLEAN: whether candidate branch still exists

vars == <<candidateHash, targetHash, auditedHash, approvalDecision, mergeState, branchExists>>

Init ==
    /\ candidateHash \in Hashes
    /\ targetHash = "h0"
    /\ auditedHash = "NONE"
    /\ approvalDecision = [h \in Hashes |-> "NONE"]
    /\ mergeState = "IDLE"
    /\ branchExists = TRUE

AuditPass ==
    /\ branchExists = TRUE
    /\ mergeState = "IDLE"
    /\ auditedHash' = candidateHash
    /\ UNCHANGED <<candidateHash, targetHash, approvalDecision, mergeState, branchExists>>

\* Candidate advances after audit (stale audit scenario).
CandidateAdvance(h) ==
    /\ h \in Hashes
    /\ h /= candidateHash
    /\ branchExists = TRUE
    /\ mergeState = "IDLE"
    /\ candidateHash' = h
    /\ UNCHANGED <<targetHash, auditedHash, approvalDecision, mergeState, branchExists>>

\* Write-once human approval decision bound to the exact candidate hash.
RecordApproval(decision) ==
    /\ decision \in {"APPROVED", "REJECTED"}
    /\ approvalDecision[candidateHash] = "NONE"
    /\ approvalDecision' = [approvalDecision EXCEPT ![candidateHash] = decision]
    /\ UNCHANGED <<candidateHash, targetHash, auditedHash, mergeState, branchExists>>

StartMerge ==
    /\ branchExists = TRUE
    /\ mergeState = "IDLE"
    /\ auditedHash = candidateHash
    /\ (~ApprovalRequired \/ approvalDecision[candidateHash] = "APPROVED")
    /\ mergeState' = "MERGE_STARTED"
    /\ UNCHANGED <<candidateHash, targetHash, auditedHash, approvalDecision, branchExists>>

CommitMerge ==
    /\ mergeState = "MERGE_STARTED"
    /\ targetHash' = candidateHash
    /\ mergeState' = "MERGED"
    /\ UNCHANGED <<candidateHash, auditedHash, approvalDecision, branchExists>>

CleanupBranch ==
    /\ branchExists = TRUE
    /\ mergeState \in {"MERGED", "FAILED"}
    /\ branchExists' = FALSE
    /\ UNCHANGED <<candidateHash, targetHash, auditedHash, approvalDecision, mergeState>>

Next ==
    \/ AuditPass
    \/ \E h \in Hashes : CandidateAdvance(h)
    \/ \E d \in {"APPROVED", "REJECTED"} : RecordApproval(d)
    \/ StartMerge
    \/ CommitMerge
    \/ CleanupBranch

Spec == Init /\ [][Next]_vars

\* Safety invariant 1: Target never publishes an unapproved hash when approval is required.
NeverPublishUnapproved ==
    (targetHash /= "h0" /\ ApprovalRequired) => approvalDecision[targetHash] = "APPROVED"

\* Safety invariant 2: Target never publishes a hash that was not audited.
CandidateBoundAuditIntegrity ==
    targetHash /= "h0" => targetHash = auditedHash

\* Safety invariant 3: Candidate branch is never deleted while merge is pending.
NoCleanupOfActiveCandidate ==
    mergeState = "MERGE_STARTED" => branchExists = TRUE

=============================================================================
