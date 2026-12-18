package main

import (
	"fmt"
	"sort"
	"strings"
	"time"
	"unicode/utf8"
)

// tab is one of the screen's pages: the overview, then a list of each kind
// of thing phlo knows.
type tab int

const (
	overviewTab tab = iota
	runsTab
	assetsTab
	pipelinesTab
	servicesTab
	nTabs
)

var tabNames = [nTabs]string{"Overview", "Runs", "Assets", "Pipelines", "Services"}

// The numbers a service has, in this order.
const (
	mCPU = iota
	mMem
	mNet
	mDisk
	nMetrics
)

const (
	frameEvery = time.Second / 10 // the clock, "running for" times and spinners move on
	points     = 120              // readings kept for each service's lines
	panelFresh = 2 * time.Second  // a live panel (a running run, a service's output) is read again after this
	toastFor   = 4 * time.Second
)

type metrics [nMetrics]float64

// item is a thing the cursor can stand on: a run, an asset, a pipeline or a
// service. Every key does the same kind of thing whatever the item is.
type item struct {
	key  string
	svc  *service
	ast  *asset
	pipe *pipeline
	run  *run
}

// line is one line of a tab's body. Lines with an item can be selected; the
// rest are headings, notes and blank lines.
type line struct {
	it   *item
	draw func(c *canvas, x, y, w int, selected bool)
}

// history is a service's readings, one each time the feed samples.
type history [nMetrics][]float64

type confirm struct {
	c confirmation
}

type pager struct {
	title  string
	lines  []string
	top    int
	follow bool // a live page (a running run, a service's output) is read again while open
	op     string
	target string
	at     time.Time
	asking bool
	why    []string // a failed run's cause, above its tree
	toEnd  bool     // the next reading opens at the end (a service's output)
}

type toast struct {
	icon, text string
	color      rgb
	born       time.Time
}

type event struct {
	at        time.Time
	mark      string
	col       rgb
	who, text string
}

type panel struct {
	lines  []string
	at     time.Time
	asking bool
}

type model struct {
	p     palette
	hello hello
	svc   *services
	lake  *lakehouse
	rn    *runs
	ended string // why the feed stopped

	tab     tab
	lines   []line
	cursor  int // index into lines; always a line with an item when there is one
	top     int // first body line on screen
	selKey  [nTabs]string
	moved   [nTabs]bool // the person moved the cursor on this tab; until then it stays on the first item
	hist    map[string]*history
	total   history // the machine's totals
	events  []event
	toast   *toast
	w, h    int
	lay     layout
	started time.Time

	filter    string
	filtering bool
	help      bool
	ask       *confirm
	page      *pager
	cv        *canvas
	tabX      [nTabs][2]int // where each tab's name is in the tab bar

	send    func(request) int
	waiting map[int]func(reply)
	panels  map[string]*panel
}

func newModel(p palette, send func(request) int) *model {
	return &model{p: p, send: send, hist: map[string]*history{},
		waiting: map[int]func(reply){}, panels: map[string]*panel{}, started: time.Now()}
}

func (m *model) resize(w, h int) {
	if w == m.w && h == m.h {
		return
	}
	m.w, m.h = w, h
	m.lay = plan(w, h, m.tab)
	m.show()
}

// take uses a message from the feed.
func (m *model) take(msg message) {
	switch {
	case msg.hello != nil:
		m.hello = *msg.hello
		if m.hello.APINote != "" {
			m.log("▲", m.p.yellow, "phlo-api", m.hello.APINote)
		}
		if m.hello.ServicesNote != "" {
			m.log("▲", m.p.yellow, "services", m.hello.ServicesNote)
		}
	case msg.services != nil:
		m.svc = msg.services
		m.record()
		m.recordTotal()
	case msg.lakehouse != nil:
		m.lake = msg.lakehouse
	case msg.runs != nil:
		m.rn = msg.runs
	case msg.event != nil:
		m.feedEvent(*msg.event)
	case msg.reply != nil:
		if f := m.waiting[msg.reply.ID]; f != nil {
			delete(m.waiting, msg.reply.ID)
			f(*msg.reply)
		}
		return
	case msg.ended != nil:
		m.ended = msg.ended.Error()
		m.log("✕", m.p.red, "", m.ended)
		return
	}
	m.rebuild()
	m.wantPanel()
}

// ready says whether the screen has anything to show yet.
// unreadable is a source the feed could not read, and why.
type unreadable struct{ what, why string }

// unread are the sources that answered with a failure, so the screen never
// reads as all good only because it could not see.
func (m *model) unread() []unreadable {
	var out []unreadable
	if m.rn != nil && !m.rn.Available {
		out = append(out, unreadable{"runs", or(m.rn.Note, "the run journal did not answer")})
	}
	if m.lake != nil && m.lake.Error != "" {
		out = append(out, unreadable{"phlo-api", m.lake.Error})
	}
	if m.svc != nil && !m.svc.Available {
		out = append(out, unreadable{"services", or(m.svc.Note, "the container runtime did not answer")})
	}
	// A source the feed could not attach at all never answers; its note
	// from the start is the only word of it.
	if m.lake == nil && m.hello.APINote != "" {
		out = append(out, unreadable{"phlo-api", m.hello.APINote})
	}
	if m.svc == nil && m.hello.ServicesNote != "" {
		out = append(out, unreadable{"services", m.hello.ServicesNote})
	}
	return out
}

func or(s, otherwise string) string {
	if s == "" {
		return otherwise
	}
	return s
}

func (m *model) ready() bool { return m.svc != nil || m.lake != nil || m.rn != nil || m.ended != "" }

func (m *model) feedEvent(e feedEvent) {
	mark, col := "·", m.p.dim
	switch e.Severity {
	case "error":
		mark, col = "✗", m.p.red
	case "warning":
		mark, col = "▲", m.p.yellow
	case "ok":
		mark, col = "✓", m.p.green
	case "info":
		mark, col = "·", m.p.accent
	}
	at := time.Now()
	if t, ok := when(e.At); ok {
		at = t.Local()
	}
	m.events = append(m.events, event{at: at, mark: mark, col: col, who: e.Who, text: e.Text})
	m.trimEvents()
}

const maxEvents = 50

func (m *model) log(mark string, col rgb, who, text string) {
	m.events = append(m.events, event{at: time.Now(), mark: mark, col: col, who: who, text: text})
	m.trimEvents()
}

func (m *model) trimEvents() {
	if len(m.events) > maxEvents {
		m.events = m.events[len(m.events)-maxEvents:]
	}
}

func (m *model) say(icon, text string, color rgb) {
	m.toast = &toast{icon: icon, text: text, color: color, born: time.Now()}
}

func push(h []float64, v float64) []float64 {
	h = append(h, v)
	if len(h) > points {
		h = h[len(h)-points:]
	}
	return h
}

// record adds each service's reading to its history.
func (m *model) record() {
	seen := map[string]bool{}
	for i := range m.svc.Rows {
		s := &m.svc.Rows[i]
		if !s.HasUsage {
			continue
		}
		seen[s.Service] = true
		h := m.hist[s.Service]
		if h == nil {
			h = &history{}
			m.hist[s.Service] = h
		}
		for k, v := range s.metrics() {
			h[k] = push(h[k], v)
		}
	}
	for k := range m.hist {
		if !seen[k] {
			delete(m.hist, k)
		}
	}
}

// matches says whether an item passes the filter.
func (m *model) matches(texts ...string) bool {
	if m.filter == "" {
		return true
	}
	f := strings.ToLower(m.filter)
	for _, t := range texts {
		if strings.Contains(strings.ToLower(t), f) {
			return true
		}
	}
	return false
}

// rebuild lays out the open tab's lines, then keeps the cursor on the same item.
func (m *model) rebuild() {
	switch m.tab {
	case overviewTab:
		m.lines = m.overviewLines()
	case runsTab:
		m.lines = m.listLines(m.runItems(), m.drawRunRow, runHeader)
	case assetsTab:
		m.lines = m.listLines(m.assetItems(), m.drawAssetRow, assetHeader)
	case pipelinesTab:
		m.lines = m.listLines(m.pipelineItems(), m.drawPipelineRow, pipelineHeader)
	case servicesTab:
		m.lines = m.listLines(m.serviceItems(), m.drawServiceRow, serviceHeader)
	}
	m.restore()
}

// listLines are a list tab's lines: a header, then a row for each item.
func (m *model) listLines(items []*item, draw func(*canvas, int, int, int, *item, bool), header func(*model, *canvas, int, int, int)) []line {
	if len(items) == 0 {
		return nil
	}
	lines := []line{{draw: func(c *canvas, x, y, w int, _ bool) { header(m, c, x, y, w) }}}
	for _, it := range items {
		it := it
		lines = append(lines, line{it: it, draw: func(c *canvas, x, y, w int, sel bool) { draw(c, x, y, w, it, sel) }})
	}
	return lines
}

func (m *model) runItems() []*item {
	var out []*item
	if m.rn == nil || !m.rn.Available {
		return out
	}
	for i := range m.rn.Runs {
		r := &m.rn.Runs[i]
		if m.matches(r.RunID, strings.Join(r.Assets, " "), r.Status, r.Partition, r.Reason) {
			out = append(out, &item{key: "r" + r.RunID, run: r})
		}
	}
	return out
}

var freshRank = map[string]int{"stale": 0, "unknown": 1, "fresh": 2}

func (m *model) assetItems() []*item {
	var out []*item
	if m.lake == nil || m.lake.Error != "" {
		return out
	}
	list := make([]*asset, 0, len(m.lake.Assets))
	for i := range m.lake.Assets {
		a := &m.lake.Assets[i]
		if m.matches(a.ID, a.Group, a.Layer, a.Kind, a.Fresh) {
			list = append(list, a)
		}
	}
	// Stale first, then by name: the order stays put while you read it.
	sort.SliceStable(list, func(i, j int) bool {
		a, b := list[i], list[j]
		if freshRank[a.Fresh] != freshRank[b.Fresh] {
			return freshRank[a.Fresh] < freshRank[b.Fresh]
		}
		return a.ID < b.ID
	})
	for _, a := range list {
		out = append(out, &item{key: "a" + a.ID, ast: a})
	}
	return out
}

func (m *model) pipelineItems() []*item {
	var out []*item
	if m.lake == nil || m.lake.Error != "" {
		return out
	}
	list := make([]*pipeline, 0, len(m.lake.Pipelines))
	for i := range m.lake.Pipelines {
		p := &m.lake.Pipelines[i]
		if m.matches(p.ID, p.Name, strings.Join(p.Assets, " ")) {
			list = append(list, p)
		}
	}
	// Named pipelines first, the orchestrator's ad hoc one last.
	sort.SliceStable(list, func(i, j int) bool {
		a, b := list[i], list[j]
		if adhoc(a) != adhoc(b) {
			return !adhoc(a)
		}
		return a.Name < b.Name
	})
	for _, p := range list {
		out = append(out, &item{key: "p" + p.ID, pipe: p})
	}
	return out
}

func adhoc(p *pipeline) bool { return strings.HasPrefix(p.ID, "__ASSET_JOB") }

var statusRank = map[string]int{"down": 0, "unhealthy": 1, "starting": 2, "up": 3, "done": 4}

func (m *model) serviceItems() []*item {
	var out []*item
	if m.svc == nil {
		return out
	}
	list := make([]*service, 0, len(m.svc.Rows))
	for i := range m.svc.Rows {
		s := &m.svc.Rows[i]
		if m.matches(s.Service, s.Container, s.Status, strings.Join(s.Ports, " ")) {
			list = append(list, s)
		}
	}
	// Trouble first, then by name, so a row never jumps because its CPU moved.
	sort.SliceStable(list, func(i, j int) bool {
		a, b := list[i], list[j]
		if statusRank[a.Status] != statusRank[b.Status] {
			return statusRank[a.Status] < statusRank[b.Status]
		}
		return a.Service < b.Service
	})
	for _, s := range list {
		out = append(out, &item{key: "s" + s.Service, svc: s})
	}
	return out
}

// restore keeps the cursor on the same item after the lines change. If that
// item is gone, the cursor stays near where it was.
func (m *model) restore() {
	if !m.moved[m.tab] {
		// Until the person moves, the cursor is on the first thing to look at,
		// whatever arrives above it.
		m.cursor = m.nearest(0, 1)
		m.remember()
		m.show()
		return
	}
	for i, l := range m.lines {
		if l.it != nil && l.it.key == m.selKey[m.tab] {
			m.cursor = i
			m.show()
			return
		}
	}
	m.cursor = m.nearest(m.cursor, 1)
	m.remember()
	m.show()
}

// nearest is the selectable line at i, or the next one in direction dir, or
// the other way when there is none that way. It is -1 when nothing can be selected.
func (m *model) nearest(i, dir int) int {
	i = max(0, min(i, len(m.lines)-1))
	for j := i; j >= 0 && j < len(m.lines); j += dir {
		if m.lines[j].it != nil {
			return j
		}
	}
	for j := i; j >= 0 && j < len(m.lines); j -= dir {
		if m.lines[j].it != nil {
			return j
		}
	}
	return -1
}

func (m *model) remember() {
	if it := m.current(); it != nil {
		m.selKey[m.tab] = it.key
	}
}

func (m *model) current() *item {
	if m.cursor < 0 || m.cursor >= len(m.lines) {
		return nil
	}
	return m.lines[m.cursor].it
}

// move steps the cursor n selectable lines on (or back, when n is negative).
func (m *model) move(n int) {
	if m.nearest(0, 1) < 0 {
		return
	}
	dir := 1
	if n < 0 {
		dir, n = -1, -n
	}
	m.moved[m.tab] = true
	i := m.cursor
	for ; n > 0; n-- {
		j := i + dir
		for j >= 0 && j < len(m.lines) && m.lines[j].it == nil {
			j += dir
		}
		if j < 0 || j >= len(m.lines) {
			break
		}
		i = j
	}
	m.cursor = i
	m.remember()
	m.show()
	m.wantPanel()
}

func (m *model) moveTo(i int) {
	dir := 1
	if i >= len(m.lines)-1 {
		dir = -1
	}
	if j := m.nearest(i, dir); j >= 0 {
		m.moved[m.tab] = true
		m.cursor = j
		m.remember()
		m.show()
		m.wantPanel()
	}
}

// show scrolls so that the cursor is on screen, with its heading when it has one.
func (m *model) show() {
	h := m.bodyHeight()
	if m.cursor >= 0 {
		if m.cursor < m.top {
			m.top = m.cursor
			// Keep the heading or blank line just above in view.
			for m.top > 0 && m.lines[m.top-1].it == nil && m.cursor-m.top < 2 {
				m.top--
			}
		}
		if m.cursor >= m.top+h {
			m.top = m.cursor - h + 1
		}
	}
	m.top = max(0, min(m.top, len(m.lines)-h))
}

func (m *model) bodyHeight() int { return max(1, m.lay.body.h) }

func (m *model) switchTo(t tab) {
	if t == m.tab || t < 0 || t >= nTabs {
		return
	}
	m.tab = t
	m.filter, m.filtering = "", false
	m.lay = plan(m.w, m.h, t)
	m.cursor, m.top = 0, 0
	m.rebuild()
	m.wantPanel()
}

// key handles a key press, and says whether to quit.
func (m *model) key(k key) bool {
	if k == "ctrl+c" {
		return true
	}
	if m.ask != nil {
		switch k {
		case "y", "enter":
			m.act(m.ask.c)
			m.ask = nil
		case "n", "esc", "q":
			m.ask = nil
		}
		return false
	}
	if m.help {
		m.help = false
		return false
	}
	if m.page != nil {
		m.pageKey(k)
		return false
	}
	if m.filtering {
		switch k {
		case "esc":
			m.filter, m.filtering = "", false
		case "enter", "down", "up":
			m.filtering = false
		case "backspace":
			if r := []rune(m.filter); len(r) > 0 {
				m.filter = string(r[:len(r)-1])
			}
		case "ctrl+u":
			m.filter = ""
		default:
			if utf8.RuneCountInString(string(k)) == 1 {
				m.filter += string(k)
			}
		}
		m.rebuild()
		return false
	}
	half := max(1, m.bodyHeight()/2)
	switch k {
	case "q":
		return true
	case "esc":
		if m.filter != "" {
			m.filter = ""
			m.rebuild()
		}
	case "j", "down":
		m.move(1)
	case "k", "up":
		m.move(-1)
	case "pgdown", "ctrl+d", " ":
		m.move(half)
	case "pgup", "ctrl+u":
		m.move(-half)
	case "g", "home":
		m.moveTo(0)
	case "G", "end":
		m.moveTo(len(m.lines) - 1)
	case "tab", "right", "l":
		m.switchTo((m.tab + 1) % nTabs)
	case "shift+tab", "left", "h":
		m.switchTo((m.tab + nTabs - 1) % nTabs)
	case "1", "2", "3", "4", "5":
		m.switchTo(tab(k[0] - '1'))
	case "/":
		if m.tab != overviewTab {
			m.filtering = true
		}
	case "?":
		m.help = true
	default:
		m.itemKey(k)
	}
	return false
}

// action is something a key does to the selected item.
type action struct {
	key, label string
	do         func()
}

// actions are what the keys do to an item, in the order the key line shows
// them. The same keys mean the same kind of thing for every item: enter opens
// it, r runs it again, c cancels it, p pauses its schedule.
func (m *model) actions(it *item) []action {
	if it == nil {
		return nil
	}
	var out []action
	switch {
	case it.run != nil:
		r := it.run
		out = append(out, action{"enter", "open", func() { m.open(it) }})
		// Only what phlo-api accepts: cancel a run that is running and not
		// already being cancelled, retry a run that failed.
		switch {
		case r.Status == "running" && r.Doing != "cancelling":
			out = append(out, action{"c", "cancel", func() { m.plan("cancel", r.RunID) }})
		case r.Status == "failed":
			out = append(out, action{"r", "retry", func() { m.plan("retry", r.RunID) }})
		}
	case it.ast != nil:
		out = append(out, action{"enter", "open", func() { m.open(it) }})
		out = append(out, action{"r", "materialize", func() { m.plan("materialize", it.ast.ID) }})
	case it.pipe != nil:
		p := it.pipe
		out = append(out, action{"enter", "open", func() { m.open(it) }})
		if !adhoc(p) {
			out = append(out, action{"r", "launch", func() { m.plan("launch", p.ID) }})
		}
		if len(p.Schedules) > 0 {
			word := "pause"
			if p.Schedules[0].Status != "RUNNING" {
				word = "resume"
			}
			out = append(out, action{"p", word + " schedule", func() { m.plan("schedule", p.ID) }})
		}
	case it.svc != nil:
		s := it.svc
		out = append(out, action{"enter", "output", func() { m.open(it) }})
		out = append(out, action{"r", "restart", func() { m.plan("restart", s.Service) }})
	}
	return out
}

func (m *model) itemKey(k key) {
	for _, a := range m.actions(m.current()) {
		if string(k) == a.key {
			a.do()
			return
		}
	}
}

// open shows an item on a whole page: a run's steps (with why it failed), a
// service's output, an asset's facts or a pipeline's runs.
func (m *model) open(it *item) {
	switch {
	case it.run != nil:
		r := it.run
		pg := &pager{title: "run " + short(r.RunID) + " · " + strings.Join(r.Assets, ", "), op: "tree", target: r.RunID,
			follow: r.Status == "running"}
		m.page = pg
		if r.Status == "failed" {
			id := m.send(request{Op: "why", Target: r.RunID})
			m.waiting[id] = func(rp reply) {
				if rp.Error == "" {
					pg.why = rp.Lines
				}
			}
		}
		m.readPage(pg)
	case it.svc != nil:
		pg := &pager{title: it.svc.Service + " · output", op: "output", target: it.svc.Container, follow: true, toEnd: true}
		m.page = pg
		m.readPage(pg)
	case it.ast != nil:
		m.page = &pager{title: it.ast.ID, lines: m.assetPage(it.ast)}
	case it.pipe != nil:
		m.page = &pager{title: it.pipe.Name, lines: m.pipelinePage(it.pipe)}
	}
}

// readPage asks the feed for a live page's text.
func (m *model) readPage(pg *pager) {
	pg.asking = true
	id := m.send(request{Op: pg.op, Target: pg.target})
	m.waiting[id] = func(r reply) {
		pg.asking, pg.at = false, time.Now()
		// A page at its end stays at its end as lines arrive.
		atEnd := pg.toEnd || pg.top >= len(pg.all())-m.pageHeight()
		pg.toEnd = false
		if r.Error != "" {
			pg.lines = []string{r.Error}
		} else {
			pg.lines = r.Lines
		}
		if pg.op == "output" && atEnd {
			pg.top = len(pg.all())
		}
		pg.top = max(0, min(pg.top, len(pg.all())-m.pageHeight()))
	}
}

// all is what a page shows: a failed run's cause, then its steps.
func (pg *pager) all() []string {
	if len(pg.why) == 0 {
		return pg.lines
	}
	out := append([]string{}, pg.why...)
	out = append(out, "", "\x1b[2m── steps ──\x1b[0m", "")
	return append(out, pg.lines...)
}

func (m *model) pageHeight() int { return max(1, m.h-4) }

func (m *model) pageKey(k key) {
	pg := m.page
	h := m.pageHeight()
	n := len(pg.all())
	switch k {
	case "q", "esc", "enter", "backspace", "left", "h":
		m.page = nil
		return
	case "j", "down":
		pg.top++
	case "k", "up":
		pg.top--
	case "pgdown", "ctrl+d", " ":
		pg.top += h / 2
	case "pgup", "ctrl+u":
		pg.top -= h / 2
	case "g", "home":
		pg.top = 0
	case "G", "end":
		pg.top = n
	}
	pg.top = max(0, min(pg.top, n-h))
}

// plan asks the feed what an action would do; its answer is a question.
func (m *model) plan(action, target string) {
	m.say("…", "checking", m.p.dim)
	id := m.send(request{Op: "plan", Action: action, Target: target})
	m.waiting[id] = func(r reply) {
		switch {
		case r.Error != "":
			m.say("✗", r.Error, m.p.red)
		case r.Confirm != nil:
			m.toast = nil
			m.ask = &confirm{c: *r.Confirm}
		case r.Toast != "":
			m.say("·", r.Toast, m.p.dim)
		}
	}
}

// act does what was confirmed.
func (m *model) act(c confirmation) {
	m.say("…", c.Yes+"…", m.p.accent)
	id := m.send(request{Op: "do", Token: c.Token})
	m.waiting[id] = func(r reply) {
		switch {
		case r.Error != "":
			m.say("✗", r.Error, m.p.red)
		case r.Confirm != nil:
			// The plan went out of date: the fresh one, with why it asks again.
			c := *r.Confirm
			if r.Note != "" {
				c.Lines = append([]string{"\x1b[33m" + r.Note + "\x1b[0m", ""}, c.Lines...)
			}
			m.toast = nil
			m.ask = &confirm{c: c}
		case r.Toast != "":
			m.say("✓", r.Toast, m.p.green)
		}
	}
}

// wantPanel reads what the selected item's panel shows from the feed: a
// run's steps, or a service's latest output. A running run's steps and a
// service's output are read again every couple of seconds.
func (m *model) wantPanel() {
	if m.lay.panel.h == 0 {
		return
	}
	it := m.current()
	if it == nil {
		return
	}
	var op, target string
	var settled bool
	switch {
	case it.run != nil:
		op, target, settled = "tree", it.run.RunID, it.run.Status != "running"
	case it.svc != nil:
		op, target = "output", it.svc.Container
	default:
		return
	}
	k := op + " " + target
	p := m.panels[k]
	if p != nil && (p.asking || (settled && p.lines != nil) || time.Since(p.at) < panelFresh) {
		return
	}
	if p == nil {
		p = &panel{}
		m.panels[k] = p
	}
	p.asking = true
	id := m.send(request{Op: op, Target: target})
	m.waiting[id] = func(rp reply) {
		p.asking, p.at = false, time.Now()
		p.lines = rp.Lines
		if rp.Error != "" {
			p.lines = []string{rp.Error}
		}
	}
	if len(m.panels) > 50 {
		for key := range m.panels {
			if key != k {
				delete(m.panels, key)
				break
			}
		}
	}
}

// tick moves the clock on: live pages and panels are read again, and an old toast goes.
func (m *model) tick() {
	if m.toast != nil && time.Since(m.toast.born) > toastFor {
		m.toast = nil
	}
	if pg := m.page; pg != nil && pg.follow && !pg.asking && time.Since(pg.at) > panelFresh {
		m.readPage(pg)
	}
	m.wantPanel()
}

// mouse handles a click or the wheel: a tab's name opens it, a row is
// selected, and a click on the selected row opens it.
func (m *model) mouse(e click) {
	switch {
	case m.ask != nil || m.help:
	case m.page != nil:
		if e.button == 65 {
			m.pageKey("down")
			m.pageKey("down")
			m.pageKey("down")
		} else if e.button == 64 {
			m.pageKey("up")
			m.pageKey("up")
			m.pageKey("up")
		}
	case e.button == 65:
		m.move(3)
	case e.button == 64:
		m.move(-3)
	case e.button == 0:
		if e.y == m.lay.tabs.y {
			for i, x := range m.tabX {
				if e.x >= x[0] && e.x < x[1] {
					m.switchTo(tab(i))
					return
				}
			}
			return
		}
		b := m.lay.body
		if e.x < b.x || e.x >= b.x+b.w || e.y < b.y || e.y >= b.y+b.h {
			return
		}
		i := m.top + e.y - b.y
		if i < 0 || i >= len(m.lines) || m.lines[i].it == nil {
			return
		}
		if i == m.cursor {
			m.open(m.lines[i].it)
			return
		}
		m.moved[m.tab] = true
		m.cursor = i
		m.remember()
		m.wantPanel()
	}
}

// attention is something that needs a person to look at it, for the overview.
type attention struct {
	it    *item
	mark  string
	col   rgb
	name  string
	state string
	why   string
}

// troubles are what needs looking at now: the last failed run of each set of
// assets (when no later run of them succeeded), stale assets, and services
// that are down or unhealthy.
func (m *model) troubles() []attention {
	var out []attention
	p := m.p
	if m.svc != nil {
		for i := range m.svc.Rows {
			s := &m.svc.Rows[i]
			if !s.trouble() {
				continue
			}
			why := s.Health
			switch {
			case s.OOM:
				why = "ran out of memory"
			case s.ExitCode != nil && s.Status == "down":
				why = fmt.Sprintf("exited with code %d", *s.ExitCode)
			}
			if s.Restarts > 0 {
				why += fmt.Sprintf(" · restarted %d %s", s.Restarts, plural(s.Restarts, "time", "times"))
			}
			out = append(out, attention{&item{key: "!s" + s.Service, svc: s}, "✗", p.red, s.Service, s.Status, strings.TrimPrefix(why, " · ")})
		}
	}
	if m.rn != nil {
		seen := map[string]bool{}
		for i := range m.rn.Runs { // newest first
			r := &m.rn.Runs[i]
			what := strings.Join(r.Assets, ",")
			if seen[what] {
				continue
			}
			if r.Status == "ok" || r.Status == "failed" {
				seen[what] = true
			}
			if r.Status != "failed" {
				continue
			}
			name := strings.Join(r.Assets, ", ")
			if name == "" {
				name = "run " + short(r.RunID)
			}
			why := r.Reason
			if why == "" {
				why = "enter shows why"
			}
			out = append(out, attention{&item{key: "!r" + r.RunID, run: r}, "✗", p.red, name,
				"failed " + ago(r.EndedAt, time.Now()), why})
		}
	}
	if m.lake != nil && m.lake.Error == "" {
		for i := range m.lake.Assets {
			a := &m.lake.Assets[i]
			if a.Fresh != "stale" {
				continue
			}
			why := a.Reason
			if why == "" {
				why = "last written " + ago(a.WrittenAt, time.Now())
			}
			out = append(out, attention{&item{key: "!a" + a.ID, ast: a}, "▲", p.yellow, a.ID, "stale", why})
		}
	}
	return out
}

// running are the runs that have not finished, oldest first.
func (m *model) running() []*run {
	var out []*run
	if m.rn == nil {
		return out
	}
	for i := len(m.rn.Runs) - 1; i >= 0; i-- {
		if r := &m.rn.Runs[i]; r.Status == "running" {
			out = append(out, r)
		}
	}
	return out
}

func (m *model) failedToday() int {
	if m.rn == nil {
		return 0
	}
	n := 0
	for _, r := range m.rn.Runs {
		if r.Status == "failed" {
			n++
		}
	}
	return n
}
