### Changed

- Step workers for phlo's definitions now start with Python's garbage collector paused, as the `phlo materialize` run process already does. The forkserver pauses it before preloading Dagster, dlt and pandas, and each worker resumes it once its definitions are loaded. Workers for any other code location collect as usual. In a medium lakehouse, materializing 25 small dlt assets went from 43.8 s to 38.5 s.
