--------------------------- MODULE StorageCleanup ---------------------------
\* Formal model of the cleanup of old files of an Iceberg table in a catalogue with
\* branches (packages/phlo-iceberg, live_files.py and resource.py; the catalogue's
\* part is live_metadata_locations in packages/phlo-nessie).
\*
\* One table has files on two references, main and a branch of a write-audit-publish
\* run. Loads write a file first and commit it later. The branch is published and
\* deleted, people go back to earlier versions, and a cleanup that deletes file by
\* file runs at the same time. It may stop half way, as when its process is killed.
\*
\* Each guard below has a switch. TRUE is what the code does; FALSE takes the guard
\* away, and the checker then finds an order that deletes a file somebody needs.
\*
\* Outside the model: a load that takes longer than Grace (7 days) to commit, clocks
\* that differ by more than the window, and a tool other than phlo that goes back to a
\* version from before the window while a cleanup runs.

EXTENDS Naturals, Sequences, FiniteSets

CONSTANTS
    FileCount,          \* How many files there are, numbered from 1; main starts with file 1
    Window,             \* Files and versions older than this may go
    Grace,              \* A file that no version is known to have used stays this long
    MaxTime,            \* The clock stops here
    MaxVersions,        \* How many versions a reference may have
    KeepsUncommitted,   \* BOOLEAN: files of no known version stay for Grace, not Window
    ListsTwice,         \* BOOLEAN: a file goes only if the plan and its confirmation both list it
    RestoreChecks,      \* BOOLEAN: going back to a version first checks that its files exist
    RestoreExcludes     \* BOOLEAN: going back and deleting wait for each other

VARIABLES
    now,        \* The clock
    store,      \* Set of files that exist
    written,    \* Function [Files -> time]: when it was written
    load,       \* Function [Files -> {"new", "writing", "ended"}]: the load that writes it
    target,     \* Function [Files -> Refs]: where that load commits
    history,    \* Function [Refs -> sequence of versions], oldest first; <<>> for no reference
    forkedAt,   \* How many versions main had when the branch was made
    lock,       \* Who keeps the other out: "free", "cleanup" or "restore"
    restore,    \* A version somebody goes back to: its files were checked, it is not committed
    clean       \* The running cleanup

vars == <<now, store, written, load, target, history, forkedAt, lock, restore, clean>>

Files == 1..FileCount
Refs == {"main", "branch"}
Exists(r) == history[r] /= <<>>
Newest(r) == history[r][Len(history[r])].files
HasRoom(r) == Len(history[r]) < MaxVersions
Version(files) == [files |-> files, time |-> now]

Idle == [phase |-> "idle", began |-> 0, live |-> {}, known |-> {}, again |-> FALSE]
NoRestore == [ref |-> "none", files |-> {}]

\* The files of each version that the history had at or after `since`, which includes
\* the version in force at that moment, and of its newest one.
FilesSince(h, since) ==
    UNION {h[i].files : i \in {n \in DOMAIN h :
        n = Len(h) \/ h[n].time >= since \/ h[n + 1].time >= since}}

Before(length) == IF clean.began >= length THEN clean.began - length ELSE 0

Init ==
    /\ now = 0
    /\ store = {1}
    /\ written = [f \in Files |-> 0]
    /\ load = [f \in Files |-> IF f = 1 THEN "ended" ELSE "new"]
    /\ target = [f \in Files |-> "main"]
    /\ history = [r \in Refs |-> IF r = "main" THEN <<[files |-> {1}, time |-> 0]>> ELSE <<>>]
    /\ forkedAt = 0
    /\ lock = "free"
    /\ restore = NoRestore
    /\ clean = Idle

\* A load commits before Grace is over.
Tick ==
    /\ now < MaxTime
    /\ \A f \in Files : load[f] = "writing" => now - written[f] < Grace
    /\ now' = now + 1
    /\ UNCHANGED <<store, written, load, target, history, forkedAt, lock, restore, clean>>

WriteFile(f, r) ==
    /\ load[f] = "new"
    /\ \A g \in Files : g < f => load[g] /= "new"
    /\ Exists(r)
    /\ load' = [load EXCEPT ![f] = "writing"]
    /\ target' = [target EXCEPT ![f] = r]
    /\ written' = [written EXCEPT ![f] = now]
    /\ store' = store \cup {f}
    /\ UNCHANGED <<now, history, forkedAt, lock, restore, clean>>

\* A load adds its file, or replaces the rows that were there.
Commit(f, replaces) ==
    /\ load[f] = "writing"
    /\ HasRoom(target[f])
    /\ load' = [load EXCEPT ![f] = "ended"]
    /\ LET r == target[f]
           files == IF replaces THEN {f} ELSE Newest(r) \cup {f}
       IN history' = [history EXCEPT ![r] = Append(@, Version(files))]
    /\ UNCHANGED <<now, store, written, target, forkedAt, lock, restore, clean>>

\* The load fails. Nothing needs its file any more.
GiveUp(f) ==
    /\ load[f] = "writing"
    /\ load' = [load EXCEPT ![f] = "ended"]
    /\ UNCHANGED <<now, store, written, target, history, forkedAt, lock, restore, clean>>

MakeBranch ==
    /\ ~Exists("branch")
    /\ history' = [history EXCEPT !["branch"] = history["main"]]
    /\ forkedAt' = Len(history["main"])
    /\ UNCHANGED <<now, store, written, load, target, lock, restore, clean>>

\* The branch becomes main's newest version, unless main moved meanwhile.
Publish ==
    /\ Exists("branch")
    /\ Len(history["main"]) = forkedAt
    /\ Len(history["branch"]) > forkedAt
    /\ HasRoom("main")
    /\ history' = [history EXCEPT !["main"] = Append(@, Version(Newest("branch")))]
    /\ UNCHANGED <<now, store, written, load, target, forkedAt, lock, restore, clean>>

\* Loads that wrote to the branch have nowhere to commit.
DeleteBranch ==
    /\ Exists("branch")
    /\ history' = [history EXCEPT !["branch"] = <<>>]
    /\ load' = [f \in Files |->
        IF load[f] = "writing" /\ target[f] = "branch" THEN "ended" ELSE load[f]]
    /\ UNCHANGED <<now, store, written, target, forkedAt, lock, restore, clean>>

ChooseVersion(r, i) ==
    /\ restore = NoRestore
    /\ Exists(r)
    /\ i \in DOMAIN history[r]
    /\ i < Len(history[r])
    /\ HasRoom(r)
    /\ RestoreExcludes => lock = "free"
    /\ RestoreChecks => history[r][i].files \subseteq store
    /\ restore' = [ref |-> r, files |-> history[r][i].files]
    /\ lock' = IF RestoreExcludes THEN "restore" ELSE lock
    /\ UNCHANGED <<now, store, written, load, target, history, forkedAt, clean>>

\* The commit is refused when the branch is gone; going back may also fail or be killed.
EndRestore(commits) ==
    /\ restore /= NoRestore
    /\ commits => Exists(restore.ref) /\ HasRoom(restore.ref)
    /\ history' = IF commits
                  THEN [history EXCEPT ![restore.ref] = Append(@, Version(restore.files))]
                  ELSE history
    /\ restore' = NoRestore
    /\ lock' = IF RestoreExcludes THEN "free" ELSE lock
    /\ UNCHANGED <<now, store, written, load, target, forkedAt, clean>>

StartCleanup ==
    /\ clean.phase = "idle"
    /\ now > Window
    /\ RestoreExcludes => lock = "free"
    /\ clean' = [Idle EXCEPT !.phase = "list main", !.began = now]
    /\ lock' = IF RestoreExcludes THEN "cleanup" ELSE lock
    /\ UNCHANGED <<now, store, written, load, target, history, forkedAt, restore>>

\* The references come one after the other, so others change them in between. What a
\* reference held when it was listed stays readable.
List(r) ==
    /\ clean.phase = "list " \o r
    /\ clean' = [clean EXCEPT
        !.live = @ \cup FilesSince(history[r], Before(Window)),
        !.known = @ \cup FilesSince(history[r], Before(Grace)),
        !.again = @ \/ r = "branch",
        !.phase = IF r = "main" THEN "list branch"
                  ELSE IF ListsTwice /\ ~clean.again THEN "list main" ELSE "delete"]
    /\ UNCHANGED <<now, store, written, load, target, history, forkedAt, lock, restore>>

MayGo(f) ==
    /\ f \in store
    /\ f \notin clean.live
    /\ written[f] < Before(Window)
    /\ KeepsUncommitted => f \in clean.known \/ written[f] < Before(Grace)

Delete(f) ==
    /\ clean.phase = "delete"
    /\ MayGo(f)
    /\ store' = store \ {f}
    /\ UNCHANGED <<now, written, load, target, history, forkedAt, lock, restore, clean>>

\* It is done, or it was killed.
EndCleanup ==
    /\ clean.phase \notin {"idle", "ended"}
    /\ clean' = [Idle EXCEPT !.phase = "ended"]
    /\ lock' = IF RestoreExcludes THEN "free" ELSE lock
    /\ UNCHANGED <<now, store, written, load, target, history, forkedAt, restore>>

Next ==
    \/ Tick
    \/ \E f \in Files : \/ \E r \in Refs : WriteFile(f, r)
                        \/ \E replaces \in BOOLEAN : Commit(f, replaces)
                        \/ GiveUp(f)
                        \/ Delete(f)
    \/ MakeBranch
    \/ Publish
    \/ DeleteBranch
    \/ \E r \in Refs : \/ List(r)
                       \/ \E i \in DOMAIN history[r] : ChooseVersion(r, i)
    \/ \E commits \in BOOLEAN : EndRestore(commits)
    \/ StartCleanup
    \/ EndCleanup

Spec == Init /\ [][Next]_vars

-----------------------------------------------------------------------------

TypeOK ==
    /\ now \in 0..MaxTime
    /\ store \subseteq Files
    /\ load \in [Files -> {"new", "writing", "ended"}]
    /\ target \in [Files -> Refs]
    /\ lock \in {"free", "cleanup", "restore"}
    /\ clean.phase \in {"idle", "list main", "list branch", "delete", "ended"}

\* What main and the branch read now is there.
ReferencesAreWhole == \A r \in Refs : Exists(r) => Newest(r) \subseteq store

\* A load that is still going finds the file that it wrote.
UnfinishedLoadsAreWhole == \A f \in Files : load[f] = "writing" => f \in store

\* Whoever started to read main less than Window ago can finish, and go back to it.
RecentVersionsStay ==
    now >= Window => FilesSince(history["main"], now - Window) \subseteq store

=============================================================================
