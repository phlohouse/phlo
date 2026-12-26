// Adapted from rex-stack's agent monitor (internal/monitor/view.go),
// https://github.com/tornikegomareli/rex-stack, MIT licence, Copyright (c)
// 2026 Tornike Gomareli. See NOTICE-rex-stack.txt.

package main

import (
	"fmt"
	"math"
	"sort"
	"strings"
	"time"

	"github.com/mattn/go-runewidth"
)

// The graphs: the machine's totals with a dotted line of their last minutes,
// what each service takes of the CPU and memory as one thin bar, and the
// selected service's CPU and memory over time. They are drawn from readings
// as they arrive, with nothing that moves on its own.

var (
	eighths = []rune(" ▏▎▍▌▋▊▉█") // eighths of a cell, from the left
	dotBits = [2][4]int{{0x01, 0x02, 0x04, 0x40}, {0x08, 0x10, 0x20, 0x80}}
)

const (
	nTiles      = 5 // CPU, memory, network, disk, runs
	runsTile    = 4
	legendParts = 4 // services with a colour of their own; the rest are "other"
)

var tileNames = [nTiles]string{"CPU", "MEMORY", "NETWORK", "DISK", "RUNS · 24H"}

// floors are the smallest tops of a scale, so that idle noise stays small.
var floors = [nMetrics]float64{10, 64 << 20, 32 << 10, 32 << 10}

// recordTotal adds the machine's totals to their own history.
func (m *model) recordTotal() {
	var t metrics
	for i := range m.svc.Rows {
		if s := &m.svc.Rows[i]; s.HasUsage {
			for k, v := range s.metrics() {
				t[k] += v
			}
		}
	}
	for k, v := range t {
		m.total[k] = push(m.total[k], v)
	}
}

// tileLines are the machine's totals in five columns: a name, the number, and
// a dotted line of the last minutes; then the runs of the last day.
func (m *model) tileLines() []line {
	out := make([]line, 3)
	for row := range out {
		row := row
		out[row] = line{draw: func(c *canvas, x, y, w int, _ bool) { m.drawTiles(c, x, y, w, row) }}
	}
	return out
}

func (m *model) drawTiles(c *canvas, x, y, w, row int) {
	p := m.p
	for i := 0; i < nTiles; i++ {
		x0, x1 := x+i*w/nTiles, x+(i+1)*w/nTiles
		if i > 0 {
			c.set(x0, y, '│', fg(p.line))
		}
		tx, tw := x0+2, x1-x0-4
		if i == 0 {
			tx, tw = x0, x1-x0-2
		}
		switch {
		case row == 0:
			c.text(tx, y, tileNames[i], fg(p.metric[i].mix(p.bg, 0.3)))
		case i == runsTile:
			m.drawRunsTile(c, tx, y, tw, row)
		case m.svc != nil && m.svc.Available && !m.svc.counts(i):
			if row == 1 {
				c.text(tx, y, "not counted", fg(p.faint), tw)
			}
		case m.svc == nil || !m.svc.Available:
			if row == 1 {
				c.text(tx, y, "·", fg(p.faint))
			}
		case row == 1:
			num, unit := m.tileFigure(i)
			n := c.text(tx, y, num, fg(p.fg).strong())
			c.text(tx+n+1, y, unit, fg(p.metric[i].mix(p.bg, 0.35)), tw-n-1)
		default:
			m.trend(c, tx, y, tw, m.total[i], i, p.metric[i].mix(p.bg, 0.15))
		}
	}
}

func (m *model) tileFigure(k int) (string, string) {
	v := 0.0
	if h := m.total[k]; len(h) > 0 {
		v = h[len(h)-1]
	}
	switch k {
	case mCPU:
		if m.svc.CPUs > 0 {
			share := v / float64(m.svc.CPUs)
			if share < 10 {
				return fmt.Sprintf("%.1f", share), fmt.Sprintf("%% of %d cores", m.svc.CPUs)
			}
			return fmt.Sprintf("%.0f", share), fmt.Sprintf("%% of %d cores", m.svc.CPUs)
		}
		return fmt.Sprintf("%.0f", v), "% of a core"
	case mMem:
		if m.svc.Memory > 0 {
			return size(v), "of " + size(m.svc.Memory)
		}
		return size(v), ""
	}
	if v < 0.5 {
		return "0", "B/s"
	}
	s := size(v)
	if last := s[len(s)-1]; last > '9' {
		return s[:len(s)-1], string(last) + "B/s"
	}
	return s, "B/s"
}

// drawRunsTile writes how many runs work now and failed today, and a strip of
// the latest runs, oldest at the left.
func (m *model) drawRunsTile(c *canvas, x, y, w, row int) {
	p := m.p
	if m.rn == nil || !m.rn.Available {
		if row == 1 {
			c.text(x, y, "·", fg(p.faint))
		}
		return
	}
	if row == 1 {
		failed := 0
		for _, r := range m.rn.Runs {
			if r.Status == "failed" {
				failed++
			}
		}
		// Both counts when they fit; failures first when they do not.
		running := fmt.Sprint(len(m.running()))
		bad := fmt.Sprint(failed)
		if failed > 0 && len(running)+len(bad)+len(" running  failed")+1 > w {
			n := c.text(x, y, bad, fg(p.red).strong())
			c.text(x+n+1, y, "failed", fg(p.dim), max(0, w-n-1))
			return
		}
		n := c.text(x, y, running, fg(p.fg).strong())
		n += c.text(x+n+1, y, "running", fg(p.dim)) + 1
		if failed > 0 {
			n += c.text(x+n+2, y, bad, fg(p.red).strong()) + 2
			c.text(x+n+1, y, "failed", fg(p.dim), max(0, w-n-1))
		}
		return
	}
	k := min(len(m.rn.Runs), w)
	for i := 0; i < k; i++ {
		r := m.rn.Runs[k-1-i] // newest first in the feed; oldest at the left here
		ch, col := '▪', p.green
		switch r.Status {
		case "failed":
			ch, col = '✕', p.red
		case "running":
			col = p.blue
		case "cancelled", "interrupted":
			col = p.yellow
		}
		c.set(x+i, y, ch, fg(col))
	}
}

// trend draws the newest readings as a dotted line in braille, two readings a
// cell. Memory moves little, so its line spans its own range; the others
// start at zero.
func (m *model) trend(c *canvas, x, y, w int, vals []float64, k int, col rgb) {
	if w <= 0 {
		return
	}
	var pts []float64 // newest first
	for j := 0; j < w*2 && j < len(vals); j++ {
		pts = append(pts, vals[len(vals)-1-j])
	}
	if len(pts) == 0 {
		return
	}
	lo, hi := pts[0], pts[0]
	for _, v := range pts {
		lo, hi = min(lo, v), max(hi, v)
	}
	base, top := 0.0, max(hi, floors[k])
	if k == mMem {
		top = max(hi-lo, hi/20, 1)
		base = hi - top
	}
	cells := make([]int, w)
	for j, v := range pts {
		dot := w*2 - 1 - j
		level := int(math.Round(max(0, min(1, (v-base)/top)) * 3))
		cells[dot/2] |= dotBits[dot%2][3-level]
	}
	for i, b := range cells {
		if b != 0 {
			c.set(x+i, y, rune(0x2800+b), fg(col))
		}
	}
}

// part is one piece of a stacked bar.
type part struct {
	v    float64
	col  rgb
	name string
}

// colours gives the four busiest services by CPU a colour each; the rest are
// gray, in the bars and their legends alike.
func (m *model) colours() map[string]rgb {
	var rows []*service
	for i := range m.svc.Rows {
		if s := &m.svc.Rows[i]; s.HasUsage {
			rows = append(rows, s)
		}
	}
	sort.SliceStable(rows, func(a, b int) bool {
		if rows[a].CPU != rows[b].CPU {
			return rows[a].CPU > rows[b].CPU
		}
		return rows[a].Service < rows[b].Service
	})
	out := map[string]rgb{}
	for i, s := range rows {
		if i < legendParts {
			out[s.Service] = m.p.ramp[i]
		}
	}
	return out
}

// shareLines are two thin bars, CPU and memory, split by service.
func (m *model) shareLines() []line {
	if m.svc == nil || !m.svc.Available {
		return nil
	}
	var out []line
	if m.svc.CPUs > 0 {
		cores := float64(m.svc.CPUs)
		// Shares of the whole machine, so the parts add up to the total.
		out = append(out, m.shareLine("CPU", mCPU, 100*cores,
			func(v float64) string { return percentOr0(v / cores) },
			fmt.Sprintf("of %d cores", m.svc.CPUs)))
	}
	if m.svc.Memory > 0 {
		out = append(out, m.shareLine("memory", mMem, m.svc.Memory, size, "of "+size(m.svc.Memory)))
	}
	return out
}

func (m *model) shareLine(name string, k int, whole float64, show func(float64) string, of string) line {
	p := m.p
	return line{draw: func(c *canvas, x, y, w int, _ bool) {
		cols := m.colours()
		var parts, legend []part
		used, rest := 0.0, 0.0
		for i := range m.svc.Rows {
			s := &m.svc.Rows[i]
			if !s.HasUsage {
				continue
			}
			v := s.metrics()[k]
			used += v
			if col, ok := cols[s.Service]; ok {
				parts = append(parts, part{v, col, s.Service})
			} else {
				rest += v
			}
		}
		sort.SliceStable(parts, func(a, b int) bool { return parts[a].v > parts[b].v })
		legend = append(legend, parts...)
		if rest > 0 {
			parts = append(parts, part{rest, p.other, "other"})
			legend = append(legend, part{rest, p.other, "other"})
		}
		shares := make([]part, len(parts))
		for i, pt := range parts {
			shares[i] = part{pt.v / whole, pt.col, pt.name}
		}
		x += 2
		c.text(x, y, name, fg(p.dim))
		bx := x + 8
		bw := min(40, max(12, w/4))
		m.stack(c, bx, y, bw, shares)
		vx := bx + bw + 2
		n := c.text(vx, y, strings.TrimSpace(show(used)), fg(p.fg).strong())
		n += c.text(vx+n+1, y, of, fg(p.dim)) + 1
		lx := vx + max(n, 18) + 2
		for _, l := range legend {
			label := l.name + " " + strings.TrimSpace(show(l.v))
			if lx+runewidth.StringWidth(label)+2 > x+w {
				break
			}
			lx += c.text(lx, y, "■ ", fg(l.col))
			lx += c.text(lx, y, label, fg(p.faint)) + 2
		}
	}}
}

// stack draws parts of a whole as one thin bar, with edges to an eighth of a
// cell. The empty rest is a dotted track.
func (m *model) stack(c *canvas, x, y, w int, parts []part) {
	p := m.p
	ends := make([]int, len(parts))
	sum := 0.0
	for i, pt := range parts {
		sum += max(0, pt.v)
		ends[i] = int(math.Round(min(1, sum) * float64(w*8)))
	}
	at := func(e int) int {
		for i, end := range ends {
			if e < end {
				return i
			}
		}
		return -1
	}
	for i := 0; i < w; i++ {
		e := i * 8
		ch, st := '·', fg(p.track)
		if a := at(e); a >= 0 {
			k := min(8, ends[a]-e)
			ch, st = eighths[k], fg(parts[a].col)
			if k == 8 {
				// A whole cell is painted as background, so neighbouring cells
				// join up without the seams some fonts leave between blocks.
				ch, st = ' ', st.on(parts[a].col)
			} else if b := at(e + k); b >= 0 {
				st = st.on(parts[b].col)
			}
		}
		c.set(x+i, y, ch, st)
	}
}

// chart draws a metric's readings as columns, newest at the right, with its
// scale on the left and the time it covers underneath.
func (m *model) chart(c *canvas, r rect, vals []float64, k int, title string, col rgb) {
	p := m.p
	rows := r.h - 1 // the last line is the time axis
	if rows < 1 || r.w < 20 {
		return
	}
	const lw = 6
	ax, px, pw := r.x+lw, r.x+lw+1, r.w-lw-1
	var cols []float64 // newest first
	for j := 0; j < pw && j < len(vals); j++ {
		cols = append(cols, vals[len(vals)-1-j])
	}
	top := floors[k]
	for _, v := range cols {
		top = max(top, v*1.1)
	}
	if k == mMem {
		top = nice(top/(1<<20)) * (1 << 20)
	} else {
		top = nice(top)
	}
	for y := 0; y < rows; y++ {
		ch := '│'
		if y == 0 {
			ch = '┤'
		}
		c.set(ax, r.y+y, ch, fg(p.line))
	}
	c.right(ax, r.y, metricText(k, top)+" ", fg(p.faint))
	for j, v := range cols {
		x := px + pw - 1 - j
		n := int(math.Round(v / top * float64(rows*8)))
		if v > 0 {
			n = max(n, 1)
		}
		for y := 0; y < rows && n > y*8; y++ {
			if k == mMem && n > (y+1)*8 {
				// Memory barely moves, so it is a line, not a filled block.
				continue
			}
			// Higher cells are brighter, so the shape reads at a glance.
			cc := col.mix(p.bg, 0.45*(1-float64(y+1)/float64(rows)))
			c.set(x, r.y+rows-1-y, bars[min(8, n-y*8)], fg(cc))
		}
	}
	y := r.y + rows
	c.set(ax, y, '└', fg(p.line))
	for x := px; x < px+pw; x++ {
		c.set(x, y, '─', fg(p.line))
	}
	back := time.Duration(pw) * m.interval()
	c.text(px, y, " -"+span(back)+" ", fg(p.faint))
	label := " " + title + " "
	c.text(px+(pw-runewidth.StringWidth(label))/2, y, label, fg(col))
	c.right(px+pw-1, y, " now ", fg(p.faint))
}

// interval is how often the feed sends services.
func (m *model) interval() time.Duration {
	if m.hello.Interval > 0 {
		return time.Duration(m.hello.Interval * float64(time.Second))
	}
	return time.Second
}

func metricText(k int, v float64) string {
	switch k {
	case mCPU:
		return strings.TrimSpace(percentOr0(v))
	case mMem:
		return size(v)
	}
	return rate(v)
}

// nice rounds a scale's top up to 1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6 or 8 times
// a power of ten, so the labels read well.
func nice(v float64) float64 {
	if v <= 0 {
		return 1
	}
	e := math.Pow(10, math.Floor(math.Log10(v)))
	for _, f := range []float64{1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10} {
		if f*e >= v {
			return f * e
		}
	}
	return 10 * e
}
