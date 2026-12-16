#!/usr/bin/env python3
"""Generate GAIA topology/scenario files for experiment M (multi-agent service).

Topology (same Edge link as experiment A, so the base RTT stays 40 ms):

  c0..c{N-1} --(1 ms)-- r0 ==(18 ms, 50 Mbit/s, loss)== r1 --(1 ms)-- s0  Edge Master
                                                          r1 --(20 ms)-- s1  Cloud Entity

Matrix (default): detector {naive, ded} x mode {rest, h3} x N {1,4,8} x loss {0,1}
                  + detector poll x mode h3 x N x loss
Run with run_sweep.sh and DONE_FILE=agent_c0.json.

  python3 gen_multiagent.py --gaia $GAIA --rpcbench $REPO/rpcbench_ext --out $REPO/scripts/manifest_ma
"""
import argparse, json, os, sys

ACCESS_DELAY, WAN_DELAY, CLOUD_DELAY = 1.0, 18.0, 20.0
ACCESS_BW, WAN_BW, CLOUD_BW = 1000.0, 50.0, 100.0
ACCESS_Q, WAN_Q = 1000, 100


def tag(x):
    return str(int(x)) if float(x).is_integer() else str(x).replace(".", "p")


def topo_text(n, loss):
    L = ["topoType:Generic",
         "router:r0,10.0.1.0/24,10.0.1.1",
         "router:r1,10.0.2.0/24,10.0.2.1"]
    for i in range(n):
        L.append(f"client:c{i},r0,10.0.1.{2 + i}")
    L += ["server:s0,r1,10.0.2.2", "server:s1,r1,10.0.2.3"]
    for i in range(n):
        L.append(f"link:c{i},r0,{ACCESS_DELAY},{ACCESS_Q},{ACCESS_BW},0.0,0")
    L.append(f"link:r0,r1,{WAN_DELAY},{WAN_Q},{WAN_BW},{loss},0")
    L.append(f"link:s0,r1,{ACCESS_DELAY},{ACCESS_Q},{ACCESS_BW},0.0,0")
    L.append(f"link:s1,r1,{CLOUD_DELAY},{ACCESS_Q},{CLOUD_BW},0.0,0")
    L += ["transitSubnet:172.31.0.0/16", "changeNetem:false"]
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gaia", required=True)
    ap.add_argument("--rpcbench", required=True, help="rpcbench_ext folder (bin/ and certs/)")
    ap.add_argument("--out", required=True, help="folder for manifest.json")
    ap.add_argument("--detectors", default="naive,ded")
    ap.add_argument("--modes", default="rest,h3")
    ap.add_argument("--agents", default="1,4,8")
    ap.add_argument("--losses", default="0,1")
    ap.add_argument("--poll", default="h3", help="modes for the poll (always-on) arm; empty to skip")
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--duration", type=int, default=180)
    ap.add_argument("--warmup", type=int, default=10)
    ap.add_argument("--service-ms", type=float, default=800)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--qmax", type=int, default=64)
    ap.add_argument("--cloud-service-ms", type=float, default=300)
    ap.add_argument("--cloud-workers", type=int, default=4)
    ap.add_argument("--mean-gap", type=float, default=10)
    ap.add_argument("--deadline-ms", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()

    gaia, rb = os.path.abspath(a.gaia), os.path.abspath(a.rpcbench)
    for p in (os.path.join(gaia, "cli.py"), os.path.join(rb, "bin", "agentsim"), os.path.join(rb, "bin", "mastersim"),
              os.path.join(rb, "certs", "ca.pem")):
        if not os.path.exists(p):
            print("warning: missing", p, file=sys.stderr)
    certs, bin_ = os.path.join(rb, "certs"), os.path.join(rb, "bin")
    topo_dir, xp_dir = os.path.join(gaia, "config", "topo"), os.path.join(gaia, "config", "xp")
    os.makedirs(topo_dir, exist_ok=True)
    os.makedirs(xp_dir, exist_ok=True)

    cells = []
    for det in a.detectors.split(","):
        for mode in a.modes.split(","):
            cells.append((det.strip(), mode.strip()))
    for mode in [m for m in a.poll.split(",") if m.strip()]:
        cells.append(("poll", mode.strip()))

    runs, topos = [], {}
    for loss in [float(x) for x in a.losses.split(",")]:
        for n in [int(x) for x in a.agents.split(",")]:
            tp = os.path.join(topo_dir, f"topo_ma_n{n}_l{tag(loss)}")
            with open(tp, "w") as f:
                f.write(topo_text(n, loss))
            topos[f"n{n}_l{tag(loss)}"] = tp
            for det, mode in cells:
                name = f"xp_ma_{det}_{mode}_n{n}_l{tag(loss)}"
                cloud = (f"{bin_}/mastersim -role cloud -modes h3 -workers {a.cloud_workers} "
                         f"-service-ms {a.cloud_service_ms} -certs {certs} -out {{output_dir}}")
                master = (f"{bin_}/mastersim -role edge -modes {mode} -workers {a.workers} -qmax {a.qmax} "
                          f"-service-ms {a.service_ms} -cloud 10.0.2.3 -cloud-server-name 10.0.2.2 "
                          f"-ca {certs}/ca.pem -certs {certs} -out {{output_dir}}")
                lines = ["xpType:workload_exp", f"topo_file:{tp}",
                         f"duration:{a.warmup + a.duration + 10}", "mptcp:no", "pcap:no", "congctrl:cubic",
                         f"workload:s1,custom_server,{cloud}",
                         f"workload:s0,custom_server,{master}"]
                for i in range(n):
                    lines.append(
                        f"workload:c{i},custom_client,{bin_}/agentsim -id c{i} -server 10.0.2.2 -mode {mode} "
                        f"-ca {certs}/ca.pem -server-name 10.0.2.2 -detector {det} -seed {a.seed} "
                        f"-duration {a.duration}s -warmup {a.warmup}s -mean-gap {a.mean_gap}s "
                        f"-deadline {a.deadline_ms}ms -out {{output_dir}}/agent_c{i}.json "
                        f"-param loss_pct={loss} -param n={n}")
                xp = os.path.join(xp_dir, name)
                with open(xp, "w") as f:
                    f.write("\n".join(lines) + "\n")
                runs.append(dict(name=name, topo=tp, xp=xp, det=det, mode=mode, n=n, loss_pct=loss))

    man = dict(schema="rpcbench.ma.manifest/1", gaia=gaia, rpcbench=rb, repeats=a.repeats,
               params=vars(a), topologies=topos, runs=runs)
    os.makedirs(a.out, exist_ok=True)
    mp = os.path.join(os.path.abspath(a.out), "manifest.json")
    with open(mp, "w") as f:
        json.dump(man, f, indent=2)
    per = a.warmup + a.duration + 10 + 25
    print(f"scenarios {len(runs)}, repeats {a.repeats} -> {len(runs) * a.repeats} runs, "
          f"about {len(runs) * a.repeats * per / 3600:.1f} h")
    print("manifest  ", mp)


if __name__ == "__main__":
    main()
