"""Figures for Experiments M and T (figs/fig_ma_service.pdf, figs/fig_task_cache.pdf).
Reads the per-run results and draws medians with 95 % bootstrap intervals.
Usage: python3 fig_ma_task.py <results folder> <output folder>
  e.g. python3 scripts/paper_figures/fig_ma_task.py results /tmp/figs
The results folder holds multiagent/runs_ma.csv and task_cache/runs_task.csv.
"""
import sys
from pathlib import Path
import numpy as np, pandas as pd, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RES = Path(sys.argv[1]); OUT = Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
m = pd.read_csv(RES / "multiagent/runs_ma.csv"); t = pd.read_csv(RES / "task_cache/runs_task.csv")
plt.rcParams.update({"font.size": 9, "axes.labelsize": 9, "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 8,
                     "legend.frameon": False, "axes.spines.top": False, "axes.spines.right": False,
                     "pdf.fonttype": 42, "savefig.bbox": "tight"})
FW = 6.5; BLUE, RED, ORANGE, GREY = "#2B59C3", "#C8433A", "#D08A00", "#555555"
rng = np.random.default_rng(1)

def med_ci(v, B=10000):
    v = np.asarray(v); bs = np.median(rng.choice(v, (B, len(v))), axis=1); return np.median(v), *np.percentile(bs, [2.5, 97.5])

def ratio_ci(a, b, B=10000):
    a, b = np.asarray(a), np.asarray(b)
    r = np.median(rng.choice(a, (B, len(a))), axis=1) / np.median(rng.choice(b, (B, len(b))), axis=1) - 1
    return 100 * (np.median(a) / np.median(b) - 1), *np.percentile(100 * r, [2.5, 97.5])

def letters(axes):
    for a, l in zip(axes, "abc"):
        a.text(-0.08, 1.04, l, transform=a.transAxes, fontweight="bold", fontsize=10, ha="right", va="bottom")

# Experiment M: QUIC multi-stream, 1 % loss
N = [1, 4, 8]; sub = m[(m["mode"] == "h3") & (m.loss == 1.0)]
DET = [("ded", "DED", BLUE, "-", "o", -0.18), ("naive", "Naive threshold", RED, "--", "s", 0.0), ("poll", "Periodic polling (5 s)", ORANGE, ":", "^", 0.18)]
fig, ax = plt.subplots(1, 3, figsize=(FW, 2.35))
for a, (col, sc, yl) in zip(ax, [("req_per_min", 1, "Upstream requests (per min)"), ("util_mean", 1, "Worker utilization"), ("reaction_p99_ms", 1e-3, "Reaction time, p99 (s)")]):
    for d, lab, c, ls, mk, off in DET:
        st = [med_ci(sub[(sub.det == d) & (sub.n == n)][col].values * sc) for n in N]
        a.errorbar(np.array(N) + off, [s[0] for s in st], yerr=[[s[0] - s[1] for s in st], [s[2] - s[0] for s in st]],
                   color=c, ls=ls, marker=mk, mfc="white", mew=1.4, lw=1.6, ms=5, capsize=2, elinewidth=0.9, label=lab)
    a.set_xticks(N); a.set_xlabel("Number of Edge Agents"); a.set_ylabel(yl); a.margins(x=0.08)
ax[0].set_ylim(0, 105); ax[1].set_ylim(0, 0.7); ax[2].set_ylim(0, 7.5)
ax[2].axhline(2.0, color=GREY, ls=(0, (4, 3)), lw=1.0)
ax[2].text(0.03, 2.15 / 7.5, "deadline 2 s", fontsize=7, color=GREY, transform=ax[2].transAxes, ha="left", va="bottom")
fig.tight_layout(w_pad=2.2, rect=(0, 0, 1, 0.88)); letters(ax)
h, l = ax[0].get_legend_handles_labels(); fig.legend(h, l, loc="lower center", ncol=3, bbox_to_anchor=(0.5, 0.9))
fig.savefig(OUT / "fig_ma_service.pdf"); plt.close(fig)

# Experiment T: request size and change vs the full template on QUIC multi-stream
def arm(mode, tm, l, col): return t[(t["mode"] == mode) & (t.tmode == tm) & (t.loss == l)][col].values
arms = [("rest", "full", "REST, full template", GREY), ("grpc", "full", "gRPC, full template", RED),
        ("h3", "full", "gRPC over QUIC, full template", "#8DA6E0"), ("h3", "ref", "gRPC over QUIC, TaskID", BLUE),
        ("h3", "refpack", "gRPC over QUIC, TaskID + dict.", "#1B3A80")]
sz = [t[(t["mode"] == a) & (t.tmode == b)].bytes_per_req.median() / 1000 for a, b, _, _ in arms]
fig, ax = plt.subplots(1, 3, figsize=(FW, 2.3), gridspec_kw=dict(width_ratios=[1.25, 1, 1]))
ys = np.arange(len(arms))[::-1]
ax[0].barh(ys, sz, color=[a[3] for a in arms], height=0.6)
for y, s in zip(ys, sz): ax[0].text(s + 0.12, y, f"{s:.1f}", va="center", fontsize=7)
ax[0].set_yticks(ys); ax[0].set_yticklabels([a[2] for a in arms]); ax[0].set_xlabel("Task request size (kB)"); ax[0].set_xlim(0, 8.2)
sty = {"ref": ("TaskID reference", BLUE, "o", -0.12), "refpack": ("TaskID + dictionary", "#1B3A80", "D", 0.12)}
for a, col, yl in [(ax[1], "msgs_per_s", "Throughput change (%)"), (ax[2], "rtt_p99_ms", "p99 RTT change (%)")]:
    for tm, (lab, c, mk, off) in sty.items():
        for i, l in enumerate([1.0, 5.0]):
            r, lo, hi = ratio_ci(arm("h3", tm, l, col), arm("h3", "full", l, col))
            a.errorbar(i + off, r, yerr=[[r - lo], [hi - r]], color=c, marker=mk, mfc="white", mew=1.4, ms=5,
                       capsize=2.5, elinewidth=1.0, ls="none", label=lab if i == 0 else None)
    a.set_xticks([0, 1]); a.set_xticklabels(["1 %", "5 %"]); a.set_xlabel("Loss rate"); a.set_ylabel(yl); a.set_xlim(-0.6, 1.6)
ax[1].set_ylim(0, 150); ax[2].set_ylim(-75, 0)
fig.tight_layout(w_pad=1.6, rect=(0, 0, 1, 0.88)); letters(ax)
h, l = ax[1].get_legend_handles_labels(); fig.legend(h, l, loc="lower center", ncol=2, bbox_to_anchor=(0.72, 0.9))
fig.savefig(OUT / "fig_task_cache.pdf"); plt.close(fig)
