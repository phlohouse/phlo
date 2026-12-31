package main

import (
	"fmt"
	"os"
	"strings"
	"sync/atomic"
)

// Bar is one line that fills up while something takes a while. Where nobody is watching, such
// as in a log, it is only a line that says what happens.
type Bar struct {
	what  string
	total int64
	done  atomic.Int64
	seen  bool
}

func startBar(what string, total int) *Bar {
	bar := &Bar{what: what, total: int64(total), seen: total > 0 && isTerminal(os.Stderr)}
	if bar.seen {
		bar.paint(0)
	} else {
		say(what)
	}
	return bar
}

// Add adds what is done since the last time. Several goroutines may call this at once.
func (b *Bar) Add(more int) {
	now := b.done.Add(int64(more))
	if b.seen && b.percent(now) != b.percent(now-int64(more)) {
		b.paint(b.percent(now))
	}
}

func (b *Bar) Finish() {
	if b.seen {
		say("")
	}
}

func (b *Bar) percent(done int64) int { return int(min(done, b.total) * 100 / b.total) }

func (b *Bar) paint(now int) {
	full := now * 40 / 100
	fmt.Fprintf(os.Stderr, "\r%-18s\x1b[38;5;214m%s%s\x1b[0m %d%%", b.what, strings.Repeat("■", full), strings.Repeat("･", 40-full), now)
}

func say(line string) { fmt.Fprintln(os.Stderr, line) }

func isTerminal(f *os.File) bool {
	info, err := f.Stat()
	return err == nil && info.Mode()&os.ModeCharDevice != 0 && info.Name() != "null"
}
