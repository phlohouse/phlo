# phlo-monitor

The screen of `phlo monitor`: a live terminal view of a phlo lakehouse's
services, assets, pipelines and runs.

phlo reads the lakehouse and streams it to this program as JSON lines; the
program only draws and asks phlo to act. It is written in Go, and you don't need
Go to use it: a released wheel carries it compiled for Linux, macOS and Windows
on amd64 and arm64, and an install from GitHub downloads it the first time you
run `phlo monitor`. Only changing its source, in `go/`, needs Go.

The drawing (its cell canvas, colours, layout, charts and motion) is adapted
from the agent monitor in [rex-stack](https://github.com/tornikegomareli/rex-stack)
by Tornike Gomareli, under the MIT licence; see `NOTICE-rex-stack.txt`.
