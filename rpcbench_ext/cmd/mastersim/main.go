// mastersim is the Edge Master (or, with -role cloud, the Cloud Entity) of
// experiment M.
//
// It serves the same transports as cloudgw. Telemetry batches are acknowledged
// at once. Task batches go through the Intelligent Task Router:
//
//   - a bounded Pending Queue (-qmax) in front of K model workers (-workers);
//   - the model itself is a stub that holds a worker for -service-ms
//     (calibrate it once with a real small model, see calibrate_model.py);
//   - the router estimates the wait as EWMA(service) x (queued/K + 1) and
//     delegates to the Cloud Entity when the queue is full or the estimate
//     would miss the task deadline.
//
// The handler blocks until the decision is ready, so the Ack is the decision.
// Results are rewritten atomically to <out>/master.json every 2 s, because the
// GAIA runner stops servers with kill followed by kill -9 0.1 s later.
package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"math"
	"math/rand"
	"os"
	"os/signal"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"

	"github.com/MrCO0W/A-gRPC-over-QUIC-Multi-Stream/rpcbench_ext/internal/ma"
	"github.com/MrCO0W/A-gRPC-over-QUIC-Multi-Stream/rpcbench_ext/internal/transport"
	"github.com/MrCO0W/A-gRPC-over-QUIC-Multi-Stream/rpcbench_ext/internal/wire"
)

type reqRec struct {
	Agent   string  `json:"agent"`
	Event   int     `json:"event"`
	Kind    string  `json:"kind"`
	Where   string  `json:"where"` // local | cloud | local_fallback
	ArriveS float64 `json:"t"`     // seconds since start
	WaitMs  float64 `json:"wait_ms"`
	SvcMs   float64 `json:"svc_ms"`
	TotalMs float64 `json:"total_ms"`
	Late    bool    `json:"late"` // finished after its deadline
}

type sample struct {
	T       float64 `json:"t"`
	Queued  int64   `json:"queued"`
	Busy    int64   `json:"busy"`
	Reqs    int64   `json:"reqs"`
	Deleg   int64   `json:"delegated"`
	TelMsgs int64   `json:"tel_msgs"`
}

func main() {
	role := flag.String("role", "edge", "edge (Edge Master) or cloud (Cloud Entity)")
	modes := flag.String("modes", "rest,h3", "transports to serve")
	bind := flag.String("bind", "0.0.0.0", "bind address")
	certs := flag.String("certs", "./certs", "directory with server.pem/server.key")
	workers := flag.Int("workers", 2, "model workers (K)")
	qmax := flag.Int("qmax", 64, "Pending Queue length; when full, delegate")
	serviceMs := flag.Float64("service-ms", 800, "stub model service time per task (ms)")
	jitter := flag.Float64("service-jitter", 0.2, "uniform +/- fraction applied to service time")
	alpha := flag.Float64("alpha", 0.2, "EWMA weight for the service-time estimate")
	cloudHost := flag.String("cloud", "", "Cloud Entity address (edge role); empty disables delegation")
	cloudPort := flag.Int("cloud-port", transport.DefaultPorts[transport.ModeH3], "Cloud Entity h3 port")
	cloudName := flag.String("cloud-server-name", "10.0.2.2", "SNI / certificate name used towards the Cloud Entity")
	ca := flag.String("ca", "", "CA for the Cloud Entity certificate")
	cloudStreams := flag.Int("cloud-streams", 32, "streams kept open towards the Cloud Entity")
	out := flag.String("out", ".", "output directory (master.json or cloud.json is written here)")
	seed := flag.Int64("seed", 1, "jitter seed")
	portShift := flag.Int("port-shift", 0, "add to the default ports (local testing only)")
	flag.Parse()

	start := time.Now()
	name := "master.json"
	if *role == "cloud" {
		name = "cloud.json"
	}
	outPath := filepath.Join(*out, name)
	_ = os.MkdirAll(*out, 0o755)

	var (
		queued, busy, nreq, ndeleg, ntel atomic.Int64
		ewmaBits                         atomic.Uint64
		mu                               sync.Mutex
		recs                             []reqRec
		timeline                         []sample
	)
	ewmaBits.Store(math.Float64bits(*serviceMs))
	sem := make(chan struct{}, *workers)
	rngMu := sync.Mutex{}
	rng := rand.New(rand.NewSource(*seed))

	// --- Cloud delegation pool --------------------------------------------
	var cloudPool chan transport.Stream
	if *role == "edge" && *cloudHost != "" {
		cloudPool = make(chan transport.Stream, *cloudStreams)
		go func() {
			var cli transport.Client
			var err error
			for i := 0; i < 60; i++ { // the cloud host may start a moment later
				ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
				cli, err = transport.NewClient(ctx, transport.ModeH3, transport.ClientOptions{
					Host: *cloudHost, Port: *cloudPort, CAPath: *ca, ServerName: *cloudName, Insecure: *ca == ""})
				cancel()
				if err == nil {
					break
				}
				time.Sleep(500 * time.Millisecond)
			}
			if err != nil {
				log.Printf("mastersim: cloud unreachable, delegation disabled: %v", err)
				return
			}
			for i := 0; i < *cloudStreams; i++ {
				st, err := cli.Open(context.Background(), fmt.Sprintf("deleg-%d", i))
				if err != nil {
					log.Printf("mastersim: open cloud stream %d: %v", i, err)
					continue
				}
				cloudPool <- st
			}
			log.Printf("mastersim: %d cloud streams ready", len(cloudPool))
		}()
	}

	runLocal := func() (waitMs, svcMs float64) {
		t0 := time.Now()
		queued.Add(1)
		sem <- struct{}{}
		queued.Add(-1)
		busy.Add(1)
		t1 := time.Now()
		rngMu.Lock()
		f := 1 + (*jitter)*(2*rng.Float64()-1)
		rngMu.Unlock()
		d := time.Duration(*serviceMs * f * float64(time.Millisecond))
		time.Sleep(d)
		busy.Add(-1)
		<-sem
		svc := float64(time.Since(t1)) / 1e6
		old := math.Float64frombits(ewmaBits.Load())
		ewmaBits.Store(math.Float64bits((1-*alpha)*old + (*alpha)*svc))
		return float64(t1.Sub(t0)) / 1e6, svc
	}

	handler := func(b *wire.Batch) *wire.Ack {
		meta, ok := ma.Extract(b)
		if !ok {
			ntel.Add(int64(len(b.Items)))
			return transport.DefaultHandler(b)
		}
		nreq.Add(1)
		arrive := time.Now()
		where := "local"
		decided := uint32(ma.DecidedLocal)
		var waitMs, svcMs float64

		delegate := false
		if *role == "edge" && cloudPool != nil && len(cloudPool) > 0 {
			est := math.Float64frombits(ewmaBits.Load()) * (float64(queued.Load())/float64(*workers) + 1)
			full := queued.Load() >= int64(*qmax)
			late := meta.DeadlineAtNs > 0 && arrive.Add(time.Duration(est*float64(time.Millisecond))).UnixNano() > meta.DeadlineAtNs
			delegate = full || late
		}
		if delegate {
			var st transport.Stream
			select {
			case st = <-cloudPool:
			case <-time.After(50 * time.Millisecond):
			}
			if st != nil {
				meta2 := meta
				meta2.Delegated = true
				fb := &wire.Batch{Stream: b.Stream, BatchSeq: b.BatchSeq, SentUnixNs: b.SentUnixNs}
				for _, it := range b.Items {
					if it.Kind != ma.MetaKind {
						fb.Items = append(fb.Items, it)
					}
				}
				ma.Attach(fb, meta2)
				_, err := st.Send(fb)
				if err == nil {
					_, err = st.Recv()
				}
				cloudPool <- st
				if err == nil {
					ndeleg.Add(1)
					where, decided = "cloud", ma.DecidedCloud
				} else {
					log.Printf("mastersim: cloud send failed, local fallback: %v", err)
					where = "local_fallback"
					waitMs, svcMs = runLocal()
				}
			} else {
				where = "local_fallback"
				waitMs, svcMs = runLocal()
			}
		} else {
			waitMs, svcMs = runLocal()
		}
		done := time.Now()
		rec := reqRec{Agent: meta.Agent, Event: meta.Event, Kind: meta.Kind, Where: where,
			ArriveS: arrive.Sub(start).Seconds(), WaitMs: waitMs, SvcMs: svcMs,
			TotalMs: float64(done.Sub(arrive)) / 1e6,
			Late:    meta.DeadlineAtNs > 0 && done.UnixNano() > meta.DeadlineAtNs}
		mu.Lock()
		recs = append(recs, rec)
		mu.Unlock()
		return &wire.Ack{Stream: b.Stream, BatchSeq: b.BatchSeq, RecvUnixNs: arrive.UnixNano(),
			SrvUnixNs: done.UnixNano(), Accepted: decided}
	}

	var servers []transport.Server
	for _, m := range strings.Split(*modes, ",") {
		m = strings.TrimSpace(m)
		if m == "" {
			continue
		}
		mode, err := transport.ParseMode(m)
		if err != nil {
			log.Fatal(err)
		}
		srv, err := transport.NewServer(mode, *bind, transport.DefaultPorts[mode]+*portShift, *certs, handler)
		if err != nil {
			log.Fatalf("mastersim: %v", err)
		}
		servers = append(servers, srv)
		go func(s transport.Server) {
			if err := s.Serve(); err != nil {
				log.Printf("mastersim: %s stopped: %v", s.Mode(), err)
			}
		}(srv)
		log.Printf("mastersim(%s) listening %s on %s", *role, mode, srv.Addr())
	}

	dump := func() {
		mu.Lock()
		rs := append([]reqRec(nil), recs...)
		tl := append([]sample(nil), timeline...)
		mu.Unlock()
		sort.Slice(rs, func(i, j int) bool { return rs[i].ArriveS < rs[j].ArriveS })
		_ = ma.WriteJSONAtomic(outPath, map[string]any{
			"schema": "rpcbench.ma.master/1", "role": *role, "modes": *modes,
			"params": map[string]any{"workers": *workers, "qmax": *qmax, "service_ms": *serviceMs,
				"service_jitter": *jitter, "alpha": *alpha, "cloud": *cloudHost},
			"uptime_s": time.Since(start).Seconds(),
			"totals":   map[string]any{"requests": nreq.Load(), "delegated": ndeleg.Load(), "telemetry_msgs": ntel.Load()},
			"timeline": tl, "requests": rs,
		})
	}

	sig := make(chan os.Signal, 1)
	signal.Notify(sig, os.Interrupt, syscall.SIGTERM)
	tick := time.NewTicker(time.Second)
	n := 0
	for {
		select {
		case <-tick.C:
			n++
			mu.Lock()
			timeline = append(timeline, sample{T: time.Since(start).Seconds(), Queued: queued.Load(),
				Busy: busy.Load(), Reqs: nreq.Load(), Deleg: ndeleg.Load(), TelMsgs: ntel.Load()})
			mu.Unlock()
			if n%2 == 0 {
				dump()
			}
		case <-sig:
			dump()
			for _, s := range servers {
				_ = s.Close()
			}
			return
		}
	}
}
