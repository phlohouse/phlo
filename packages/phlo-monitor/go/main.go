// phlo-monitor draws the screen of `phlo monitor`: services, assets,
// pipelines and runs of a phlo lakehouse, live.
//
// phlo starts it with the command that feeds it after "--". The feed reads
// the lakehouse and writes one JSON message a line; this program draws them
// and sends the feed requests (a run's tree, an action's plan, the action).
// It reads nothing itself, so what it shows is what phlo knows.
package main

import (
	"fmt"
	"os"
	"os/signal"
	"syscall"
	"time"

	"golang.org/x/term"
)

// version is set when the binary is built for a release.
var version = "dev"

func main() {
	args := os.Args[1:]
	if len(args) == 1 && args[0] == "--version" {
		fmt.Println("phlo-monitor", version)
		return
	}
	feedArgs := []string{}
	for i, a := range args {
		if a == "--" {
			feedArgs = args[i+1:]
			break
		}
	}
	if len(feedArgs) == 0 {
		fmt.Fprintln(os.Stderr, "phlo-monitor is started by `phlo monitor`.")
		os.Exit(2)
	}
	if !term.IsTerminal(int(os.Stdin.Fd())) || !term.IsTerminal(int(os.Stdout.Fd())) {
		fmt.Fprintln(os.Stderr, "phlo monitor needs an interactive terminal.")
		os.Exit(2)
	}
	if err := serve(feedArgs); err != nil {
		fmt.Fprintln(os.Stderr, "phlo monitor:", err)
		os.Exit(1)
	}
}

func serve(feedArgs []string) error {
	pal := loadPalette() // asks the terminal, so it comes before raw mode
	messages := make(chan message, 64)
	f, err := startFeed(feedArgs, messages)
	if err != nil {
		return err
	}
	defer f.close()
	s, err := openScreen()
	if err != nil {
		return err
	}
	defer s.close()

	m := newModel(pal, f.ask)
	m.resize(s.size())
	input := make(chan any, 64)
	go readInput(os.Stdin, input)
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM, syscall.SIGINT)

	tick := time.NewTicker(frameEvery)
	defer tick.Stop()
	for {
		select {
		case msg := <-messages:
			m.take(msg)
			continue // the next frame shows it
		case e, ok := <-input:
			if !ok {
				return nil
			}
			switch e := e.(type) {
			case key:
				if m.key(e) {
					return nil
				}
			case click:
				m.mouse(e)
			}
		case <-stop:
			return nil
		case now := <-tick.C:
			m.resize(s.size())
			m.step(now.Sub(m.last))
			m.last = now
		}
		s.draw(m.draw())
	}
}
