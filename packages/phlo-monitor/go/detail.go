package main

// The selected row, the events, the keys and the dialogs, after rex-stack's
// agent monitor (internal/monitor/view.go, MIT, Copyright (c) 2026 Tornike
// Gomareli). See NOTICE-rex-stack.txt.

import (
	"fmt"
	"math"
	"sort"
	"strings"
	"time"

	"github.com/mattn/go-runewidth"
)

func sortBy[T any](list []T, less func(a, b T) bool) {
	sort.SliceStable(list, func(i, j int) bool { return less(list[i], list[j]) })
}

func (m *model) drawDetail(c *canvas, r rect) {
	row, ok := m.current()
	if !ok {
		c.box(r.x, r.y, r.w, r.h, fg(m.p.line), "INSPECT", fg(m.p.dim), "", style{})
		return
	}
	switch m.view {
	case servicesView:
		m.serviceDetail(c, r, row)
	case assetsView:
		m.assetDetail(c, r, row.ast)
	case pipelinesView:
		m.pipelineDetail(c, r, row.pipe)
	case runsView:
		m.runDetail(c, r, row.run)
	}
}

// figures writes labelled numbers along one line, as many as fit.
type figures struct {
	c    *canvas
	x, y int
	end  int
}

func (f *figures) put(label, value string, lc, col rgb) {
	if f.x+runewidth.StringWidth(label+value)+1 > f.end {
		return
	}
	f.x += f.c.text(f.x, f.y, label+" ", fg(lc))
	f.x += f.c.text(f.x, f.y, value, fg(col).strong()) + 3
}

// facts writes labels and values in two columns from line y, and returns the
// line after them.
func (m *model) facts(c *canvas, in rect, y int, list []fact) int {
	lw := 0
	for _, f := range list {
		lw = max(lw, runewidth.StringWidth(f.Label))
	}
	for _, f := range list {
		for i, line := range strings.Split(f.Value, "\n") {
			if y >= in.y+in.h {
				return y
			}
			if i == 0 {
				c.text(in.x+1, y, f.Label, fg(m.p.faint))
			}
			c.text(in.x+3+lw, y, line, fg(m.p.fg), in.w-lw-4)
			y++
		}
	}
	return y
}

func (m *model) serviceDetail(c *canvas, r rect, row row) {
	p := m.p
	s := row.svc
	v := s.metrics()
	if sh := m.shown[m.rowKey(row)]; sh != nil {
		v = sh.v
	}
	hist := m.hist["s"+s.Service]
	if hist == nil {
		hist = &history{}
	}
	c.box(r.x, r.y, r.w, r.h, fg(p.line), s.Service+" · "+s.Container, fg(p.fg).strong(), s.Status, fg(m.statusColor(s)))
	in := r.inset()
	peak := 0.0
	for _, x := range hist[mCPU] {
		peak = max(peak, x)
	}
	tint := func(k int) rgb { return p.metric[k].mix(p.bg, 0.3) }
	f := &figures{c: c, x: in.x + 1, y: in.y, end: in.x + in.w}
	if s.State == "running" && s.HasUsage {
		f.put("CPU", percent(v[mCPU]), tint(mCPU), m.hot(mCPU, v[mCPU]))
		f.put("PEAK", fmt.Sprintf("%.0f%%", peak), tint(mCPU), p.fg)
		mem := size(v[mMem])
		if s.MemoryLimit > 0 {
			mem += " of " + size(s.MemoryLimit)
		}
		f.put("MEM", mem, tint(mMem), m.hot(mMem, v[mMem]))
	}
	restarts := p.fg
	if s.Restarts > 0 {
		restarts = p.yellow
	}
	f.put("RESTARTS", fmt.Sprint(s.Restarts), p.faint, restarts)
	if s.Uptime != nil && s.State == "running" {
		f.put("UP", span(seconds(*s.Uptime)), p.faint, p.fg)
	}

	k := m.sortBy[servicesView]
	if k >= nMetrics {
		k = mCPU
	}
	if s.State != "running" {
		y := in.y + 2
		why := "not running"
		switch {
		case s.OOM:
			why = "ran out of memory"
		case s.ExitCode != nil && *s.ExitCode == 0:
			why = "finished its work and exited"
		case s.ExitCode != nil:
			why = fmt.Sprintf("exited with code %d", *s.ExitCode)
		}
		c.text(in.x+1, y, why, fg(m.statusColor(s)))
		c.text(in.x+1, y+2, "l shows its output · r restarts it", fg(p.faint))
		return
	}
	// The chart takes the room a narrow panel has; a tall one keeps it to a
	// dozen lines and shows the service's latest output below.
	ch := min(in.h-3, 12)
	m.chart(c, rect{in.x, in.y + 1, in.w, ch}, hist[k], k)
	y := in.y + 1 + ch
	x := in.x + 1 + c.text(in.x+1, y, "NET ", fg(tint(mNet)))
	x += c.text(x, y, "↓ "+rate(s.NetIn)+"  ↑ "+rate(s.NetOut), fg(p.fg)) + 3
	x += c.text(x, y, "DISK ", fg(tint(mDisk)))
	c.text(x, y, "read "+rate(s.DiskRead)+"  write "+rate(s.DiskWrite), fg(p.fg), in.x+in.w-x)
	y++
	x = in.x + 1
	if s.Health != "" {
		hc := p.green
		if s.Health != "healthy" {
			hc = p.yellow
		}
		x += c.text(x, y, "health ", fg(p.faint))
		x += c.text(x, y, s.Health, fg(hc)) + 3
	}
	x += c.text(x, y, "ports ", fg(p.faint))
	if len(s.Ports) > 0 {
		c.text(x, y, strings.Join(s.Ports, " "), fg(p.cyan), in.x+in.w-x)
	} else {
		c.text(x, y, "none published", fg(p.dim), in.x+in.w-x)
	}
	y += 2
	if left := in.y + in.h - y - 1; left >= 3 {
		m.outputTail(c, rect{in.x, y, in.w, left + 1}, s.Container)
	}
}

// outputTail shows the newest lines a service wrote, newest at the bottom.
func (m *model) outputTail(c *canvas, r rect, container string) {
	p := m.p
	for x := r.x + 1; x < r.x+r.w-1; x++ {
		c.set(x, r.y, '┄', fg(p.line))
	}
	c.text(r.x+2, r.y, " OUTPUT ", fg(p.dim))
	t := m.trees["output "+container]
	if t == nil || t.lines == nil {
		c.text(r.x+1, r.y+1, "reading…", fg(p.faint))
		return
	}
	lines := t.lines
	if n := r.h - 1; len(lines) > n {
		lines = lines[len(lines)-n:]
	}
	for i, line := range lines {
		c.pieces(r.x+1, r.y+1+i, p.pieces(line), r.w-2)
	}
	if len(t.lines) == 0 {
		c.text(r.x+1, r.y+1, "nothing written in the last day", fg(p.faint))
	}
}

func (m *model) chart(c *canvas, r rect, vals []float64, k int) {
	p := m.p
	rows := r.h - 1 // the last line is the time axis
	if rows < 1 {
		return
	}
	const lw = 6 // the scale's labels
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
	high := hotAt[k][0]
	hrow := -1
	if high > 0 && high < top {
		hrow = rows - 1 - int(high/top*float64(rows))
	}
	for y := 0; y < rows; y++ {
		ch := '│'
		if y == 0 || y == hrow {
			ch = '┤'
		}
		c.set(ax, r.y+y, ch, fg(p.line))
		if y == hrow {
			for x := px; x < px+pw; x++ {
				c.set(x, r.y+y, '╌', fg(p.red.mix(p.bg, 0.45)))
			}
		}
	}
	c.right(ax, r.y, amount(k, top)+" ", fg(p.faint))
	if hrow > 0 {
		c.right(ax, r.y+hrow, amount(k, high)+" ", fg(p.red.mix(p.bg, 0.3)))
	}
	for j, v := range cols {
		x := px + pw - 1 - j
		n := int(math.Round(v / top * float64(rows*8)))
		if v > 0 {
			n = max(n, 1)
		}
		for y := 0; y < rows && n > y*8; y++ {
			f := (float64(y) + 0.5) / float64(rows)
			cc := along(p.wave[k][:], f)
			if high > 0 && v > high && f*top >= high {
				cc = cc.mix(p.red, 0.6)
			}
			if n <= (y+1)*8 {
				cc = cc.mix(p.fg, 0.2)
			}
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
	label := " " + strings.ToUpper(metricNames[k]) + " "
	c.text(px+(pw-runewidth.StringWidth(label))/2, y, label, fg(p.metric[k]))
	c.right(px+pw-1, y, " now ", fg(p.faint))
}

func (m *model) assetDetail(c *canvas, r rect, a *asset) {
	p := m.p
	word := a.Fresh
	if word == "" {
		word = "unknown"
	}
	c.box(r.x, r.y, r.w, r.h, fg(p.line), a.ID, fg(p.fg).strong(), word, fg(freshColor(p, a.Fresh)))
	in := r.inset()
	f := &figures{c: c, x: in.x + 1, y: in.y, end: in.x + in.w}
	rows, sz := "·", "·"
	if a.Rows != nil {
		rows = count(*a.Rows)
	}
	if a.Size != nil {
		sz = size(*a.Size)
	}
	f.put("ROWS", rows, p.metric[mCPU].mix(p.bg, 0.3), p.fg)
	f.put("SIZE", sz, p.metric[mMem].mix(p.bg, 0.3), p.fg)
	if a.Layer != "" {
		f.put("LAYER", a.Layer, p.faint, p.fg)
	}
	if a.Kind != "" {
		f.put("KIND", a.Kind, p.faint, p.fg)
	}
	y := in.y + 2
	if a.Description != "" {
		c.text(in.x+1, y, a.Description, fg(p.dim), in.w-2)
		y += 2
	}
	written := ago(a.WrittenAt, time.Now())
	if a.WrittenBy != "" && a.WrittenAt != "" {
		written += " · " + a.WrittenBy
	}
	fresh := word
	if a.Reason != "" {
		fresh += " · " + a.Reason
	}
	list := append([]fact{{"fresh", fresh}, {"last written", written}}, a.Facts...)
	m.facts(c, in, y, list)
}

func (m *model) pipelineDetail(c *canvas, r rect, pl *pipeline) {
	p := m.p
	note, nc := "never ran", p.faint
	if len(pl.Runs) > 0 {
		note, nc = statusWord(pl.Runs[0].Status), m.runColor(pl.Runs[0].Status)
	}
	c.box(r.x, r.y, r.w, r.h, fg(p.line), pl.Name, fg(p.fg).strong(), note, fg(nc))
	in := r.inset()
	var durations []float64
	for _, run := range pl.Runs {
		// How long it usually takes is how long it takes when it works.
		if run.Seconds != nil && run.Status == "SUCCESS" {
			durations = append(durations, *run.Seconds)
		}
	}
	sort.Float64s(durations)
	fails := failures(pl)
	f := &figures{c: c, x: in.x + 1, y: in.y, end: in.x + in.w}
	f.put("RUNS", fmt.Sprint(len(pl.Runs)), p.metric[runsTile].mix(p.bg, 0.3), p.fg)
	fc := p.fg
	if fails > 0 {
		fc = p.red
	}
	f.put("FAILED", fmt.Sprint(fails), p.red.mix(p.bg, 0.3), fc)
	if len(durations) > 0 {
		f.put("USUAL", span(seconds(durations[len(durations)/2])), p.faint, p.fg)
	}
	y := in.y + 2
	list := []fact{}
	if pl.Description != "" {
		list = append(list, fact{"about", pl.Description})
	}
	for _, s := range pl.Schedules {
		list = append(list, fact{"schedule", s.ID + " · " + scheduleWord(s.Status)})
	}
	if len(pl.Owners) > 0 {
		list = append(list, fact{"owners", strings.Join(pl.Owners, ", ")})
	}
	assets := pl.Assets
	more := ""
	if len(assets) > 6 {
		more = fmt.Sprintf(" and %d more", len(assets)-6)
		assets = assets[:6]
	}
	list = append(list, fact{"assets", strings.Join(assets, ", ") + more})
	y = m.facts(c, in, y, list) + 1
	if h := min(in.y+in.h-y, 10); h >= 4 && len(pl.Runs) > 0 {
		m.runChart(c, rect{in.x, y, in.w, h}, pl.Runs)
	}
}

// runChart draws each run's time as a column, oldest at the left, coloured
// by how it ended.
func (m *model) runChart(c *canvas, r rect, runs []pipelineRun) {
	p := m.p
	rows := r.h - 1
	const lw = 6
	ax, px, pw := r.x+lw, r.x+lw+1, r.w-lw-1
	n := min(len(runs), pw/2)
	top := 1.0
	for _, run := range runs[:n] {
		if run.Seconds != nil {
			top = max(top, *run.Seconds*1.1)
		}
	}
	top = nice(top)
	for y := 0; y < rows; y++ {
		ch := '│'
		if y == 0 {
			ch = '┤'
		}
		c.set(ax, r.y+y, ch, fg(p.line))
	}
	c.right(ax, r.y, span(seconds(top))+" ", fg(p.faint))
	// Few runs get wider bars, so the chart fills its width as rex's do.
	slot := 2
	if n > 0 {
		slot = max(2, min(4, pw/n))
	}
	bw := slot - 1
	for j := 0; j < n; j++ {
		run := runs[j]
		x := px + pw - slot - j*slot
		col := m.runColor(run.Status)
		if run.Seconds == nil {
			c.set(x+bw/2, r.y+rows-1, '·', fg(col))
			continue
		}
		h := int(math.Round(*run.Seconds / top * float64(rows*8)))
		h = max(h, 1)
		for y := 0; y < rows && h > y*8; y++ {
			ch, st := bars[min(8, h-y*8)], fg(col)
			if h-y*8 >= 8 {
				ch, st = ' ', st.on(col) // no font seams between whole cells
			}
			for dx := 0; dx < bw; dx++ {
				c.set(x+dx, r.y+rows-1-y, ch, st)
			}
		}
	}
	y := r.y + rows
	c.set(ax, y, '└', fg(p.line))
	for x := px; x < px+pw; x++ {
		c.set(x, y, '─', fg(p.line))
	}
	label := fmt.Sprintf(" TIME · LAST %d %s ", n, plural(n, "RUN", "RUNS"))
	c.text(px+(pw-runewidth.StringWidth(label))/2, y, label, fg(p.metric[runsTile]))
	c.right(px+pw-1, y, " latest ", fg(p.faint))
}

func (m *model) runDetail(c *canvas, r rect, rn *run) {
	p := m.p
	what := strings.Join(rn.Assets, ", ")
	title := "run " + short(rn.RunID)
	if what != "" {
		title += " · " + what
	}
	word := map[string]string{
		"ok": "ok", "failed": "failed", "running": "working", "cancelled": "cancelled",
	}[rn.Status]
	c.box(r.x, r.y, r.w, r.h, fg(p.line), title, fg(p.fg).strong(), word, fg(m.runColor(rn.Status)))
	in := r.inset()
	y := in.y
	if rn.Status == "running" && rn.Doing != "" {
		x := in.x + 1 + c.text(in.x+1, y, "now ", fg(p.faint))
		dc := p.blue
		if rn.Doing == "cancelling" {
			dc = p.yellow
		}
		x += c.text(x, y, rn.Doing, fg(dc).strong())
		if rn.ElapsedMs != nil {
			x += c.text(x+1, y, span(time.Duration(*rn.ElapsedMs)*time.Millisecond), fg(p.fg)) + 1
		}
		if rn.Usual != "" {
			uc := p.dim
			if rn.Slow {
				uc = p.yellow
			}
			c.text(x+1, y, "("+rn.Usual+")", fg(uc), in.x+in.w-x-1)
		}
		y += 2
	}
	t := m.trees["tree "+rn.RunID]
	if t == nil || t.lines == nil {
		c.text(in.x+1, y, "reading the run…", fg(p.faint))
		return
	}
	for _, line := range t.lines {
		if y >= in.y+in.h {
			break
		}
		c.pieces(in.x+1, y, p.pieces(line), in.w-2)
		y++
	}
}

// drawEvents lists what changed, newest first. A new line fades in, and its
// row glows for a moment.
func (m *model) drawEvents(c *canvas, r rect) {
	p := m.p
	c.box(r.x, r.y, r.w, r.h, fg(p.line), "EVENTS", fg(p.dim), "", style{})
	in := r.inset()
	for i := 0; i < in.h && i < len(m.events); i++ {
		e := m.events[len(m.events)-1-i]
		y := in.y + i
		ago := time.Since(e.at)
		if glow := 1 - float64(ago)/float64(2*time.Second); glow > 0 {
			c.fill(in.x, y, in.w, 1, p.bg.mix(e.col, 0.12*glow))
		}
		x := in.x + 1 + c.text(in.x+1, y, e.at.Format("15:04:05"), fg(p.faint))
		x += 1 + c.text(x+1, y, e.mark, fg(e.col))
		if e.who != "" {
			x += 1 + c.text(x+1, y, e.who, fg(p.fg), in.x+in.w-x-2)
		}
		c.text(x+1, y, e.text, fg(e.col.mix(p.dim, 0.35)), in.x+in.w-x-2)
		if fade := float64(ago) / float64(400*time.Millisecond); fade < 1 {
			c.fadeRect(rect{in.x, y, in.w, 1}, 1-fade)
		}
	}
}

// viewKeys are the open view's own keys, for the key line and the help.
func (m *model) viewKeys() [][2]string {
	switch m.view {
	case servicesView:
		return [][2]string{{"l", "output"}, {"r", "restart"}}
	case assetsView:
		return [][2]string{{"m", "materialize"}}
	case pipelinesView:
		return [][2]string{{"L", "launch"}, {"p", "pause or resume"}}
	}
	return [][2]string{{"⏎", "whole run"}, {"w", "why"}, {"c", "cancel"}, {"R", "retry"}}
}

func (m *model) drawKeys(c *canvas, r rect) {
	p := m.p
	y := r.y
	if m.filtering || m.filter != "" {
		x := 1 + c.text(1, y, "/", fg(p.accent).strong())
		x += c.text(x, y, m.filter, fg(p.fg))
		if m.filtering && m.pulse(time.Second) > 0.5 {
			c.set(x, y, '▏', fg(p.accent))
		}
		c.right(r.w-1, y, fmt.Sprintf("%d %s", len(m.rows), plural(len(m.rows), "match", "matches")), fg(p.dim))
		return
	}
	keys := append([][2]string{{"↑↓", "select"}}, m.viewKeys()...)
	keys = append(keys, [][2]string{{"/", "filter"}}...)
	if len(sortNames[m.view]) > 1 {
		keys = append(keys, [2]string{"s", "sort"})
	}
	keys = append(keys, [][2]string{{"⇥", "next view"}, {"?", "keys"}, {"q", "quit"}}...)
	clock := time.Now().Format("15:04:05")
	limit := r.w - runewidth.StringWidth(clock) - 3
	x := 1
	for _, k := range keys {
		if x+runewidth.StringWidth(k[0]+" "+k[1]) > limit {
			break
		}
		x += c.text(x, y, k[0], fg(p.dim).strong())
		x += c.text(x, y, " "+k[1]+"  ", fg(p.faint))
	}
	c.right(r.w-1, y, clock, fg(p.faint))
}

func (m *model) drawToasts(c *canvas) {
	p := m.p
	y := m.listTop() + m.listHeight() - 1
	w := 0
	for _, t := range m.toasts {
		w = max(w, runewidth.StringWidth(t.icon+"  "+t.text)+4)
	}
	w = min(w, m.w-4)
	x := m.w - 2 - w
	for i := len(m.toasts) - 1; i >= 0 && y >= m.listTop(); i-- {
		t := m.toasts[i]
		age := time.Since(t.born)
		alpha := min(1, float64(age)/float64(150*time.Millisecond))
		if left := 4*time.Second - age; left < 400*time.Millisecond {
			alpha = max(0, float64(left)/float64(400*time.Millisecond))
		}
		bg := p.bg.mix(p.bg.mix(t.color, 0.22), alpha)
		c.fill(x, y, w, 1, bg)
		c.text(x+2, y, t.icon, style{fg: bg.mix(t.color, alpha), bg: bg, hasBg: true, bold: true})
		c.text(x+5, y, t.text, style{fg: bg.mix(p.fg, alpha), bg: bg, hasBg: true}, w-6)
		y--
	}
}

// dialog fades the screen and draws a centered panel over it.
func (m *model) dialog(c *canvas, born time.Time, w, h int, border rgb, title string) (x, y, width int) {
	in := min(1, float64(time.Since(born))/float64(150*time.Millisecond))
	c.fade(0.75 * in)
	w = min(w, m.w-2)
	h = min(h, m.h-2)
	x, y = (m.w-w)/2, max(1, (m.h-h)/2)
	panel := m.p.bg.mix(m.p.fg, 0.05)
	c.fill(x, y, w, h, panel)
	edge := style{fg: panel.mix(border, in), bg: panel, hasBg: true}
	c.box(x, y, w, h, edge, title, edge.strong(), "", style{})
	return x, y, w
}

func (m *model) drawConfirm(c *canvas) {
	p, a := m.p, m.ask
	border := p.accent
	if a.c.Danger {
		border = p.orange
	}
	w := 64
	for _, l := range a.c.Lines {
		w = max(w, min(m.w-4, runewidth.StringWidth(plain(l))+8))
	}
	x, y, w := m.dialog(c, a.born, w, len(a.c.Lines)+6, border, a.c.Title)
	for i, l := range a.c.Lines {
		c.pieces(x+3, y+2+i, p.pieces(l), w-6)
	}
	yes := style{fg: p.bg, bg: border, hasBg: true, bold: true}
	no := style{fg: p.fg, bg: p.bg.mix(p.fg, 0.14), hasBg: true}
	bx, by := x+3, y+len(a.c.Lines)+3
	bx += c.text(bx, by, " y  "+a.c.Yes+" ", yes) + 2
	c.text(bx, by, " n  keep ", no)
}

func (m *model) drawPage(c *canvas) {
	p, pg := m.p, m.page
	w, h := m.w-4, m.h-2
	x, y, w := m.dialog(c, pg.born, w, h, p.accent, pg.title)
	ph := m.pageHeight()
	for i := 0; i < ph && pg.top+i < len(pg.lines); i++ {
		c.pieces(x+2, y+2+i, p.pieces(pg.lines[pg.top+i]), w-4)
	}
	if len(pg.lines) == 0 {
		c.text(x+2, y+2, "Nothing to show.", fg(p.dim))
	}
	note := "esc closes"
	if len(pg.lines) > ph {
		note = fmt.Sprintf("%d–%d of %d · ↑↓ scroll · esc closes", pg.top+1, min(len(pg.lines), pg.top+ph), len(pg.lines))
	}
	c.right(x+w-2, y+h-1, " "+note+" ", style{fg: p.dim, bg: p.bg.mix(p.fg, 0.05), hasBg: true})
}

func (m *model) drawHelp(c *canvas) {
	p := m.p
	keys := [][2]string{
		{"j k  ↑ ↓", "move"},
		{"⇥  1 2 3 4", "services, assets, pipelines, runs"},
		{"/", "filter by name"},
		{"s", "sort"},
		{"click", "a view's name opens it; a total sorts services"},
		{"g  G", "first, last"},
	}
	for _, k := range m.viewKeys() {
		keys = append(keys, [2]string{k[0], k[1]})
	}
	keys = append(keys, [2]string{"q", "quit"})
	x, y, w := m.dialog(c, m.started, 64, len(keys)+5, p.accent, "keys · "+viewNames[m.view])
	for i, k := range keys {
		c.text(x+3, y+2+i, k[0], fg(p.accent).strong())
		c.text(x+17, y+2+i, k[1], fg(p.fg), w-20)
	}
	c.text(x+3, y+3+len(keys), "Every action shows what it will do and waits for y.", fg(p.dim), w-6)
}
