package main

import (
	"strings"
	"testing"
	"time"
)

func testPalette() palette {
	p := palette{bg: hex("#16181d"), fg: hex("#d8dee9")}
	p.paint()
	return p
}

// row is the text of one canvas row, with trailing spaces trimmed.
func (c *canvas) row(y int) string {
	var b strings.Builder
	for x := 0; x < c.w; x++ {
		if ch := c.at(x, y).ch; ch != 0 {
			b.WriteRune(ch)
		}
	}
	return strings.TrimRight(b.String(), " ")
}

func (c *canvas) contains(s string) bool {
	for y := 0; y < c.h; y++ {
		if strings.Contains(c.row(y), s) {
			return true
		}
	}
	return false
}

func mustDecode(t *testing.T, line string) message {
	t.Helper()
	m, err := decode([]byte(line))
	if err != nil {
		t.Fatalf("decode %s: %v", line, err)
	}
	return m
}

const servicesLine = `{"type":"services","data":{"available":true,"cpus":4,"memory":17179869184,"rows":[
{"service":"trino","container":"fresh-trino-1","state":"running","status":"up","cpu":40,"memory":1073741824,"has_usage":true},
{"service":"minio","container":"fresh-minio-1","state":"running","status":"up","cpu":30,"memory":104857600,"has_usage":true},
{"service":"postgres","container":"fresh-postgres-1","state":"running","status":"up","cpu":20,"memory":209715200,"has_usage":true},
{"service":"nessie","container":"fresh-nessie-1","state":"running","status":"up","cpu":10,"memory":314572800,"has_usage":true},
{"service":"dagster","container":"fresh-dagster-1","state":"running","status":"up","cpu":5,"memory":419430400,"has_usage":true},
{"service":"setup","container":"fresh-setup-1","state":"exited","status":"done","has_usage":false}]}}`

func fedModel(t *testing.T, w, h int) (*model, []request) {
	t.Helper()
	var asked []request
	m := newModel(testPalette(), func(r request) int { asked = append(asked, r); return len(asked) })
	m.resize(w, h)
	m.take(mustDecode(t, `{"type":"hello","data":{"project":"fresh","env":"dev","api_note":"","services_note":"","services_seconds":2}}`))
	m.take(mustDecode(t, servicesLine))
	started := time.Now().Add(-10 * time.Minute).UTC().Format(time.RFC3339)
	m.take(mustDecode(t, `{"type":"runs","data":{"available":true,"note":"","runs":[
{"run_id":"abcdef0123","assets":["dlt_events"],"status":"failed","started_at":"`+started+`","ended_at":"`+started+`","reason":"ConnectionError: the API timed out"}]}}`))
	m.take(mustDecode(t, `{"type":"lakehouse","data":{"error":"","assets":[{"id":"dlt_events","fresh":"fresh","facts":[]}],
"pipelines":[{"id":"__ASSET_JOB","name":"Ad-hoc materialization","assets":["dlt_events"],"schedules":[],"runs":[{"run_id":"r1","status":"SUCCESS","seconds":1.5}]}]}}`))
	return m, asked
}

func TestDecodeKnowsEveryMessage(t *testing.T) {
	for _, line := range []string{
		`{"type":"hello","data":{"project":"p"}}`,
		`{"type":"event","data":{"text":"x","severity":"ok"}}`,
		`{"type":"reply","data":{"id":1,"lines":["a"]}}`,
	} {
		m := mustDecode(t, line)
		if m.hello == nil && m.event == nil && m.reply == nil {
			t.Errorf("%s decoded to nothing", line)
		}
	}
	if _, err := decode([]byte("not json")); err == nil {
		t.Error("a broken line must be an error")
	}
}

func TestFormat(t *testing.T) {
	cases := map[string]string{
		span(450 * time.Millisecond):                  "450ms",
		span(3200 * time.Millisecond):                 "3.2s",
		span(192 * time.Second):                       "3m 12s",
		span(125 * time.Minute):                       "2h 05m",
		plural(1, "run", "runs") + plural(2, "", "s"): "runs",
		short("0123456789"):                           "01234567",
		short("manual__2026-12-24T01:00:00+00:00"):    "2d7295d2",
		statusWord("QUEUED_UP"):                       "queued up",
		ago("", time.Now()):                           "never",
		ago("2026-12-17T10:00:00Z", time.Date(2026, 12, 17, 10, 5, 0, 0, time.UTC)): "5m ago",
	}
	for got, want := range cases {
		if got != want {
			t.Errorf("got %q, want %q", got, want)
		}
	}
}

func TestLayoutPutsThePanelBesideTheListOnlyWhenWide(t *testing.T) {
	if l := plan(120, 40, servicesTab); l.side || l.panel.y <= l.body.y {
		t.Errorf("120 columns should put the panel under the list: %+v", l)
	}
	if l := plan(170, 50, servicesTab); !l.side || l.panel.y != l.body.y || l.panel.x <= l.body.x {
		t.Errorf("170 columns should put the panel beside the list: %+v", l)
	}
	if l := plan(170, 50, overviewTab); l.panel.h != 0 {
		t.Errorf("the overview has no panel: %+v", l)
	}
}

func TestOverviewLeadsWithWhatNeedsAttention(t *testing.T) {
	m, _ := fedModel(t, 120, 40)
	c := m.draw()
	for _, want := range []string{"RUNNING NOW", "Nothing is running.", "NEEDS ATTENTION", "ConnectionError: the API timed out", "SERVICES", "5 of 5 up, 1 setup job finished", "RECENT RUNS"} {
		if !c.contains(want) {
			t.Errorf("the overview does not show %q", want)
		}
	}
	if !c.contains("✗ 1 failing") {
		t.Errorf("the title does not count the failing run: %q", c.row(0))
	}
	// The cursor starts on the first thing to look at: the failed run.
	if it := m.current(); it == nil || it.run == nil || it.run.RunID != "abcdef0123" {
		t.Errorf("the cursor is on %+v", it)
	}
}

func TestAFailureFixedByALaterRunNoLongerNeedsAttention(t *testing.T) {
	m, _ := fedModel(t, 120, 40)
	now := time.Now().UTC().Format(time.RFC3339)
	old := time.Now().Add(-time.Hour).UTC().Format(time.RFC3339)
	m.take(mustDecode(t, `{"type":"runs","data":{"available":true,"runs":[
{"run_id":"bbbb","assets":["dlt_events"],"status":"ok","started_at":"`+now+`","ended_at":"`+now+`"},
{"run_id":"aaaa","assets":["dlt_events"],"status":"failed","started_at":"`+old+`","ended_at":"`+old+`"}]}}`))
	for _, tr := range m.troubles() {
		if tr.it.run != nil {
			t.Errorf("a failure fixed by a later run still needs attention: %+v", tr)
		}
	}
}

func TestEveryTabDraws(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	for k, want := range map[key]string{"1": "RUNNING NOW", "2": "RUN", "3": "ASSET", "4": "PIPELINE", "5": "SERVICE"} {
		m.key(k)
		c := m.draw()
		if !c.contains(want) {
			t.Errorf("tab %s does not show %s", k, want)
		}
		if !strings.Contains(c.row(1), tabNames[tab(k[0]-'1')]) {
			t.Errorf("tab %s: the tab bar is %q", k, c.row(1))
		}
	}
}

func TestSmallTerminalsDoNotPanic(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	for _, k := range []key{"1", "2", "3", "4", "5"} {
		m.key(k)
		for _, size := range [][2]int{{40, 10}, {60, 12}, {80, 24}, {100, 30}, {250, 70}} {
			m.resize(size[0], size[1])
			m.draw()
		}
	}
}

func TestServicesStayInNameOrderWithTroubleFirst(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	m.take(mustDecode(t, strings.Replace(servicesLine, `"service":"nessie","container":"fresh-nessie-1","state":"running","status":"up"`,
		`"service":"nessie","container":"fresh-nessie-1","state":"running","status":"unhealthy"`, 1)))
	m.key("5")
	var names []string
	for _, l := range m.lines {
		if l.it != nil {
			names = append(names, l.it.svc.Service)
		}
	}
	if got := strings.Join(names, " "); got != "nessie dagster minio postgres trino setup" {
		t.Errorf("order %s", got)
	}
}

// keysFor are the keys the footer offers on a tab's first item.
func keysFor(t *testing.T, m *model, k key) []string {
	t.Helper()
	m.key(k)
	m.moveTo(0)
	var out []string
	for _, a := range m.actions(m.current()) {
		out = append(out, a.key+" "+a.label)
	}
	return out
}

func TestTheSameKeysMeanTheSameThingOnEveryTab(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	cases := map[key]string{
		"2": "enter open, r retry",
		"3": "enter open, r materialize",
		"4": "enter open, r launch, p pause schedule",
		"5": "enter output, r restart",
	}
	m.take(mustDecode(t, `{"type":"lakehouse","data":{"error":"","assets":[{"id":"dlt_events","fresh":"fresh","facts":[]}],
"pipelines":[{"id":"nightly","name":"nightly","assets":["dlt_events"],"schedules":[{"id":"nightly_at_2","status":"RUNNING"}],"runs":[]}]}}`))
	for k, want := range cases {
		if got := strings.Join(keysFor(t, m, k), ", "); got != want {
			t.Errorf("tab %s offers %q, want %q", k, got, want)
		}
	}
	started := time.Now().UTC().Format(time.RFC3339)
	m.take(mustDecode(t, `{"type":"runs","data":{"available":true,"runs":[{"run_id":"cccc","assets":["slow"],"status":"running","started_at":"`+started+`"}]}}`))
	if got := strings.Join(keysFor(t, m, "2"), ", "); got != "enter open, c cancel" {
		t.Errorf("a running run offers %q", got)
	}
	// Every key the footer offers is lower case: no shifted letters to remember.
	for _, k := range []key{"2", "3", "4", "5"} {
		for _, a := range keysFor(t, m, k) {
			if strings.ToLower(a) != a {
				t.Errorf("tab %s offers an upper case key %q", k, a)
			}
		}
	}
}

func TestActionsAskTheFeedFirst(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	var asked []request
	m.send = func(r request) int { asked = append(asked, r); return len(asked) }
	m.key("3")
	m.key("r")
	if len(asked) != 1 || asked[0].Op != "plan" || asked[0].Action != "materialize" || asked[0].Target != "dlt_events" {
		t.Fatalf("r on an asset asked %+v", asked)
	}
	m.take(message{reply: &reply{ID: 1, Confirm: &confirmation{Title: "Materialize dlt_events", Yes: "materialize", Token: "t1"}}})
	if m.ask == nil || !m.draw().contains("Materialize dlt_events") {
		t.Fatal("the plan is not shown")
	}
	m.key("enter")
	if len(asked) != 2 || asked[1].Op != "do" || asked[1].Token != "t1" {
		t.Fatalf("confirming asked %+v", asked)
	}
	// The plan went out of date: the fresh one is shown again, with why.
	m.take(message{reply: &reply{ID: 2, Note: "The lakehouse changed.", Confirm: &confirmation{Title: "Materialize dlt_events", Yes: "materialize", Token: "t2"}}})
	if m.ask == nil || m.ask.c.Token != "t2" || !m.draw().contains("The lakehouse changed.") {
		t.Fatalf("an out of date plan is not asked again: %+v", m.ask)
	}
	m.key("esc")
	if m.ask != nil || len(asked) != 2 {
		t.Error("esc must keep things as they are")
	}
}

func TestEnterOnAFailedRunShowsWhyThenItsSteps(t *testing.T) {
	m, _ := fedModel(t, 120, 40)
	var asked []request
	m.send = func(r request) int { asked = append(asked, r); return len(asked) }
	m.key("2") // the panel reads the run's steps
	n := len(asked)
	m.key("enter")
	opened := asked[n:]
	if len(opened) != 2 || opened[0].Op != "why" || opened[1].Op != "tree" {
		t.Fatalf("opening a failed run asked %+v", opened)
	}
	m.take(message{reply: &reply{ID: n + 1, Lines: []string{"Cause  ConnectionError"}}})
	m.take(message{reply: &reply{ID: n + 2, Lines: []string{"dlt_events failed"}}})
	c := m.draw()
	if !c.contains("Cause  ConnectionError") || !c.contains("dlt_events failed") {
		t.Error("the page does not show why and the steps")
	}
	m.key("esc")
	if m.page != nil {
		t.Error("esc does not go back")
	}
}

func TestFilterNarrowsTheList(t *testing.T) {
	m, _ := fedModel(t, 120, 40)
	m.key("5")
	for _, k := range []key{"/", "m", "i", "n", "enter"} {
		m.key(k)
	}
	n := 0
	for _, l := range m.lines {
		if l.it != nil {
			n++
		}
	}
	if n != 1 || m.current().svc.Service != "minio" {
		t.Errorf("filtering by min left %d items", n)
	}
	m.key("esc")
	if m.filter != "" {
		t.Error("esc does not clear the filter")
	}
}

func TestTabsShowAsSpaces(t *testing.T) {
	c := newCanvas(20, 1, hex("#000000"))
	c.text(0, 0, "WARN\tmain", style{})
	if got := c.row(0); got != "WARN main" {
		t.Errorf("got %q", got)
	}
}

func TestCancelledAndCancellingRunsSaySo(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	started := time.Now().Add(-time.Minute).UTC().Format(time.RFC3339)
	m.take(mustDecode(t, `{"type":"runs","data":{"available":true,"note":"","runs":[
{"run_id":"aaaa000001","assets":["slow"],"status":"running","doing":"cancelling","started_at":"`+started+`"},
{"run_id":"bbbb000002","assets":["slow"],"status":"cancelled","started_at":"`+started+`","ended_at":"`+started+`"}]}}`))
	m.key("2")
	c := m.draw()
	if !c.contains("cancelling") || !c.contains("cancelled") {
		t.Errorf("the runs tab does not say cancelling and cancelled")
	}
	if c.contains("failing") {
		t.Errorf("a cancelled run counts as failing")
	}
}

func TestDagsterSpellingsReadAsBritish(t *testing.T) {
	if statusWord("CANCELED") != "cancelled" || statusWord("CANCELING") != "cancelling" || statusWord("STARTED") != "running" {
		t.Errorf("got %q, %q and %q", statusWord("CANCELED"), statusWord("CANCELING"), statusWord("STARTED"))
	}
}

func TestAServiceOutputPageDrawsBeforeAndAfterItsReply(t *testing.T) {
	m, _ := fedModel(t, 120, 40)
	var asked []request
	m.send = func(r request) int { asked = append(asked, r); return len(asked) }
	m.key("5")
	m.key("enter")
	m.draw() // before the feed answers
	if len(asked) == 0 || asked[len(asked)-1].Op != "output" {
		t.Fatalf("opening a service asked %+v", asked)
	}
	m.take(message{reply: &reply{ID: len(asked), Error: "the container is gone"}})
	if c := m.draw(); !c.contains("the container is gone") {
		t.Error("the page does not show the error")
	}
	// A long reply opens at its end, and the last line is on screen.
	m.readPage(m.page)
	lines := make([]string, 200)
	for i := range lines {
		lines[i] = "line " + strings.Repeat("x", i%3) + string(rune('a'+i%26))
	}
	lines[199] = "the very last line"
	m.take(message{reply: &reply{ID: len(asked), Lines: lines}})
	c := m.draw()
	if !c.contains("the very last line") {
		t.Error("a page at its end does not draw its last line")
	}
	if !c.contains("of 200") || !c.contains("–200 of 200") {
		t.Errorf("the page note does not match what is shown: %q", c.row(2))
	}
}

func TestTheCursorStaysOnTheRowChosenWhenARunShowsTwice(t *testing.T) {
	m, _ := fedModel(t, 120, 40)
	// The failed run is under Needs attention and again under Recent runs.
	first := m.cursor
	for i := 0; i < 20; i++ {
		m.key("j")
		if it := m.current(); it != nil && it.run != nil && it.run.RunID == "abcdef0123" && m.cursor != first {
			break
		}
	}
	chosen := m.cursor
	if chosen == first {
		t.Fatal("the run does not show twice on the overview")
	}
	m.take(mustDecode(t, servicesLine))
	if m.cursor != chosen {
		t.Errorf("the cursor moved from line %d to line %d", chosen, m.cursor)
	}
}

func TestASourceThatCannotBeReadIsNeverAllGood(t *testing.T) {
	m, _ := fedModel(t, 120, 40)
	m.take(mustDecode(t, `{"type":"runs","data":{"available":false,"note":"the run journal is locked","runs":[]}}`))
	c := m.draw()
	if c.contains("all good") || c.contains("Nothing needs attention") {
		t.Error("the screen reads as fine while runs cannot be read")
	}
	for _, want := range []string{"runs not readable", "runs cannot be read: the run journal is locked", "Runs cannot be read."} {
		if !c.contains(want) {
			t.Errorf("the overview does not say %q", want)
		}
	}
}

func TestRunKeysAreOnlyTheOnesTheApiAccepts(t *testing.T) {
	m, _ := fedModel(t, 120, 40)
	keys := func(r run) []string {
		var out []string
		for _, a := range m.actions(&item{run: &r}) {
			out = append(out, a.key)
		}
		return out
	}
	cases := map[string]run{
		"enter":   {Status: "ok"},
		"enter ":  {Status: "cancelled"},
		"enter  ": {Status: "running", Doing: "cancelling"},
		"enter c": {Status: "running"},
		"enter r": {Status: "failed"},
	}
	for want, r := range cases {
		if got := strings.Join(keys(r), " "); got != strings.TrimSpace(want) {
			t.Errorf("a %s %s run offers %q", r.Status, r.Doing, got)
		}
	}
}

func TestTheGraphsAreBack(t *testing.T) {
	m, _ := fedModel(t, 150, 46)
	for i := 0; i < 5; i++ {
		m.take(mustDecode(t, servicesLine))
	}
	c := m.draw()
	for _, want := range []string{"NETWORK", "DISK", "RUNS · 24H", "of 4 cores", "■ trino 10.0%", "■ other"} {
		if !c.contains(want) {
			t.Errorf("the overview does not show %q", want)
		}
	}
	m.key("5")
	c = m.draw()
	for _, want := range []string{"CPU", "MEMORY", "now"} {
		if !c.contains(want) {
			t.Errorf("the service panel does not show %q", want)
		}
	}
	// A small screen keeps its rows for what needs attention.
	small, _ := fedModel(t, 80, 24)
	if small.draw().contains("NETWORK") {
		t.Error("a small screen shows the machine tiles")
	}
}

func TestWhatNobodyCountsIsNotShownAsNothing(t *testing.T) {
	m, _ := fedModel(t, 150, 46)
	m.take(mustDecode(t, strings.Replace(servicesLine, `"rows"`, `"not_counted":["network"],"rows"`, 1)))
	if !m.draw().contains("not counted") {
		t.Error("the network shows a number that nobody counted")
	}
	m.key("5")
	if m.draw().contains("net ") {
		t.Error("the service panel shows a network rate that nobody counted")
	}
}

func TestASourceThatWasNeverAttachedIsNeverAllGood(t *testing.T) {
	var asked []request
	m := newModel(testPalette(), func(r request) int { asked = append(asked, r); return len(asked) })
	m.resize(120, 40)
	m.take(mustDecode(t, `{"type":"hello","data":{"project":"fresh","env":"dev","api_note":"phlo-api is not running","services_note":"no container runtime","services_seconds":1}}`))
	m.take(mustDecode(t, `{"type":"runs","data":{"available":true,"note":"","runs":[]}}`))
	c := m.draw()
	if c.contains("all good") || c.contains("Nothing needs attention") {
		t.Error("the screen reads as fine while phlo-api and services were never attached")
	}
	for _, want := range []string{"phlo-api not readable", "phlo-api cannot be read: phlo-api is not running", "services not readable"} {
		if !c.contains(want) {
			t.Errorf("the screen does not say %q", want)
		}
	}
}

func TestOnlyTheKeysInTheHelpDoAnything(t *testing.T) {
	m, _ := fedModel(t, 120, 40)
	before, cursor := m.tab, m.cursor
	for _, k := range []key{"l", "h", "G"} {
		m.key(k)
	}
	if m.tab != before || m.cursor != cursor {
		t.Errorf("keys outside the help moved the screen: tab %d, line %d", m.tab, m.cursor)
	}
	m.key("tab")
	if m.tab != before+1 {
		t.Error("tab does not go to the next tab")
	}
}

func TestANarrowOverviewCountsCPUAgainstEveryCore(t *testing.T) {
	m, _ := fedModel(t, 80, 40)
	// The services use 105% of one core, which is 26% of the 4 cores.
	if c := m.draw(); !c.contains("CPU 26.2% of 4 cores") {
		t.Error("the narrow overview does not divide CPU by the cores")
	}
}

func TestSmallWindowsShowNoClippedWords(t *testing.T) {
	m, _ := fedModel(t, 100, 30)
	c := m.draw()
	if !c.contains("1 failed") || c.contains("fa…") {
		t.Errorf("the runs tile clips its words at 100 columns: %q", c.row(4))
	}
	m.key("5")
	narrow, _ := fedModel(t, 80, 24)
	narrow.key("5")
	c = narrow.draw()
	for y := 0; y < c.h; y++ {
		if row := c.row(y); strings.Contains(row, "SERVICE") && !strings.HasSuffix(row, "UP") {
			t.Errorf("a ports column too narrow to read is drawn: %q", row)
		}
	}
}

func TestAnUnhealthyServiceIsNotCalledDown(t *testing.T) {
	m, _ := fedModel(t, 120, 40)
	m.take(mustDecode(t, strings.Replace(servicesLine, `"service":"trino","container":"fresh-trino-1","state":"running","status":"up"`,
		`"service":"trino","container":"fresh-trino-1","state":"running","status":"unhealthy"`, 1)))
	title := m.draw().row(0)
	if strings.Contains(title, "down") || !strings.Contains(title, "1 unhealthy") {
		t.Errorf("the title reads %q", title)
	}
}
