"""Message-flow charts of the proposed scheme (two scenarios).

python3 fig_seq.py <outdir>   -> fig_flow_local.pdf, fig_flow_cloud.pdf
"""
import os, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

OUT = sys.argv[1]
plt.rcParams.update({"font.family": "Carlito", "pdf.fonttype": 42})
W = 7.4            # figure width (in)
ROW = 0.40         # vertical space per step (in)
HEAD_H = 0.52
FS_L, FS_S, FS_H = 8.4, 7.0, 8.2
GREY = "#555555"


def draw(lanes, steps, out):
    n = len(lanes)
    xs = [0.75 + i * (W - 1.5) / (n - 1) for i in range(n)]
    X = {k: x for (k, *_), x in zip(lanes, xs)}
    H = HEAD_H + 0.25 + ROW * len(steps) + 0.15
    fig = plt.figure(figsize=(W, H))
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, W); ax.set_ylim(0, H); ax.axis("off")
    bw = min(1.45, (W - 1.5) / (n - 1) - 0.12)
    top = H - 0.05
    for (k, l1, l2, shade) in lanes:
        x = X[k]
        ax.add_patch(Rectangle((x - bw / 2, top - HEAD_H), bw, HEAD_H, fc="#d9d9d9" if shade else "white",
                               ec="black", lw=1.0, zorder=3))
        ax.text(x, top - HEAD_H * 0.34, l1, ha="center", va="center", fontsize=FS_H, fontweight="bold", zorder=4)
        ax.text(x, top - HEAD_H * 0.72, l2, ha="center", va="center", fontsize=FS_S + 0.3, zorder=4)
        ax.plot([x, x], [0.05, top - HEAD_H], color="black", lw=0.7, ls=(0, (3, 3)), zorder=0)

    y = top - HEAD_H - 0.25
    for i, st in enumerate(steps, 1):
        kind, a, b, label, sub = st[:5]
        circ = chr(0x2460 + i - 1)
        yy = y - ROW * 0.42
        if kind == "self":
            side = st[5] if len(st) > 5 else 1
            x0 = X[a]; dx = 0.32 * side
            ax.plot([x0, x0 + dx, x0 + dx], [yy + 0.07, yy + 0.07, yy - 0.11], color="black", lw=1.1, zorder=2)
            ax.annotate("", xy=(x0, yy - 0.11), xytext=(x0 + dx, yy - 0.11),
                        arrowprops=dict(arrowstyle="-|>", lw=1.1, color="black", mutation_scale=9, shrinkA=0, shrinkB=0))
            tx = x0 + dx + 0.08 * side
            ha = "left" if side > 0 else "right"
            ax.text(tx, yy + 0.06, f"{circ} {label}", ha=ha, va="center", fontsize=FS_L, fontweight="bold",
                    bbox=dict(fc="white", ec="none", pad=0.4), zorder=5)
            ax.text(tx, yy - 0.10, sub, ha=ha, va="center", fontsize=FS_S, color=GREY,
                    bbox=dict(fc="white", ec="none", pad=0.4), zorder=5)
        else:
            xa, xb = X[a], X[b]
            ax.annotate("", xy=(xb, yy), xytext=(xa, yy), zorder=2,
                        arrowprops=dict(arrowstyle="<|-|>" if kind == "both" else "-|>", lw=1.3, color="black",
                                        mutation_scale=10, shrinkA=0, shrinkB=0))
            xm = (xa + xb) / 2
            ax.text(xm, yy + 0.04, f"{circ} {label}", ha="center", va="bottom", fontsize=FS_L, fontweight="bold",
                    bbox=dict(fc="white", ec="none", pad=0.3), zorder=5)
            ax.text(xm, yy - 0.05, sub, ha="center", va="top", fontsize=FS_S, color=GREY,
                    bbox=dict(fc="white", ec="none", pad=0.3), zorder=5)
        y -= ROW
    fig.savefig(out, bbox_inches="tight", pad_inches=0.03)
    plt.close(fig)


DEV = ("dev", "IoT device", "sensor / actuator", False)
EA = ("ea", "Edge Agent", "C-gRPC-Gateway", True)
EM = ("em", "Edge Master", "S-gRPC-Gateway", True)
AI = ("ai", "Local AI service", "lightweight model", False)
CL = ("cl", "Cloud Entity", "LMM AI service", False)

common_head = [
    ("msg", "dev", "ea", "Telemetry", "periodic, MQTT / CoAP"),
    ("self", "ea", None, "Event detected", "condition met, task raised"),
    ("msg", "ea", "em", "New task stream", "same QUIC connection"),
    ("self", "em", None, "Stream validation", "credential and delegation scope"),
    ("msg", "em", "ai", "Task request", "JSON-RPC 2.0"),
]

def tail(cmd_from):
    return [
        ("both", "ea", "em", "Cache lookup", "agent data cache"),
        ("msg", cmd_from, "em", "Control decision", "e.g., turn on the fan"),
        ("msg", "em", "ea", "Control command", "control stream"),
        ("self", "ea", None, "Duplicate check", "idempotency, history logged", -1),
        ("msg", "ea", "dev", "Actuation", "MQTT / CoAP command"),
        ("msg", "ea", "em", "Task closed", "task stream closed"),
    ]

local = common_head + [("msg", "ai", "em", "Decision", "within the deadline")] + tail("ai")
local = [s for s in local if not (s[3] == "Control decision")]
local[local.index(("msg", "ai", "em", "Decision", "within the deadline"))] = \
    ("msg", "ai", "em", "Decision", "in time, e.g., fan on")

cloud = common_head + [
    ("self", "ai", None, "Deadline exceeded", "no decision in time"),
    ("msg", "em", "cl", "Delegation", "task context, gRPC over QUIC"),
] + tail("cl")
cloud = [s for s in cloud if not (s[3] == "Control decision")]
cloud.insert(cloud.index(("both", "ea", "em", "Cache lookup", "agent data cache")),
             ("msg", "cl", "em", "Decision", "LMM result, e.g., fan on"))

os.makedirs(OUT, exist_ok=True)
draw([DEV, EA, EM, AI], local, os.path.join(OUT, "fig_flow_local.pdf"))
draw([DEV, EA, EM, AI, CL], cloud, os.path.join(OUT, "fig_flow_cloud.pdf"))
print("ok", len(local), len(cloud))
