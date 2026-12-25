package main

import (
	"crypto/sha1"
	"fmt"
	"math"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// The ways numbers are written. size, rate, percent and figure follow
// rex-stack's agent monitor (internal/monitor/view.go, MIT, Copyright (c)
// 2026 Tornike Gomareli).

func percent(v float64) string {
	switch {
	case v < 0.05:
		return "·"
	case v >= 100:
		return fmt.Sprintf("%.0f%%", v)
	}
	return fmt.Sprintf("%.1f%%", v)
}

func rate(v float64) string {
	if v < 0.5 {
		return "·"
	}
	return size(v)
}

// size writes bytes as 0, 820, 4.0K, 12K, 1.2M or 3.1G.
func size(b float64) string {
	units := []string{"", "K", "M", "G", "T"}
	i := 0
	for b >= 1000 && i < len(units)-1 {
		b /= 1024
		i++
	}
	switch {
	case b < 0.5 && i == 0:
		return "0"
	case i == 0 || b >= 10:
		return fmt.Sprintf("%.0f%s", b, units[i])
	}
	return fmt.Sprintf("%.1f%s", b, units[i])
}

// count writes a count with thousands grouped, or 1.2M once it is long.
func count(v float64) string {
	switch {
	case v >= 10_000_000:
		return fmt.Sprintf("%.0fM", v/1e6)
	case v >= 1_000_000:
		return fmt.Sprintf("%.1fM", v/1e6)
	}
	s := strconv.FormatInt(int64(math.Round(v)), 10)
	var b strings.Builder
	for i, r := range s {
		if i > 0 && (len(s)-i)%3 == 0 {
			b.WriteByte(',')
		}
		b.WriteRune(r)
	}
	return b.String()
}

// span writes a length of time as 450ms, 12s, 3m 12s, 2h 05m or 3d 4h.
func span(d time.Duration) string {
	switch {
	case d < 0:
		return "·"
	case d < time.Second:
		return fmt.Sprintf("%dms", d.Milliseconds())
	case d < 10*time.Second:
		return fmt.Sprintf("%.1fs", d.Seconds())
	case d < time.Minute:
		return fmt.Sprintf("%ds", int(d.Seconds()))
	case d < time.Hour:
		return fmt.Sprintf("%dm %02ds", int(d.Minutes()), int(d.Seconds())%60)
	case d < 24*time.Hour:
		return fmt.Sprintf("%dh %02dm", int(d.Hours()), int(d.Minutes())%60)
	}
	return fmt.Sprintf("%dd %dh", int(d.Hours())/24, int(d.Hours())%24)
}

func seconds(s float64) time.Duration { return time.Duration(s * float64(time.Second)) }

// when reads a time the feed sent.
func when(s string) (time.Time, bool) {
	if s == "" {
		return time.Time{}, false
	}
	for _, layout := range []string{time.RFC3339Nano, "2006-01-02T15:04:05.999999999", "2006-01-02 15:04:05.999999999Z07:00"} {
		if t, err := time.Parse(layout, s); err == nil {
			return t, true
		}
	}
	return time.Time{}, false
}

// ago writes how long ago s was, as 12s ago, 5m ago or 2h ago.
func ago(s string, now time.Time) string {
	t, ok := when(s)
	if !ok {
		return "never"
	}
	d := now.Sub(t)
	switch {
	case d < 5*time.Second:
		return "just now"
	case d < time.Minute:
		return fmt.Sprintf("%ds ago", int(d.Seconds()))
	case d < time.Hour:
		return fmt.Sprintf("%dm ago", int(d.Minutes()))
	case d < 48*time.Hour:
		return fmt.Sprintf("%dh ago", int(d.Hours()))
	}
	return fmt.Sprintf("%dd ago", int(d.Hours())/24)
}

func plural(n int, one, many string) string {
	if n == 1 {
		return one
	}
	return many
}

var kindPrefixed = regexp.MustCompile(`^[a-z_]+__\S`)

// short is eight characters that name a run, as phlo's short_run_id writes them.
// Airflow's ids (manual__<time>) all start alike, so theirs come from a hash.
func short(id string) string {
	if kindPrefixed.MatchString(id) {
		sum := sha1.Sum([]byte(id))
		return fmt.Sprintf("%x", sum)[:8]
	}
	if len(id) > 8 {
		return id[:8]
	}
	return id
}

// pipelineLabel writes a pipeline's orchestrator status as people read it.
func statusWord(s string) string {
	if s == "CANCELED" {
		return "cancelled"
	}
	if s == "CANCELING" {
		return "cancelling"
	}
	if s == "STARTED" {
		return "running"
	}
	return strings.ToLower(strings.ReplaceAll(s, "_", " "))
}

// scheduleWord is how a schedule's state reads, in the words the list uses.
func scheduleWord(s string) string {
	if s == "RUNNING" {
		return "scheduled"
	}
	return "paused"
}
