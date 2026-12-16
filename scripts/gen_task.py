#!/usr/bin/env python3
"""Generate GAIA topology/scenario files for experiment T (Task Cache).

Same Edge link as experiment A (c0 -- r0 == r1 -- s0, base RTT 40 ms, 50 Mbit/s,
loss on the r0-r1 link) and the same hol load (8 streams, batch 20, one batch in
flight). Each batch is one task request carrying the template (full), or the
32-byte TaskID after a one-time registration (ref), or the TaskID plus
dictionary-compressed observations (refpack).

  python3 gen_task.py --gaia $GAIA --rpcbench $REPO/rpcbench_ext --out $REPO/scripts/manifest_task
"""
import argparse, json, os

ARMS = [("rest", "full"), ("grpc", "full"), ("h3", "full"), ("h3", "ref"), ("h3", "refpack")]
TOPO = """topoType:Generic
router:r0,10.0.1.0/24,10.0.1.1
router:r1,10.0.2.0/24,10.0.2.1
client:c0,r0,10.0.1.2
server:s0,r1,10.0.2.2
link:c0,r0,1.0,1000,1000.0,0.0,0
link:r0,r1,18.0,100,50.0,{loss},0
link:s0,r1,1.0,1000,1000.0,0.0,0
transitSubnet:172.31.0.0/16
changeNetem:false
"""


def tag(x):
    return str(int(x)) if float(x).is_integer() else str(x).replace(".", "p")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gaia", required=True)
    ap.add_argument("--rpcbench", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--losses", default="0,1,5")
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--duration", type=int, default=30)
    ap.add_argument("--warmup", type=int, default=5)
    ap.add_argument("--template", default=None, help="default: <rpcbench>/templates/agent_4k.txt")
    a = ap.parse_args()
    gaia, rb = os.path.abspath(a.gaia), os.path.abspath(a.rpcbench)
    tmpl = a.template or os.path.join(rb, "templates", "agent_4k.txt")
    bins, certs = os.path.join(rb, "bin"), os.path.join(rb, "certs")
    os.makedirs(os.path.join(gaia, "config", "topo"), exist_ok=True)
    os.makedirs(os.path.join(gaia, "config", "xp"), exist_ok=True)
    runs, topos = [], {}
    for loss in [float(x) for x in a.losses.split(",")]:
        tp = os.path.join(gaia, "config", "topo", f"topo_task_l{tag(loss)}")
        open(tp, "w").write(TOPO.format(loss=loss))
        topos[tag(loss)] = tp
        for mode, tm in ARMS:
            name = f"xp_task_{mode}_{tm}_l{tag(loss)}"
            server = f"{bins}/cloudgw -certs {certs} -bind 0.0.0.0 -modes {mode}"
            client = (f"{bins}/edgegw -server {{server_ip:s0}} -mode {mode} -streams 8 -batch 20 -pad 0 "
                      f"-inflight 1 -duration {a.duration}s -warmup {a.warmup}s -ca {certs}/ca.pem "
                      f"-server-name 10.0.2.2 -label task-{mode}-{tm}-loss{tag(loss)} "
                      f"-template {tmpl} -template-mode {tm} -out {{output_dir}}/rpcbench.json "
                      f"-param loss_pct={loss} -param regime=task -param tmode={tm} -param streams=8")
            xp = os.path.join(gaia, "config", "xp", name)
            open(xp, "w").write("\n".join([
                "xpType:workload_exp", f"topo_file:{tp}", f"duration:{a.warmup + a.duration + 10}",
                "mptcp:no", "pcap:no", "congctrl:cubic",
                f"workload:s0,custom_server,{server}", f"workload:c0,custom_client,{client}"]) + "\n")
            runs.append(dict(name=name, topo=tp, xp=xp, mode=mode, tmode=tm, loss_pct=loss))
    os.makedirs(a.out, exist_ok=True)
    mp = os.path.join(os.path.abspath(a.out), "manifest.json")
    json.dump(dict(schema="rpcbench.task.manifest/1", gaia=gaia, rpcbench=rb, repeats=a.repeats,
                   template=tmpl, template_bytes=os.path.getsize(tmpl) if os.path.exists(tmpl) else None,
                   topologies=topos, runs=runs), open(mp, "w"), indent=2)
    per = a.warmup + a.duration + 10 + 20
    print(f"scenarios {len(runs)}, repeats {a.repeats} -> {len(runs) * a.repeats} runs, "
          f"about {len(runs) * a.repeats * per / 3600:.1f} h")
    print("manifest  ", mp)


if __name__ == "__main__":
    main()
