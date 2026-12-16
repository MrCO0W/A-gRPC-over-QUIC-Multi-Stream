#!/usr/bin/env python3
"""Measure how long a small local model takes per task request (for mastersim -service-ms).

Sends the task template + 20 observations to Ollama N times and prints the median and p90.
Standard library only.

  python3 calibrate_model.py --model qwen2.5:0.5b --template ../rpcbench/templates/agent_4k.txt --n 30
"""
import argparse, json, random, statistics, time, urllib.request


def observations(k=20, seed=1):
    rng = random.Random(seed)
    now = int(time.time())
    return "\n".join(f"greenhouse-1/temp-{i % 4} t={now + i} value={24 + rng.gauss(6, 1.5):.2f} C" for i in range(k))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen2.5:0.5b")
    ap.add_argument("--template", required=True)
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--num-predict", type=int, default=64)
    ap.add_argument("--threads", type=int, default=0, help="0 = Ollama default")
    ap.add_argument("--url", default="http://localhost:11434/api/generate")
    a = ap.parse_args()
    tmpl = open(a.template, encoding="utf-8").read()
    opts = {"num_predict": a.num_predict, "temperature": 0}
    if a.threads:
        opts["num_thread"] = a.threads

    def call(i):
        body = json.dumps({"model": a.model, "stream": False, "options": opts,
                           "prompt": tmpl + "\n\n[관측값]\n" + observations(seed=i) +
                           "\n\n위 관측값으로 판단과 제어 명령을 JSON으로 답하라."}).encode()
        req = urllib.request.Request(a.url, data=body, headers={"Content-Type": "application/json"})
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=300) as r:
            out = json.load(r)
        return (time.perf_counter() - t0) * 1000, out.get("prompt_eval_count"), out.get("eval_count")

    print("warm-up (model load)...")
    call(-1)
    xs = []
    for i in range(a.n):
        ms, pin, pout = call(i)
        xs.append(ms)
        print(f"{i + 1:3d}: {ms:8.1f} ms  (prompt tokens {pin}, output tokens {pout})")
    xs.sort()
    p90 = xs[int(0.9 * (len(xs) - 1))]
    print(f"\nmodel={a.model} num_predict={a.num_predict} threads={a.threads or 'default'}")
    print(f"median {statistics.median(xs):.1f} ms, p90 {p90:.1f} ms  -> use -service-ms {round(statistics.median(xs))}")


if __name__ == "__main__":
    main()
