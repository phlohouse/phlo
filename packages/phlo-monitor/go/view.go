package main

// The drawing follows rex-stack's agent monitor (internal/monitor/view.go,
// https://github.com/tornikegomareli/rex-stack, MIT licence, Copyright (c)
// 2026 Tornike Gomareli): the title with the most urgent state as a pill,
// the totals with dotted lines, stacked bars with a hatched high zone, a
// ranked list with thin bars and trends, the selected row with its chart, the
// events, and the keys. See NOTICE-rex-stack.txt.

import (
	"fmt"
	"math"
	"strings"
	"time"

	"github.com/mattn/go-runewidth"
)

var (
	bars    = []rune(" ▁▂▃▄▅▆▇█") // eighths of a cell, from the bottom
	eighths = []rune(" ▏▎▍▌▋▊▉█") // eighths of a cell, from the left
	dotBits = [2][4]int{{0x01, 0x02, 0x04, 0x40}, {0x08, 0x10, 0x20, 0x80}}
)

// rect is a part of the screen.
type rect struct{ x, y, w, h int }

func (r rect) inset() rect { return rect{r.x + 1, r.y + 1, r.w - 2, r.h - 2} }

// layout is where each part goes. A part with no height is not shown.
type layout struct {
	header, kpi, top, bottom, list, detail, events rect
	bar                                            int  // the height of the two bars
	wide                                           bool // the list and the selected row side by side
}

// plan lays the parts out from the top: the title, the totals, two bars, the
// list, the selected row, the events and the keys. A short screen drops the
// parts that matter least, and the list takes the rest. A wide one puts the
// selected row beside the list.
func plan(w, h int) layout {
	l := layout{bar: 1, wide: w >= 150}
	left := h - 2 - 1 - 1 - 7 // the title and its rule, the keys, a blank line, a list of five rows
	take := func(n int) int {
		if left >= n {
			left -= n
			return n
		}
		return 0
	}
	kpi := take(4)
	detail := 0
	if !l.wide {
		detail = take(12)
	}
	top := take(3 + l.bar)
	bottom := 0
	if top > 0 {
		bottom = take(3 + l.bar)
	}
	events := take(7)

	l.header = rect{0, 0, w, 2}
	y := 2
	if kpi > 0 {
		l.kpi = rect{0, y + 1, w, 3}
		y += kpi
	}
	if top > 0 {
		l.top = rect{0, y + 1, w, 2 + l.bar}
		y += top
	}
	if bottom > 0 {
		l.bottom = rect{0, y + 1, w, 2 + l.bar}
		y += bottom
	}
	body := h - 1 - detail - events - y - 1
	if l.wide {
		lw := w * 11 / 20
		l.list = rect{0, y + 1, lw, body}
		l.detail = rect{lw, y + 1, w - lw, body}
		y += 1 + body
	} else {
		l.list = rect{0, y + 1, w, body}
		y += 1 + body
		if detail > 0 {
			l.detail = rect{0, y, w, detail}
			y += detail
		}
	}
	if events > 0 {
		l.events = rect{0, y, w, events}
	}
	return l
}

func (m *model) listTop() int    { return m.lay.list.y + 1 }
func (m *model) listHeight() int { return max(1, m.lay.list.h-2) }

// pulse runs from 0 to 1 and back, once a period.
func (m *model) pulse(period time.Duration) float64 {
	t := float64(time.Since(m.started)%period) / float64(period)
	return 0.5 + 0.5*math.Sin(2*math.Pi*t)
}

// appear says how far a part has faded in on launch. Parts come in one after
// another, from the top.
func (m *model) appear(delay time.Duration) float64 {
	if m.introAt.IsZero() {
		return 1
	}
	t := max(0, min(1, float64(time.Since(m.introAt)-delay)/float64(350*time.Millisecond)))
	return 1 - (1-t)*(1-t)
}

func (m *model) draw() *canvas {
	if m.cv == nil || m.cv.w != m.w || m.cv.h != m.h {
		m.cv = newCanvas(m.w, m.h, m.p.bg)
	}
	c := m.cv
	c.clear()
	if m.w < 40 || m.h < 16 {
		c.text(1, 0, "phlo monitor needs a larger window", fg(m.p.dim))
		return c
	}
	if !m.ready() {
		c.text(2, 1, "reading the lakehouse…", fg(m.p.dim))
		return c
	}
	l := m.lay
	parts := []struct {
		r     rect
		delay time.Duration
		draw  func(*canvas, rect)
	}{
		{l.header, 0, m.drawHeader},
		{l.kpi, 80, m.drawKPI},
		{l.top, 160, func(c *canvas, r rect) { m.drawHero(c, r, 0) }},
		{l.bottom, 220, func(c *canvas, r rect) { m.drawHero(c, r, 1) }},
		{l.list, 280, m.drawList},
		{l.detail, 360, m.drawDetail},
		{l.events, 440, m.drawEvents},
		{rect{0, m.h - 1, m.w, 1}, 500, m.drawKeys},
	}
	for _, p := range parts {
		if p.r.h > 0 {
			p.draw(c, p.r)
			c.fadeRect(p.r, 1-m.appear(p.delay*time.Millisecond))
		}
	}
	m.drawToasts(c)
	switch {
	case m.ask != nil:
		m.drawConfirm(c)
	case m.page != nil:
		m.drawPage(c)
	case m.help:
		m.drawHelp(c)
	}
	return c
}

// recentFailures are the runs that failed in the last hour.
func (m *model) recentFailures() int {
	if m.rn == nil {
		return 0
	}
	n := 0
	for _, r := range m.rn.Runs {
		if t, ok := when(r.StartedAt); ok && r.Status == "failed" && time.Since(t) < time.Hour {
			n++
		}
	}
	return n
}

func (m *model) working() int {
	if m.rn == nil {
		return 0
	}
	n := 0
	for _, r := range m.rn.Runs {
		if r.Status == "running" {
			n++
		}
	}
	return n
}

func (m *model) stale() int {
	if m.lake == nil {
		return 0
	}
	n := 0
	for _, a := range m.lake.Assets {
		if a.Fresh == "stale" {
			n++
		}
	}
	return n
}

// status is the state the title shows at the right, most urgent first.
func (m *model) status() (mark, text string, col rgb, pulse bool) {
	p := m.p
	if m.ended != "" {
		return "▲", "FEED STOPPED", p.red, false
	}
	if m.svc != nil && !m.svc.Available && m.svc.Note != "" {
		return "▲", "RUNTIME NOT ANSWERING", p.red, true
	}
	down := 0
	if m.svc != nil {
		for _, s := range m.svc.Rows {
			if s.trouble() {
				down++
			}
		}
	}
	switch failed, stale, working := m.recentFailures(), m.stale(), m.working(); {
	case down > 0:
		return "▲", fmt.Sprintf("%d %s DOWN", down, plural(down, "SERVICE", "SERVICES")), p.red, true
	case failed > 0:
		return "▲", fmt.Sprintf("%d %s FAILED IN 1H", failed, plural(failed, "RUN", "RUNS")), p.red, false
	case stale > 0:
		return "▲", fmt.Sprintf("%d STALE", stale), p.yellow, false
	case working > 0:
		return "●", fmt.Sprintf("%d WORKING", working), p.green, true
	}
	return "●", "ALL GOOD", p.dim, false
}

// counts are what each view lists, for the title.
func (m *model) counts() [nViews]string {
	var out [nViews]string
	for i := range out {
		out[i] = "·"
	}
	if m.svc != nil && m.svc.Available {
		out[servicesView] = fmt.Sprint(len(m.svc.Rows))
	}
	if m.lake != nil && m.lake.Error == "" {
		out[assetsView] = fmt.Sprint(len(m.lake.Assets))
		out[pipelinesView] = fmt.Sprint(len(m.lake.Pipelines))
	}
	if m.rn != nil && m.rn.Available {
		out[runsView] = fmt.Sprint(len(m.rn.Runs))
	}
	return out
}

func (m *model) drawHeader(c *canvas, r rect) {
	p := m.p
	mark, text, col, pulse := m.status()
	pill := runewidth.StringWidth(text) + 5
	px := r.w - 1 - pill
	x := 1 + c.text(1, r.y, strings.ToUpper(viewNames[m.view]), fg(p.fg).strong())
	x += c.text(x, r.y, " / ", fg(p.faint))
	sub := m.hello.Project
	if m.hello.Env != "" {
		sub += " · " + m.hello.Env
	}
	x += c.text(x, r.y, sub, fg(p.blue.mix(p.bg, 0.25)), px-x-1)

	// The views, by name and count; the open one lit. A click switches.
	counts := m.counts()
	tabs := 0
	for i, name := range viewNames {
		tabs += runewidth.StringWidth(fmt.Sprintf("%d %s %s", i+1, name, counts[i])) + 3
	}
	tx := px - 2 - tabs
	if tx > x+2 {
		for i, name := range viewNames {
			start := tx
			open := view(i) == m.view
			tx += c.text(tx, r.y, fmt.Sprintf("%d ", i+1), fg(p.faint))
			nameSt := fg(p.dim)
			if open {
				nameSt = fg(p.accent).strong()
			}
			tx += c.text(tx, r.y, name, nameSt)
			tx += c.text(tx, r.y, " "+counts[i], fg(p.faint)) + 3
			m.tabX[i] = [2]int{start, tx - 3}
		}
	} else {
		m.tabX = [nViews][2]int{}
	}

	bg := p.bg.mix(col, 0.14)
	dot := col
	if pulse {
		dot = bg.mix(col, 0.35+0.65*m.pulse(1600*time.Millisecond))
	}
	c.fill(px, r.y, pill, 1, bg)
	c.text(px+1, r.y, mark, style{fg: dot, bg: bg, hasBg: true})
	c.text(px+3, r.y, text, style{fg: col, bg: bg, hasBg: true, bold: true})
	for x := 0; x < r.w; x++ {
		c.set(x, r.y+1, '─', fg(p.line))
	}
}

var kpiNames = [nTiles]string{"CPU", "MEMORY", "NETWORK", "DISK", "RUNS · 24H"}

// drawKPI writes the services' totals in columns, a name, the number and a
// dotted line of the last minutes, then the runs of the last day. The column
// the services sort by is lit.
func (m *model) drawKPI(c *canvas, r rect) {
	p := m.p
	t := m.totals()
	hist := m.hist["t"]
	for i := 0; i < nTiles; i++ {
		x0, x1 := r.x+i*r.w/nTiles, r.x+(i+1)*r.w/nTiles
		if i > 0 {
			for y := r.y; y < r.y+r.h; y++ {
				c.set(x0, y, '│', fg(p.line))
			}
		}
		label := fg(p.metric[i].mix(p.bg, 0.45))
		if m.view == servicesView && i == m.sortBy[servicesView] {
			label = fg(p.metric[i]).strong()
		}
		c.text(x0+2, r.y, kpiNames[i], label)
		if i == runsTile {
			m.drawRunsTile(c, x0+2, r.y+1, x1-x0-4)
			continue
		}
		if m.svc == nil || !m.svc.Available {
			c.text(x0+2, r.y+1, "·", fg(p.faint))
			continue
		}
		num, unit := figure(i, t[i])
		if i == mCPU && m.svc.CPUs > 0 {
			unit = fmt.Sprintf("%% of %d cores", m.svc.CPUs)
			num = fmt.Sprintf("%.0f", t[i]/float64(m.svc.CPUs))
		}
		x := x0 + 2 + c.text(x0+2, r.y+1, num, fg(p.fg).strong())
		c.text(x+1, r.y+1, strings.TrimSpace(unit), fg(p.metric[i].mix(p.bg, 0.35)), x1-x-2)
		if hist != nil {
			m.trend(c, x0+2, r.y+2, x1-x0-4, hist[i], i, p.metric[i].mix(p.bg, 0.2))
		}
	}
}

// drawRunsTile writes how many runs work now and failed today, and a strip
// of the latest runs, oldest at the left.
func (m *model) drawRunsTile(c *canvas, x, y, w int) {
	p := m.p
	if m.rn == nil || !m.rn.Available {
		c.text(x, y, "·", fg(p.faint))
		return
	}
	failed := 0
	for _, r := range m.rn.Runs {
		if r.Status == "failed" {
			failed++
		}
	}
	nx := x + c.text(x, y, fmt.Sprint(m.working()), fg(p.fg).strong())
	nx += c.text(nx+1, y, "working", fg(p.dim)) + 1
	if failed > 0 {
		nx += c.text(nx+2, y, fmt.Sprint(failed), fg(p.red).strong()) + 2
		c.text(nx+1, y, "failed", fg(p.dim), x+w-nx-1)
	}
	n := min(len(m.rn.Runs), w)
	for i := 0; i < n; i++ {
		r := m.rn.Runs[n-1-i]
		ch, col := '▪', p.green
		switch r.Status {
		case "failed":
			ch, col = '✕', p.red
		case "running":
			col = p.bg.mix(p.blue, 0.45+0.55*m.pulse(1600*time.Millisecond))
		}
		c.set(x+i, y+1, ch, fg(col))
	}
}

// part is one piece of a stacked bar.
type part struct {
	v    float64
	col  rgb
	name string
}

// hero is one of the two bars under the totals.
type hero struct {
	title, value, unit string
	parts              []part // shares of the whole, from 0 to 1, in order
	legend             []part // what the legend names, with its own numbers
	high               float64
	used               float64
	empty              string // said instead of a bar when there is nothing to show
}

// colorOf is a service's color: the ramp in the list's order, so the busiest
// services stand out. The rest share a gray.
func (m *model) colorOf(name string) rgb {
	if i, ok := m.rank[name]; ok && i < legendParts {
		return m.p.ramp[i]
	}
	return m.p.fg.mix(m.p.bg, 0.55)
}

func (m *model) drawHero(c *canvas, r rect, which int) {
	h := m.heroes()[which]
	p := m.p
	c.text(1, r.y, h.title, fg(p.faint))
	ux := r.w - 1 - runewidth.StringWidth(h.unit)
	c.text(ux, r.y, h.unit, fg(p.dim))
	c.right(ux, r.y, h.value, fg(p.fg).strong())
	if h.empty != "" {
		c.text(1, r.y+1, h.empty, fg(p.faint), r.w-2)
		return
	}
	m.stack(c, 1, r.y+1, r.w-2, r.h-2, h.parts, h.high)
	y := r.y + r.h - 1
	x := 1
	for _, l := range h.legend {
		need := runewidth.StringWidth(l.name) + 4
		if x+need > r.w-16 {
			break
		}
		x += c.text(x, y, "■ ", fg(l.col))
		x += c.text(x, y, l.name, fg(p.faint)) + 2
	}
	if h.high <= 0 {
		return
	}
	mark := fg(p.faint)
	if h.used >= h.high {
		mark = fg(p.yellow)
	}
	hx := 1 + int(math.Round(h.high*float64(r.w-2)))
	if label := fmt.Sprintf("high %.0f%% ", h.high*100); hx-runewidth.StringWidth(label) > x {
		c.right(hx, y, label, mark)
	}
	c.set(hx, y, '▲', mark)
}

// heroes are the two bars of the open view.
func (m *model) heroes() [2]hero {
	// The machine's CPU and memory stay in view whatever the list shows, so a
	// run's load or a service gone heavy is seen from every view.
	return [2]hero{m.cpuHero(), m.memoryHero()}
}

// servicesInOrder are the running services in the list's order, so the bars
// and the list agree.
func (m *model) servicesInOrder() []string {
	if m.svc == nil {
		return nil
	}
	names := make([]string, 0, len(m.rank))
	for name := range m.rank {
		names = append(names, name)
	}
	sortBy(names, func(a, b string) bool { return m.rank[a] < m.rank[b] })
	return names
}

// topFour keeps the list's top four services, the only ones with a color,
// and folds the rest into one gray "other", so the bar, its legend and the
// list agree on every color.
func (m *model) topFour(parts []part) []part {
	var out []part
	rest := 0.0
	for i, pt := range parts {
		if i < legendParts {
			out = append(out, pt)
		} else {
			rest += pt.v
		}
	}
	if rest > 0 {
		out = append(out, part{rest, m.p.other, "other"})
	}
	return out
}

const legendParts = 4

func (m *model) legendOf(parts []part, show func(float64) string) []part {
	out := make([]part, len(parts))
	for i, pt := range parts {
		out[i] = part{pt.v, pt.col, pt.name + " " + show(pt.v)}
	}
	return out
}

func (m *model) cpuHero() hero {
	h := hero{title: "CPU · BY SERVICE", high: 0.85}
	if m.svc == nil || !m.svc.Available {
		h.empty = "The container runtime is not answering."
		if m.svc != nil && m.svc.Note != "" {
			h.empty = m.svc.Note
		} else if m.hello.ServicesNote != "" {
			h.empty = m.hello.ServicesNote
		}
		return h
	}
	if m.svc.CPUs == 0 {
		h.empty = "The container runtime does not say how many cores it has."
		return h
	}
	whole := 100 * float64(m.svc.CPUs)
	var shares []part
	for _, name := range m.servicesInOrder() {
		if v := m.svcV[name]; v != nil {
			shares = append(shares, part{v[mCPU] / whole, m.colorOf(name), name})
		}
	}
	used := m.cpuV / whole
	shares = m.topFour(shares)
	h.parts, h.used = shares, used
	h.value, h.unit = fmt.Sprintf("%.0f%%", used*100), fmt.Sprintf(" of %d cores", m.svc.CPUs)
	h.legend = m.legendOf(shares, func(v float64) string { return fmt.Sprintf("%.0f%%", v*100) })
	return h
}

func (m *model) memoryHero() hero {
	h := hero{title: "MEMORY · BY SERVICE", high: 0.9}
	if m.svc == nil || !m.svc.Available || m.svc.Memory <= 0 {
		h.empty = "The container runtime does not say how much memory it has."
		if m.svc == nil || !m.svc.Available {
			h.empty = "The container runtime is not answering."
		}
		return h
	}
	var shares []part
	used := 0.0
	for _, name := range m.servicesInOrder() {
		if v := m.svcV[name]; v != nil {
			shares = append(shares, part{v[mMem] / m.svc.Memory, m.colorOf(name), name})
			used += v[mMem]
		}
	}
	shares = m.topFour(shares)
	h.parts, h.used = shares, used/m.svc.Memory
	h.value, h.unit = size(used), " of "+size(m.svc.Memory)
	h.legend = m.legendOf(shares, func(v float64) string { return size(v * m.svc.Memory) })
	return h
}

func (m *model) lakeEmpty() string {
	if m.lake == nil {
		if m.hello.APINote != "" {
			return m.hello.APINote
		}
		return "reading phlo-api…"
	}
	return m.lake.Error
}

func (r *run) took(now time.Time) (time.Duration, bool) {
	start, ok := when(r.StartedAt)
	if !ok {
		return 0, false
	}
	end, ok := when(r.EndedAt)
	if !ok || r.Status == "running" {
		end = now
	}
	return end.Sub(start), true
}

// stack draws parts of a whole as one bar, with edges to an eighth of a cell,
// so the bar grows smoothly. The empty rest is a dotted track, hatched where
// use is high.
func (m *model) stack(c *canvas, x, y, w, h int, parts []part, high float64) {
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
	hi := w
	if high > 0 {
		hi = int(math.Round(high * float64(w)))
	}
	for i := 0; i < w; i++ {
		e := i * 8
		ch, st := '·', fg(p.track)
		if i >= hi {
			ch, st = '╱', fg(p.red.mix(p.bg, 0.6))
		}
		if a := at(e); a >= 0 {
			k := min(8, ends[a]-e)
			ch, st = eighths[k], fg(parts[a].col)
			if k == 8 {
				// A whole cell is painted as background, so neighbouring
				// cells join up without the seams some fonts leave between
				// full blocks.
				ch, st = ' ', st.on(parts[a].col)
			} else if b := at(e + k); b >= 0 {
				st = st.on(parts[b].col)
			}
		}
		for j := 0; j < h; j++ {
			c.set(x+i, y+j, ch, st)
		}
	}
}

// cols are the services list's columns from the right: the change over half
// a minute, a dotted line of the last minutes, the number, and a bar of the
// row's share.
type cols struct{ delta, trend, bar bool }

const (
	deltaW = 7
	trendW = 12
	valueW = 7
	barW   = 12
)

func listCols(w int) cols { return cols{delta: w >= 60, trend: w >= 70, bar: w >= 48} }

func (c cols) width() int {
	w := valueW + 1
	if c.delta {
		w += deltaW + 1
	}
	if c.trend {
		w += trendW + 1
	}
	if c.bar {
		w += barW + 1
	}
	return w
}

func (m *model) listTitle() string {
	by := sortNames[m.view][m.sortBy[m.view]]
	switch m.view {
	case servicesView:
		return "SERVICES BY " + strings.ToUpper(by)
	case runsView:
		return "RUNS · NEWEST FIRST"
	}
	return strings.ToUpper(viewNames[m.view]) + " BY " + strings.ToUpper(by)
}

// emptyList says why the open view has no rows, and what to do.
func (m *model) emptyList() (string, string) {
	if m.filter != "" {
		return "Nothing matches “" + m.filter + "”.", "Esc clears the filter."
	}
	switch m.view {
	case servicesView:
		if m.svc == nil {
			if m.hello.ServicesNote != "" {
				return m.hello.ServicesNote, ""
			}
			return "Reading the container runtime…", ""
		}
		if !m.svc.Available {
			return m.svc.Note, ""
		}
		return "No services run for this project.", "Start them with `phlo services start`."
	case assetsView, pipelinesView:
		if e := m.lakeEmpty(); e != "" {
			return e, ""
		}
		if m.view == assetsView {
			return "No assets yet.", "Add one with `phlo workflow create`."
		}
		return "No pipelines.", ""
	}
	if m.rn == nil {
		return "Reading the run journal…", ""
	}
	if !m.rn.Available {
		return m.rn.Note, ""
	}
	return "No runs in the last day.", "Runs show here as soon as something is materialized."
}

func (m *model) drawList(c *canvas, r rect) {
	p := m.p
	note := fmt.Sprintf("%d", len(m.rows))
	if m.filter != "" {
		note = "“" + m.filter + "” · " + note
	}
	titleCol := p.metric[runsTile]
	if m.view == servicesView && m.sortBy[servicesView] < nMetrics {
		titleCol = p.metric[m.sortBy[servicesView]]
	}
	c.box(r.x, r.y, r.w, r.h, fg(p.line), m.listTitle(), fg(titleCol), note, fg(p.faint))
	in := r.inset()
	if len(m.rows) == 0 {
		msg, sub := m.emptyList()
		c.text(in.x+2, in.y+1, msg, fg(p.dim), in.w-3)
		c.text(in.x+2, in.y+2, sub, fg(p.faint), in.w-3)
		return
	}
	// The cursor's highlight glides to its row.
	if sy := int(math.Round(m.selY - m.topY)); sy >= 0 && sy < in.h {
		c.fill(in.x, in.y+sy, in.w, 1, p.sel)
		c.set(in.x, in.y+sy, '▌', fg(p.accent))
	}
	total := 0.0
	if m.view == servicesView && m.sortBy[servicesView] < nMetrics {
		total = m.totals()[m.sortBy[servicesView]]
	}
	now := time.Now()
	for i, row := range m.rows {
		ly, ok := m.line(row)
		if !ok || ly < 0 || ly >= in.h {
			continue
		}
		lr := rect{in.x, in.y + ly, in.w, 1}
		switch m.view {
		case servicesView:
			m.drawService(c, lr, row, i == m.cursor, total)
		case assetsView:
			m.drawAsset(c, lr, row.ast, i == m.cursor, now)
		case pipelinesView:
			m.drawPipeline(c, lr, row.pipe, i == m.cursor, now)
		case runsView:
			m.drawRun(c, lr, row.run, i == m.cursor, now)
		}
		if s := m.shown[m.rowKey(row)]; s != nil {
			if alpha := float64(time.Since(s.born)) / float64(300*time.Millisecond); alpha < 1 {
				c.fadeRect(lr, 1-max(0, alpha))
			}
		}
	}
}

// statusColor is how a service's state reads.
func (m *model) statusColor(s *service) rgb {
	switch s.Status {
	case "down":
		return m.p.red
	case "unhealthy", "starting":
		return m.p.yellow
	case "done":
		return m.p.faint
	}
	return m.p.dim
}

// drawService draws one service. total is what all services use of the
// metric the list sorts by; the bar is the row's share of it.
func (m *model) drawService(c *canvas, r rect, row row, selected bool, total float64) {
	p := m.p
	s := row.svc
	k := m.sortBy[servicesView]
	byName := k >= nMetrics
	if byName {
		k = mCPU
	}
	v := s.metrics()
	if sh := m.shown[m.rowKey(row)]; sh != nil {
		v = sh.v
	}
	cl := listCols(r.w)
	room := r.x + r.w - cl.width() - 1
	col := m.colorOf(s.Service)
	if selected {
		col = col.mix(p.fg, 0.3)
	}
	y := r.y
	sq := col
	name := fg(p.fg).strong()
	switch s.Status {
	case "starting", "unhealthy":
		sq = p.bg.mix(p.yellow, 0.4+0.6*m.pulse(700*time.Millisecond))
	case "down":
		sq = p.red
	case "done":
		sq, name = p.line, fg(p.faint)
	}
	c.set(r.x+2, y, '■', fg(sq))
	x := r.x + 4 + c.text(r.x+4, y, s.Service, name, room-r.x-4)
	if s.Status != "up" {
		x += 1 + c.text(x+1, y, s.Status, fg(m.statusColor(s)), room-x-1)
	}
	if len(s.Ports) > 0 && x < room-3 {
		c.text(x+2, y, strings.Join(s.Ports, " "), fg(p.cyan.mix(p.bg, 0.3)), room-x-2)
	}
	if s.State != "running" {
		return
	}

	// The columns, from the right.
	x = r.x + r.w - 1
	series := m.hist["s"+s.Service]
	if cl.delta {
		if d, ok := m.delta(series, k); ok {
			mark, dc := "▲ +", p.yellow
			if d < 0 {
				mark, dc = "▼ −", p.green
			}
			c.right(x+1, y, mark+change(k, math.Abs(d)), fg(dc.mix(p.bg, 0.15)))
		}
		x -= deltaW + 1
	}
	if cl.trend {
		if series != nil {
			m.trend(c, x-trendW+1, y, trendW, series[k], k, col.mix(p.bg, 0.25))
		}
		x -= trendW + 1
	}
	text, tc := amount(k, v[k]), m.hot(k, v[k])
	if text == "·" {
		tc = p.line
	}
	c.right(x+1, y, text, fg(tc))
	x -= valueW + 1
	if cl.bar && !byName {
		share := 0.0
		if total > 0 {
			share = min(1, v[k]/total)
		}
		m.thin(c, x-barW+1, y, barW, share, col)
	}
}

var freshColor = func(p palette, f string) rgb {
	switch f {
	case "fresh":
		return p.green
	case "stale":
		return p.yellow
	}
	return p.other
}

func (m *model) drawAsset(c *canvas, r rect, a *asset, selected bool, now time.Time) {
	p := m.p
	y := r.y
	col := freshColor(p, a.Fresh)
	if a.Fresh == "stale" {
		col = p.bg.mix(p.yellow, 0.55+0.45*m.pulse(1600*time.Millisecond))
	}
	right := 34
	room := r.x + r.w - right - 2
	c.set(r.x+2, y, '■', fg(col))
	x := r.x + 4 + c.text(r.x+4, y, a.ID, fg(p.fg).strong(), room-r.x-4)
	meta := strings.Trim(strings.Join([]string{a.Group, a.Layer, a.Kind}, " · "), " ·")
	meta = strings.ReplaceAll(meta, " ·  · ", " · ")
	if x < room-3 && meta != "" {
		c.text(x+2, y, meta, fg(p.faint), room-x-2)
	}
	x = r.x + r.w - 2
	word := a.Fresh
	if word == "" {
		word = "unknown"
	}
	x -= c.right(x, y, word, fg(freshColor(p, a.Fresh))) + 2
	x -= c.right(x, y, ago(a.WrittenAt, now), fg(p.dim)) + 2
	rows := "·"
	if a.Rows != nil {
		rows = count(*a.Rows)
	}
	c.right(x, y, rows, fg(p.fg))
}

// runColor is how an orchestrator's run status reads.
func (m *model) runColor(status string) rgb {
	switch status {
	case "SUCCESS", "ok":
		return m.p.green
	case "FAILURE", "failed":
		return m.p.red
	case "STARTED", "STARTING", "running":
		return m.p.blue
	case "QUEUED", "CANCELING", "CANCELED", "cancelled":
		return m.p.yellow
	}
	return m.p.faint
}

func (m *model) drawPipeline(c *canvas, r rect, pl *pipeline, selected bool, now time.Time) {
	p := m.p
	y := r.y
	strip := 14
	right := strip + 26
	room := r.x + r.w - right - 2
	col := p.line
	if len(pl.Runs) > 0 {
		col = m.runColor(pl.Runs[0].Status)
	}
	c.set(r.x+2, y, '■', fg(col))
	x := r.x + 4 + c.text(r.x+4, y, pl.Name, fg(p.fg).strong(), room-r.x-4)
	sched := ""
	for _, s := range pl.Schedules {
		if s.Status == "RUNNING" {
			sched = "scheduled"
		} else if sched == "" {
			sched = "paused"
		}
	}
	if sched != "" && x < room-3 {
		sc := p.green.mix(p.bg, 0.2)
		if sched == "paused" {
			sc = p.yellow.mix(p.bg, 0.2)
		}
		x += 2 + c.text(x+2, y, sched, fg(sc), room-x-2)
	}
	if x < room-3 {
		c.text(x+2, y, fmt.Sprintf("%d %s", len(pl.Assets), plural(len(pl.Assets), "asset", "assets")), fg(p.faint), room-x-2)
	}
	// The latest runs, oldest at the left, then the last one.
	x = r.x + r.w - 2
	n := min(len(pl.Runs), strip)
	for i := 0; i < n; i++ {
		run := pl.Runs[n-1-i]
		ch := '▪'
		if run.Status == "FAILURE" {
			ch = '✕'
		}
		c.set(x-strip+1+i, y, ch, fg(m.runColor(run.Status)))
	}
	x -= strip + 2
	if len(pl.Runs) > 0 {
		last := pl.Runs[0]
		x -= c.right(x, y, ago(last.Created, now), fg(p.dim)) + 1
		c.right(x, y, statusWord(last.Status), fg(m.runColor(last.Status)))
	} else {
		c.right(x, y, "never ran", fg(p.faint))
	}
}

func (m *model) drawRun(c *canvas, r rect, rn *run, selected bool, now time.Time) {
	p := m.p
	y := r.y
	col := m.runColor(rn.Status)
	if rn.Status == "running" {
		col = p.bg.mix(p.blue, 0.45+0.55*m.pulse(1600*time.Millisecond))
	}
	right := 44
	room := r.x + r.w - right - 2
	c.set(r.x+2, y, '■', fg(col))
	x := r.x + 4 + c.text(r.x+4, y, short(rn.RunID), fg(p.faint))
	what := strings.Join(rn.Assets, ", ")
	if what == "" {
		what = "·"
	}
	x += 2 + c.text(x+2, y, what, fg(p.fg).strong(), room-x-2)
	if rn.Partition != "" && x < room-3 {
		c.text(x+2, y, rn.Partition, fg(p.faint), room-x-2)
	}
	x = r.x + r.w - 2
	if t, ok := when(rn.StartedAt); ok {
		x -= c.right(x, y, t.Local().Format("15:04:05"), fg(p.faint)) + 2
	}
	if d, ok := rn.took(now); ok {
		x -= c.right(x, y, span(d), fg(p.dim)) + 2
	}
	switch rn.Status {
	case "running":
		doing := "working"
		if rn.Doing != "" {
			doing = rn.Doing
		}
		if rn.Usual != "" {
			doing += " · " + rn.Usual
		}
		dc := p.blue
		if rn.Slow || rn.Doing == "cancelling" {
			dc = p.yellow
		}
		c.right(x, y, doing, fg(dc))
	case "failed":
		c.right(x, y, "failed", fg(p.red).strong())
	case "cancelled":
		c.right(x, y, "cancelled", fg(p.yellow))
	default:
		c.right(x, y, "ok", fg(p.green))
	}
}

// thin draws a thin bar on a track, to half a cell.
func (m *model) thin(c *canvas, x, y, w int, share float64, col rgb) {
	n := int(math.Round(share * float64(w*2)))
	for i := 0; i < w; i++ {
		switch {
		case n >= (i+1)*2:
			c.set(x+i, y, '━', fg(col))
		case n == i*2+1:
			c.set(x+i, y, '╸', fg(col))
		default:
			c.set(x+i, y, '─', fg(m.p.track))
		}
	}
}

// trend draws the newest readings as a dotted line in braille, two readings
// a cell. Memory moves little, so its line spans its own range; other lines
// start at zero.
func (m *model) trend(c *canvas, x, y, w int, vals []float64, k int, col rgb) {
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
	base, span := 0.0, max(hi, floors[k])
	if k == mMem {
		span = max(hi-lo, hi/20, 1)
		base = hi - span
	}
	cells := make([]int, w)
	for j, v := range pts {
		dot := w*2 - 1 - j
		level := int(math.Round(max(0, min(1, (v-base)/span)) * 3))
		cells[dot/2] |= dotBits[dot%2][3-level]
	}
	for i, b := range cells {
		if b != 0 {
			c.set(x+i, y, rune(0x2800+b), fg(col))
		}
	}
}

func mean(v []float64) float64 {
	s := 0.0
	for _, x := range v {
		s += x
	}
	return s / float64(max(1, len(v)))
}

// floors are the smallest tops of a scale, so that noise stays small.
var floors = [nMetrics]float64{10, 64 << 20, 32 << 10, 32 << 10}

// deltaMin is the smallest change worth showing.
var deltaMin = [nMetrics]float64{3, 16 << 20, 8 << 10, 8 << 10}

// delta is how much a metric changed over the last half minute, comparing
// the mean of the newest readings with those then.
func (m *model) delta(h *history, k int) (float64, bool) {
	per := max(1, int(math.Round(float64(30*time.Second)/float64(m.interval()))))
	if h == nil || len(h[k]) < per+2 {
		return 0, false
	}
	v := h[k]
	d := mean(v[len(v)-2:]) - mean(v[len(v)-per-2:len(v)-per])
	return d, math.Abs(d) >= deltaMin[k]
}

// change writes a change short enough for its column.
func change(k int, d float64) string {
	if k == mCPU && d >= 10 {
		return fmt.Sprintf("%.0f%%", d)
	}
	return amount(k, d)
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

// hotAt are the levels where a number turns amber, then red: CPU in shares
// of one core, memory in bytes.
var hotAt = [nMetrics][2]float64{{100, 300}, {2 << 30, 8 << 30}}

func (m *model) hot(k int, v float64) rgb {
	switch t := hotAt[k]; {
	case t[1] > 0 && v >= t[1]:
		return m.p.red
	case t[0] > 0 && v >= t[0]:
		return m.p.yellow
	}
	return m.p.fg
}
