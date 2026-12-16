"""Edge Agent procedure as implemented in rpcbench (cmd/edgegw, cmd/ctrledge), lab-paper flowchart style.

(a) upward flow of one data type, (b) downward command on the control stream.
python3 fig_algo.py <out.pdf>
"""
import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Polygon

OUT = sys.argv[1]
plt.rcParams.update({"font.family": "Carlito", "pdf.fonttype": 42})
FS, NOTE = 7.9, "#5a5a5a"
fig, ax = plt.subplots(figsize=(7.4, 6.2))
ax.set_xlim(-0.4, 18.45); ax.set_ylim(1.4, 15.0); ax.axis("off")


def rect(x, y, w, h, t, r=0.0):
    ax.add_patch(FancyBboxPatch((x - w/2, y - h/2), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                                fc="white", ec="black", lw=1.3, zorder=3))
    ax.text(x, y, t, ha="center", va="center", fontsize=FS, zorder=4, linespacing=1.3)


def diamond(x, y, w, h, t):
    ax.add_patch(Polygon([(x-w/2, y), (x, y+h/2), (x+w/2, y), (x, y-h/2)], closed=True,
                         fc="white", ec="black", lw=1.3, zorder=3))
    ax.text(x, y, t, ha="center", va="center", fontsize=FS - 0.3, zorder=4, linespacing=1.25)


def line(pts, head=True):
    xs, ys = zip(*pts)
    ax.plot(xs, ys, color="black", lw=1.8, zorder=1, solid_capstyle="butt")
    if head:
        ax.annotate("", xy=pts[-1], xytext=pts[-2], arrowprops=dict(arrowstyle="-|>", lw=1.8, color="black",
                    mutation_scale=11, shrinkA=0, shrinkB=0), zorder=2)


def lab(x, y, t):
    ax.text(x, y, t, ha="center", va="center", fontsize=FS)


def note(x, y, t, ha="left"):
    ax.text(x, y, t, ha=ha, va="center", fontsize=FS - 1.2, color=NOTE, style="italic", zorder=5,
            linespacing=1.15, bbox=dict(fc="white", ec="none", pad=0.4))


def title(x, t):
    ax.text(x, 14.7, t, ha="center", va="center", fontsize=FS + 1.2, fontweight="bold")


# =============================================================== (a) upward flow of data type k
L, R, BW, RW, BX = 3.1, 8.75, 5.0, 4.9, 5.9
G0, G1 = L + BW/2, R - RW/2
title(5.6, "(a) Upward flow of data type k")
rect(L, 13.75, 5.2, 0.7, "Start: data type k becomes active", r=0.35)
rect(L, 12.45, BX, 0.65, "conn ← QUIC_Conn(Edge Master)")
diamond(L, 11.15, BW, 1.15, "conn = NULL ?")
rect(R, 11.15, RW, 1.75, "conn ← Connect_QUIC();\ncontrol ← Open_Stream(conn,\nControl.Session);\nSend(control, Hello(last_seq))")
note(R, 12.3, "TLS 1.3 in 1 RTT", ha="center")
note(R, 10.02, "in the experiments: downward-command runs only", ha="center")
rect(L, 9.15, BX, 1.0, "stream[k] ← Open_Stream(conn,\nIngest.StreamBatches);  seq ← 0")
note(L, 8.4, "new stream on conn, no handshake", ha="center")
diamond(L, 7.15, BW, 1.15, "Flow still active ?")
rect(R, 7.15, RW, 0.7, "CloseSend(stream[k])")
diamond(L, 5.3, BW, 1.25, "Previous batch\nacknowledged ?")
rect(L, 3.15, BX, 1.25, "seq ← seq + 1;\nbatch ← Batch(k, seq, B meas.);\nSend(stream[k], batch)")
note(L, 2.2, "B = 20, or 600 under bulk load;\nAck(k, seq) returns on stream[k]", ha="center")
rect(R, 3.15, 2.0, 0.6, "End", r=0.3)

line([(L, 13.4), (L, 12.775)])
line([(L, 12.125), (L, 11.725)])
line([(G0, 11.15), (G1, 11.15)]); lab((G0+G1)/2, 11.4, "Yes")
line([(R, 9.85), (R, 9.72), (L, 9.72)], head=False)
ax.plot([R, R], [10.275, 10.17], color="black", lw=1.8, zorder=1)
line([(L, 10.575), (L, 9.65)]); lab(L - 0.35, 10.2, "No")
line([(L, 8.65), (L, 7.725)])
line([(G0, 7.15), (G1, 7.15)]); lab((G0+G1)/2, 7.4, "No")
line([(R, 6.8), (R, 3.45)])
line([(L, 6.575), (L, 5.925)]); lab(L - 0.4, 6.25, "Yes")
line([(L - BW/2, 5.3), (0.05, 5.3), (0.05, 7.9), (L, 7.9)]); lab(L - BW/2 - 0.05, 5.55, "No")
note(G0 + 0.15, 5.3, "wait for the ack\nor the end of the flow")
note(G0 + 0.15, 4.45, "one batch in flight\nper stream")
line([(L, 4.675), (L, 3.775)]); lab(L - 0.4, 4.2, "Yes")
line([(L - BX/2, 3.15), (-0.25, 3.15), (-0.25, 7.9), (0.05, 7.9)], head=False)

# =============================================================== (b) downward command
ax.plot([11.45, 11.45], [1.6, 14.9], color="#9a9a9a", lw=0.8, ls=(0, (3, 3)))
X, W2, D = 13.85, 3.9, 17.45
title(14.9, "(b) Downward command")
rect(X, 13.6, W2, 1.0, "Start: command c arrives\non the control stream", r=0.35)
diamond(X, 11.5, W2, 1.45, "c.seq already\nreceived ?")
rect(D, 11.5, 1.8, 0.9, "Discard c\n(duplicate)")
note(D, 10.75, "no second ack", ha="center")
rect(X, 9.3, W2, 1.0, "Mark c.seq as received;\nActuate(c)")
note(X, 8.5, "actuator stub in the experiments", ha="center")
rect(X, 7.0, W2, 1.0, "Send(control,\nCommandAck(c.seq))")
note(X, 6.15, "same stream, no extra request", ha="center")
rect(X, 3.15, 2.0, 0.6, "End", r=0.3)

line([(X, 13.1), (X, 12.225)])
line([(X + W2/2, 11.5), (D - 0.9, 11.5)]); lab((X + W2/2 + D - 0.9)/2, 11.75, "Yes")
line([(X, 10.775), (X, 9.8)]); lab(X - 0.35, 10.3, "No")
line([(X, 8.8), (X, 7.5)])
line([(X, 6.5), (X, 3.45)])
line([(D, 10.45), (D, 3.15), (X + 1.0, 3.15)])
ax.plot([D, D], [11.05, 10.95], color="black", lw=1.8, zorder=1)
fig.savefig(OUT, bbox_inches="tight", pad_inches=0.03)
print("ok")
