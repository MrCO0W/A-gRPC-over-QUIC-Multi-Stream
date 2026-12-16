# Event-Driven gRPC-over-QUIC Gateway for Multi-Agent AIoT Services

Testbed, experiment scripts and measured data for the paper

> G.-S. Shin, J.-H. Jung, D.-K. Choi and S.-J. Koh, "Event-Driven gRPC-over-QUIC Gateway
> Architecture for Multi-Agent AIoT Services in IoT Networks,"
> submitted to *Computers and Electrical Engineering*, 2026.

A preliminary version of the transport comparison (Experiment A) has been accepted at
ICACT 2027: G.-S. Shin, J.-H. Jung, D.-K. Choi and S.-J. Koh, "Use of QUIC Multi-Streaming
for gRPC Transport in IoT Edge-Cloud Networks."

Agents built on large language models interpret data from IoT devices and drive
actuators, so many devices share upstream inference resources across lossy wireless
edge links. The paper proposes a split gateway that acts at three layers: a dynamic event
detector (DED) turns an anomaly into one task, a task cache replaces the repeated task
template with a 32-byte identifier, and each data type, task flow and command flow is
carried on its own stream of one gRPC-over-QUIC connection. This repository contains
the programs and the data of the four experiments that evaluate it.

| Experiment | Question | Runs | Paper | Code | Data |
|---|---|---|---|---|---|
| **M** multi-agent service | requests and reaction time when 1, 4 or 8 Edge Agents share one Edge Master | 150 | Sec. 5.2, Fig. 8, Table 5 | `rpcbench_ext/cmd/agentsim`, `mastersim` | `results/multiagent/`, `results/raw_ma/` |
| **T** task request size | full template vs. TaskID reference vs. reference + dictionary | 75 | Sec. 5.3, Fig. 9 | `rpcbench_ext/internal/taskcache` | `results/task_cache/`, `results/raw_task/` |
| **A** transport and connection layout | five configurations × eight loss rates, streams, flow addition, bulk load | 1,760 | Sec. 5.4, Table 6, Figs. 10–12 | `rpcbench/` | `results/`, `results/raw/` |
| **C** downward commands | polling, long polling, SSE and the gRPC stream over HTTP/2 and HTTP/3 | 156 | Sec. 5.5, Figs. 13–14 | `rpcbench/cmd/ctrlgw`, `ctrledge` | `scripts/report_ctrl/`, `results/raw_ctrl/` |

## Design

![Architecture](.README.assets/architecture.png)

The system is placed on a four-layer client–platform–network–device model. A sending
gateway (C-gRPC-Gateway) and a receiving gateway (S-gRPC-Gateway) sit at the two ends of
each link, so that only gRPC over QUIC crosses the link while MQTT/CoAP toward devices
and JSON-RPC 2.0 toward AI services are kept as they are. Three modules decide how much
reaches the inference service:

- **Dynamic event detector (DED)**, at the Edge Agent: a seven-state machine (IDLE,
  DEGRADED, WAIT_RESPONSE, WAIT_ACTUATION_ACK, HANDLING, RESOLVED, ESCALATED_LOCAL) that
  raises one task per anomaly, asks again only when the reading does not recover within a
  trend window (up to a re-evaluation cap), and falls back to a local action when no
  decision arrives in time.
- **Task cache**, between the gateways: the first request on a task stream carries the
  template (system instructions, tool schemas, examples) with its SHA-256 TaskID; later
  requests carry only the 32-byte TaskID and the observations. The receiving gateway
  restores the template, so the AI service receives the same message as without the cache.
- **Task router**, at the Edge Master: a bounded queue with an EWMA estimate of the
  waiting time; a task that would miss its deadline, or meets a full queue, is delegated
  to the Cloud Entity.

![Gateway modules](.README.assets/gateway.png)

## Stream mapping

Each data type is one gRPC streaming call carried on one QUIC stream of a single
connection. Telemetry streams, a task stream and a downward control stream stay open;
a bulk stream is opened on demand. A new data type adds a stream without a handshake.

![Scope of a single loss](.README.assets/scope.png)

![Procedure of the C-gRPC-Gateway](.README.assets/algo.png)

The transport experiments separate the effect of the transport protocol from that of the
number of connections with five configurations that share the same application code:

| Configuration | Code name | Connections × streams | Transport / application |
|---|---|---|---|
| REST | `rest` | N × 1 | TCP / HTTP/1.1, JSON |
| TCP multi-stream | `grpc` | 1 × N | TCP / gRPC over HTTP/2 |
| TCP multi-connection | `grpcm` | N × 1 | TCP / gRPC over HTTP/2 |
| **QUIC multi-stream (proposed)** | `h3` | 1 × N | QUIC / gRPC over HTTP/3 |
| QUIC multi-connection | `h3m` | N × 1 | QUIC / gRPC over HTTP/3 |
| control arm (not in the paper's tables) | `qtun` | 1 × N | QUIC / gRPC framing without HTTP/3 |

## Testbed

![Testbed](.README.assets/testbed.png)

| Item | Value |
|---|---|
| Emulation | Mininet on the GAIA framework, one Linux server |
| Edge Agent – Edge Master link | access 1 ms / 1 Gbit/s, WAN 18 ms / 50 Mbit/s per direction, base RTT 40 ms, no jitter |
| Edge Master – Cloud Entity (M only) | further wide-area link, one-way delay 20 ms |
| Buffer | bandwidth–delay product + ≈22 ms of queueing (≈362 kB) |
| Loss | netem on both directions of the WAN link, independent uniform |
| Software | Go, quic-go v0.48.2 (pinned), TLS 1.3, TCP CUBIC; analysis in Python 3 standard library |
| Statistics | medians over repetitions; 95 % intervals of the ratio of medians from 10,000 bootstrap resamples over repetitions |

**Experiment M.** N = 1, 4 or 8 Edge Agents (`agentsim`), each with four telemetry streams,
a pool of task streams and its own schedule of anomalies: an event starts after the
previous one ends plus 8 s and an exponential gap with a mean of 10 s, lasts 10–20 s, and
is *normal* (60 %), *partial* (30 %) or *no-effect* (10 %). Detectors: DED; naive threshold
(one request per second while the reading is beyond the threshold); periodic polling
(every 5 s). The Edge Master (`mastersim -role edge`) has one mock inference worker with a
service time of 800 ms (±20 %), a queue of 64 and a 2 s deadline; the Cloud Entity
(`mastersim -role cloud`) has four workers of 300 ms. Configurations: REST (HTTP/1.1) and
QUIC multi-stream; in both the decision returns as the response to the task request on
the same stream. Polling runs over QUIC multi-stream only.
Loss 0 and 1 %; five repetitions of 180 s after a 10 s warm-up; 150 runs, 3,310 events.

**Experiment T.** One Edge Agent, eight streams, one request in flight per stream, 20
observations per request; template `rpcbench_ext/templates/agent_4k.txt` (3,739 B). Arms:
full template on `rest`, `grpc` and `h3`; TaskID reference on `h3`; reference with
dictionary-compressed observations on `h3`. Loss 0, 1 and 5 %; five repetitions of 30 s
after a 5 s warm-up; 75 runs. No unknown identifier, mismatch or decompression error
occurred.

**Experiment A.** Telemetry load (20 measurements per batch, one batch in flight per
stream) and bulk load (link-saturating); loss 0, 0.05, 0.1, 0.2, 0.5, 1, 2, 5 % per
direction; 2, 4, 8 or 16 streams; flow addition (one stream to eight, one every 3 s);
ten repetitions of 30 s after a 5 s warm-up; 176 conditions, 1,760 runs.

**Experiment C.** Commands of 64 B issued as a Poisson process at five per second;
command-only and mixed (four telemetry streams alongside) conditions; three repetitions;
156 runs.

**Model service time.** For comparison with the mock service time, `scripts/calibrate_model.py`
sent the Experiment T template with 20 observations to small models served by Ollama on
the experiment server's CPU (Intel Core i7-8750H, no GPU), 30 times each: Qwen2.5 0.5B
took a median of 3.8 s (p90 6.9 s), 3.0 s with 32 output tokens on six threads, and
Qwen2.5 1.5B 20.9 s (`results/calibration/`). The paper therefore reads Experiment M
relative to the service time, through the worker utilization.

## Repository layout

```text
.
├── rpcbench/                 Go benchmark used for Experiments A and C (module root)
│   ├── cmd/edgegw/           Edge gateway: generates telemetry, measures rate, RTT, HoL stalls
│   ├── cmd/cloudgw/          Cloud gateway: listens on all transports at once
│   ├── cmd/ctrlgw, ctrledge/ downward command experiment (Experiment C)
│   ├── cmd/gencerts/         test CA and server certificate
│   ├── internal/transport/   rest, grpc (HTTP/2), h3 (HTTP/3), qtun; shared framing and pacing
│   ├── internal/wire/        hand-written Protocol Buffers codec
│   ├── internal/control/     Control.Session: commands, acknowledgments, resume by sequence number
│   ├── proto/                telemetry.proto, control.proto (wire schemas)
│   └── build.sh              dependencies, binaries, unit tests, certificates
├── rpcbench_ext/             rpcbench plus the programs of Experiments M and T (separate module)
│   ├── cmd/agentsim/         Edge Agent: sensors, anomaly injection, DED / naive / polling, actuator model
│   ├── cmd/mastersim/        Edge Master and Cloud Entity: bounded queue, workers, EWMA router, delegation
│   ├── internal/ma/          task metadata shared by agentsim and mastersim
│   ├── internal/taskcache/   SHA-256 TaskID, template store, shared-dictionary compression
│   ├── templates/agent_4k.txt  task template of Experiment T (3,739 B)
│   └── build.sh              as above, also builds agentsim and mastersim
├── scripts/
│   ├── gen_scenarios.py, run_sweep.sh, analyze.py, manifest.json      Experiment A
│   ├── gen_ctrl_scenarios.py, run_ctrl_sweep.sh, analyze_ctrl.py,
│   │   manifest_ctrl.json, report_ctrl/                                Experiment C
│   ├── gen_multiagent.py, analyze_multiagent.py, manifest_ma/          Experiment M
│   ├── gen_task.py, analyze_task.py, manifest_task/, run_after_m.sh    Experiment T
│   ├── bootstrap_ci.py       95 % bootstrap intervals for Experiments A and C
│   ├── calibrate_model.py    service time of a small model (Ollama)
│   ├── patch_grpch3.py       guards a nil logger in the quic-go v0.48.2 HTTP/3 server (no behavior change)
│   └── paper_figures/        scripts that draw the paper's figures
├── results/
│   ├── summary.csv, runs.csv, streams.csv, stream_sweep.csv, ramp.csv, report.md   Experiment A
│   ├── raw/<condition>/rep1..rep10/   Experiment A per-run rpcbench.json, workloads.json, exec.log
│   ├── raw_ma/<cell>/rep1..rep5/      Experiment M per-run agent_c*.json, master.json, cloud.json, workloads.json, exec.log
│   ├── raw_task/<cell>/rep1..rep5/    Experiment T per-run rpcbench.json, workloads.json, exec.log
│   ├── raw_ctrl/<cell>/rep1..rep3/    Experiment C per-run ctrlbench.json
│   ├── multiagent/           Experiment M: runs_ma.csv, events_ma.csv, summary_ma.csv
│   ├── task_cache/           Experiment T: runs_task.csv, summary_task.csv
│   ├── ci/                   bootstrap intervals (ci_compare.csv, ci_cells.csv; ctrl_* for C)
│   └── calibration/          calibrate_model.py output for the three model settings
├── gaia-experiment-main/     GAIA, the Mininet-based experiment framework
└── docs/                     detailed guides in Korean (setup, experiment design, downward commands)
```

`run_sweep.sh` now takes `DONE_FILE` (default `rpcbench.json`, so Experiment A is unchanged);
Experiment M marks a finished run by `agent_c0.json`, and a sweep log is appended rather
than overwritten when a sweep is restarted.

## 1. Checking the paper's numbers (no Mininet needed)

Every number in the paper can be traced to a file in `results/` or `scripts/report_ctrl/`.

| Paper | Source |
|---|---|
| Fig. 8 (requests, utilization, p99 reaction vs. agents) | `results/multiagent/runs_ma.csv`, `mode=h3, loss=1.0`, columns `req_per_min`, `util_mean`, `reaction_p99_ms` |
| Delegation, deadline misses, requests per event (Sec. 5.2) | same file, columns `deleg_ratio`, `miss_rate`, `req_per_event` |
| Table 5 (behavior per event type) | `results/multiagent/events_ma.csv`, `mode=h3, loss=1.0, n=8`, by `det` and `type` |
| REST vs. QUIC in Experiment M | `runs_ma.csv`, `mode=rest` vs. `mode=h3` |
| Fig. 9 (task request size, throughput and p99 change) | `results/task_cache/runs_task.csv`, columns `bytes_per_req`, `msgs_per_s`, `rtt_p99_ms` |
| Table 6 (throughput, 8 streams) | `results/summary.csv`, `regime=hol, streams=8, ramp=0`, column `messages_per_s` |
| Fig. 10 (99th-percentile RTT) | same rows, column `rtt_p99_ms` |
| Fig. 11 (per-stream throughput vs. streams) | `results/stream_sweep.csv`, column `one_conn_per_stream` |
| Ratios to one connection per stream (Sec. 5.4) | `results/stream_sweep.csv`, column `ratio_pct` |
| Fig. 12 (flow addition) | `results/ramp.csv`, columns `add_p99_ms` and `peer_progress_pct` |
| Bulk goodput (Sec. 5.4) | `results/summary.csv`, `regime=tput`, column `goodput_mbps` |
| Fig. 13 (command latency) | `scripts/report_ctrl/summary_ctrl.csv`, `regime=busy`, column `lat_p99_ms` |
| Fig. 14 (cost per command) | same file, `regime=idle, loss_pct=0`, columns `requests_per_cmd`, `bytes_per_cmd` |
| Upward telemetry with commands (Sec. 5.5) | same file, `regime=busy`, column `uplink_msg_per_s` |
| Confidence intervals, Experiment A (Sec. 5.4) | `results/ci/ci_compare.csv` |

In `summary_ctrl.csv`, `regime=busy` is the paper's mixed condition and `regime=idle` its
command-only condition. The intervals for Experiments M and T are computed by
`analyze_multiagent.py`, `analyze_task.py` and `paper_figures/fig_ma_task.py` from the
per-run CSV files. `results/ci/ctrl_ci_*.csv` come from a later run of the mixed condition
with ten repetitions and are not used in the paper's figures.

Every table is rebuilt from the per-run raw results with Python alone (the M and T scripts use
the standard library only):

```bash
git clone https://github.com/MrCO0W/A-gRPC-over-QUIC-Multi-Stream.git
cd A-gRPC-over-QUIC-Multi-Stream/scripts
python3 analyze.py --results ../results/raw --out /tmp/report
diff --strip-trailing-cr /tmp/report/summary.csv ../results/summary.csv && echo identical
python3 bootstrap_ci.py --runs ../results/runs.csv --out /tmp/ci --compare h3:grpc --compare h3:h3m --compare grpc:rest

python3 analyze_multiagent.py --results ../results/raw_ma --out /tmp/ma      # Experiment M
python3 analyze_task.py --results ../results/raw_task --out /tmp/task        # Experiment T
python3 analyze_ctrl.py --results ../results/raw_ctrl --out /tmp/ctrl        # Experiment C
```

`summary_ma.csv`, `events_ma.csv`, `summary_task.csv` and `summary_ctrl.csv` come out identical
to the published files; `runs_ma.csv` and `runs_task.csv` contain the same values in another
row order (one column of `runs_ma.csv` differs by floating-point rounding, below 10⁻¹¹).

Figures:

```bash
pip install matplotlib numpy pandas
cd A-gRPC-over-QUIC-Multi-Stream
python3 scripts/paper_figures/fig_ma_task.py results /tmp/figs            # Figures 8 and 9
python3 scripts/paper_figures/figs.py /tmp/figs en                         # Figures 10–12
python3 scripts/paper_figures/figs_ctrl.py scripts/report_ctrl/summary_ctrl.csv /tmp/figs  # Figures 13–14
python3 scripts/paper_figures/fig_scope.py /tmp/figs en                    # Figure 4
python3 scripts/paper_figures/fig_algo.py /tmp/figs/fig_algo.pdf           # Figure 5
python3 scripts/paper_figures/fig_seq.py /tmp/figs                         # Figure 6
```

`figs.py` also draws the rate-ratio and bulk-goodput charts of the earlier version of the
paper, and `figs_ctrl.py` the upward-telemetry chart; the paper now reports those numbers
in the text.

![Multi-agent service](.README.assets/multiagent.png)

![Task cache](.README.assets/task_cache.png)

## 2. Re-running the experiments

Requirements: Linux with root, Mininet 2.3+, Go 1.22+, Python 3.8+, `tc`/netem.
Experiment A takes about 2–2.5 hours, M about 9.5 hours and T about 1.5 hours.
Run M and T one after the other, not together: they share the server's CPU.

```bash
# 0) restore the execute permission of the shell scripts (lost when committed from Windows)
chmod +x rpcbench/build.sh rpcbench_ext/build.sh scripts/*.sh gaia-experiment-main/tools/*.sh

# 1) build the gateways, run unit tests, create test certificates
(cd rpcbench && ./build.sh)          # Experiments A and C
(cd rpcbench_ext && ./build.sh)      # Experiments M and T

# 2) Experiment A: 176 scenarios × 10
cd scripts
python3 gen_scenarios.py --repeats 10 --ramp
sudo ./run_sweep.sh
python3 analyze.py --out ../report

# 3) Experiment M: 150 runs (absolute paths, because the sweep runs under sudo)
export GAIA=$PWD/../gaia-experiment-main REPO=$(cd .. && pwd)
python3 gen_multiagent.py --gaia $GAIA --rpcbench $REPO/rpcbench_ext --out $REPO/scripts/manifest_ma
sudo MANIFEST=$REPO/scripts/manifest_ma/manifest.json OUT_ROOT=$GAIA/output/ma \
     DONE_FILE=agent_c0.json ./run_sweep.sh
python3 analyze_multiagent.py --results $GAIA/output/ma --out $REPO/report_ma

# 4) Experiment T: 75 runs (or start run_after_m.sh to run it when M has finished)
python3 gen_task.py --gaia $GAIA --rpcbench $REPO/rpcbench_ext --out $REPO/scripts/manifest_task
sudo MANIFEST=$REPO/scripts/manifest_task/manifest.json OUT_ROOT=$GAIA/output/task ./run_sweep.sh
python3 analyze_task.py --results $GAIA/output/task --out $REPO/report_task

# 5) model service time (needs Ollama with the model pulled)
python3 calibrate_model.py --model qwen2.5:0.5b --template ../rpcbench_ext/templates/agent_4k.txt --n 30
```

The manifests in `scripts/manifest_ma/` and `scripts/manifest_task/` are the exact matrices
used in the paper; they contain the absolute paths of the original server
(`/home/user/Desktop/...`), so regenerate them with the commands above on another machine.
`gen_multiagent.py --service-ms`, `--workers` and `--deadline-ms` change the Edge Master
for other service times. Experiment C is described in
[`docs/DOWNLINK_EXPERIMENT.md`](docs/DOWNLINK_EXPERIMENT.md) (Korean).

The gateways can also be run by hand, without Mininet:

```bash
cd rpcbench
./bin/cloudgw -certs certs -bind 127.0.0.1 -modes rest,grpc,h3 &
./bin/edgegw -server 127.0.0.1 -mode h3 -streams 8 -batch 20 -inflight 1 \
             -duration 30s -warmup 5s -ca certs/ca.pem -out /tmp/run.json
```

See [`docs/SETUP_AND_USAGE.md`](docs/SETUP_AND_USAGE.md) (Korean) for every option,
parameter changes and troubleshooting, and [`docs/EXPERIMENT_DESIGN.md`](docs/EXPERIMENT_DESIGN.md)
for metric definitions and threats to validity.

## Notes

- **Naming.** During the experiments the project, Go modules and identifiers used the
  working name `ICACT2027`. For publication they were renamed throughout: the Go module
  paths (`github.com/MrCO0W/A-gRPC-over-QUIC-Multi-Stream/rpcbench` and `.../rpcbench_ext`),
  scenario and topology names (`xp_icact_*` → `xp_test_*`, `topo_icact_*` → `topo_test_*`),
  output folders (`output/icact` → `output/test`), result schema strings, gRPC service
  names (`/icact.telemetry.v1.Ingest/StreamBatches` → `/test.telemetry.v1.Ingest/StreamBatches`),
  the ALPN of the control arm, the certificate subject and the server directory
  (`/home/user/Desktop/ICACT2027` → `/home/user/Desktop/test`). The same strings were
  replaced in `results/raw`, `results/raw_ma`, `results/raw_task` and `results/raw_ctrl`
  (cell folders `xp_icact_ctrl_*` → `xp_test_ctrl_*`); no measured value was changed. Experiments M and T use their
  own names (`xp_ma_*`, `xp_task_*`), which were not renamed.
- **Mock inference.** Experiment M measures the event detector, the queue and the router
  with a mock inference service of fixed service time; the accuracy of model decisions is
  outside its scope. Without `-template`, `edgegw` and `cloudgw` in `rpcbench_ext` behave
  exactly like those in `rpcbench` and send the same bytes.
- **Not included.** Compiled binaries, TLS keys and certificates (run `build.sh`),
  packet captures, the Python virtual environment, GAIA's unrelated sample applications,
  the per-run helper files of all experiments (PID and return-code files, per-process
  console logs, empty command logs, sysctl restore logs, GAIA summary, metadata, results.csv
  and goodput charts that do not apply to custom workloads), and a pilot run of
  Experiment M that is not part of the paper.
- **Not designed here.** The identity verifier, the prompt injector and the validity-window
  check of the idempotency checker are presented in the paper as design only.
