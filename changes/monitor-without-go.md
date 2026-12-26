### Fixed
- phlo-monitor: installing phlo from GitHub never runs Go. A Go that did not work, such as one whose `GOROOT` pointed at a removed version, stopped the whole install, and a working one compiled the screen for six platforms first
- phlo-monitor: `phlo monitor` works after an install from GitHub without Go, by downloading its ready-made screen on first use (ADR 0130)
