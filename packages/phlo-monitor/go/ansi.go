package main

import (
	"strconv"
	"strings"
)

// span of text with one look, from a line phlo printed with colour codes.
type piece struct {
	text string
	st   style
}

// pieces turns a line with SGR colour codes into styled pieces, in the
// palette's colours: phlo's own output (run trees, `phlo why`) keeps its
// meaning without bringing the terminal's 16 colours into the screen.
func (p palette) pieces(line string) []piece {
	var out []piece
	cur := fg(p.fg)
	dim := false
	base := p.fg
	apply := func() {
		c := base
		if dim {
			c = c.mix(p.bg, 0.45)
		}
		cur.fg = c
	}
	for len(line) > 0 {
		i := strings.Index(line, "\x1b[")
		if i < 0 {
			out = append(out, piece{line, cur})
			break
		}
		if i > 0 {
			out = append(out, piece{line[:i], cur})
		}
		rest := line[i+2:]
		end := strings.IndexByte(rest, 'm')
		if end < 0 {
			break
		}
		for _, code := range strings.Split(rest[:end], ";") {
			n, _ := strconv.Atoi(code)
			switch {
			case n == 0:
				base, dim, cur.bold = p.fg, false, false
			case n == 1:
				cur.bold = true
			case n == 2:
				dim = true
			case n == 22:
				cur.bold, dim = false, false
			case n == 39:
				base = p.fg
			case (n >= 30 && n <= 37) || (n >= 90 && n <= 97):
				base = p.ansi(n % 10)
			}
		}
		apply()
		line = rest[end+1:]
	}
	return out
}

// ansi is the palette's colour for one of the terminal's eight.
func (p palette) ansi(n int) rgb {
	switch n {
	case 0:
		return p.faint
	case 1:
		return p.red
	case 2:
		return p.green
	case 3:
		return p.yellow
	case 4:
		return p.blue
	case 5:
		return p.magenta
	case 6:
		return p.cyan
	}
	return p.fg
}

// plain is a line without its colour codes.
func plain(line string) string {
	var b strings.Builder
	for _, pc := range (palette{}).pieces(line) {
		b.WriteString(pc.text)
	}
	return b.String()
}

// write draws a coloured line from x, cut at limit columns.
func (c *canvas) pieces(x, y int, ps []piece, limit int) int {
	start := x
	for _, pc := range ps {
		left := start + limit - x
		if left <= 0 {
			break
		}
		x += c.text(x, y, pc.text, pc.st, left)
	}
	return x - start
}
