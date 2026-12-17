// Adapted from rex-stack's agent monitor (internal/monitor/term.go),
// https://github.com/tornikegomareli/rex-stack, MIT licence, Copyright (c)
// 2026 Tornike Gomareli. See NOTICE-rex-stack.txt. Raw mode and the size come
// from golang.org/x/term here, so the screen also runs on Windows.

package main

import (
	"io"
	"os"
	"strconv"
	"strings"
	"unicode/utf8"

	"github.com/mattn/go-runewidth"
	"github.com/muesli/termenv"
	"golang.org/x/term"
)

// key is a key press: a name such as "up", "enter" or "ctrl+c", or the
// character typed.
type key string

// click is a mouse press or a turn of the wheel, at a cell.
type click struct {
	x, y   int
	button int // 0 left, 64 wheel up, 65 wheel down
}

// screen is the terminal in raw mode, on the alternate screen. It remembers
// the cells on screen and writes only the cells that change.
type screen struct {
	in      int
	out     *os.File
	old     *term.State
	restore func() error
	prev    []cell
	w       int
	buf     []byte
}

func openScreen() (*screen, error) {
	in := int(os.Stdin.Fd())
	old, err := term.MakeRaw(in)
	if err != nil {
		return nil, err
	}
	s := &screen{in: in, out: os.Stdout, old: old}
	// Windows consoles draw escape sequences only when asked to.
	if restore, err := termenv.EnableVirtualTerminalProcessing(termenv.NewOutput(os.Stdout)); err == nil {
		s.restore = restore
	}
	// The alternate screen, no cursor, no wrap at the right edge, and mouse
	// presses in SGR form.
	s.out.WriteString("\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[?1000h\x1b[?1006h")
	return s, nil
}

func (s *screen) close() {
	s.out.WriteString("\x1b[?1006l\x1b[?1000l\x1b[?7h\x1b[?25h\x1b[0m\x1b[?1049l")
	term.Restore(s.in, s.old)
	if s.restore != nil {
		s.restore()
	}
}

func (s *screen) size() (int, int) {
	w, h, err := term.GetSize(int(s.out.Fd()))
	if err != nil || w == 0 {
		return 80, 24
	}
	return w, h
}

// read sends each key and click typed until stdin closes.
func readInput(r io.Reader, events chan<- any) {
	buf := make([]byte, 4096)
	for {
		n, err := r.Read(buf)
		if err != nil {
			close(events)
			return
		}
		parse(buf[:n], func(e any) { events <- e })
	}
}

// draw writes the cells that changed since the last frame, as one
// synchronized update, so the terminal never shows half a frame.
func (s *screen) draw(c *canvas) {
	s.buf = frame(s.buf[:0], c, &s.prev, &s.w)
	s.out.Write(s.buf)
}

// frame appends the codes that turn the last frame into c.
func frame(b []byte, c *canvas, prev *[]cell, width *int) []byte {
	b = append(b, "\x1b[?2026h\x1b[0m"...)
	if *width != c.w || len(*prev) != len(c.cells) {
		// A new size: clear the screen, which leaves every cell blank.
		b = append(b, "\x1b[2J"...)
		*prev = make([]cell, len(c.cells))
		for i := range *prev {
			(*prev)[i] = cell{ch: ' '}
		}
		*width = c.w
	}
	p := *prev
	cur := style{fg: rgb{1, 2, 3}} // after a reset, no color is known
	cx, cy := -1, -1
	for y := 0; y < c.h; y++ {
		for x := 0; x < c.w; x++ {
			i := y*c.w + x
			if c.cells[i] == p[i] {
				continue
			}
			// The right half of a wide rune, or a cell where one was: write
			// from the cell before it.
			if x > 0 && (c.cells[i].ch == 0 || p[i].ch == 0) {
				x--
				i--
			}
			cl := c.cells[i]
			if cl.ch == 0 {
				cl.ch = ' '
			}
			if cx != x || cy != y {
				b = append(b, "\x1b["...)
				b = strconv.AppendInt(b, int64(y+1), 10)
				b = append(b, ';')
				b = strconv.AppendInt(b, int64(x+1), 10)
				b = append(b, 'H')
			}
			st := cl.st
			blank := cl.ch == ' ' && st.hasBg == cur.hasBg && (!st.hasBg || st.bg == cur.bg)
			if !blank && st != cur {
				b = appendStyle(b, cur, st)
				cur = st
			}
			b = utf8.AppendRune(b, cl.ch)
			p[i] = c.cells[i]
			w := 1
			if runewidth.RuneWidth(cl.ch) == 2 && x+1 < c.w {
				w = 2
				p[i+1] = c.cells[i+1]
			}
			x += w - 1
			cx, cy = x+1, y
		}
	}
	return append(b, "\x1b[?2026l"...)
}

// appendStyle writes the codes that change one style into the next.
func appendStyle(b []byte, from, to style) []byte {
	if (from.bold && !to.bold) || (from.hasBg && !to.hasBg) {
		b = append(b, "\x1b[0m"...)
		from = style{fg: rgb{1, 2, 3}} // not a color in use, so the color is written
	}
	if to.bold && !from.bold {
		b = append(b, "\x1b[1m"...)
	}
	if to.fg != from.fg {
		b = appendColor(b, 38, to.fg)
	}
	if to.hasBg && (!from.hasBg || to.bg != from.bg) {
		b = appendColor(b, 48, to.bg)
	}
	return b
}

func appendColor(b []byte, kind int, c rgb) []byte {
	b = append(b, "\x1b["...)
	b = strconv.AppendInt(b, int64(kind), 10)
	b = append(b, ";2;"...)
	b = strconv.AppendInt(b, int64(c.r), 10)
	b = append(b, ';')
	b = strconv.AppendInt(b, int64(c.g), 10)
	b = append(b, ';')
	b = strconv.AppendInt(b, int64(c.b), 10)
	return append(b, 'm')
}

var sequences = map[string]key{
	"\x1b[A": "up", "\x1b[B": "down", "\x1b[C": "right", "\x1b[D": "left",
	"\x1bOA": "up", "\x1bOB": "down", "\x1bOC": "right", "\x1bOD": "left",
	"\x1b[H": "home", "\x1b[F": "end", "\x1bOH": "home", "\x1bOF": "end",
	"\x1b[1~": "home", "\x1b[4~": "end", "\x1b[7~": "home", "\x1b[8~": "end",
	"\x1b[5~": "pgup", "\x1b[6~": "pgdown", "\x1b[Z": "shift+tab",
}

var controls = map[byte]key{
	0x03: "ctrl+c", 0x04: "ctrl+d", 0x09: "tab", 0x0a: "enter", 0x0d: "enter",
	0x0e: "ctrl+n", 0x10: "ctrl+p", 0x15: "ctrl+u", 0x08: "backspace", 0x7f: "backspace", 0x1b: "esc",
}

// parse splits what the terminal sent into keys and clicks. It drops
// sequences it does not know.
func parse(b []byte, emit func(any)) {
	for len(b) > 0 {
		n := 1
		switch {
		case b[0] == 0x1b && len(b) > 2 && b[1] == '[':
			// A control sequence: parameters, then one final byte.
			n = 2
			for n < len(b) && (b[n] < 0x40 || b[n] > 0x7e) {
				n++
			}
			n = min(n+1, len(b))
			seq := string(b[:n])
			if c, ok := mouse(seq); ok {
				emit(c)
			} else if k, ok := sequences[seq]; ok {
				emit(k)
			}
		case b[0] == 0x1b && len(b) > 2 && b[1] == 'O':
			n = 3
			if k, ok := sequences[string(b[:3])]; ok {
				emit(k)
			}
		case controls[b[0]] != "":
			emit(controls[b[0]])
		case b[0] < 0x20:
		default:
			r, size := utf8.DecodeRune(b)
			n = size
			emit(key(string(r)))
		}
		b = b[n:]
	}
}

// mouse reads an SGR mouse report: ESC [ < button ; x ; y M for a press.
func mouse(seq string) (click, bool) {
	if !strings.HasPrefix(seq, "\x1b[<") || !strings.HasSuffix(seq, "M") {
		return click{}, false
	}
	f := strings.Split(seq[3:len(seq)-1], ";")
	if len(f) != 3 {
		return click{}, false
	}
	b, e1 := strconv.Atoi(f[0])
	x, e2 := strconv.Atoi(f[1])
	y, e3 := strconv.Atoi(f[2])
	if e1 != nil || e2 != nil || e3 != nil {
		return click{}, false
	}
	return click{x: x - 1, y: y - 1, button: b}, true
}
