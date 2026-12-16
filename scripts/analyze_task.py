#!/usr/bin/env python3
"""Analyse experiment T. Reads <results>/<cell>/rep*/rpcbench.json.

Writes runs_task.csv, summary_task.csv (medians, 95 % bootstrap CI) and prints
the summary plus the key comparisons. Standard library only.

  python3 analyze_task.py --results $GAIA/output/task --out $REPO/report_task
"""
import argparse, csv, json, os, random, re, statistics
from collections import defaultdict


def boot(vals, b=10000, seed=1):
    if len(vals) < 2:
        return (vals[0], vals[0]) if vals else (None, None)
    rng = random.Random(seed)
    m = sorted(statistics.median(rng.choices(vals, k=len(vals))) for _ in range(b))
    return m[int(.025 * b)], m[int(.975 * b) - 1]


def boot_ratio(a, c, b=10000, seed=2):
    rng = random.Random(seed)
    rs = sorted(statistics.median(rng.choices(a, k=len(a))) / statistics.median(rng.choices(c, k=len(c))) for _ in range(b))
    return rs[int(.025 * b)], rs[int(.975 * b) - 1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rows = []
    for root, _d, files in os.walk(a.results):
        if "rpcbench.json" not in files:
            continue
        d = json.load(open(os.path.join(root, "rpcbench.json")))
        p, t = d.get("params", {}), d["totals"]
        if t.get("batches", 0) == 0:
            continue
        cell = os.path.basename(os.path.dirname(root))
        m = re.fullmatch(r"xp_task_([a-z0-9]+)_([a-z]+)_l([0-9p]+)", cell)
        tmode = p.get("tmode") or (m.group(2) if m else "?")
        loss = float(p["loss_pct"]) if "loss_pct" in p else (float(m.group(3).replace("p", ".")) if m else 0.0)
        rows.append(dict(cell=cell, rep=os.path.basename(root),
                         mode=d.get("mode"), tmode=tmode, loss=loss,
                         msgs_per_s=t["messages_per_s"], bytes_per_msg=t["wire_bytes"] / max(t["messages"], 1),
                         bytes_per_req=t["wire_bytes"] / max(t["batches"], 1),
                         rtt_p50_ms=d["rtt"]["p50_ms"], rtt_p99_ms=d["rtt"]["p99_ms"],
                         errors=t.get("send_errors", 0) + t.get("recv_errors", 0)))
    os.makedirs(a.out, exist_ok=True)
    if not rows:
        print("no results under", a.results); return
    with open(os.path.join(a.out, "runs_task.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    cells = defaultdict(list)
    for r in rows:
        cells[(r["loss"], r["mode"], r["tmode"])].append(r)
    K = ["msgs_per_s", "bytes_per_req", "bytes_per_msg", "rtt_p50_ms", "rtt_p99_ms", "errors"]
    summ = []
    for key in sorted(cells):
        rs = cells[key]
        row = dict(loss=key[0], mode=key[1], tmode=key[2], reps=len(rs))
        for k in K:
            row[k] = round(statistics.median([r[k] for r in rs]), 2)
        lo, hi = boot([r["rtt_p99_ms"] for r in rs])
        row["rtt_p99_ci"] = f"{lo:.1f}~{hi:.1f}"
        summ.append(row)
    with open(os.path.join(a.out, "summary_task.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summ[0])); w.writeheader(); w.writerows(summ)
    cols = ["loss", "mode", "tmode", "reps", "msgs_per_s", "bytes_per_req", "bytes_per_msg", "rtt_p50_ms", "rtt_p99_ms", "rtt_p99_ci", "errors"]
    print("  ".join(f"{c:>12}" for c in cols))
    for r in summ:
        print("  ".join(f"{str(r[c]):>12}" for c in cols))
    print("\n비교 (A/B 중앙값 비, 95 % CI)")
    for loss in sorted({k[0] for k in cells}):
        for A, B in [(("h3", "ref"), ("h3", "full")), (("h3", "refpack"), ("h3", "full")), (("h3", "ref"), ("rest", "full"))]:
            ca, cb = cells.get((loss,) + A), cells.get((loss,) + B)
            if not ca or not cb or len(ca) < 2 or len(cb) < 2:
                continue
            for m in ("bytes_per_req", "rtt_p99_ms", "msgs_per_s"):
                va, vb = [r[m] for r in ca], [r[m] for r in cb]
                ratio = statistics.median(va) / statistics.median(vb)
                lo, hi = boot_ratio(va, vb)
                sig = "유의" if lo > 1 or hi < 1 else "유의하지 않음"
                print(f"  손실 {loss:>3} %  {A[0]}-{A[1]} / {B[0]}-{B[1]}  {m:<13} {100 * (ratio - 1):+7.1f} %  [{100 * (lo - 1):+.1f}, {100 * (hi - 1):+.1f}]  {sig}")


if __name__ == "__main__":
    main()
