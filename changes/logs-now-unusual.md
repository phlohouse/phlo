### Added
- phlo: `phlo logs` with no arguments shows what is running now (each run's stage, how long it has taken and how long it usually takes) and what is unusual in the last hour: failed runs, numbers outside the range of earlier good runs, services that went down, kinds of line a service never wrote before, a service writing far more than usual, and regular lines or scheduled assets that have gone missing. Services with nothing to report are one line. `--since` widens the window and `--json` emits it as data
- phlo: `phlo logs --follow` keeps going after that view, printing every run's stages and your own log lines as they happen and each new unusual thing once
- phlo: steps and stages note in the run journal when they begin, so a run view can name the stage under way and a run that was cut off is described by the stage it was in
- phlo: the background recorder learns what each service normally writes (the shape of each line, how often, and how many lines per ten minutes; not the lines themselves) under `.phlo/runs/normal/`

### Changed
- phlo: `phlo logs` with no arguments no longer prints container output. `phlo logs --all`, naming a service, any raw-output option (`--tail`, `--until`, `--timestamps`, `--backend`) and `phlo services logs` still do
- phlo: `phlo services stop` and `phlo services restart` note in the run journal that the services were stopped on request, so that is not reported as unusual
