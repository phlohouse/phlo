package main

// The drawing keeps a few things from rex-stack's agent monitor
// (https://github.com/tornikegomareli/rex-stack, MIT licence, Copyright (c)
// 2026 Tornike Gomareli): the cell canvas, the palette drawn from the
// terminal's own colors, and thin one-row bars. See NOTICE-rex-stack.txt.

import (
	"fmt"
	"strings"
	"time"

	"github.com/mattn/go-runewidth"
)

var bars = []rune(" ▁▂▃▄▅▆▇█") // eighths of a cell, from the bottom

// rect is a part of the screen.
type rect struct{ x, y, w, h int }

// layout is where each part goes. A part with no height is not shown.
type layout struct {
	header, tabs, body, panel rect
	footer                    int
	side                      bool // the panel is beside the list, not under it
}

// plan lays the screen out: the title, the tabs, the body, the selected
// item's panel (on list tabs) and the key line.
func plan(w, h int, t tab) layout {
	l := layout{header: rect{0, 0, w, 1}, tabs: rect{0, 1, w, 1}, footer: h - 1}
	top := 3
	bodyH := h - top - 1
	l.body = rect{0, top, w, bodyH}
	if t == overviewTab {
		return l
	}
	switch {
	case w >= 150 && bodyH >= 8:
		lw := w * 11 / 20
		l.side = true
		l.body = rect{0, top, lw, bodyH}
		l.panel = rect{lw + 1, top, w - lw - 1, bodyH}
	case bodyH >= 22:
		ph := min(14, bodyH*2/5)
		l.body = rect{0, top, w, bodyH - ph}
		l.panel = rect{0, top + bodyH - ph, w, ph}
	}
	return l
}

func (m *model) spin() string {
	frames := []rune("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏")
	return string(frames[int(time.Since(m.started)/(100*time.Millisecond))%len(frames)])
}

func (m *model) draw() *canvas {
	if m.cv == nil || m.cv.w != m.w || m.cv.h != m.h {
		m.cv = newCanvas(m.w, m.h, m.p.bg)
	}
	c := m.cv
	c.clear()
	if m.w < 60 || m.h < 12 {
		c.text(1, 0, "phlo monitor needs a window of at least 60×12", fg(m.p.dim))
		return c
	}
	m.drawHeader(c)
	m.drawTabs(c)
	if !m.ready() {
		c.text(2, 4, m.spin()+" reading the lakehouse…", fg(m.p.dim))
		m.drawFooter(c)
		return c
	}
	if m.page != nil {
		m.drawPage(c)
		m.drawFooter(c)
		return c
	}
	m.drawBody(c)
	if m.lay.panel.h > 0 {
		m.drawPanel(c, m.lay.panel)
	}
	m.drawFooter(c)
	if m.ask != nil {
		m.drawConfirm(c)
	}
	if m.help {
		m.drawHelp(c)
	}
	return c
}

// status is the whole lakehouse in a few words, for the title line.
func (m *model) status() []piece {
	p := m.p
	var out []piece
	add := func(text string, col rgb) {
		if len(out) > 0 {
			out = append(out, piece{"   ", fg(p.faint)})
		}
		out = append(out, piece{text, fg(col).strong()})
	}
	if m.ended != "" {
		add("✗ feed stopped", p.red)
	}
	down, unhealthy := 0, 0
	if m.svc != nil {
		for i := range m.svc.Rows {
			switch m.svc.Rows[i].Status {
			case "down":
				down++
			case "unhealthy":
				unhealthy++
			}
		}
	}
	failing, stale := 0, 0
	for _, t := range m.troubles() {
		switch {
		case t.it.run != nil:
			failing++
		case t.it.ast != nil:
			stale++
		}
	}
	if down > 0 {
		add(fmt.Sprintf("✗ %d %s down", down, plural(down, "service", "services")), p.red)
	}
	if unhealthy > 0 {
		add(fmt.Sprintf("▲ %d unhealthy", unhealthy), p.yellow)
	}
	if failing > 0 {
		add(fmt.Sprintf("✗ %d failing", failing), p.red)
	}
	if stale > 0 {
		add(fmt.Sprintf("▲ %d stale", stale), p.yellow)
	}
	if n := len(m.running()); n > 0 {
		add(fmt.Sprintf("%s %d running", m.spin(), n), p.accent)
	}
	for _, u := range m.unread() {
		add("▲ "+u.what+" not readable", p.yellow)
	}
	if len(out) == 0 && m.ready() {
		add("✓ all good", p.green)
	}
	return out
}

func (m *model) drawHeader(c *canvas) {
	p := m.p
	x := 1
	x += c.text(x, 0, "phlo", fg(p.accent).strong())
	x += c.text(x, 0, " monitor", fg(p.dim))
	if m.hello.Project != "" {
		x += c.text(x, 0, "  "+m.hello.Project, fg(p.fg).strong())
		if m.hello.Env != "" {
			x += c.text(x, 0, " · "+m.hello.Env, fg(p.dim))
		}
	}
	clock := time.Now().Format("15:04:05")
	end := m.w - 1 - runewidth.StringWidth(clock)
	c.text(end, 0, clock, fg(p.faint))
	st := m.status()
	w := 0
	for _, s := range st {
		w += runewidth.StringWidth(s.text)
	}
	sx := max(x+2, end-3-w)
	for _, s := range st {
		sx += c.text(sx, 0, s.text, s.st, max(0, end-2-sx))
	}
}

// counts are what each tab's name shows after it.
func (m *model) counts() [nTabs]string {
	var n [nTabs]string
	if m.rn != nil && m.rn.Available {
		n[runsTab] = fmt.Sprint(len(m.rn.Runs))
	}
	if m.lake != nil && m.lake.Error == "" {
		n[assetsTab] = fmt.Sprint(len(m.lake.Assets))
		n[pipelinesTab] = fmt.Sprint(len(m.lake.Pipelines))
	}
	if m.svc != nil && m.svc.Available {
		n[servicesTab] = fmt.Sprint(len(m.svc.Rows))
	}
	return n
}

func (m *model) drawTabs(c *canvas) {
	p := m.p
	y := m.lay.tabs.y
	x := 1
	counts := m.counts()
	for i := tab(0); i < nTabs; i++ {
		label := fmt.Sprintf(" %d %s ", i+1, tabNames[i])
		if counts[i] != "" {
			label = fmt.Sprintf(" %d %s %s ", i+1, tabNames[i], counts[i])
		}
		start := x
		if i == m.tab {
			st := style{fg: p.bg, bg: p.accent, hasBg: true, bold: true}
			x += c.text(x, y, label, st)
		} else {
			x += c.text(x, y, fmt.Sprintf(" %d ", i+1), fg(p.faint))
			x += c.text(x, y, tabNames[i], fg(p.fg))
			if counts[i] != "" {
				x += c.text(x, y, " "+counts[i], fg(p.dim))
			}
			x += c.text(x, y, " ", fg(p.dim))
		}
		m.tabX[i] = [2]int{start, x}
		x++
	}
	for i := 0; i < m.w; i++ {
		c.set(i, y+1, '─', fg(p.line))
	}
}

func (m *model) drawBody(c *canvas) {
	p := m.p
	b := m.lay.body
	if len(m.lines) == 0 {
		title, hint := m.empty()
		c.text(b.x+2, b.y+1, title, fg(p.fg))
		c.text(b.x+2, b.y+2, hint, fg(p.dim), b.w-4)
		return
	}
	for i := 0; i < b.h && m.top+i < len(m.lines); i++ {
		l := m.lines[m.top+i]
		sel := m.top+i == m.cursor && l.it != nil
		y := b.y + i
		if sel {
			c.tint(b.x, y, b.w, p.sel)
			c.set(b.x, y, '▌', fg(p.accent).on(p.sel))
		}
		if l.draw != nil {
			l.draw(c, b.x+2, y, b.w-3, sel)
		}
	}
	// A list longer than the screen says where it is.
	if len(m.lines) > b.h {
		note := fmt.Sprintf(" %d–%d of %d ", m.top+1, min(len(m.lines), m.top+b.h), len(m.lines))
		c.right(b.x+b.w-1, b.y+b.h-1, note, fg(p.faint))
	}
}

// empty says why a tab has nothing in it, and what to do.
func (m *model) empty() (string, string) {
	if m.filter != "" {
		return "Nothing matches “" + m.filter + "”.", "esc clears the filter."
	}
	switch m.tab {
	case runsTab:
		if m.rn != nil && !m.rn.Available {
			return "Runs cannot be read.", m.rn.Note
		}
		return "No runs in the last day.", "Start one with r on an asset or a pipeline, or `phlo materialize`."
	case assetsTab, pipelinesTab:
		if m.lake == nil {
			if m.hello.APINote != "" {
				return "phlo-api is not reachable.", m.hello.APINote
			}
			return m.spin() + " reading phlo-api…", ""
		}
		if m.lake.Error != "" {
			return "phlo-api did not answer.", m.lake.Error
		}
		if m.tab == assetsTab {
			return "No assets yet.", "Add one with `phlo workflow create`."
		}
		return "No pipelines yet.", "Pipelines are the orchestrator's jobs; define one in your workflows."
	case servicesTab:
		if m.svc != nil && !m.svc.Available {
			return "Services cannot be read.", m.svc.Note
		}
		if m.hello.ServicesNote != "" {
			return "Services cannot be read.", m.hello.ServicesNote
		}
		return "No services are running.", "Start them with `phlo services start`."
	}
	return "", ""
}

// ── the overview ────────────────────────────────────────────────────────────

func (m *model) heading(title, note string, col rgb) line {
	p := m.p
	return line{draw: func(c *canvas, x, y, w int, _ bool) {
		n := c.text(x, y, title, fg(col).strong())
		if note != "" {
			c.text(x+n+2, y, note, fg(p.dim), w-n-2)
		}
	}}
}

func (m *model) note(text string, col rgb) line {
	return line{draw: func(c *canvas, x, y, w int, _ bool) { c.text(x+2, y, text, fg(col), w-2) }}
}

var blank = line{}

func (m *model) overviewLines() []line {
	p := m.p
	now := time.Now()
	var out []line

	// The machine at a glance, when there is room for it.
	if m.lay.body.h >= 26 && m.lay.body.w >= 90 {
		out = append(out, m.tileLines()...)
		out = append(out, blank)
	}

	// Running now.
	running := m.running()
	out = append(out, m.heading("RUNNING NOW", "", p.fg))
	if len(running) == 0 {
		out = append(out, m.note("Nothing is running.", p.dim))
	}
	for _, r := range running {
		it := &item{key: "r" + r.RunID, run: r}
		out = append(out, line{it: it, draw: func(c *canvas, x, y, w int, sel bool) { m.drawRunning(c, x, y, w, it.run, now) }})
	}
	out = append(out, blank)

	// Needs attention.
	tr := m.troubles()
	unread := m.unread()
	switch {
	case len(tr) == 0 && len(unread) == 0:
		out = append(out, m.heading("NEEDS ATTENTION", "", p.fg), m.note("✓ Nothing needs attention.", p.green))
	case len(tr) == 0:
		out = append(out, m.heading("NEEDS ATTENTION", "", p.fg))
	default:
		out = append(out, m.heading("NEEDS ATTENTION", fmt.Sprint(len(tr)), p.fg))
	}
	nameW := 10
	for _, t := range tr {
		nameW = max(nameW, min(32, runewidth.StringWidth(t.name)))
	}
	for _, t := range tr {
		t := t
		out = append(out, line{it: t.it, draw: func(c *canvas, x, y, w int, sel bool) {
			c.text(x, y, t.mark, fg(t.col).strong())
			c.text(x+2, y, t.name, fg(p.fg).strong(), nameW)
			sx := x + 4 + nameW
			c.text(sx, y, t.state, fg(t.col), 16)
			c.text(sx+18, y, t.why, fg(p.dim), max(0, w-(sx-x)-18))
		}})
	}
	// A source that cannot be read is said so here, so nothing reads as fine
	// only because it was not seen.
	for _, u := range unread {
		out = append(out, m.note("▲ "+u.what+" cannot be read: "+u.why, p.yellow))
	}
	out = append(out, blank)

	// Services, all on a line or two.
	out = append(out, m.servicesSummary()...)
	out = append(out, blank)

	// Recent runs.
	recent := []*run{}
	if m.rn != nil {
		for i := range m.rn.Runs {
			if r := &m.rn.Runs[i]; r.Status != "running" {
				recent = append(recent, r)
			}
		}
	}
	out = append(out, m.heading("RECENT RUNS", "last 24 hours", p.fg))
	switch {
	case m.rn != nil && !m.rn.Available:
		out = append(out, m.note("Runs cannot be read.", p.yellow))
	case len(recent) == 0:
		out = append(out, m.note("No finished runs in the last day.", p.dim))
	}
	limit := max(3, m.lay.body.h-len(out)-8)
	for i, r := range recent {
		if i >= limit {
			out = append(out, m.note(fmt.Sprintf("… %d more on the Runs tab (2)", len(recent)-i), p.faint))
			break
		}
		it := &item{key: "r" + r.RunID, run: r}
		out = append(out, line{it: it, draw: func(c *canvas, x, y, w int, sel bool) { m.drawRunRow(c, x, y, w, it, sel) }})
	}

	// What happened, newest first, in the room that is left.
	room := m.lay.body.h - len(out) - 2
	if room >= 2 && len(m.events) > 0 {
		out = append(out, blank, m.heading("ACTIVITY", "", p.fg))
		for i := len(m.events) - 1; i >= 0 && room > 0; i, room = i-1, room-1 {
			e := m.events[i]
			out = append(out, line{draw: func(c *canvas, x, y, w int, _ bool) {
				c.text(x, y, e.at.Format("15:04:05"), fg(p.faint))
				c.text(x+10, y, e.mark, fg(e.col).strong())
				n := 12
				if e.who != "" {
					n += c.text(x+n, y, e.who+"  ", fg(p.dim))
				}
				c.text(x+n, y, e.text, fg(p.fg), w-n)
			}})
		}
	}
	return out
}

// servicesSummary is every service as a coloured dot and its name, with the
// totals: enough to see at a glance that the stack is up.
func (m *model) servicesSummary() []line {
	p := m.p
	if m.svc == nil {
		if m.hello.ServicesNote != "" {
			return []line{m.heading("SERVICES", "", p.fg), m.note(m.hello.ServicesNote, p.yellow)}
		}
		return []line{m.heading("SERVICES", m.spin(), p.fg)}
	}
	if !m.svc.Available {
		return []line{m.heading("SERVICES", "", p.fg), m.note(m.svc.Note, p.yellow)}
	}
	up, done := 0, 0
	var cpu, mem float64
	for i := range m.svc.Rows {
		s := &m.svc.Rows[i]
		switch s.Status {
		case "up":
			up++
		case "done":
			done++
		}
		cpu += s.CPU
		mem += s.Memory
	}
	note := fmt.Sprintf("%d of %d up", up, len(m.svc.Rows)-done)
	if done > 0 {
		note += fmt.Sprintf(", %d setup %s finished", done, plural(done, "job", "jobs"))
	}
	out := []line{m.heading("SERVICES", note, p.fg)}
	if m.lay.body.w >= 90 {
		// What each service takes, as two thin bars.
		out = append(out, m.shareLines()...)
	} else {
		if m.svc.CPUs > 0 {
			// cpu adds up shares of one core; the machine has CPUs of them.
			share := cpu / float64(m.svc.CPUs)
			out[0] = m.heading("SERVICES", note+fmt.Sprintf(" · CPU %s of %d cores", strings.TrimSpace(percentOr0(share)), m.svc.CPUs), p.fg)
		}
	}
	// Chips, wrapped to the width.
	items := m.serviceItems()
	w := m.lay.body.w - 6
	var rows [][]*item
	var cur []*item
	used := 0
	for _, it := range items {
		cw := runewidth.StringWidth(it.svc.Service) + 4
		if used+cw > w && len(cur) > 0 {
			rows = append(rows, cur)
			cur, used = nil, 0
		}
		cur = append(cur, it)
		used += cw
	}
	if len(cur) > 0 {
		rows = append(rows, cur)
	}
	for _, r := range rows {
		r := r
		out = append(out, line{draw: func(c *canvas, x, y, w int, _ bool) {
			cx := x
			for _, it := range r {
				c.text(cx, y, "●", fg(m.statusColor(it.svc)))
				cx += 2
				col := p.dim
				if it.svc.trouble() {
					col = m.statusColor(it.svc)
				}
				cx += c.text(cx, y, it.svc.Service, fg(col)) + 2
			}
		}})
	}
	return out
}

func percentOr0(v float64) string {
	if v < 0.05 {
		return "0%"
	}
	return percent(v)
}

// drawRunning is a running run: what it builds, what it is doing, how long
// it has run and how long it usually takes.
func (m *model) drawRunning(c *canvas, x, y, w int, r *run, now time.Time) {
	p := m.p
	col := p.accent
	if r.Slow {
		col = p.yellow
	}
	c.text(x, y, m.spin(), fg(col).strong())
	what := strings.Join(r.Assets, ", ")
	if what == "" {
		what = "run " + short(r.RunID)
	}
	n := c.text(x+2, y, what, fg(p.fg).strong(), min(40, w/3))
	if r.Partition != "" {
		n += c.text(x+2+n, y, " · "+r.Partition, fg(p.dim))
	}
	took := ""
	if t, ok := r.took(now); ok {
		took = span(t)
	}
	right := took
	if r.Usual != "" {
		right += "  " + r.Usual
	}
	rw := runewidth.StringWidth(right)
	c.text(x+w-rw, y, took, fg(col).strong())
	if r.Usual != "" {
		c.text(x+w-rw+runewidth.StringWidth(took), y, "  "+r.Usual, fg(p.dim))
	}
	doing := r.Doing
	if doing == "" {
		doing = "starting"
	}
	dx := x + 4 + n
	c.text(dx, y, doing, fg(p.dim), max(0, w-(dx-x)-rw-2))
}

func (r *run) took(now time.Time) (time.Duration, bool) {
	if r.ElapsedMs != nil && r.Status == "running" {
		return time.Duration(*r.ElapsedMs) * time.Millisecond, true
	}
	start, ok := when(r.StartedAt)
	if !ok {
		return 0, false
	}
	end := now
	if e, ok := when(r.EndedAt); ok {
		end = e
	}
	return end.Sub(start), true
}

// ── the list tabs ───────────────────────────────────────────────────────────

// columns writes a row of cells at fixed widths; the last one takes the rest.
type column struct {
	text  string
	st    style
	width int
	right bool
}

func (m *model) columns(c *canvas, x, y, w int, cols []column) {
	cx := x
	for i, col := range cols {
		cw := col.width
		if i == len(cols)-1 || cx+cw > x+w {
			cw = x + w - cx
		}
		if cw <= 0 || (i == len(cols)-1 && col.width == 0 && cw < 8) {
			// A last column with only a few cells left would show a stray
			// character or two; it is left out.
			return
		}
		if col.right {
			tw := min(runewidth.StringWidth(col.text), cw-1)
			c.text(cx+cw-1-tw, y, col.text, col.st, cw-1)
		} else {
			c.text(cx, y, col.text, col.st, cw-1)
		}
		cx += cw
	}
}

func headerStyle(m *model) style { return fg(m.p.faint).strong() }

func runHeader(m *model, c *canvas, x, y, w int) {
	h := headerStyle(m)
	m.columns(c, x, y, w, []column{{"", h, 2, false}, {"RUN", h, 10, false}, {"ASSETS", h, runWhatWidth(w), false},
		{"STARTED", h, 10, false}, {"TOOK", h, 9, true}, {"", h, 2, false}, {"", h, 0, false}})
}

func runWhatWidth(w int) int { return max(14, min(36, w/3)) }

func (m *model) runMark(r *run) (string, rgb) {
	p := m.p
	switch r.Status {
	case "ok":
		return "✓", p.green
	case "failed":
		return "✗", p.red
	case "cancelled", "interrupted":
		return "⊘", p.yellow
	case "running":
		return m.spin(), p.accent
	}
	return "·", p.dim
}

func (m *model) drawRunRow(c *canvas, x, y, w int, it *item, sel bool) {
	p := m.p
	r := it.run
	now := time.Now()
	mark, col := m.runMark(r)
	what := strings.Join(r.Assets, ", ")
	if r.Partition != "" {
		what += " · " + r.Partition
	}
	took := ""
	if t, ok := r.took(now); ok {
		took = span(t)
	}
	detail, dcol := "", p.dim
	switch r.Status {
	case "failed":
		detail, dcol = r.Reason, p.red.mix(p.fg, 0.35)
	case "running":
		detail = r.Doing
		if r.Usual != "" {
			detail += " · " + r.Usual
		}
	case "cancelled", "interrupted":
		detail = r.Status
	}
	m.columns(c, x, y, w, []column{
		{mark, fg(col).strong(), 2, false},
		{short(r.RunID), fg(p.dim), 10, false},
		{what, fg(p.fg), runWhatWidth(w), false},
		{ago(r.StartedAt, now), fg(p.dim), 10, false},
		{took, fg(p.fg), 9, true},
		{"", style{}, 2, false},
		{detail, fg(dcol), 0, false},
	})
}

func assetHeader(m *model, c *canvas, x, y, w int) {
	h := headerStyle(m)
	m.columns(c, x, y, w, []column{{"", h, 2, false}, {"ASSET", h, assetNameWidth(w), false}, {"GROUP", h, 14, false},
		{"WRITTEN", h, 12, false}, {"ROWS", h, 10, true}, {"", h, 2, false}, {"BY", h, 0, false}})
}

func assetNameWidth(w int) int { return max(16, min(40, w/3)) }

func (m *model) drawAssetRow(c *canvas, x, y, w int, it *item, sel bool) {
	p := m.p
	a := it.ast
	mark, col := "·", p.dim
	switch a.Fresh {
	case "fresh":
		mark, col = "✓", p.green
	case "stale":
		mark, col = "▲", p.yellow
	}
	rows := ""
	if a.Rows != nil {
		rows = count(*a.Rows)
	}
	by := a.WrittenBy
	if a.Fresh == "stale" && a.Reason != "" {
		by = a.Reason
	}
	m.columns(c, x, y, w, []column{
		{mark, fg(col).strong(), 2, false},
		{a.ID, fg(p.fg), assetNameWidth(w), false},
		{a.Group, fg(p.dim), 14, false},
		{ago(a.WrittenAt, time.Now()), fg(p.dim), 12, false},
		{rows, fg(p.fg), 10, true},
		{"", style{}, 2, false},
		{by, fg(p.dim), 0, false},
	})
}

func pipelineHeader(m *model, c *canvas, x, y, w int) {
	h := headerStyle(m)
	m.columns(c, x, y, w, []column{{"", h, 2, false}, {"PIPELINE", h, pipeNameWidth(w), false}, {"SCHEDULE", h, 11, false},
		{"LAST RUN", h, 20, false}, {"RECENT", h, 0, false}})
}

func pipeNameWidth(w int) int { return max(16, min(40, w/3)) }

func (m *model) drawPipelineRow(c *canvas, x, y, w int, it *item, sel bool) {
	p := m.p
	pl := it.pipe
	mark, col := "·", p.dim
	last := "never run"
	if len(pl.Runs) > 0 {
		r := pl.Runs[0]
		mark, col = m.orchestratorMark(r.Status)
		last = statusWord(r.Status) + " " + ago(r.Created, time.Now())
	}
	sched, scol := "—", p.faint
	if len(pl.Schedules) > 0 {
		sched, scol = scheduleWord(pl.Schedules[0].Status), p.green
		if pl.Schedules[0].Status != "RUNNING" {
			scol = p.yellow
		}
	}
	m.columns(c, x, y, w, []column{
		{mark, fg(col).strong(), 2, false},
		{pl.Name, fg(p.fg), pipeNameWidth(w), false},
		{sched, fg(scol), 11, false},
		{last, fg(p.dim), 20, false},
	})
	// The last runs, oldest on the left, one mark each.
	rx := x + 2 + pipeNameWidth(w) + 11 + 20
	for i := min(len(pl.Runs), max(0, (x+w-rx)/2)) - 1; i >= 0; i-- {
		mk, mc := m.orchestratorMark(pl.Runs[i].Status)
		c.text(rx, y, mk, fg(mc))
		rx += 2
	}
}

func (m *model) orchestratorMark(status string) (string, rgb) {
	p := m.p
	switch status {
	case "SUCCESS":
		return "✓", p.green
	case "FAILURE":
		return "✗", p.red
	case "CANCELED", "CANCELING":
		return "⊘", p.yellow
	case "STARTED", "STARTING", "QUEUED", "NOT_STARTED":
		return m.spin(), p.accent
	}
	return "·", p.dim
}

func serviceHeader(m *model, c *canvas, x, y, w int) {
	h := headerStyle(m)
	m.columns(c, x, y, w, []column{{"", h, 2, false}, {"SERVICE", h, svcNameWidth(w), false}, {"STATUS", h, 11, false},
		{"CPU", h, 8, true}, {"", h, 12, false}, {"MEMORY", h, 16, true}, {"", h, 2, false}, {"UP", h, 9, false}, {"PORTS", h, 0, false}})
}

func svcNameWidth(w int) int { return max(14, min(24, w/5)) }

func (m *model) statusColor(s *service) rgb {
	p := m.p
	switch s.Status {
	case "up":
		return p.green
	case "starting":
		return p.yellow
	case "done":
		return p.dim
	}
	return p.red
}

func (m *model) drawServiceRow(c *canvas, x, y, w int, it *item, sel bool) {
	p := m.p
	s := it.svc
	col := m.statusColor(s)
	status := s.Status
	if s.Restarts > 0 {
		status += fmt.Sprintf(" ↻%d", s.Restarts)
	}
	cpu, mem, up := "", "", ""
	if s.HasUsage {
		cpu = percentOr0(s.CPU)
		mem = size(s.Memory)
		if s.MemoryLimit > 0 {
			mem += " / " + size(s.MemoryLimit)
		}
	}
	if s.Uptime != nil && s.State == "running" {
		up = span(seconds(*s.Uptime))
	}
	m.columns(c, x, y, w, []column{
		{"●", fg(col), 2, false},
		{s.Service, fg(p.fg), svcNameWidth(w), false},
		{status, fg(col), 11, false},
		{cpu, fg(p.fg), 8, true},
		{"", style{}, 12, false},
		{mem, fg(p.fg), 16, true},
		{"", style{}, 2, false},
		{up, fg(p.dim), 9, false},
		{strings.Join(s.Ports, " "), fg(p.dim), 0, false},
	})
	// A short line of the last minutes of CPU, between the number and memory.
	if h := m.hist[s.Service]; h != nil {
		m.spark(c, x+2+svcNameWidth(w)+11+8+1, y, 10, h[mCPU], p.accent)
	}
}

// spark draws the last readings as one row of bars, scaled to their highest.
func (m *model) spark(c *canvas, x, y, w int, vals []float64, col rgb) {
	if len(vals) > w {
		vals = vals[len(vals)-w:]
	}
	// Idle noise stays flat: the scale starts at a tenth of a core.
	top := 10.0
	for _, v := range vals {
		top = max(top, v)
	}
	x += w - len(vals)
	for i, v := range vals {
		n := int(v / top * 8)
		if v > 0 && n == 0 {
			n = 1
		}
		c.set(x+i, y, bars[n], fg(col.mix(m.p.bg, 0.25)))
	}
}

// ── the panel of the selected item ─────────────────────────────────────────

func (m *model) drawPanel(c *canvas, r rect) {
	p := m.p
	if m.lay.side {
		for y := r.y; y < r.y+r.h; y++ {
			c.set(r.x-1, y, '│', fg(p.line))
		}
	} else {
		for x := r.x; x < r.x+r.w; x++ {
			c.set(x, r.y, '─', fg(p.line))
		}
		r = rect{r.x, r.y + 1, r.w, r.h - 1}
	}
	in := rect{r.x + 2, r.y, r.w - 4, r.h}
	it := m.current()
	if it == nil {
		return
	}
	var facts []fact
	var title string
	var body []string
	skip := 0 // rows a graph takes above the body
	switch {
	case it.run != nil:
		// The run's steps say what it is in their first line.
		y := in.y
		for _, l := range m.panelLines("tree " + it.run.RunID) {
			if y >= in.y+in.h {
				break
			}
			c.pieces(in.x, y, p.pieces(l), in.w)
			y++
		}
		return
	case it.svc != nil:
		s := it.svc
		title = s.Service
		facts = append(facts, fact{"status", s.Status})
		if s.Health != "" {
			facts = append(facts, fact{"health", s.Health})
		}
		if s.HasUsage {
			if m.svc.counts(mNet) {
				facts = append(facts, fact{"net", rate(s.NetIn+s.NetOut) + "/s"})
			}
			if m.svc.counts(mDisk) {
				facts = append(facts, fact{"disk", rate(s.DiskRead+s.DiskWrite) + "/s"})
			}
		}
		body = m.panelLines("output " + s.Container)
		// CPU and memory over the last minutes, side by side, above the
		// output, when the panel has the room.
		if h := m.hist[s.Service]; h != nil && in.h >= 14 {
			ch := min(8, in.h/2)
			gw := (in.w - 2) / 2
			m.chart(c, rect{in.x, in.y + 2, gw, ch}, h[mCPU], mCPU, "CPU", p.metric[mCPU])
			m.chart(c, rect{in.x + gw + 2, in.y + 2, gw, ch}, h[mMem], mMem, "MEMORY", p.metric[mMem])
			skip = ch + 1
		}
		// Output reads best from its newest end.
		if n := in.h - 3 - skip; len(body) > n && n > 0 {
			body = body[len(body)-n:]
		}
	case it.ast != nil:
		title = it.ast.ID
		body = m.assetPage(it.ast)
	case it.pipe != nil:
		title = it.pipe.Name
		body = m.pipelinePage(it.pipe)
	}
	y := in.y
	n := c.text(in.x, y, title, fg(p.fg).strong(), in.w)
	fx := in.x + n + 3
	for _, f := range facts {
		if fx >= in.x+in.w {
			break
		}
		fx += c.text(fx, y, f.Label+" ", fg(p.faint))
		fx += c.text(fx, y, f.Value, fg(p.fg), max(0, in.x+in.w-fx)) + 2
	}
	y += 2 + skip
	for _, l := range body {
		if y >= in.y+in.h {
			break
		}
		c.pieces(in.x, y, p.pieces(l), in.w)
		y++
	}
}

func (m *model) panelLines(k string) []string {
	pn := m.panels[k]
	if pn == nil || pn.lines == nil {
		return []string{"\x1b[2m" + "reading…" + "\x1b[0m"}
	}
	if len(pn.lines) == 0 {
		return []string{"\x1b[2mNothing yet.\x1b[0m"}
	}
	return pn.lines
}

// ansi helpers for lines the screen writes itself.
func dimText(s string) string  { return "\x1b[2m" + s + "\x1b[0m" }
func boldText(s string) string { return "\x1b[1m" + s + "\x1b[0m" }

func (m *model) assetPage(a *asset) []string {
	var out []string
	if a.Description != "" {
		out = append(out, a.Description, "")
	}
	put := func(label, value string) {
		if value != "" {
			out = append(out, dimText(fmt.Sprintf("%-16s", label))+value)
		}
	}
	fresh := a.Fresh
	if a.Reason != "" {
		fresh += " · " + a.Reason
	}
	put("freshness", fresh)
	if a.WrittenAt != "" {
		put("last written", ago(a.WrittenAt, time.Now())+"  "+dimText(a.WrittenBy))
	}
	if a.Rows != nil {
		put("rows", count(*a.Rows))
	}
	if a.Size != nil {
		put("size", size(*a.Size))
	}
	put("group", a.Group)
	put("layer", a.Layer)
	put("kind", a.Kind)
	for _, f := range a.Facts {
		put(f.Label, f.Value)
	}
	return out
}

func (m *model) pipelinePage(pl *pipeline) []string {
	var out []string
	if pl.Description != "" {
		out = append(out, pl.Description, "")
	}
	put := func(label, value string) {
		if value != "" {
			out = append(out, dimText(fmt.Sprintf("%-16s", label))+value)
		}
	}
	for _, s := range pl.Schedules {
		put("schedule", s.ID+"  "+dimText(scheduleWord(s.Status)))
	}
	if len(pl.Owners) > 0 {
		put("owners", strings.Join(pl.Owners, ", "))
	}
	put("assets", strings.Join(pl.Assets, ", "))
	if len(pl.Runs) > 0 {
		out = append(out, "", boldText("Recent runs"))
		for _, r := range pl.Runs {
			took := ""
			if r.Seconds != nil {
				took = span(seconds(*r.Seconds))
			}
			out = append(out, fmt.Sprintf("%s  %-12s %-10s %s", short(r.RunID), statusWord(r.Status), took, dimText(ago(r.Created, time.Now()))))
		}
	}
	return out
}

// ── the key line, pages and dialogs ────────────────────────────────────────

func (m *model) footerKeys() [][2]string {
	if m.ask != nil {
		return [][2]string{{"y", m.ask.c.Yes}, {"esc", "keep as is"}}
	}
	if m.help {
		return [][2]string{{"any key", "close"}}
	}
	if m.page != nil {
		return [][2]string{{"↑↓", "scroll"}, {"esc", "back"}}
	}
	if m.filtering {
		return [][2]string{{"enter", "keep filter"}, {"esc", "clear"}}
	}
	var keys [][2]string
	for _, a := range m.actions(m.current()) {
		keys = append(keys, [2]string{a.key, a.label})
	}
	keys = append(keys, [2]string{"↑↓", "move"}, [2]string{"1-5", "tabs"})
	if m.tab != overviewTab {
		keys = append(keys, [2]string{"/", "filter"})
	}
	return append(keys, [2]string{"?", "help"}, [2]string{"q", "quit"})
}

func (m *model) drawFooter(c *canvas) {
	p := m.p
	y := m.lay.footer
	x := 1
	if m.filtering || m.filter != "" {
		x += c.text(x, y, "/", fg(p.accent).strong())
		x += c.text(x, y, m.filter, fg(p.fg))
		if m.filtering {
			c.set(x, y, '▏', fg(p.accent))
		}
		x += 3
	}
	limit := m.w - 2
	if t := m.toast; t != nil {
		text := t.icon + " " + t.text
		tw := min(runewidth.StringWidth(text), m.w/2)
		c.text(m.w-1-tw, y, text, fg(t.color).strong(), tw)
		limit = m.w - 3 - tw
	}
	for _, k := range m.footerKeys() {
		if x+runewidth.StringWidth(k[0]+" "+k[1]) > limit {
			break
		}
		x += c.text(x, y, k[0], fg(p.accent).strong())
		x += c.text(x, y, " "+k[1]+"   ", fg(p.dim))
	}
}

func (m *model) drawPage(c *canvas) {
	p := m.p
	pg := m.page
	y0 := 3
	h := m.pageHeight()
	c.text(1, y0-1, " "+pg.title+" ", fg(p.fg).strong().on(p.sel))
	lines := pg.all()
	pg.top = max(0, min(pg.top, len(lines)-h))
	for i := 0; i < h && pg.top+i < len(lines); i++ {
		c.pieces(2, y0+i, p.pieces(lines[pg.top+i]), m.w-4)
	}
	switch {
	case lines == nil && pg.asking:
		c.text(2, y0, m.spin()+" reading…", fg(p.dim))
	case len(lines) == 0:
		c.text(2, y0, "Nothing to show.", fg(p.dim))
	}
	note := ""
	if len(lines) > h {
		note = fmt.Sprintf("%d–%d of %d", pg.top+1, min(len(lines), pg.top+h), len(lines))
	}
	if pg.follow {
		note += "  live"
	}
	c.right(m.w-2, y0-1, note, fg(p.faint))
}

// dialog dims the screen and draws a centered panel over it.
func (m *model) dialog(c *canvas, w, h int, border rgb, title string) (x, y, width int) {
	c.fade(0.6)
	w = min(w, m.w-2)
	h = min(h, m.h-2)
	x, y = (m.w-w)/2, max(1, (m.h-h)/2)
	panel := m.p.bg.mix(m.p.fg, 0.06)
	c.fill(x, y, w, h, panel)
	edge := style{fg: border, bg: panel, hasBg: true}
	c.box(x, y, w, h, edge, title, edge.strong(), "", style{})
	return x, y, w
}

func (m *model) drawConfirm(c *canvas) {
	p, a := m.p, m.ask
	border := p.accent
	if a.c.Danger {
		border = p.orange
	}
	w := 60
	for _, l := range a.c.Lines {
		w = max(w, min(m.w-4, runewidth.StringWidth(plain(l))+8))
	}
	x, y, w := m.dialog(c, w, len(a.c.Lines)+6, border, a.c.Title)
	for i, l := range a.c.Lines {
		c.pieces(x+3, y+2+i, p.pieces(l), w-6)
	}
	yes := style{fg: p.bg, bg: border, hasBg: true, bold: true}
	no := style{fg: p.fg, bg: p.bg.mix(p.fg, 0.16), hasBg: true}
	bx, by := x+3, y+len(a.c.Lines)+3
	bx += c.text(bx, by, " y  "+a.c.Yes+" ", yes) + 2
	c.text(bx, by, " esc  keep as is ", no)
}

func (m *model) drawHelp(c *canvas) {
	p := m.p
	keys := [][2]string{
		{"↑ ↓  j k", "move"},
		{"1 – 5", "overview, runs, assets, pipelines, services"},
		{"← →  tab", "previous, next tab"},
		{"pgup pgdn", "half a screen   home end  first, last"},
		{"enter", "open: a run's steps, a service's output, details"},
		{"r", "run again: materialize, launch, retry, restart"},
		{"c", "cancel a running run"},
		{"p", "pause or resume a pipeline's schedule"},
		{"/", "filter the list   esc clears"},
		{"q", "quit"},
	}
	x, y, w := m.dialog(c, 66, len(keys)+6, p.accent, "keys")
	for i, k := range keys {
		c.text(x+3, y+2+i, k[0], fg(p.accent).strong())
		c.text(x+15, y+2+i, k[1], fg(p.fg), w-18)
	}
	c.text(x+3, y+3+len(keys), "Every action shows what it will do and waits for y.", fg(p.dim), w-6)
}
