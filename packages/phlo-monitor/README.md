# phlo-monitor

The screen of `phlo monitor`: a live terminal view of a phlo lakehouse's
services, assets, pipelines and runs.

phlo reads the lakehouse and streams it to this program as JSON lines; the
program only draws and asks phlo to act. It is written in Go and each wheel
carries it compiled for Linux, macOS and Windows on amd64 and arm64, so
installing it needs nothing else. Run it as `phlo monitor`.

The drawing (its cell canvas, colours, layout, charts and motion) is adapted
from the agent monitor in [rex-stack](https://github.com/tornikegomareli/rex-stack)
by Tornike Gomareli, under the MIT licence; see `NOTICE-rex-stack.txt`.
