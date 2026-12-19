### Changed
- phlo: commands that delete something you can't get back now say what goes and ask first, and take `--yes` to skip the question: `phlo secrets unset`, `phlo secrets recipients remove`, `phlo branch delete`, `phlo services remove` and `phlo wap discard`. Without a terminal, in CI or with `--json` they exit 2 unless `--yes` is passed
- phlo: `phlo branch delete --force` is replaced by `--yes`; `--force` never changed anything
- phlo: `phlo services remove` names the dependent services it also removes before it removes them
