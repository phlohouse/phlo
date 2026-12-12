### Changed
- phlo: the first log event or hook event in a process now loads only hook plugins (`phlo.plugins.hooks`) instead of every installed plugin family, which cost about 1.8 s per process; CLI commands with `PHLO_LOG_EXPORT_LEVEL=INFO` drop from about 2.5 s to 0.5 s. Hook providers in other plugin families still receive events once their family is loaded
