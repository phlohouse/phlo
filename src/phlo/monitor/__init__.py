"""``phlo monitor``: a live terminal view of a lakehouse.

It shows what each service uses of the machine, every asset with its
freshness, the pipelines with their schedules and recent runs, and each run
as phlo recorded it, with the events that matter as they happen.

Each part reads one source and says plainly when that source cannot answer:
the container runtime for services, phlo-api for assets and pipelines, and
the local run journal for runs. Nothing falls back to a guess.
"""
