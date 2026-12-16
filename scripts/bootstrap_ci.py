#!/usr/bin/env python3
"""Seed-level bootstrap confidence intervals (실험 A: runs.csv, 실험 C: ctrlbench.json)."""
import argparse, csv, os, random, statistics
from collections import defaultdict

METRICS = ["messages_per_s", "rtt_p99_ms", "rtt_p50_ms", "bytes_per_msg", "goodput_mbps"]
CELL_KEY = ("regime", "mode", "loss_pct", "streams", "ramp")
CTRL_METRICS = ["up_msgs_per_s", "up_rtt_p99_ms", "cmd_p99_ms", "confirm_p99_ms", "bytes_per_command"]


def load(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            for k in METRICS:
                r[k] = float(r[k]) if r.get(k) not in (None, "") else None
            r["loss_pct"] = float(r["loss_pct"])
            r["streams"] = int(float(r.get("streams") or 0))
            r["ramp"] = int(float(r.get("ramp") or 0))
            rows.append(r)
    return rows


def load_ctrl(root):
    import json
    rows = []
    for d, _s, files in os.walk(root):
        if "ctrlbench.json" not in files:
            continue
        j = json.load(open(os.path.join(d, "ctrlbench.json"), encoding="utf-8"))
        p, dl, up = j["params"], j.get("downlink", {}), j.get("uplink", {})
        rows.append({
            "regime": p.get("regime", "?"), "mode": f"{j.get('app')}_{j.get('proto')}",
            "loss_pct": float(p.get("loss_pct", 0)), "streams": int(p.get("up_streams", 0) or 0), "ramp": 0,
            "up_msgs_per_s": up.get("messages_per_s"),
            "up_rtt_p99_ms": (up.get("rtt") or {}).get("p99_ms"),
            "cmd_p99_ms": (dl.get("latency") or {}).get("p99_ms"),
            "confirm_p99_ms": (dl.get("confirm") or {}).get("p99_ms"),
            "bytes_per_command": (j.get("link") or {}).get("bytes_per_command"),
        })
    return rows


def boot_median(vals, b, rng):
    meds = sorted(statistics.median(rng.choices(vals, k=len(vals))) for _ in range(b))
    return meds[int(0.025 * b)], meds[int(0.975 * b) - 1]


def boot_ratio(a, c, b, rng):
    rs = []
    for _ in range(b):
        mc = statistics.median(rng.choices(c, k=len(c)))
        if mc:
            rs.append(statistics.median(rng.choices(a, k=len(a))) / mc)
    rs.sort()
    return rs[int(0.025 * len(rs))], rs[int(0.975 * len(rs)) - 1]


def main():
    global METRICS
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs")
    ap.add_argument("--ctrl-dir")
    ap.add_argument("--out", default=".")
    ap.add_argument("--b", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--regime", default="hol")
    ap.add_argument("--streams", type=int, default=8)
    ap.add_argument("--compare", action="append", default=[])
    ap.add_argument("--loss", default="")
    a = ap.parse_args()
    rng = random.Random(a.seed)
    if a.ctrl_dir:
        rows = load_ctrl(os.path.expanduser(a.ctrl_dir)); METRICS = CTRL_METRICS
    else:
        rows = load(a.runs)
    cells = defaultdict(list)
    for r in rows:
        cells[tuple(r[k] for k in CELL_KEY)].append(r)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "ci_cells.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(list(CELL_KEY) + ["n", "metric", "median", "ci_low", "ci_high"])
        for key in sorted(cells, key=lambda k: (k[0], k[4], k[3], k[2], k[1])):
            for m in METRICS:
                vals = [g[m] for g in cells[key] if g[m] is not None]
                if not vals:
                    continue
                lo, hi = boot_median(vals, a.b, rng) if len(vals) > 1 else (vals[0], vals[0])
                w.writerow(list(key) + [len(vals), m, round(statistics.median(vals), 3), round(lo, 3), round(hi, 3)])
    losses = {float(x) for x in a.loss.split(",") if x.strip()} or None
    with open(os.path.join(a.out, "ci_compare.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["regime", "streams", "loss_pct", "metric", "A", "B", "n_A", "n_B",
                    "ratio_A_over_B", "ci_low", "ci_high", "change_pct", "significant"])
        for pair in a.compare:
            A, B = pair.split(":")
            for loss in sorted({r["loss_pct"] for r in rows}):
                if losses and loss not in losses:
                    continue
                ka, kb = (a.regime, A, loss, a.streams, 0), (a.regime, B, loss, a.streams, 0)
                if ka not in cells or kb not in cells:
                    continue
                for m in METRICS:
                    va = [g[m] for g in cells[ka] if g[m] is not None]
                    vb = [g[m] for g in cells[kb] if g[m] is not None]
                    if len(va) < 2 or len(vb) < 2 or not statistics.median(vb):
                        continue
                    ratio = statistics.median(va) / statistics.median(vb)
                    lo, hi = boot_ratio(va, vb, a.b, rng)
                    w.writerow([a.regime, a.streams, loss, m, A, B, len(va), len(vb), round(ratio, 4),
                                round(lo, 4), round(hi, 4), round((ratio - 1) * 100, 1),
                                "yes" if (lo > 1 or hi < 1) else "no"])
    print("wrote", os.path.join(a.out, "ci_cells.csv"), "and ci_compare.csv")


if __name__ == "__main__":
    main()
