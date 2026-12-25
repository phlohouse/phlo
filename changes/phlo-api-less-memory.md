### Changed
- phlo-ducklake: reads at the same time share one DuckDB instead of starting one each, so pages that read many tables open sooner, and phlo-api keeps about 60 MB and 130 threads less
- phlo-pandera: pandas and Pandera load when a check is used, not when phlo looks for plugins, so phlo-api takes about 30 MB less and starts sooner
