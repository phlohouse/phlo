package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"io"
	"os/exec"
	"slices"
	"strings"
	"sync"
	"time"
)

// The feed is the phlo process that reads the lakehouse: it writes one JSON
// message a line on its stdout and takes requests, one JSON line each, on its
// stdin. The screen only draws what the feed says and asks it to act.

type envelope struct {
	Type string          `json:"type"`
	Data json.RawMessage `json:"data"`
}

type hello struct {
	Project      string  `json:"project"`
	Env          string  `json:"env"`
	APINote      string  `json:"api_note"`
	ServicesNote string  `json:"services_note"`
	Interval     float64 `json:"services_seconds"`
}

type service struct {
	Service     string   `json:"service"`
	Container   string   `json:"container"`
	State       string   `json:"state"`
	Status      string   `json:"status"` // up, starting, unhealthy, done or down
	Health      string   `json:"health"`
	Restarts    int      `json:"restarts"`
	ExitCode    *int     `json:"exit_code"`
	OOM         bool     `json:"oom"`
	Uptime      *float64 `json:"uptime"`
	Ports       []string `json:"ports"`
	CPU         float64  `json:"cpu"`
	Memory      float64  `json:"memory"`
	MemoryLimit float64  `json:"memory_limit"`
	NetIn       float64  `json:"net_in"`
	NetOut      float64  `json:"net_out"`
	DiskRead    float64  `json:"disk_read"`
	DiskWrite   float64  `json:"disk_write"`
	HasUsage    bool     `json:"has_usage"`
}

func (s *service) metrics() metrics {
	return metrics{s.CPU, s.Memory, s.NetIn + s.NetOut, s.DiskRead + s.DiskWrite}
}

// counts says whether there are numbers for a metric at all.
func (s *services) counts(k int) bool {
	return !(k == mNet && slices.Contains(s.NotCounted, "network") ||
		k == mDisk && slices.Contains(s.NotCounted, "disk"))
}

// trouble says whether the service needs looking at.
func (s *service) trouble() bool { return s.Status == "down" || s.Status == "unhealthy" }

type services struct {
	Available bool    `json:"available"`
	Note      string  `json:"note"`
	CPUs      int     `json:"cpus"`
	Memory    float64 `json:"memory"`
	// What nobody counts here: "network", "disk".
	NotCounted []string  `json:"not_counted"`
	Rows       []service `json:"rows"`
}

type fact struct {
	Label string `json:"label"`
	Value string `json:"value"`
}

type asset struct {
	ID          string   `json:"id"`
	Group       string   `json:"group"`
	Layer       string   `json:"layer"`
	Kind        string   `json:"kind"`
	Description string   `json:"description"`
	Fresh       string   `json:"fresh"` // fresh, stale or unknown
	Reason      string   `json:"fresh_reason"`
	WrittenAt   string   `json:"written_at"`
	WrittenBy   string   `json:"written_by"` // a run, or the table's last commit
	Rows        *float64 `json:"rows"`
	Size        *float64 `json:"size"`
	Facts       []fact   `json:"facts"`
}

type pipelineRun struct {
	RunID   string   `json:"run_id"`
	Status  string   `json:"status"`
	Created string   `json:"created_at"`
	Seconds *float64 `json:"seconds"`
}

type schedule struct {
	ID     string `json:"id"`
	Status string `json:"status"`
}

type pipeline struct {
	ID          string        `json:"id"`
	Name        string        `json:"name"`
	Description string        `json:"description"`
	Owners      []string      `json:"owners"`
	Assets      []string      `json:"assets"`
	Schedules   []schedule    `json:"schedules"`
	Runs        []pipelineRun `json:"runs"`
}

type lakehouse struct {
	Error     string     `json:"error"`
	Assets    []asset    `json:"assets"`
	Pipelines []pipeline `json:"pipelines"`
}

type run struct {
	RunID     string   `json:"run_id"`
	Assets    []string `json:"assets"`
	Status    string   `json:"status"` // ok, failed or running
	StartedAt string   `json:"started_at"`
	EndedAt   string   `json:"ended_at"`
	Partition string   `json:"partition"`
	Doing     string   `json:"doing"`
	ElapsedMs *float64 `json:"elapsed_ms"`
	Usual     string   `json:"usual"`
	Slow      bool     `json:"slow"`
	Orchestr  string   `json:"orchestrator_status"`
	Reason    string   `json:"reason"` // why a failed run failed, in one line
}

type runs struct {
	Available bool   `json:"available"`
	Note      string `json:"note"`
	Runs      []run  `json:"runs"`
}

type feedEvent struct {
	At       string `json:"at"`
	Severity string `json:"severity"` // error, warning, ok or info
	Who      string `json:"who"`
	Text     string `json:"text"`
}

type confirmation struct {
	Title  string   `json:"title"`
	Lines  []string `json:"lines"`
	Yes    string   `json:"yes"`
	Token  string   `json:"token"`
	Danger bool     `json:"danger"`
}

type reply struct {
	ID      int           `json:"id"`
	Error   string        `json:"error"`
	Title   string        `json:"title"`
	Lines   []string      `json:"lines"`
	Confirm *confirmation `json:"confirm"`
	Toast   string        `json:"toast"`
	Note    string        `json:"note"` // why a confirmed action asks again
}

type request struct {
	ID      int    `json:"id"`
	Op      string `json:"op"`
	Action  string `json:"action,omitempty"`
	Target  string `json:"target,omitempty"`
	Token   string `json:"token,omitempty"`
	Verbose bool   `json:"verbose,omitempty"`
}

// message is one decoded line of the feed.
type message struct {
	hello     *hello
	services  *services
	lakehouse *lakehouse
	runs      *runs
	event     *feedEvent
	reply     *reply
	ended     error // the feed stopped; the error says why
}

func decode(line []byte) (message, error) {
	var e envelope
	if err := json.Unmarshal(line, &e); err != nil {
		return message{}, err
	}
	var m message
	var target any
	switch e.Type {
	case "hello":
		m.hello = &hello{}
		target = m.hello
	case "services":
		m.services = &services{}
		target = m.services
	case "lakehouse":
		m.lakehouse = &lakehouse{}
		target = m.lakehouse
	case "runs":
		m.runs = &runs{}
		target = m.runs
	case "event":
		m.event = &feedEvent{}
		target = m.event
	case "reply":
		m.reply = &reply{}
		target = m.reply
	default:
		return message{}, fmt.Errorf("unknown message %q", e.Type)
	}
	return m, json.Unmarshal(e.Data, target)
}

// feed runs the phlo process and passes its messages on.
type feed struct {
	cmd    *exec.Cmd
	in     io.WriteCloser
	mu     sync.Mutex
	next   int
	stderr *tail
	exited chan struct{} // closed once the process has ended
}

// tail keeps the last lines a process wrote, to say why it stopped.
type tail struct {
	mu    sync.Mutex
	lines []string
}

func (t *tail) Write(b []byte) (int, error) {
	t.mu.Lock()
	defer t.mu.Unlock()
	for _, l := range strings.Split(strings.TrimRight(string(b), "\n"), "\n") {
		if strings.TrimSpace(l) != "" {
			t.lines = append(t.lines, l)
		}
	}
	if len(t.lines) > 20 {
		t.lines = t.lines[len(t.lines)-20:]
	}
	return len(b), nil
}

func (t *tail) last() string {
	t.mu.Lock()
	defer t.mu.Unlock()
	if len(t.lines) == 0 {
		return ""
	}
	return t.lines[len(t.lines)-1]
}

func startFeed(args []string, out chan<- message) (*feed, error) {
	cmd := exec.Command(args[0], args[1:]...)
	in, err := cmd.StdinPipe()
	if err != nil {
		return nil, err
	}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	f := &feed{cmd: cmd, in: in, stderr: &tail{}, exited: make(chan struct{})}
	// What the feed prints for people must not land on the screen.
	cmd.Stderr = f.stderr
	if err := cmd.Start(); err != nil {
		return nil, err
	}
	go func() {
		read(stdout, out)
		err := cmd.Wait()
		close(f.exited)
		why := "the feed stopped"
		if last := f.stderr.last(); last != "" {
			why += ": " + last
		} else if err != nil {
			why += ": " + err.Error()
		}
		out <- message{ended: fmt.Errorf("%s", why)}
	}()
	return f, nil
}

// read decodes each line of r until it ends. A line that is not a message is
// skipped: the feed's own output is never fatal to the screen.
func read(r io.Reader, out chan<- message) {
	sc := bufio.NewScanner(r)
	sc.Buffer(make([]byte, 1<<20), 64<<20)
	for sc.Scan() {
		if m, err := decode(sc.Bytes()); err == nil {
			out <- m
		}
	}
}

// ask sends a request and returns its id; the reply carries the same id.
func (f *feed) ask(r request) int {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.next++
	r.ID = f.next
	b, _ := json.Marshal(r)
	f.in.Write(append(b, '\n'))
	return r.ID
}

// close ends the feed. Its stdin closing is its cue to stop the programs it
// started, which can take it a few seconds (the runtime's stats get two to
// end); it is killed only if it has not stopped by then.
const feedStopSeconds = 5

func (f *feed) close() {
	f.in.Close()
	if f.cmd.Process == nil {
		return
	}
	select {
	case <-f.exited:
	case <-time.After(feedStopSeconds * time.Second):
		f.cmd.Process.Kill()
	}
}
