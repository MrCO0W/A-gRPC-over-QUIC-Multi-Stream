#!/usr/bin/env python3
"""Analyse experiment M (multi-agent) results.

Reads <results>/<cell>/rep<k>/{agent_*.json, master.json, cloud.json} and writes

  events_ma.csv    one row per injected event
  runs_ma.csv      one row per run (repetition)
  summary_ma.csv   one row per cell: medians over repetitions + 95 % bootstrap CI of the key metrics

Cell names look like xp_ma_<detector>_<mode>_n<N>_l<loss>.
Standard library only.

  python3 analyze_multiagent.py --results $GAIA/output/ma --out $REPO/report_ma
"""
import argparse, csv, json, os, random, re, statistics
from collections import defaultdict

CELL_RE = re.compile(r"xp_ma_(?P<det>[a-z]+)_(?P<mode>[a-z0-9]+)_n(?P<n>\d+)_l(?P<loss>[0-9p]+)")


def pct(xs, q):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    k = (len(xs) - 1) * q / 100.0
    f = int(k)
    c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def boot_ci(vals, b=5000, seed=1):
    vals = [v for v in vals if v is not None]
    if len(vals) < 2:
        return (vals[0], vals[0]) if vals else (None, None)
    rng = random.Random(seed)
    meds = sorted(statistics.median(rng.choices(vals, k=len(vals))) for _ in range(b))
    return meds[int(0.025 * b)], meds[int(0.975 * b) - 1]


def load(results):
    runs, events = [], []
    for cell in sorted(os.listdir(results)):
        m = CELL_RE.fullmatch(cell)
        if not m:
            continue
        info = dict(det=m["det"], mode=m["mode"], n=int(m["n"]), loss=float(m["loss"].replace("p", ".")))
        cdir = os.path.join(results, cell)
        for rep in sorted(os.listdir(cdir)):
            rdir = os.path.join(cdir, rep)
            if not os.path.isdir(rdir):
                continue
            agents = []
            for f in sorted(os.listdir(rdir)):
                if f.startswith("agent_") and f.endswith(".json"):
                    try:
                        agents.append(json.load(open(os.path.join(rdir, f), encoding="utf-8")))
                    except Exception as e:
                        print("skip", rdir, f, e)
            if not agents:
                continue
            master = None
            mp = os.path.join(rdir, "master.json")
            if os.path.exists(mp):
                try:
                    master = json.load(open(mp, encoding="utf-8"))
                except Exception:
                    master = None
            evs = []
            for a in agents:
                for e in a.get("events", []):
                    if e.get("cross_s", -1) < 0:
                        continue          # cause never reached the threshold
                    row = dict(cell=cell, rep=rep, **info, agent=a["id"], **{k: e.get(k) for k in (
                        "idx", "type", "onset_s", "dur_s", "cross_s", "detect_s", "first_decision_s", "resolved_s",
                        "final", "requests", "decisions", "local", "cloud", "late", "reevals",
                        "reaction_ms", "resolve_ms")})
                    row["deadline_ms"] = a.get("params", {}).get("deadline_ms", 2000)
                    row["missed"] = 1 if (e.get("reaction_ms", -1) < 0 or e["reaction_ms"] > row["deadline_ms"]) else 0
                    evs.append(row)
            events += evs
            reqs = sum(a.get("totals", {}).get("requests", 0) for a in agents)
            errs = sum(a.get("totals", {}).get("errors", 0) for a in agents)
            dur = agents[0].get("params", {}).get("duration_s", 180)
            tel = sum(a.get("totals", {}).get("tel_msgs_per_s", 0) for a in agents)
            run = dict(cell=cell, rep=rep, **info, agents=len(agents), events=len(evs),
                       requests=reqs, errors=errs, req_per_min=reqs / dur * 60,
                       req_per_event=(sum(e["requests"] for e in evs) / len(evs)) if evs else None,
                       reaction_p50_ms=pct([e["reaction_ms"] for e in evs if e["reaction_ms"] >= 0], 50),
                       reaction_p99_ms=pct([e["reaction_ms"] for e in evs if e["reaction_ms"] >= 0], 99),
                       resolve_p50_ms=pct([e["resolve_ms"] for e in evs if e["resolve_ms"] >= 0], 50),
                       miss_rate=(sum(e["missed"] for e in evs) / len(evs)) if evs else None,
                       escalated=sum(1 for e in evs if e["final"] == "ESCALATED_LOCAL"),
                       tel_msgs_per_s=tel)
            if master:
                tl = master.get("timeline", [])
                rq = master.get("requests", [])
                w = master.get("params", {}).get("workers", 2)
                run.update(
                    master_requests=master.get("totals", {}).get("requests"),
                    delegated=master.get("totals", {}).get("delegated"),
                    deleg_ratio=(master["totals"]["delegated"] / master["totals"]["requests"]) if master.get("totals", {}).get("requests") else 0,
                    queue_mean=statistics.mean([s["queued"] for s in tl]) if tl else None,
                    queue_max=max([s["queued"] for s in tl]) if tl else None,
                    util_mean=statistics.mean([s["busy"] / w for s in tl]) if tl else None,
                    req_total_p99_ms=pct([r["total_ms"] for r in rq], 99),
                    late_ratio=(sum(1 for r in rq if r.get("late")) / len(rq)) if rq else None)
            runs.append(run)
    return runs, events


def write_csv(path, rows):
    if not rows:
        return
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    runs, events = load(a.results)
    write_csv(os.path.join(a.out, "events_ma.csv"), events)
    write_csv(os.path.join(a.out, "runs_ma.csv"), runs)
    cells = defaultdict(list)
    for r in runs:
        cells[(r["det"], r["mode"], r["n"], r["loss"])].append(r)
    summ = []
    KEYS = ["events", "req_per_min", "req_per_event", "reaction_p50_ms", "reaction_p99_ms", "resolve_p50_ms",
            "miss_rate", "escalated", "deleg_ratio", "queue_mean", "queue_max", "util_mean", "req_total_p99_ms",
            "late_ratio", "errors", "tel_msgs_per_s"]
    for (det, mode, n, loss), rs in sorted(cells.items(), key=lambda kv: (kv[0][3], kv[0][2], kv[0][0], kv[0][1])):
        row = dict(det=det, mode=mode, n=n, loss=loss, reps=len(rs))
        for k in KEYS:
            vals = [r.get(k) for r in rs if r.get(k) is not None]
            row[k] = round(statistics.median(vals), 3) if vals else None
        for k in ("reaction_p99_ms", "miss_rate", "req_per_min"):
            lo, hi = boot_ci([r.get(k) for r in rs])
            row[k + "_ci"] = f"{lo:.3g}~{hi:.3g}" if lo is not None else ""
        summ.append(row)
    write_csv(os.path.join(a.out, "summary_ma.csv"), summ)
    print(f"runs {len(runs)}, events {len(events)} -> {a.out}/summary_ma.csv")
    cols = ["det", "mode", "n", "loss", "reps", "events", "req_per_min", "req_per_event", "reaction_p50_ms",
            "reaction_p99_ms", "miss_rate", "util_mean", "queue_max", "deleg_ratio", "errors"]
    print("  ".join(f"{c:>9}" for c in cols))
    for r in summ:
        print("  ".join(f"{str(r.get(c) if r.get(c) is not None else '-'):>9}"[:9] for c in cols))


if __name__ == "__main__":
    main()
