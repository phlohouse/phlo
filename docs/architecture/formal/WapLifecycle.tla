----------------------------- MODULE WapLifecycle -----------------------------
\* Formal model of how one write-audit-publish (WAP) run goes live: checks, human
\* approval, publication that survives a crash or another writer, and cleanup
\* (src/phlo/orchestrators/wap/promotion.py & src/phlo/wap_approval.py).
\* `make check-specs` checks it, as CI does.
\*
\* It follows the branch strategy. A candidate is named by its rows, so moving it
\* onto a newer target keeps its name, as `_before_rebases` does for approvals.
\* Not modelled: the snapshot strategy's release pointer, and a branch that a
\* second person publishes outside phlo.

EXTENDS Naturals, Sequences

CONSTANTS
    Hashes,             \* Set of candidate hashes (e.g. {"h1", "h2"})
    MaxTarget           \* How often the target may move, to keep the model finite

VARIABLES
    approvalRequired,   \* BOOLEAN: a person must approve before publication
    boundChecks,        \* BOOLEAN: checks count only for the hash they read (opt-in)
    candidate,          \* What the run's branch holds now
    base,               \* Target version that the branch sits on
    branchExists,       \* BOOLEAN: whether the run's branch still exists
    auditedHash,        \* Hash that the run's checks passed on ("NONE" or in Hashes)
    decision,           \* Function [Hashes -> {"NONE", "APPROVED", "REJECTED"}] (write-once)
    mergeState,         \* "NONE" | "MERGE_STARTED" | "MERGED" | "MERGE_FAILED"
    pinnedSource,       \* Candidate recorded with the intent to publish
    pinnedTarget,       \* Target version recorded with the intent to publish
    target,             \* Version of the target; every writer's publication adds one
    live                \* Candidates that this run has put live, in order

policy == <<approvalRequired, boundChecks>>
branch == <<candidate, base, branchExists>>
pins == <<pinnedSource, pinnedTarget>>
vars == <<policy, branch, auditedHash, decision, mergeState, pins, target, live>>

Init ==
    /\ approvalRequired \in BOOLEAN
    /\ boundChecks \in BOOLEAN
    /\ candidate \in Hashes
    /\ base = 0
    /\ branchExists = TRUE
    /\ auditedHash = "NONE"
    /\ decision = [h \in Hashes |-> "NONE"]
    /\ mergeState = "NONE"
    /\ pinnedSource = "NONE"
    /\ pinnedTarget = 0
    /\ target = 0
    /\ live = <<>>

\* No publication is under way: none was tried, or the last one never landed.
Undecided == mergeState \in {"NONE", "MERGE_FAILED"}

Audited ==
    /\ auditedHash /= "NONE"
    /\ boundChecks => auditedHash = candidate

Approved == approvalRequired => decision[candidate] = "APPROVED"

\* A run's checks pass once; a changed candidate needs a new run to be checked again.
AuditPass ==
    /\ branchExists
    /\ mergeState = "NONE"
    /\ auditedHash = "NONE"
    /\ auditedHash' = candidate
    /\ UNCHANGED <<policy, branch, decision, mergeState, pins, target, live>>

\* Something writes to the branch late, at any point, also during publication.
CandidateAdvance(h) ==
    /\ h /= candidate
    /\ branchExists
    /\ candidate' = h
    /\ UNCHANGED <<policy, base, branchExists, auditedHash, decision, mergeState, pins, target, live>>

\* Another run or person publishes to the same target.
OtherWriterPublishes ==
    /\ target < MaxTarget
    /\ target' = target + 1
    /\ UNCHANGED <<policy, branch, auditedHash, decision, mergeState, pins, live>>

\* Write-once decision on one exact candidate, which may have changed since.
RecordDecision(h, outcome) ==
    /\ approvalRequired
    /\ Undecided
    /\ decision[h] = "NONE"
    /\ decision' = [decision EXCEPT ![h] = outcome]
    /\ UNCHANGED <<policy, branch, auditedHash, mergeState, pins, target, live>>

\* The target moved since launch: replay the same rows on top of it. Checks that
\* are bound to a hash would no longer count, so such a run stays held instead.
Rebase ==
    /\ branchExists
    /\ Undecided
    /\ Audited
    /\ Approved
    /\ ~boundChecks
    /\ base /= target
    /\ base' = target
    /\ UNCHANGED <<policy, candidate, branchExists, auditedHash, decision, mergeState, pins, target, live>>

\* Record the intent, with what to publish and what to publish it onto.
StartMerge ==
    /\ branchExists
    /\ Undecided
    /\ Audited
    /\ Approved
    /\ base = target
    /\ target < MaxTarget   \* leaves the finite model room for it to land
    /\ mergeState' = "MERGE_STARTED"
    /\ pinnedSource' = candidate
    /\ pinnedTarget' = target
    /\ UNCHANGED <<policy, branch, auditedHash, decision, target, live>>

\* The conditional assignment lands. Its answer can be lost, so nothing is
\* recorded here, and it can be a repeat or a delayed earlier attempt: only the
\* pinned target version guards it, not what phlo has recorded since.
AssignmentLands ==
    /\ pinnedSource /= "NONE"
    /\ target = pinnedTarget
    /\ target < MaxTarget
    /\ target' = target + 1
    /\ live' = Append(live, pinnedSource)
    /\ UNCHANGED <<policy, branch, auditedHash, decision, mergeState, pins>>

\* The answer, the catalogue's history or a person shows that it landed.
RecordPublished ==
    /\ mergeState = "MERGE_STARTED"
    /\ live /= <<>>
    /\ mergeState' = "MERGED"
    /\ UNCHANGED <<policy, branch, auditedHash, decision, pins, target, live>>

\* Another writer was first, so the assignment can never land. Start over.
RecordNotPublished ==
    /\ mergeState = "MERGE_STARTED"
    /\ live = <<>>
    /\ target /= pinnedTarget
    /\ mergeState' = "MERGE_FAILED"
    /\ UNCHANGED <<policy, branch, auditedHash, decision, pins, target, live>>

\* After publication the branch goes, unless someone changed it since.
CleanupPublished ==
    /\ branchExists
    /\ mergeState = "MERGED"
    /\ candidate = pinnedSource
    /\ branchExists' = FALSE
    /\ UNCHANGED <<policy, candidate, base, auditedHash, decision, mergeState, pins, target, live>>

\* Retention or `phlo wap discard` removes a run that is not going live: its
\* checks do not count, a person rejected it, the target moved on in the same
\* tables, or its publications kept being refused.
CleanupUnpublished ==
    /\ branchExists
    /\ Undecided
    /\ \/ ~Audited
       \/ approvalRequired /\ decision[candidate] = "REJECTED"
       \/ base /= target
       \/ mergeState = "MERGE_FAILED"
    /\ branchExists' = FALSE
    /\ UNCHANGED <<policy, candidate, base, auditedHash, decision, mergeState, pins, target, live>>

Next ==
    \/ AuditPass
    \/ \E h \in Hashes : CandidateAdvance(h)
    \/ OtherWriterPublishes
    \/ \E h \in Hashes, outcome \in {"APPROVED", "REJECTED"} : RecordDecision(h, outcome)
    \/ Rebase
    \/ StartMerge
    \/ AssignmentLands
    \/ RecordPublished
    \/ RecordNotPublished
    \/ CleanupPublished
    \/ CleanupUnpublished

Spec == Init /\ [][Next]_vars

\* Safety invariant 1: Nothing goes live unapproved when approval is required.
NeverPublishUnapproved ==
    approvalRequired => \A i \in DOMAIN live : decision[live[i]] = "APPROVED"

\* Safety invariant 2: Nothing goes live from a run whose checks did not pass.
NeverPublishUnaudited ==
    live /= <<>> => auditedHash /= "NONE"

\* Safety invariant 3: With candidate-bound checks, only the checked hash goes
\* live. Without them a change after the checks can, which the docs say.
CandidateBoundAuditIntegrity ==
    boundChecks => \A i \in DOMAIN live : live[i] = auditedHash

\* Safety invariant 4: No crash, retry or delayed answer publishes a run twice.
PublishedAtMostOnce ==
    Len(live) <= 1

\* Safety invariant 5: A run recorded as published is live with what was pinned.
AcknowledgedMeansPublished ==
    mergeState = "MERGED" => live = <<pinnedSource>>

\* Safety invariant 6: The branch is never deleted while a publication is unresolved.
NoCleanupOfActiveCandidate ==
    mergeState = "MERGE_STARTED" => branchExists

\* Safety invariant 7: A started publication always has a way to be settled.
UnresolvedPublicationCanSettle ==
    mergeState = "MERGE_STARTED" =>
        \/ ENABLED AssignmentLands
        \/ ENABLED RecordPublished
        \/ ENABLED RecordNotPublished

TypeOK ==
    /\ approvalRequired \in BOOLEAN
    /\ boundChecks \in BOOLEAN
    /\ candidate \in Hashes
    /\ base \in 0..MaxTarget
    /\ branchExists \in BOOLEAN
    /\ auditedHash \in Hashes \cup {"NONE"}
    /\ decision \in [Hashes -> {"NONE", "APPROVED", "REJECTED"}]
    /\ mergeState \in {"NONE", "MERGE_STARTED", "MERGED", "MERGE_FAILED"}
    /\ pinnedSource \in Hashes \cup {"NONE"}
    /\ pinnedTarget \in 0..MaxTarget
    /\ target \in 0..MaxTarget
    /\ live \in Seq(Hashes)

=============================================================================
