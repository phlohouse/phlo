### Changed
- phlo-monitor: `phlo monitor` opens on an overview of what matters now: runs in progress with what they are doing, what needs attention (failed runs with their error, stale assets, services that are down), every service's health on a line or two, recent runs and activity. Runs, Assets, Pipelines and Services are plain tables on tabs 2 to 5, in an order that stays put.
- phlo-monitor: the overview keeps the graphs: CPU, memory, network and disk totals with a dotted line of the last minutes, a strip of the day's runs, and thin bars of each service's share of CPU and memory. The Services tab charts the selected service's CPU and memory over time.
- phlo-monitor: the same keys work on every tab: `enter` opens (a run's steps with why it failed, a service's live output, an asset's or pipeline's details), `r` runs it again (materialize, launch, retry or restart), `c` cancels a running run, `p` pauses or resumes a schedule. Every key is lower case, and the key line shows only the keys that work on the selected row.
- phlo-monitor: service numbers are at most a second old. The feed keeps the runtime's `stats` running instead of asking for a two second reading every two seconds, and the screen shows readings as they arrive instead of counting and gliding to them.

### Fixed
- phlo-dagster: cancelling a `phlo materialize` run stops it. Nothing delivered the cancel to the process running it, so it ran on to the end; the run is now interrupted, ended after 10 seconds if a step does not return, and recorded as cancelled, and `phlo materialize` says it was cancelled.
- phlo: confirming a materialization in `phlo monitor` after another run wrote to the branch shows the refreshed plan to confirm again, instead of an error. Other refusals, such as the same work already in progress, are shown as phlo-api words them.
- phlo-monitor: when runs, phlo-api or services cannot be read, the overview and title say so instead of reading as all good.
