"""Downward command delivery figures (Experiment C) for the journal manuscript.

python3 figs_ctrl.py <summary_ctrl.csv> <out-dir>

All numbers are read from scripts/report_ctrl/summary_ctrl.csv
(one row per cell; percentiles pool the commands of all repetitions).
"""
import csv, os, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker

CSV, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 8, "axes.titlesize": 8.5, "axes.labelsize": 8,
    "legend.fontsize": 7.2, "xtick.labelsize": 7.5, "ytick.labelsize": 7.5,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": "#e3e3e3", "grid.linewidth": 0.6,
    "pdf.fonttype": 42, "savefig.bbox": "tight", "savefig.pad_inches": 0.03,
})

rows = list(csv.DictReader(open(CSV)))


def get(regime, app, proto, loss, col, interval=0):
    for r in rows:
        if (r["regime"], r["app"], r["proto"], int(r["poll_interval_ms"]), float(r["loss_pct"])) == \
                (regime, app, proto, interval, float(loss)):
            return float(r[col])
    raise KeyError((regime, app, proto, loss, col, interval))


LOSS = [0, 1, 2, 5]
APPS = ["lpoll", "sse", "grpc"]
NAME = {"lpoll": "REST long polling", "sse": "REST + SSE", "grpc": "gRPC stream (proposed)"}
COLOR = {"lpoll": "#e05a2b", "sse": "#eda100", "grpc": "#16509b"}
STYLE = {"lpoll": (0, (4, 2)), "sse": (0, (1, 1.2)), "grpc": "-"}
MARK = {"lpoll": "D", "sse": "o", "grpc": "^"}
POLL = dict(color="#8a8a8a", ls=(0, (6, 2, 1.5, 2)), lw=1.2, marker="s", ms=3.5)
PANEL = [("h2", "(a) HTTP/2 over TCP"), ("h3", "(b) HTTP/3 over QUIC")]


def lines(ax, col, regime="busy"):
    for a in APPS:
        ax.plot(LOSS, [get(regime, a, p_, l, col) for l in LOSS], color=COLOR[a], ls=STYLE[a],
                marker=MARK[a], ms=4, lw=1.6, label=NAME[a])


# -------------------------------------------------- Fig. C1: command latency, busy
fig, axes = plt.subplots(1, 2, figsize=(6.6, 2.5), sharey=True)
for ax, (p_, title) in zip(axes, PANEL):
    globals()["p_"] = p_
    ax.plot(LOSS, [get("busy", "poll", "h1", l, "lat_p99_ms", 100) for l in LOSS], label="REST polling 100 ms (HTTP/1.1)", **POLL)
    lines(ax, "lat_p99_ms")
    ax.axhline(20, color="#555555", lw=0.8, ls=(0, (1, 2)))
    ax.set_yscale("log"); ax.set_ylim(15, 1000)
    ax.set_yticks([20, 50, 100, 200, 500, 1000]); ax.set_yticklabels(["20", "50", "100", "200", "500", "1000"])
    ax.yaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    ax.set_xticks(LOSS); ax.set_xlabel("Loss rate (%)"); ax.set_title(title)
axes[0].set_ylabel("99th-pct command latency (ms)")
axes[0].text(5, 21.5, "one-way delay", ha="right", va="bottom", fontsize=6.8, color="#555555")
h, l = axes[0].get_legend_handles_labels()
fig.legend(h, l, loc="lower center", ncol=4, frameon=False, bbox_to_anchor=(0.5, -0.16))
fig.savefig(os.path.join(OUT, "fig_ctrl_latency.pdf")); plt.close(fig)

# -------------------------------------------------- Fig. C2: cost per command, idle, no loss
bars = [("Polling\n1 s", "poll", "h1", 1000), ("Polling\n100 ms", "poll", "h1", 100),
        ("Long\npolling", "lpoll", "h2", 0), ("Long\npolling", "lpoll", "h3", 0),
        ("REST\n+ SSE", "sse", "h2", 0), ("REST\n+ SSE", "sse", "h3", 0),
        ("gRPC\nstream", "grpc", "h2", 0), ("gRPC\nstream", "grpc", "h3", 0)]
pos = [0, 1.5, 3.05, 3.95, 5.5, 6.4, 7.95, 8.85]
fig, axes = plt.subplots(1, 2, figsize=(6.6, 2.4))
for ax, (col, ylab, title, fmt) in zip(axes, [
        ("requests_per_cmd", "HTTP requests per command", "(a) Additional requests", "{:.2f}"),
        ("bytes_per_cmd", "Link bytes per command (B)", "(b) Link bytes", "{:.0f}")]):
    for x, (lab, app, pr, iv) in zip(pos, bars):
        v = get("idle", app, pr, 0, col, iv)
        c = "#8a8a8a" if app == "poll" else COLOR[app]
        ax.bar(x, v, width=0.75, color=c if pr != "h3" else "white", edgecolor=c, lw=1.2,
               hatch="////" if pr == "h3" else None)
        ax.text(x, v, "0" if v == 0 else fmt.format(v), ha="center", va="bottom", fontsize=5.8)
    ax.set_xticks([0, 1.5, 3.5, 5.95, 8.4])
    ax.set_xticklabels(["Poll\n1 s", "Poll\n100 ms", "Long\npolling", "REST\n+ SSE", "gRPC\nstream"])
    ax.set_ylabel(ylab); ax.set_title(title); ax.grid(axis="x", visible=False)
    ax.set_ylim(0, ax.get_ylim()[1] * 1.12)
from matplotlib.patches import Patch
fig.legend([Patch(fc="#9a9a9a", ec="#9a9a9a"), Patch(fc="white", ec="#555555", hatch="////")],
           ["HTTP/1.1 (polling) or HTTP/2", "HTTP/3"], loc="lower center", ncol=2, frameon=False,
           bbox_to_anchor=(0.5, -0.14))
fig.savefig(os.path.join(OUT, "fig_ctrl_cost.pdf")); plt.close(fig)

# -------------------------------------------------- Fig. C3: uplink telemetry alongside commands, busy
fig, axes = plt.subplots(1, 2, figsize=(6.6, 2.5), sharey=True)
for ax, (p_, title) in zip(axes, PANEL):
    globals()["p_"] = p_
    ax.plot(LOSS, [get("busy", "poll", "h1", l, "uplink_msg_per_s", 100) for l in LOSS], label="REST polling 100 ms (HTTP/1.1)", **POLL)
    lines(ax, "uplink_msg_per_s")
    ax.set_ylim(0, 2100); ax.set_xticks(LOSS); ax.set_xlabel("Loss rate (%)"); ax.set_title(title)
axes[0].set_ylabel("Upward telemetry (meas./s)")
h, l = axes[0].get_legend_handles_labels()
fig.legend(h, l, loc="lower center", ncol=4, frameon=False, bbox_to_anchor=(0.5, -0.16))
fig.savefig(os.path.join(OUT, "fig_ctrl_uplink.pdf")); plt.close(fig)
print("ok")
