--------------------------- MODULE OperationJournal ---------------------------
\* Formal model of src/phlo/operations/journal.py (OperationJournal state machine).
\* Models concurrent workers claiming operations on a shared canonical (action, target),
\* pre-submission lease expiry, process crashes after submission, and operator reconciliation.
\* `make check-specs` checks it, as CI does.

EXTENDS Naturals, FiniteSets

CONSTANTS
    Ops,        \* Set of operation IDs (e.g. {"op1", "op2"})
    Targets     \* Set of canonical (action, target) pairs (e.g. {"t1"})

VARIABLES
    state,      \* Function [Ops -> {"NONE", "CLAIMED", "SUBMITTED", "SUCCEEDED", "FAILED", "UNKNOWN"}]
    targetOf,   \* Function [Ops -> Targets \cup {"NONE"}]
    leaseValid  \* Function [Ops -> BOOLEAN]

vars == <<state, targetOf, leaseValid>>

ActiveStates == {"CLAIMED", "SUBMITTED", "UNKNOWN"}
TerminalStates == {"SUCCEEDED", "FAILED"}

ActiveOnTarget(t) == {o \in Ops : targetOf[o] = t /\ state[o] \in ActiveStates}

Init ==
    /\ state = [o \in Ops |-> "NONE"]
    /\ targetOf = [o \in Ops |-> "NONE"]
    /\ leaseValid = [o \in Ops |-> FALSE]

Claim(o, t) ==
    /\ state[o] = "NONE"
    /\ ActiveOnTarget(t) = {}
    /\ state' = [state EXCEPT ![o] = "CLAIMED"]
    /\ targetOf' = [targetOf EXCEPT ![o] = t]
    /\ leaseValid' = [leaseValid EXCEPT ![o] = TRUE]

\* Time passes the claim's expiry. Nothing is written yet, so the entry still
\* reads CLAIMED, but its owner can no longer submit.
LapseLease(o) ==
    /\ state[o] = "CLAIMED"
    /\ leaseValid[o] = TRUE
    /\ leaseValid' = [leaseValid EXCEPT ![o] = FALSE]
    /\ UNCHANGED <<state, targetOf>>

\* The next claim finds the lapsed entry and records it as failed. The code does
\* this and the new claim under one lock; two steps here allow every such order.
ReleaseLapsedClaim(o) ==
    /\ state[o] = "CLAIMED"
    /\ leaseValid[o] = FALSE
    /\ state' = [state EXCEPT ![o] = "FAILED"]
    /\ UNCHANGED <<targetOf, leaseValid>>

Reject(o) ==
    /\ state[o] = "CLAIMED"
    /\ state' = [state EXCEPT ![o] = "FAILED"]
    /\ leaseValid' = [leaseValid EXCEPT ![o] = FALSE]
    /\ UNCHANGED targetOf

Submit(o) ==
    /\ state[o] = "CLAIMED"
    /\ leaseValid[o] = TRUE
    /\ state' = [state EXCEPT ![o] = "SUBMITTED"]
    /\ leaseValid' = [leaseValid EXCEPT ![o] = FALSE]
    /\ UNCHANGED targetOf

Complete(o, outcome) ==
    /\ state[o] = "SUBMITTED"
    /\ outcome \in {"SUCCEEDED", "FAILED", "UNKNOWN"}
    /\ state' = [state EXCEPT ![o] = outcome]
    /\ UNCHANGED <<targetOf, leaseValid>>

\* Operator reconciliation resolves UNKNOWN or crashed SUBMITTED entries.
Reconcile(o, outcome) ==
    /\ state[o] \in {"SUBMITTED", "UNKNOWN"}
    /\ outcome \in TerminalStates
    /\ state' = [state EXCEPT ![o] = outcome]
    /\ UNCHANGED <<targetOf, leaseValid>>

Next ==
    \/ \E o \in Ops, t \in Targets : Claim(o, t)
    \/ \E o \in Ops : LapseLease(o)
    \/ \E o \in Ops : ReleaseLapsedClaim(o)
    \/ \E o \in Ops : Reject(o)
    \/ \E o \in Ops : Submit(o)
    \/ \E o \in Ops, outcome \in {"SUCCEEDED", "FAILED", "UNKNOWN"} : Complete(o, outcome)
    \/ \E o \in Ops, outcome \in TerminalStates : Reconcile(o, outcome)

Spec == Init /\ [][Next]_vars

\* Safety invariant 1: At most one active operation per canonical target.
MutualExclusion ==
    \A t \in Targets : Cardinality(ActiveOnTarget(t)) <= 1

\* Safety invariant 2: Every non-terminal active state has a valid recovery path.
CrashedOperationIsReconcilable ==
    \A o \in Ops :
        /\ state[o] = "CLAIMED" =>
            ENABLED LapseLease(o) \/ ENABLED ReleaseLapsedClaim(o)
        /\ state[o] \in {"SUBMITTED", "UNKNOWN"} =>
            \E outcome \in TerminalStates : ENABLED Reconcile(o, outcome)

TypeOK ==
    /\ state \in [Ops -> {"NONE", "CLAIMED", "SUBMITTED", "SUCCEEDED", "FAILED", "UNKNOWN"}]
    /\ targetOf \in [Ops -> Targets \cup {"NONE"}]
    /\ leaseValid \in [Ops -> BOOLEAN]

=============================================================================
