package main

// The model follows rex-stack's agent monitor (internal/monitor/model.go,
// https://github.com/tornikegomareli/rex-stack, MIT licence, Copyright (c)
// 2026 Tornike Gomareli): rows that glide to their places, numbers that
// follow their readings, an order that changes only when one row clearly
// leads another, and a count-up on launch. See NOTICE-rex-stack.txt.

import (
	"fmt"
	"math"
	"sort"
	"strings"
	"time"
	"unicode/utf8"
)

type view int

const (
	servicesView view = iota
	assetsView
	pipelinesView
	runsView
	nViews
)

var viewNames = [nViews]string{"services", "assets", "pipelines", "runs"}

// The numbers a service row shows, in this order. The runs tile comes after.
const (
	mCPU = iota
	mMem
	mNet
	mDisk
	nMetrics
	runsTile = nMetrics
	nTiles   = nMetrics + 1
)

var metricNames = []string{"cpu", "memory", "network", "disk"}

// What each view can be sorted by, in the order s steps through them.
var sortNames = [nViews][]string{
	{"cpu", "memory", "network", "disk", "name"},
	{"trouble", "name", "written", "rows"},
	{"name", "last run", "failures"},
	{"newest"},
}

const (
	frameEvery = time.Second / 20
	rowEase    = 90 * time.Millisecond
	points     = 300 // readings kept for each line and chart
	intro      = time.Second
	passBy     = 1.15
	treeFresh  = 3 * time.Second // a running run's tree is read again after this
)

// margins are how far ahead a service must also be to pass another.
var margins = [nMetrics]float64{0.5, 16 << 20, 1 << 10, 1 << 10}

// eases are how fast each shown number follows its readings.
var eases = [nMetrics]time.Duration{150 * time.Millisecond, 150 * time.Millisecond, 600 * time.Millisecond, 150 * time.Millisecond}

type metrics [nMetrics]float64

// row is one line of a list: a service, an asset, a pipeline or a run.
type row struct {
	key  string
	svc  *service
	ast  *asset
	pipe *pipeline
	run  *run
}

func (r row) target() metrics {
	if r.svc != nil {
		return r.svc.metrics()
	}
	return metrics{}
}

// shown is where a row is drawn, the numbers it shows now, and when it came.
type shown struct {
	y    float64
	v    metrics
	born time.Time
}

// history is a service's readings, one each time the feed samples, for each metric.
type history [nMetrics][]float64

type confirm struct {
	c    confirmation
	born time.Time
}

type pager struct {
	title string
	lines []string
	top   int
	born  time.Time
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

type tree struct {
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

	view   view
	orders map[view][]string
	rows   []row
	shown  map[string]*shown
	hist   map[string]*history
	svcV   map[string]*metrics // each service's numbers, as shown
	cpuV   float64             // all services' CPU, as shown
	rank   map[string]int      // running services in the list's order
	hueOf  map[string]int      // running services by name: each keeps its color while the list moves

	events []event
	toasts []toast

	cursor, top int
	topY, selY  float64
	w, h        int
	lay         layout
	introAt     time.Time
	started     time.Time
	last        time.Time
	selKey      [nViews]string
	sortBy      [nViews]int
	filter      string
	filtering   bool
	help        bool
	ask         *confirm
	page        *pager
	cv          *canvas
	tabX        [nViews][2]int // where each view's name is in the title

	send    func(request) int
	waiting map[int]func(reply)
	trees   map[string]*tree
}

func newModel(p palette, send func(request) int) *model {
	now := time.Now()
	return &model{p: p, send: send, orders: map[view][]string{}, shown: map[string]*shown{},
		hist: map[string]*history{}, svcV: map[string]*metrics{}, rank: map[string]int{},
		waiting: map[int]func(reply){}, trees: map[string]*tree{}, started: now, last: now}
}

func (m *model) resize(w, h int) {
	if w == m.w && h == m.h {
		return
	}
	m.w, m.h = w, h
	m.lay = plan(w, h)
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
		if m.introAt.IsZero() {
			m.introAt = time.Now()
			if msg.services.Available {
				n := len(msg.services.Rows)
				m.log("●", m.p.green, "", fmt.Sprintf("watching %d %s", n, plural(n, "service", "services")))
			}
		}
		m.svc = msg.services
		m.record()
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
	m.rebuild(false)
	m.wantTree()
}

// ready says whether the screen has anything to show yet.
func (m *model) ready() bool { return m.svc != nil || m.lake != nil || m.rn != nil || m.ended != "" }

func (m *model) feedEvent(e feedEvent) {
	mark, col := "·", m.p.dim
	switch e.Severity {
	case "error":
		mark, col = "▲", m.p.red
	case "warning":
		mark, col = "▲", m.p.yellow
	case "ok":
		mark, col = "●", m.p.green
	case "info":
		mark, col = "◆", m.p.accent
	}
	m.log(mark, col, e.Who, e.Text)
}

const maxEvents = 40

func (m *model) log(mark string, col rgb, who, text string) {
	m.events = append(m.events, event{at: time.Now(), mark: mark, col: col, who: who, text: text})
	if len(m.events) > maxEvents {
		m.events = m.events[len(m.events)-maxEvents:]
	}
}

func (m *model) say(icon, text string, color rgb) {
	m.toasts = append(m.toasts, toast{icon: icon, text: text, color: color, born: time.Now()})
	if len(m.toasts) > 3 {
		m.toasts = m.toasts[len(m.toasts)-3:]
	}
}

func push(h []float64, v float64) []float64 {
	h = append(h, v)
	if len(h) > points {
		h = h[len(h)-points:]
	}
	return h
}

// record adds each service's reading, and all of them together, to its history.
func (m *model) record() {
	seen := map[string]bool{"t": true}
	add := func(key string, v metrics) {
		h := m.hist[key]
		if h == nil {
			h = &history{}
			m.hist[key] = h
		}
		for i := range v {
			h[i] = push(h[i], v[i])
		}
	}
	var total metrics
	for i := range m.svc.Rows {
		s := &m.svc.Rows[i]
		if !s.HasUsage {
			continue
		}
		v := s.metrics()
		for k := range v {
			total[k] += v[k]
		}
		seen["s"+s.Service] = true
		add("s"+s.Service, v)
	}
	if m.svc.Available {
		add("t", total)
	}
	for k := range m.hist {
		if !seen[k] {
			delete(m.hist, k)
		}
	}
}

// interval is how far apart readings are.
func (m *model) interval() time.Duration {
	if m.hello.Interval > 0 {
		return seconds(m.hello.Interval)
	}
	return 2 * time.Second
}

// matches says whether a row passes the filter.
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

// rebuild orders and lists the rows of the current view, then keeps the
// cursor on the same row.
func (m *model) rebuild(full bool) {
	m.rows = m.rows[:0]
	switch m.view {
	case servicesView:
		m.serviceRows(full)
	case assetsView:
		m.assetRows()
	case pipelinesView:
		m.pipelineRows()
	case runsView:
		m.runRows()
	}
	m.place()
	m.restore()
}

func (m *model) serviceRows(full bool) {
	if m.svc == nil {
		return
	}
	byKey := map[string]*service{}
	var keys []string
	for i := range m.svc.Rows {
		s := &m.svc.Rows[i]
		if m.matches(s.Service, s.Container, s.Status, strings.Join(s.Ports, " ")) {
			byKey[s.Service] = s
			keys = append(keys, s.Service)
		}
	}
	k := m.sortBy[servicesView]
	if k == len(metricNames) { // by name
		sort.Strings(keys)
		m.orders[servicesView] = keys
	} else {
		value := func(name string) float64 {
			s := byKey[name]
			// Services that are not running sink below the rest.
			if s.State != "running" {
				return -1
			}
			if v := m.shown[m.rowKey(row{svc: s})]; v != nil {
				return v.v[k]
			}
			return s.metrics()[k]
		}
		m.settle(keys, value, full, margins[k])
	}
	for _, name := range m.orders[servicesView] {
		if s := byKey[name]; s != nil {
			m.rows = append(m.rows, row{key: name, svc: s})
		}
	}
	clear(m.rank)
	n := 0
	for _, r := range m.rows {
		if r.svc.State == "running" {
			m.rank[r.svc.Service] = n
			n++
		}
	}
}

// settle orders items. Unless full is set, it starts from the order on screen
// and moves an item up only past one it clearly leads.
func (m *model) settle(keys []string, value func(string) float64, full bool, margin float64) {
	present := map[string]bool{}
	for _, k := range keys {
		present[k] = true
	}
	var order []string
	have := map[string]bool{}
	if !full {
		for _, k := range m.orders[m.view] {
			if present[k] && !have[k] {
				order = append(order, k)
				have[k] = true
			}
		}
	}
	var added []string
	for _, k := range keys {
		if !have[k] {
			added = append(added, k)
		}
	}
	sort.SliceStable(added, func(i, j int) bool { return value(added[i]) > value(added[j]) })
	for _, k := range added {
		i := sort.Search(len(order), func(i int) bool { return value(order[i]) < value(k) })
		order = append(order[:i], append([]string{k}, order[i:]...)...)
	}
	if !full {
		for range order {
			swapped := false
			for i := 0; i+1 < len(order); i++ {
				a, b := value(order[i]), value(order[i+1])
				// A stopped service never passes a running one, and the
				// reverse is immediate.
				if (b > a*passBy+margin) || (a < 0 && b >= 0) {
					order[i], order[i+1] = order[i+1], order[i]
					swapped = true
				}
			}
			if !swapped {
				break
			}
		}
	}
	m.orders[m.view] = order
}

var freshRank = map[string]int{"stale": 0, "unknown": 1, "fresh": 2}

func (m *model) assetRows() {
	if m.lake == nil || m.lake.Error != "" {
		return
	}
	var list []*asset
	for i := range m.lake.Assets {
		a := &m.lake.Assets[i]
		if m.matches(a.ID, a.Group, a.Layer, a.Kind, a.Fresh) {
			list = append(list, a)
		}
	}
	by := sortNames[assetsView][m.sortBy[assetsView]]
	sort.SliceStable(list, func(i, j int) bool {
		a, b := list[i], list[j]
		switch by {
		case "trouble":
			if freshRank[a.Fresh] != freshRank[b.Fresh] {
				return freshRank[a.Fresh] < freshRank[b.Fresh]
			}
		case "written":
			if a.WrittenAt != b.WrittenAt {
				return a.WrittenAt > b.WrittenAt
			}
		case "rows":
			ra, rb := -1.0, -1.0
			if a.Rows != nil {
				ra = *a.Rows
			}
			if b.Rows != nil {
				rb = *b.Rows
			}
			if ra != rb {
				return ra > rb
			}
		}
		return a.ID < b.ID
	})
	for _, a := range list {
		m.rows = append(m.rows, row{key: a.ID, ast: a})
	}
}

func failures(p *pipeline) int {
	n := 0
	for _, r := range p.Runs {
		if r.Status == "FAILURE" {
			n++
		}
	}
	return n
}

func (m *model) pipelineRows() {
	if m.lake == nil || m.lake.Error != "" {
		return
	}
	var list []*pipeline
	for i := range m.lake.Pipelines {
		p := &m.lake.Pipelines[i]
		if m.matches(p.ID, p.Name, strings.Join(p.Assets, " ")) {
			list = append(list, p)
		}
	}
	by := sortNames[pipelinesView][m.sortBy[pipelinesView]]
	sort.SliceStable(list, func(i, j int) bool {
		a, b := list[i], list[j]
		switch by {
		case "last run":
			la, lb := "", ""
			if len(a.Runs) > 0 {
				la = a.Runs[0].Created
			}
			if len(b.Runs) > 0 {
				lb = b.Runs[0].Created
			}
			if la != lb {
				return la > lb
			}
		case "failures":
			if fa, fb := failures(a), failures(b); fa != fb {
				return fa > fb
			}
		}
		return a.Name < b.Name
	})
	for _, p := range list {
		m.rows = append(m.rows, row{key: p.ID, pipe: p})
	}
}

func (m *model) runRows() {
	if m.rn == nil || !m.rn.Available {
		return
	}
	for i := range m.rn.Runs {
		r := &m.rn.Runs[i]
		if m.matches(r.RunID, strings.Join(r.Assets, " "), r.Status, r.Partition) {
			m.rows = append(m.rows, row{key: r.RunID, run: r})
		}
	}
}

// rowKey names a row on screen. Rows of each view have their own names, so a
// view's rows fade in when it opens.
func (m *model) rowKey(r row) string {
	if r.svc != nil {
		return "s" + r.svc.Service
	}
	return viewNames[m.view][:1] + r.key
}

// place gives new rows a start, where they belong, fading in. Rows that are
// gone are forgotten.
func (m *model) place() {
	now := time.Now()
	seen := map[string]bool{}
	for i, r := range m.rows {
		k := m.rowKey(r)
		seen[k] = true
		if m.shown[k] != nil {
			continue
		}
		born := now
		if !m.introAt.IsZero() && now.Sub(m.introAt) < intro {
			born = now.Add(time.Duration(i) * 25 * time.Millisecond) // rows arrive one after another
		}
		m.shown[k] = &shown{y: float64(i), v: r.target(), born: born}
	}
	for k := range m.shown {
		if !seen[k] {
			delete(m.shown, k)
		}
	}
}

// ease moves v toward target over dt, and stops once within near.
func ease(v *float64, target float64, dt, tau time.Duration, near float64) {
	*v += (target - *v) * (1 - math.Exp(-dt.Seconds()/tau.Seconds()))
	if math.Abs(target-*v) <= near {
		*v = target
	}
}

func near(target float64, i int) float64 {
	if i == mCPU {
		return 0.02
	}
	return max(0.001, math.Abs(target)*0.001)
}

// counting says how far the launch count-up is, eased, and whether it still runs.
func (m *model) counting() (float64, bool) {
	t := float64(time.Since(m.introAt)) / float64(intro)
	if m.introAt.IsZero() || t >= 1 {
		return 1, false
	}
	return 1 - math.Pow(1-t, 3), true
}

// follow moves a shown number toward its reading, or counts it up on launch.
func (m *model) follow(v *float64, target float64, dt, tau time.Duration, near float64) {
	if e, ok := m.counting(); ok {
		*v = target * e
		return
	}
	ease(v, target, dt, tau, near)
}

// step moves rows, numbers and the cursor one frame on.
func (m *model) step(dt time.Duration) {
	for i, r := range m.rows {
		s := m.shown[m.rowKey(r)]
		if s == nil {
			continue
		}
		ease(&s.y, float64(i), dt, rowEase, 0.01)
		t := r.target()
		for k := range t {
			m.follow(&s.v[k], t[k], dt, eases[k], near(t[k], k))
		}
	}
	ease(&m.topY, float64(m.top), dt, rowEase, 0.01)
	ease(&m.selY, float64(m.cursor), dt, rowEase, 0.01)
	if m.svc != nil {
		live := map[string]bool{}
		total := 0.0
		for i := range m.svc.Rows {
			s := &m.svc.Rows[i]
			live[s.Service] = true
			v := m.svcV[s.Service]
			if v == nil {
				v = &metrics{}
				m.svcV[s.Service] = v
			}
			t := s.metrics()
			for k := range t {
				m.follow(&v[k], t[k], dt, eases[k], near(t[k], k))
			}
			total += t[mCPU]
		}
		for k := range m.svcV {
			if !live[k] {
				delete(m.svcV, k)
			}
		}
		m.follow(&m.cpuV, total, dt, 150*time.Millisecond, 0.02)
	}
	for len(m.toasts) > 0 && time.Since(m.toasts[0].born) > 4*time.Second {
		m.toasts = m.toasts[1:]
	}
}

// totals are every service's numbers added up, as shown.
func (m *model) totals() metrics {
	var t metrics
	for _, v := range m.svcV {
		for i := range v {
			t[i] += v[i]
		}
	}
	return t
}

// key handles a key press, and says whether to quit.
func (m *model) key(k key) bool {
	if m.ask != nil {
		switch k {
		case "y":
			m.act(m.ask.c)
			m.ask = nil
		case "n", "esc", "q":
			m.ask = nil
		}
		return false
	}
	if m.page != nil {
		return m.pageKey(k)
	}
	if m.help {
		m.help = false
		return false
	}
	if m.filtering {
		switch k {
		case "esc":
			m.filter, m.filtering = "", false
		case "enter":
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
		m.rebuild(false)
		return false
	}
	half := max(1, m.listHeight()/2)
	switch k {
	case "q", "ctrl+c":
		return true
	case "esc":
		if m.filter != "" {
			m.filter = ""
			m.rebuild(false)
		}
	case "j", "down", "ctrl+n":
		m.moveTo(m.cursor + 1)
	case "k", "up", "ctrl+p":
		m.moveTo(m.cursor - 1)
	case "ctrl+d", "pgdown":
		m.moveTo(m.cursor + half)
	case "ctrl+u", "pgup":
		m.moveTo(m.cursor - half)
	case "g", "home":
		m.moveTo(0)
	case "G", "end":
		m.moveTo(len(m.rows) - 1)
	case "tab":
		m.switchTo((m.view + 1) % nViews)
	case "shift+tab":
		m.switchTo((m.view + nViews - 1) % nViews)
	case "1", "2", "3", "4":
		m.switchTo(view(k[0] - '1'))
	case "s":
		m.sortOn((m.sortBy[m.view] + 1) % len(sortNames[m.view]))
	case "/":
		m.filtering = true
	case "?":
		m.help = true
	default:
		m.viewKey(k)
	}
	return false
}

// viewKey handles the keys of the open view's actions.
func (m *model) viewKey(k key) {
	r, ok := m.current()
	if !ok {
		return
	}
	switch {
	case m.view == servicesView && k == "l":
		m.read("output", r.svc.Container, false, r.svc.Service+" · output")
	case m.view == servicesView && k == "r":
		m.plan("restart", r.svc.Service)
	case m.view == assetsView && k == "m":
		m.plan("materialize", r.ast.ID)
	case m.view == pipelinesView && k == "L":
		m.plan("launch", r.pipe.ID)
	case m.view == pipelinesView && k == "p":
		m.plan("schedule", r.pipe.ID)
	case m.view == runsView && (k == "enter" || k == " "):
		m.read("tree", r.run.RunID, true, "run "+short(r.run.RunID))
	case m.view == runsView && k == "w":
		m.read("why", r.run.RunID, false, "why · run "+short(r.run.RunID))
	case m.view == runsView && k == "c":
		m.plan("cancel", r.run.RunID)
	case m.view == runsView && k == "R":
		m.plan("retry", r.run.RunID)
	}
}

// read asks the feed for text and shows it on a page.
func (m *model) read(op, target string, verbose bool, title string) {
	m.say("…", "reading", m.p.dim)
	id := m.send(request{Op: op, Target: target, Verbose: verbose})
	m.waiting[id] = func(r reply) {
		if r.Error != "" {
			m.say("✕", r.Error, m.p.red)
			return
		}
		if r.Title != "" {
			title = r.Title
		}
		pg := &pager{title: title, lines: r.Lines, born: time.Now()}
		if op == "output" {
			pg.top = max(0, len(r.Lines)-m.pageHeight())
		}
		m.page = pg
	}
}

// plan asks the feed what an action would do; its answer is a question.
func (m *model) plan(action, target string) {
	m.say("…", "checking "+action, m.p.dim)
	id := m.send(request{Op: "plan", Action: action, Target: target})
	m.waiting[id] = func(r reply) {
		switch {
		case r.Error != "":
			m.say("✕", r.Error, m.p.red)
		case r.Confirm != nil:
			m.ask = &confirm{c: *r.Confirm, born: time.Now()}
		case r.Toast != "":
			m.say("·", r.Toast, m.p.dim)
		}
	}
}

// act does what was confirmed.
func (m *model) act(c confirmation) {
	m.say("→", c.Yes+"…", m.p.accent)
	id := m.send(request{Op: "do", Token: c.Token})
	m.waiting[id] = func(r reply) {
		if r.Error != "" {
			m.say("✕", r.Error, m.p.red)
			return
		}
		if r.Toast != "" {
			m.say("✓", r.Toast, m.p.green)
		}
	}
}

// wantTree reads what the selected row's panel shows from the feed: a run's
// tree, or a service's latest output. It is read again when it may have
// changed: a running run's tree, and a service's output, after a few seconds.
func (m *model) wantTree() {
	r, ok := m.current()
	if !ok {
		return
	}
	var op, target string
	var settled bool
	switch {
	case m.view == runsView:
		op, target, settled = "tree", r.run.RunID, r.run.Status != "running"
	case m.view == servicesView && m.lay.wide:
		op, target = "output", r.svc.Container
	default:
		return
	}
	key := op + " " + target
	t := m.trees[key]
	if t != nil && (t.asking || (settled && t.lines != nil) || time.Since(t.at) < treeFresh) {
		return
	}
	if t == nil {
		t = &tree{}
		m.trees[key] = t
	}
	t.asking = true
	id := m.send(request{Op: op, Target: target})
	m.waiting[id] = func(rp reply) {
		t := m.trees[key]
		if t == nil {
			return
		}
		t.asking, t.at = false, time.Now()
		t.lines = rp.Lines
		if rp.Error != "" {
			t.lines = []string{rp.Error}
		}
	}
	if len(m.trees) > 50 {
		for k := range m.trees {
			if k != key {
				delete(m.trees, k)
				break
			}
		}
	}
}

func (m *model) pageHeight() int { return max(1, m.h-6) }

func (m *model) pageKey(k key) bool {
	pg := m.page
	h := m.pageHeight()
	switch k {
	case "q", "esc", "enter":
		m.page = nil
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
		pg.top = len(pg.lines)
	case "ctrl+c":
		return true
	}
	pg.top = max(0, min(pg.top, len(pg.lines)-h))
	return false
}

func (m *model) sortOn(k int) {
	m.sortBy[m.view] = k
	m.rebuild(true)
	if len(sortNames[m.view]) > 1 {
		m.say("↕", "by "+sortNames[m.view][k], m.p.dim)
	}
}

func (m *model) switchTo(v view) {
	if v == m.view || v < 0 || v >= nViews {
		return
	}
	m.view = v
	m.filter, m.filtering = "", false
	m.cursor, m.top, m.topY, m.selY = 0, 0, 0, 0
	// The order kept from the last visit may be minutes old: sort afresh
	// rather than let rows climb past each other one reading at a time.
	m.rebuild(true)
	m.wantTree()
}

// mouse handles a click: a view's name switches to it, a total sorts the
// services by it, and a row is selected.
func (m *model) mouse(e click) {
	switch {
	case m.ask != nil || m.help:
	case m.page != nil:
		if e.button == 65 {
			m.pageKey("down")
		} else if e.button == 64 {
			m.pageKey("up")
		}
	case e.button == 65:
		m.moveTo(m.cursor + 3)
	case e.button == 64:
		m.moveTo(m.cursor - 3)
	case e.button == 0:
		if e.y == m.lay.header.y {
			for i, x := range m.tabX {
				if e.x >= x[0] && e.x < x[1] {
					m.switchTo(view(i))
					return
				}
			}
			return
		}
		if k := m.lay.kpi; m.view == servicesView && e.y >= k.y && e.y < k.y+k.h {
			if i := e.x * nTiles / max(1, m.w); i < nMetrics {
				m.sortOn(i)
			}
			return
		}
		if e.x < m.lay.list.x || e.x >= m.lay.list.x+m.lay.list.w {
			return
		}
		if i := m.rowAt(e.y - m.listTop()); i >= 0 {
			m.moveTo(i)
		}
	}
}

// line is the list line a row is drawn on now.
func (m *model) line(r row) (int, bool) {
	s := m.shown[m.rowKey(r)]
	if s == nil {
		return 0, false
	}
	return int(math.Round(s.y - m.topY)), true
}

func (m *model) rowAt(y int) int {
	if y < 0 || y >= m.listHeight() {
		return -1
	}
	for i, r := range m.rows {
		if l, ok := m.line(r); ok && l == y {
			return i
		}
	}
	return -1
}

func (m *model) current() (row, bool) {
	if m.cursor < 0 || m.cursor >= len(m.rows) {
		return row{}, false
	}
	return m.rows[m.cursor], true
}

// restore keeps the cursor on the same row after the rows change. If that row
// is gone, the cursor stays on the same line.
func (m *model) restore() {
	for i, r := range m.rows {
		if r.key == m.selKey[m.view] {
			m.cursor = i
			m.show()
			return
		}
	}
	m.moveTo(m.cursor)
}

func (m *model) moveTo(i int) {
	m.cursor = max(0, min(i, len(m.rows)-1))
	if r, ok := m.current(); ok {
		m.selKey[m.view] = r.key
	}
	m.show()
	m.wantTree()
}

// show scrolls so that the cursor is on screen.
func (m *model) show() {
	h := m.listHeight()
	if m.cursor < m.top {
		m.top = m.cursor
	}
	if m.cursor >= m.top+h {
		m.top = m.cursor - h + 1
	}
	m.top = max(0, min(m.top, len(m.rows)-h))
}
