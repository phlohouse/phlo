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
{"run_id":"abcdef0123","assets":["dlt_events"],"status":"failed","started_at":"`+started+`","ended_at":"`+started+`"}]}}`))
	m.take(mustDecode(t, `{"type":"lakehouse","data":{"error":"","assets":[{"id":"dlt_events","fresh":"fresh","facts":[]}],
"pipelines":[{"id":"__ASSET_JOB","name":"Ad-hoc materialization","assets":["dlt_events"],"schedules":[],"runs":[{"run_id":"r1","status":"SUCCESS","seconds":1.5}]}]}}`))
	m.step(10 * time.Second) // past the launch count-up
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

func TestLayoutIsSideBySideOnlyWhenWide(t *testing.T) {
	if plan(120, 40).wide {
		t.Error("120 columns should stack the list and the detail")
	}
	l := plan(170, 50)
	if !l.wide || l.list.y != l.detail.y || l.detail.x <= l.list.x {
		t.Errorf("170 columns should put the detail beside the list: %+v", l)
	}
}

func TestBarsNameEveryColor(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	h := m.cpuHero()
	if len(h.parts) != legendParts+1 {
		t.Fatalf("want the top %d services and other, got %d parts", legendParts, len(h.parts))
	}
	if got := h.parts[legendParts].name; got != "other" {
		t.Errorf("the last part is %q, want other", got)
	}
	for i, pt := range h.parts[:legendParts] {
		if pt.col != m.colorOf(pt.name) {
			t.Errorf("part %d (%s) is not the list's color", i, pt.name)
		}
		if pt.col == m.p.other {
			t.Errorf("part %d (%s) is gray like other", i, pt.name)
		}
	}
	if len(h.legend) != len(h.parts) {
		t.Errorf("%d parts but %d legend entries", len(h.parts), len(h.legend))
	}
}

func TestListIsOrderedByCPUWithStoppedServicesLast(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	var names []string
	for _, r := range m.rows {
		names = append(names, r.svc.Service)
	}
	want := "trino minio postgres nessie dagster setup"
	if strings.Join(names, " ") != want {
		t.Errorf("order %v, want %s", names, want)
	}
}

func TestEveryViewDraws(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	for k, want := range map[key]string{"1": "SERVICES", "2": "ASSETS", "3": "PIPELINES", "4": "RUNS"} {
		m.key(k)
		m.step(time.Second)
		c := m.draw()
		if !strings.HasPrefix(strings.TrimSpace(c.row(m.lay.header.y)), want) {
			t.Errorf("view %s header is %q", k, c.row(m.lay.header.y))
		}
		if !c.contains("CPU · BY SERVICE") || !c.contains("1 RUN FAILED IN 1H") {
			t.Errorf("view %s is missing its bars or status", k)
		}
	}
}

func TestSmallTerminalsDoNotPanic(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	for _, size := range [][2]int{{40, 12}, {80, 24}, {100, 30}, {250, 70}} {
		m.resize(size[0], size[1])
		m.step(time.Second)
		m.draw()
	}
}

func TestMaterializeAsksTheFeedFirst(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	var asked []request
	m.send = func(r request) int { asked = append(asked, r); return len(asked) }
	m.key("2")
	m.key("m")
	if len(asked) != 1 || asked[0].Op != "plan" || asked[0].Action != "materialize" || asked[0].Target != "dlt_events" {
		t.Fatalf("materialize asked %+v", asked)
	}
}

func TestStackPaintsWholeCellsAsBackground(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	c := newCanvas(20, 1, m.p.bg)
	m.stack(c, 0, 0, 20, 1, []part{{0.5, m.p.ramp[0], "a"}}, 0.9)
	whole := c.at(2, 0)
	if whole.ch != ' ' || !whole.st.hasBg || whole.st.bg != m.p.ramp[0] {
		t.Errorf("a whole cell is %q %+v", whole.ch, whole.st)
	}
	if c.at(15, 0).ch != '·' || c.at(19, 0).ch != '╱' {
		t.Errorf("the track is %q", c.row(0))
	}
}

func TestTabsShowAsSpaces(t *testing.T) {
	c := newCanvas(20, 1, hex("#000000"))
	c.text(0, 0, "WARN\tmain", style{})
	if got := c.row(0); got != "WARN main" {
		t.Errorf("got %q", got)
	}
}

func TestReturningToAViewSortsAfresh(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	m.introAt = time.Now().Add(-time.Minute)
	m.key("4")
	// While another view shows, the quietest service becomes the busiest.
	m.take(mustDecode(t, strings.Replace(servicesLine, `"cpu":5,`, `"cpu":90,`, 1)))
	m.step(5 * time.Second)
	m.key("1")
	if got := m.rows[0].svc.Service; got != "dagster" {
		t.Errorf("the busiest service is %s, want dagster first", got)
	}
}

func TestCancelledAndCancellingRunsSaySo(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	started := time.Now().Add(-time.Minute).UTC().Format(time.RFC3339)
	m.take(mustDecode(t, `{"type":"runs","data":{"available":true,"note":"","runs":[
{"run_id":"aaaa000001","assets":["slow"],"status":"running","doing":"cancelling","started_at":"`+started+`"},
{"run_id":"bbbb000002","assets":["slow"],"status":"cancelled","started_at":"`+started+`","ended_at":"`+started+`"}]}}`))
	m.key("4")
	m.step(time.Second)
	c := m.draw()
	if !c.contains("cancelling") || !c.contains("cancelled") {
		t.Errorf("runs view does not say cancelling and cancelled")
	}
	if c.contains("1 RUN FAILED") {
		t.Errorf("a cancelled run counts as failed")
	}
}

func TestScheduleReadsTheSameInListAndDetail(t *testing.T) {
	m, _ := fedModel(t, 170, 50)
	m.take(mustDecode(t, `{"type":"lakehouse","data":{"error":"","assets":[{"id":"slow","fresh":"fresh","facts":[]}],
"pipelines":[{"id":"slow_pipeline","name":"slow_pipeline","assets":["slow"],"schedules":[{"id":"slow_schedule","status":"STOPPED"}],"runs":[]}]}}`))
	m.key("3")
	m.step(time.Second)
	c := m.draw()
	if !c.contains("slow_schedule · paused") || c.contains("stopped") {
		t.Errorf("the pipeline detail does not say paused like the list")
	}
}

func TestDagsterSpellingsReadAsBritish(t *testing.T) {
	if statusWord("CANCELED") != "cancelled" || statusWord("CANCELING") != "cancelling" {
		t.Errorf("got %q and %q", statusWord("CANCELED"), statusWord("CANCELING"))
	}
}
