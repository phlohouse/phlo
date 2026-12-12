### Changed
- phlo-dagster: in dev mode the Dagster containers install their local extra packages (`PHLO_DEV_EXTRA_PACKAGES`) in one `uv pip install` instead of one per package, falling back to one at a time if the batch fails. With the default 14 packages this cuts each container's install from about 17 s to 5 s; `phlo services start` on a dev stack fell from 121 s to 109 s
