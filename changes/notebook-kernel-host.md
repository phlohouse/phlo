### Fixed
- phlo-api: each notebook kernel accepts only messages signed with a key of its own; its key was empty, so with `notebooks.kernel_network: open` one person's notebook could run code in another's
- phlo-api: a notebook kernel that is stopped while its packages install or its process starts no longer comes up afterwards, under a user that may already belong to another kernel
- phlo-api: restarting a notebook kernel that is still starting, or twice at once, leaves one running process, and the earlier start no longer stops the later one
- phlo-api: a cell that prints nothing for more than 35 minutes keeps its kernel when `PHLO_NOTEBOOK_CELL_TIMEOUT` allows that long
- phlo-api: when Dagster answers a reload of the project without data, in another shape or without JSON, the API says that the files were written and could not be loaded, instead of failing with an internal error
- phlo-api: a program's account named only with spaces is refused as invalid instead of failing with an internal error, and so are impossible times and cursors in runs
- Observatory: a service with several containers shows the restarts and exit code of the container whose status it shows, and a port published for this computer alone, like Ollama's, gets its link; the services of a project whose name or folder has spaces, capitals or underscores no longer all show as unknown when phlo-api runs outside Docker
