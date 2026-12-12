### Fixed
- phlo: `phlo services start` no longer gives up on a working Observatory whose home page takes more than 10 s to render (as it did in a lakehouse with about 125 assets): each readiness attempt may now use the time left before the start deadline instead of a fixed 10 s
