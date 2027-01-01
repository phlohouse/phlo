---------------------------- MODULE WapLaunchQueue ----------------------------
\* Formal model of the write-audit-publish launch queue
\* (src/phlo/orchestrators/wap/serial.py): launches from schedules, watches, the
\* API and people wait in line, and launches that share an asset run one at a time.
\*
\* Each process may pause (a laptop sleeps) or die at any moment before its run
\* ends. Queue times may be in any order, since a host and its containers have
\* clocks of their own.
\*
\* Each guard below has a switch. TRUE is what the code does; FALSE takes the guard
\* away, and the checker then finds two runs of one asset at the same time.
\*
\* Outside the model: a run still going after STALE_AFTER (6 hours) stops holding
\* others up by design, and promotion's drift check refuses the second of two runs.

EXTENDS Naturals

CONSTANTS
    LaunchCount,        \* How many launches there are, numbered from 1
    MaxFaults,          \* How many pauses and deaths may happen in all (2 passes too, in a minute)
    StartsUnderLock,    \* BOOLEAN: looking for blockers and marking the start is one step
    ConfirmsStart       \* BOOLEAN: a start is confirmed before its run is submitted

VARIABLES
    assetsOf,   \* Function [Launches -> sets of assets]
    held,       \* Function [Launches -> BOOLEAN]: a command waits for it and keeps it fresh;
                \* otherwise the orchestrator's sensor starts it, and tries again after a death
    place,      \* Function [Launches -> Nat]: its queue time (0 before it is queued)
    step,       \* Function [Launches -> Steps]
    process,    \* Function [Launches -> {"up", "paused", "dead"}]
    fresh,      \* Function [Launches -> BOOLEAN]: its heartbeat or start mark has not lapsed
    marked,     \* Function [Launches -> BOOLEAN]: its queue record still has its start mark
    report,     \* Function [Launches -> {"none", "unsettled", "settled"}]
    faults      \* Number of pauses and deaths so far

Launches == 1..LaunchCount

\* Either all launches build one asset, or they form a chain: the first and the last
\* share nothing, and the ones between share an asset with each neighbour.
Selections ==
    {[l \in Launches |-> {1}], [l \in Launches |-> {l, l + 1}]}

vars == <<assetsOf, held, place, step, process, fresh, marked, report, faults>>

Steps == {"new", "waiting", "cleared", "starting", "reported", "running", "done"}
Queued == {"waiting", "cleared", "starting", "reported"}

Share(l, o) == l /= o /\ assetsOf[l] \cap assetsOf[o] /= {}

\* A command's record that nobody refreshes no longer counts.
InLine(l) == step[l] \in Queued /\ (held[l] => fresh[l])

Blockers(l) ==
    {o \in Launches :
        /\ Share(l, o)
        /\ \/ report[o] = "unsettled"
           \/ InLine(o) /\ place[o] < place[l]
           \/ InLine(o) /\ marked[o] /\ fresh[o]}

Init ==
    /\ assetsOf \in Selections
    /\ held \in [Launches -> BOOLEAN]
    /\ place = [l \in Launches |-> 0]
    /\ step = [l \in Launches |-> "new"]
    /\ process = [l \in Launches |-> "up"]
    /\ fresh = [l \in Launches |-> TRUE]
    /\ marked = [l \in Launches |-> FALSE]
    /\ report = [l \in Launches |-> "none"]
    /\ faults = 0

Enqueue(l, time) ==
    /\ step[l] = "new"
    /\ \A o \in Launches : place[o] /= time
    /\ place' = [place EXCEPT ![l] = time]
    /\ step' = [step EXCEPT ![l] = "waiting"]
    /\ UNCHANGED <<assetsOf, held, process, fresh, marked, report, faults>>

\* Mark a launch as starting, and take the mark off a start that lapsed.
Mark(l) ==
    /\ step' = [step EXCEPT ![l] = "starting"]
    /\ fresh' = [fresh EXCEPT ![l] = TRUE]
    /\ marked' = [o \in Launches |-> o = l \/ (marked[o] /\ ~(Share(l, o) /\ ~fresh[o]))]
    /\ UNCHANGED <<assetsOf, held, place, process, report, faults>>

Start(l) ==
    /\ StartsUnderLock
    /\ process[l] = "up"
    /\ step[l] = "waiting"
    /\ Blockers(l) = {}
    /\ Mark(l)

\* Without the lock, others move between the look and the mark.
Look(l) ==
    /\ ~StartsUnderLock
    /\ process[l] = "up"
    /\ step[l] = "waiting"
    /\ Blockers(l) = {}
    /\ step' = [step EXCEPT ![l] = "cleared"]
    /\ UNCHANGED <<assetsOf, held, place, process, fresh, marked, report, faults>>

StartAfterLook(l) ==
    /\ process[l] = "up"
    /\ step[l] = "cleared"
    /\ Mark(l)

\* Preparing the launch ends with its report, which holds others up from then on.
WriteReport(l) ==
    /\ process[l] = "up"
    /\ step[l] = "starting"
    /\ step' = [step EXCEPT ![l] = "reported"]
    /\ report' = [report EXCEPT ![l] = "unsettled"]
    /\ UNCHANGED <<assetsOf, held, place, process, fresh, marked, faults>>

\* A launch whose start was taken from it is refused before anything runs.
Confirm(l) ==
    /\ process[l] = "up"
    /\ step[l] = "reported"
    /\ IF marked[l] \/ ~ConfirmsStart
       THEN /\ step' = [step EXCEPT ![l] = "running"]
            /\ UNCHANGED report
       ELSE /\ step' = [step EXCEPT ![l] = "done"]
            /\ report' = [report EXCEPT ![l] = "settled"]
    /\ marked' = [marked EXCEPT ![l] = FALSE]
    /\ UNCHANGED <<assetsOf, held, place, process, fresh, faults>>

\* The run published, failed, was cancelled, or waits for a person.
Settle(l) ==
    /\ process[l] = "up"
    /\ step[l] = "running"
    /\ step' = [step EXCEPT ![l] = "done"]
    /\ report' = [report EXCEPT ![l] = "settled"]
    /\ UNCHANGED <<assetsOf, held, place, process, fresh, marked, faults>>

Fault(l, kind) ==
    /\ faults < MaxFaults
    /\ process[l] = "up"
    /\ step[l] \in Queued \cup {"running"}
    /\ kind = "paused" => step[l] /= "running"
    /\ process' = [process EXCEPT ![l] = kind]
    /\ faults' = faults + 1
    /\ UNCHANGED <<assetsOf, held, place, step, fresh, marked, report>>

Lapse(l) ==
    /\ process[l] /= "up"
    /\ step[l] \in Queued
    /\ fresh[l]
    /\ fresh' = [fresh EXCEPT ![l] = FALSE]
    /\ UNCHANGED <<assetsOf, held, place, step, process, marked, report, faults>>

\* A command's heartbeat goes on after a pause; a sensor's start mark has an end time.
Wake(l) ==
    /\ process[l] = "paused"
    /\ process' = [process EXCEPT ![l] = "up"]
    /\ fresh' = [fresh EXCEPT ![l] = fresh[l] \/ held[l]]
    /\ UNCHANGED <<assetsOf, held, place, step, marked, report, faults>>

\* A dead command's launch leaves the line; the sensor starts any other one again.
AfterDeath(l) ==
    /\ process[l] = "dead"
    /\ step[l] \in {"waiting", "cleared", "starting"}
    /\ ~fresh[l]
    /\ process' = [process EXCEPT ![l] = "up"]
    /\ step' = [step EXCEPT ![l] = IF held[l] THEN "done" ELSE "waiting"]
    /\ marked' = [marked EXCEPT ![l] = FALSE]
    /\ UNCHANGED <<assetsOf, held, place, fresh, report, faults>>

\* A run that its orchestrator lost stops holding others up after STALE_AFTER.
Deadline(l) ==
    /\ process[l] = "dead"
    /\ report[l] = "unsettled"
    /\ step' = [step EXCEPT ![l] = "done"]
    /\ report' = [report EXCEPT ![l] = "settled"]
    /\ UNCHANGED <<assetsOf, held, place, process, fresh, marked, faults>>

Progress(l) ==
    \/ Start(l)
    \/ Look(l)
    \/ StartAfterLook(l)
    \/ WriteReport(l)
    \/ Confirm(l)
    \/ Settle(l)
    \/ Lapse(l)
    \/ Wake(l)
    \/ AfterDeath(l)
    \/ Deadline(l)

\* Every launch ended: nothing is left to do.
Finished ==
    /\ \A l \in Launches : step[l] = "done"
    /\ UNCHANGED vars

Next ==
    \/ \E l \in Launches, time \in 1..LaunchCount : Enqueue(l, time)
    \/ \E l \in Launches : Progress(l)
    \/ \E l \in Launches, kind \in {"paused", "dead"} : Fault(l, kind)
    \/ Finished

Spec == Init /\ [][Next]_vars /\ \A l \in Launches : WF_vars(Progress(l))

\* Safety: two launches that share an asset never run at the same time.
NoOverlap ==
    \A l, o \in Launches : Share(l, o) => ~(step[l] = "running" /\ step[o] = "running")

\* Liveness: no launch waits forever, whoever pauses or dies.
NobodyWaitsForever ==
    \A l \in Launches : step[l] = "waiting" ~> step[l] = "done"

TypeOK ==
    /\ assetsOf \in Selections
    /\ held \in [Launches -> BOOLEAN]
    /\ place \in [Launches -> 0..LaunchCount]
    /\ step \in [Launches -> Steps]
    /\ process \in [Launches -> {"up", "paused", "dead"}]
    /\ fresh \in [Launches -> BOOLEAN]
    /\ marked \in [Launches -> BOOLEAN]
    /\ report \in [Launches -> {"none", "unsettled", "settled"}]
    /\ faults \in 0..MaxFaults

=============================================================================
