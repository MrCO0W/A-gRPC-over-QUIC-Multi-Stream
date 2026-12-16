// agentsim is one Edge Agent of experiment M.
//
// It keeps -tel-streams telemetry streams busy (closed loop, like the hol
// regime) and, on a separate pool of -task-streams streams, sends task
// requests to the Edge Master according to -detector:
//
//	ded    the 7-state DED FSM: one request per event, re-evaluation bounded by
//	       -max-reeval, local fallback (ESCALATED_LOCAL) on timeouts
//	naive  threshold only: a request every -naive-interval while the value is
//	       above the threshold (alarm flood)
//	poll   no detector: every -poll-interval the recent window goes up
//
// Events are injected from a seeded schedule (the repetition number in -out
// is mixed into the seed, so every configuration sees the same events in the
// same repetition). A simple plant model turns decisions into recovery:
// normal events recover after one decision, partial events need a
// re-evaluation, and "none" events only recover by the local fallback (or when
// the cause ends).
package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"math"
	"math/rand"
	"os"
	"sort"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/MrCO0W/A-gRPC-over-QUIC-Multi-Stream/rpcbench_ext/internal/ma"
	"github.com/MrCO0W/A-gRPC-over-QUIC-Multi-Stream/rpcbench_ext/internal/sensor"
	"github.com/MrCO0W/A-gRPC-over-QUIC-Multi-Stream/rpcbench_ext/internal/transport"
	"github.com/MrCO0W/A-gRPC-over-QUIC-Multi-Stream/rpcbench_ext/internal/wire"
)

type paramList map[string]string

func (p paramList) String() string { return fmt.Sprint(map[string]string(p)) }
func (p paramList) Set(v string) error {
	k, val, ok := strings.Cut(v, "=")
	if !ok {
		return fmt.Errorf("want key=value")
	}
	p[k] = val
	return nil
}

type event struct {
	Idx        int     `json:"idx"`
	Type       string  `json:"type"` // normal | partial | none
	OnsetS     float64 `json:"onset_s"`
	DurS       float64 `json:"dur_s"`
	CrossS     float64 `json:"cross_s"`  // value first above threshold (-1 if never)
	DetectS    float64 `json:"detect_s"` // detector noticed (poll: response that saw it)
	FirstReqS  float64 `json:"first_req_s"`
	FirstDecS  float64 `json:"first_decision_s"`
	ResolvedS  float64 `json:"resolved_s"`
	Final      string  `json:"final"` // RESOLVED | ESCALATED_LOCAL | NATURAL | UNRESOLVED
	Requests   int     `json:"requests"`
	Decisions  int     `json:"decisions"`
	Local      int     `json:"local"`
	Cloud      int     `json:"cloud"`
	Late       int     `json:"late"` // decisions that arrived after their deadline
	Reevals    int     `json:"reevals"`
	ReactionMs float64 `json:"reaction_ms"` // first decision - cross
	ResolveMs  float64 `json:"resolve_ms"`  // resolved - cross

	// plant state (not exported)
	controls int
	m, mt, r float64
}

type resp struct {
	event    int
	kind     string
	issued   time.Time
	got      time.Time
	deadline time.Time
	decided  uint32
	waitMs   float64
	err      error
}

func main() {
	id := flag.String("id", "c0", "agent id (host name)")
	server := flag.String("server", "10.0.2.2", "Edge Master address")
	modeStr := flag.String("mode", "h3", "transport: rest or h3")
	ca := flag.String("ca", "", "CA certificate")
	serverName := flag.String("server-name", "", "SNI override")
	detector := flag.String("detector", "ded", "ded | naive | poll")
	seed := flag.Int64("seed", 1, "base seed (repetition and agent index are mixed in)")
	duration := flag.Duration("duration", 180*time.Second, "measured window")
	warmup := flag.Duration("warmup", 10*time.Second, "warm-up before the first event")
	telStreams := flag.Int("tel-streams", 4, "telemetry streams")
	telBatch := flag.Int("tel-batch", 20, "measurements per telemetry batch")
	taskStreams := flag.Int("task-streams", 8, "task stream pool")
	obs := flag.Int("obs", 20, "observations carried by one task request")
	meanGap := flag.Duration("mean-gap", 20*time.Second, "mean quiet time between events (exponential, plus 5 s)")
	durMin := flag.Duration("dur-min", 10*time.Second, "shortest event cause")
	durMax := flag.Duration("dur-max", 20*time.Second, "longest event cause")
	mix := flag.String("mix", "0.6,0.3,0.1", "share of normal,partial,none events")
	thr := flag.Float64("threshold", 30, "alarm threshold")
	fix := flag.Float64("fix", 27, "target (modified) condition: resolved below this")
	deadline := flag.Duration("deadline", 2*time.Second, "decision deadline per request")
	respTimeout := flag.Duration("resp-timeout", 4*time.Second, "DED: give up waiting for a decision")
	eventTimeout := flag.Duration("event-timeout", 12*time.Second, "DED: escalate locally if not resolved")
	trend := flag.Duration("trend", 4*time.Second, "DED: trend window")
	trendMin := flag.Float64("trend-min", 2.0, "DED: minimum drop over the trend window")
	maxReeval := flag.Int("max-reeval", 2, "DED: re-evaluation limit")
	naiveIv := flag.Duration("naive-interval", time.Second, "naive: request interval while above threshold")
	pollIv := flag.Duration("poll-interval", 5*time.Second, "poll: interval")
	out := flag.String("out", "", "result JSON path")
	portShift := flag.Int("port-shift", 0, "add to the default port (local testing only)")
	connectTimeout := flag.Duration("connect-timeout", 60*time.Second, "dial + open budget")
	params := paramList{}
	flag.Var(params, "param", "extra key=value recorded in the result")
	flag.Parse()

	mode, err := transport.ParseMode(*modeStr)
	if err != nil {
		log.Fatal(err)
	}
	agentIdx, _ := strconv.Atoi(strings.TrimLeft(*id, "abcdefghijklmnopqrstuvwxyz"))
	rep := ma.RepFromPath(*out)
	rs := *seed + int64(rep)*1000 + int64(agentIdx)
	rng := rand.New(rand.NewSource(rs))

	// ---- schedule --------------------------------------------------------
	var shares [3]float64
	for i, s := range strings.Split(*mix, ",") {
		if i < 3 {
			shares[i], _ = strconv.ParseFloat(strings.TrimSpace(s), 64)
		}
	}
	var events []*event
	t := warmup.Seconds() + rng.Float64()*meanGap.Seconds()
	end := warmup.Seconds() + duration.Seconds()
	for t+durMax.Seconds()+8 < end {
		d := durMin.Seconds() + rng.Float64()*(durMax.Seconds()-durMin.Seconds())
		u := rng.Float64() * (shares[0] + shares[1] + shares[2])
		typ := "normal"
		if u >= shares[0] {
			typ = "partial"
		}
		if u >= shares[0]+shares[1] {
			typ = "none"
		}
		events = append(events, &event{Idx: len(events), Type: typ, OnsetS: t, DurS: d,
			CrossS: -1, DetectS: -1, FirstReqS: -1, FirstDecS: -1, ResolvedS: -1, Final: "UNRESOLVED",
			ReactionMs: -1, ResolveMs: -1})
		t += d + 5 + 3 + rng.ExpFloat64()*meanGap.Seconds()
	}

	// ---- connect -----------------------------------------------------------
	port := transport.DefaultPorts[mode] + *portShift
	var cli transport.Client
	dl := time.Now().Add(*connectTimeout)
	for {
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		cli, err = transport.NewClient(ctx, mode, transport.ClientOptions{Host: *server, Port: port,
			CAPath: *ca, ServerName: *serverName, Insecure: *ca == "", ConnsPerStream: 1})
		cancel()
		if err == nil || time.Now().After(dl) {
			break
		}
		time.Sleep(500 * time.Millisecond)
	}
	if err != nil {
		log.Fatalf("agentsim: dial: %v", err)
	}
	open := func(name string) transport.Stream {
		for {
			// Open must get a long-lived context: the stream lives as long as
			// the request, and cancelling it resets the stream.
			st, err := cli.Open(context.Background(), name)
			if err == nil {
				return st
			}
			if time.Now().After(dl) {
				log.Fatalf("agentsim: open %s: %v", name, err)
			}
			time.Sleep(500 * time.Millisecond)
		}
	}
	pool := make(chan transport.Stream, *taskStreams)
	for i := 0; i < *taskStreams; i++ {
		pool <- open(fmt.Sprintf("task-%s-%d", *id, i))
	}
	names := sensor.StreamNames(*telStreams)
	tels := make([]transport.Stream, len(names))
	for i, n := range names {
		tels[i] = open("tel-" + *id + "-" + n)
	}

	t0 := time.Now()
	sec := func(x time.Time) float64 { return x.Sub(t0).Seconds() }
	stop := make(chan struct{})

	// ---- telemetry ---------------------------------------------------------
	var telMsgs atomic.Int64
	var wg sync.WaitGroup
	for i, st := range tels {
		wg.Add(1)
		go func(i int, st transport.Stream) {
			defer wg.Done()
			g := sensor.NewGenerator(i, names[i], 0, rs)
			var items []wire.Measurement
			var seq uint64
			for {
				select {
				case <-stop:
					return
				default:
				}
				seq++
				items = g.Next(items, *telBatch)
				b := &wire.Batch{Stream: names[i], BatchSeq: seq, SentUnixNs: time.Now().UnixNano(), Items: items}
				if _, err := st.Send(b); err != nil {
					return
				}
				if _, err := st.Recv(); err != nil {
					return
				}
				if time.Since(t0) > *warmup {
					telMsgs.Add(int64(*telBatch))
				}
			}
		}(i, st)
	}

	// ---- task requests -----------------------------------------------------
	resps := make(chan resp, 4096)
	var reqSeq, inflight atomic.Int64
	obsGen := sensor.NewGenerator(0, "temperature", 0, rs+77)
	var obsMu sync.Mutex
	issue := func(evIdx int, kind string, deadlineAt time.Time) {
		n := int(reqSeq.Add(1))
		inflight.Add(1)
		go func() {
			defer inflight.Add(-1)
			issued := time.Now()
			st := <-pool
			waitMs := float64(time.Since(issued)) / 1e6
			obsMu.Lock()
			items := append([]wire.Measurement(nil), obsGen.Next(nil, *obs)...)
			obsMu.Unlock()
			b := &wire.Batch{Stream: "task", BatchSeq: uint64(n), SentUnixNs: time.Now().UnixNano(), Items: items}
			ma.Attach(b, ma.TaskMeta{Agent: *id, Event: evIdx, Kind: kind, Seq: n,
				IssuedNs: issued.UnixNano(), DeadlineAtNs: deadlineAt.UnixNano()})
			var ack *wire.Ack
			_, err := st.Send(b)
			if err == nil {
				ack, err = st.Recv()
			}
			pool <- st
			r := resp{event: evIdx, kind: kind, issued: issued, got: time.Now(), deadline: deadlineAt, waitMs: waitMs, err: err}
			if ack != nil {
				r.decided = ack.Accepted
			}
			resps <- r
		}()
	}

	// ---- plant + detector loop ---------------------------------------------
	const dt = 100 * time.Millisecond
	noise := rand.New(rand.NewSource(rs + 5))
	cur := -1 // index of the event the plant is in, -1 = none
	applyControl := func(e *event, fallback bool) {
		e.controls++
		switch {
		case fallback:
			e.mt, e.r = 1, 1.0/3
		case e.Type == "normal":
			e.mt, e.r = 1, 1.0/3
		case e.Type == "partial":
			if e.controls == 1 {
				e.mt, e.r = 1, 1.0/30
			} else {
				e.mt, e.r = 1, 1.0/3
			}
		}
	}
	value := func(now float64) (float64, *event) {
		if cur < 0 {
			return 25 + noise.NormFloat64()*0.2, nil
		}
		e := events[cur]
		var cause float64
		el := now - e.OnsetS
		switch {
		case el < 1:
			cause = 10 * el
		case el < e.DurS:
			cause = 10
		default:
			cause = 10 * math.Max(0, 1-(el-e.DurS)/3)
		}
		if e.m < e.mt {
			e.m = math.Min(e.mt, e.m+e.r*dt.Seconds())
		}
		return 25 + cause*(1-e.m) + noise.NormFloat64()*0.2, e
	}

	// DED state
	const (
		sIdle = iota
		sDegraded
		sWaitResp
		sWaitAck
		sHandling
		sResolved
		sEscalated
	)
	state := sIdle
	var waitSince, ackAt, trendStart time.Time
	var trendVal float64
	lastNaive := time.Time{}
	nextPoll := t0.Add(*warmup)
	var reqKinds = map[string]int{}
	var errs int
	var streamWait []float64

	finishEvent := func(e *event) {
		if e.Final == "UNRESOLVED" && e.ResolvedS >= 0 {
			e.Final = "RESOLVED"
		}
	}

	tick := time.NewTicker(dt)
	endAt := t0.Add(*warmup + *duration)
	for now := range tick.C {
		if now.After(endAt) {
			break
		}
		ns := sec(now)
		// enter the next event
		if cur < 0 {
			for i, e := range events {
				if e.Final == "UNRESOLVED" && e.CrossS < 0 && ns >= e.OnsetS && ns < e.OnsetS+e.DurS {
					cur = i
					state = sIdle
					break
				}
			}
		}
		v, e := value(ns)

		// drain decisions
	drain:
		for {
			select {
			case r := <-resps:
				streamWait = append(streamWait, r.waitMs)
				if r.err != nil {
					errs++
					continue
				}
				if r.event < 0 || r.event >= len(events) {
					continue
				}
				ev := events[r.event]
				ev.Decisions++
				if r.decided == ma.DecidedCloud {
					ev.Cloud++
				} else {
					ev.Local++
				}
				if r.got.After(r.deadline) {
					ev.Late++
				}
				if ev.FirstDecS < 0 && (*detector != "poll" || r.kind == "poll") {
					ev.FirstDecS = sec(r.got)
					if ev.CrossS >= 0 {
						ev.ReactionMs = (ev.FirstDecS - ev.CrossS) * 1000
					}
				}
				if e == nil || ev != e {
					continue
				}
				switch *detector {
				case "ded":
					if state == sWaitResp {
						applyControl(e, false)
						state, ackAt = sWaitAck, r.got.Add(100*time.Millisecond)
					}
				default: // naive, poll: every decision is applied
					applyControl(e, false)
				}
			default:
				break drain
			}
		}

		if e == nil {
			// poll without event still costs a request
			if *detector == "poll" && !now.Before(nextPoll) {
				issue(-1, "poll", now.Add(*deadline))
				reqKinds["poll"]++
				nextPoll = nextPoll.Add(*pollIv)
			}
			continue
		}

		above := v > *thr
		if above && e.CrossS < 0 {
			e.CrossS = ns
		}
		switch *detector {
		case "ded":
			switch state {
			case sIdle:
				if above {
					state = sDegraded
					e.DetectS = ns
					e.FirstReqS = ns
					e.Requests++
					reqKinds["new"]++
					issue(e.Idx, "new", now.Add(*deadline))
					state, waitSince = sWaitResp, now
				}
			case sWaitResp:
				if now.Sub(waitSince) > *respTimeout {
					applyControl(e, true)
					e.Final = "ESCALATED_LOCAL"
					state = sEscalated
				}
			case sWaitAck:
				if !now.Before(ackAt) {
					state, trendStart, trendVal = sHandling, now, v
				}
			case sHandling:
				if v < *fix {
					e.ResolvedS = ns
					state = sResolved
				} else if now.Sub(trendStart) >= *trend {
					if trendVal-v < *trendMin && e.Reevals < *maxReeval {
						e.Reevals++
						e.Requests++
						reqKinds["reeval"]++
						issue(e.Idx, "reeval", now.Add(*deadline))
						state, waitSince = sWaitResp, now
					}
					trendStart, trendVal = now, v
				}
			}
			if e.DetectS >= 0 && state != sResolved && state != sEscalated && ns-e.DetectS > eventTimeout.Seconds() {
				applyControl(e, true)
				e.Final = "ESCALATED_LOCAL"
				state = sEscalated
			}
			if state == sEscalated && e.ResolvedS < 0 && v < *fix {
				e.ResolvedS = ns
			}
		case "naive":
			if above {
				if e.DetectS < 0 {
					e.DetectS = ns
				}
				if now.Sub(lastNaive) >= *naiveIv {
					if e.FirstReqS < 0 {
						e.FirstReqS = ns
					}
					e.Requests++
					reqKinds["naive"]++
					issue(e.Idx, "naive", now.Add(*deadline))
					lastNaive = now
				}
			} else if e.DetectS >= 0 && e.ResolvedS < 0 && v < *fix {
				e.ResolvedS = ns
			}
		case "poll":
			if !now.Before(nextPoll) {
				// the model only sees the anomaly if the window already shows it
				idx := -1
				if above {
					idx = e.Idx
					if e.FirstReqS < 0 {
						e.FirstReqS = ns
					}
					e.Requests++
				}
				reqKinds["poll"]++
				issue(idx, "poll", now.Add(*deadline))
				nextPoll = nextPoll.Add(*pollIv)
			}
			if e.FirstDecS >= 0 && e.DetectS < 0 {
				e.DetectS = e.FirstDecS
			}
			if e.CrossS >= 0 && e.ResolvedS < 0 && e.Decisions > 0 && v < *fix {
				e.ResolvedS = ns
			}
		}

		// leave the event once the cause is over and the value is back
		if ns > e.OnsetS+e.DurS+3 && v < *fix {
			if e.ResolvedS < 0 && e.CrossS >= 0 {
				e.ResolvedS = ns
				if e.Final == "UNRESOLVED" {
					e.Final = "NATURAL"
				}
			}
			finishEvent(e)
			cur = -1
			state = sIdle
		}
	}
	tick.Stop()
	close(stop)
	// let outstanding requests finish (bounded)
	for i := 0; i < 50 && inflight.Load() > 0; i++ {
		time.Sleep(100 * time.Millisecond)
	}
drain2:
	for {
		select {
		case r := <-resps:
			if r.err == nil && r.event >= 0 && r.event < len(events) {
				events[r.event].Decisions++
			}
		default:
			break drain2
		}
	}
	for _, e := range events {
		if e.CrossS >= 0 && e.ResolvedS >= 0 {
			e.ResolveMs = (e.ResolvedS - e.CrossS) * 1000
		}
		finishEvent(e)
	}
	sort.Float64s(streamWait)
	p99 := 0.0
	if len(streamWait) > 0 {
		p99 = streamWait[int(0.99*float64(len(streamWait)-1))]
	}
	res := map[string]any{
		"schema": "rpcbench.ma.agent/1", "id": *id, "mode": string(mode), "detector": *detector,
		"rep": rep, "seed": rs,
		"params": map[string]any{"duration_s": duration.Seconds(), "warmup_s": warmup.Seconds(),
			"tel_streams": *telStreams, "task_streams": *taskStreams, "deadline_ms": deadline.Milliseconds(),
			"threshold": *thr, "fix": *fix, "mix": *mix, "mean_gap_s": meanGap.Seconds(),
			"max_reeval": *maxReeval, "poll_interval_s": pollIv.Seconds(), "naive_interval_s": naiveIv.Seconds(),
			"extra": params},
		"totals": map[string]any{"requests": reqSeq.Load(), "by_kind": reqKinds, "errors": errs,
			"stream_wait_p99_ms": p99, "tel_msgs_per_s": float64(telMsgs.Load()) / duration.Seconds()},
		"events": events,
	}
	if *out == "" {
		*out = "agent_" + *id + ".json"
	}
	if err := ma.WriteJSONAtomic(*out, res); err != nil {
		log.Fatalf("agentsim: write: %v", err)
	}
	// Half-close every stream so the server ends each request cleanly, then
	// exit without waiting on goroutines that may still sit in Recv (that
	// could hold the process past the GAIA timeout). The result is on disk.
	for {
		select {
		case st := <-pool:
			_ = st.CloseSend()
			continue
		default:
		}
		break
	}
	for _, st := range tels {
		_ = st.CloseSend()
	}
	time.Sleep(300 * time.Millisecond)
	log.Printf("agentsim %s done: %d events, %d requests, %d errors", *id, len(events), reqSeq.Load(), errs)
	os.Exit(0)
}
