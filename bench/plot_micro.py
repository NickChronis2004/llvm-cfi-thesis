#!/usr/bin/env python3
"""Overhead per indirect call as a function of N (microbenchmark).

Reads <run>/N<N>/results.csv written by run_bench.py for every N, and makes

    <run>/micro_overhead.png        one panel per call pattern (first/mid/last/rand)
    <run>/micro_overhead_nochain.png   same without chain (small values readable)
    <run>/micro_summary.csv         N, workload, variant, median_s, overhead_ns

overhead_ns = (median(variant) - median(baseline)) / iters * 1e9
  baseline = ltobase for clangcfi (same -flto build without the check),
             base for everything else (same pipeline without the pass)

Usage:
    python3 plot_micro.py --run results/micro/run_20261202_0015
    python3 plot_micro.py --run ... --mark lua=95,sqlite=40   # real bucket sizes
"""
import argparse
import csv
import glob
import os
import re
import statistics
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

COLORS = {"clangcfi": "#cc79a7", "chain": "#d55e00",
          "binsearch": "#0072b2", "trie": "#009e73"}
MARKERS = {"clangcfi": "D", "chain": "o", "binsearch": "s", "trie": "^"}


def quartiles(xs):
    if len(xs) < 2:
        return xs[0], xs[0]
    q = statistics.quantiles(xs, n=4)
    return q[0], q[2]


def load(run):
    """-> data[(N, workload, variant)] = [seconds, ...]"""
    data = defaultdict(list)
    for p in glob.glob(os.path.join(run, "N*", "results.csv")):
        m = re.search(r"N(\d+)$", os.path.dirname(p))
        if not m:
            continue
        n = int(m.group(1))
        with open(p) as f:
            for r in csv.DictReader(f):
                data[(n, r["workload"], r["variant"])].append(float(r["seconds"]))
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="folder with N*/results.csv")
    ap.add_argument("--iters", type=float, default=20e6,
                    help="calls per run (first argument in specs/micro.json)")
    ap.add_argument("--mark", default="",
                    help="vertical lines at real bucket sizes, e.g. lua=95,sqlite=40")
    a = ap.parse_args()

    data = load(a.run)
    if not data:
        raise SystemExit(f"no N*/results.csv under {a.run}")
    Ns = sorted({k[0] for k in data})
    workloads = [w for w in ("first", "mid", "last", "rand")
                 if any(k[1] == w for k in data)]
    variants = [v for v in ("chain", "binsearch", "trie", "clangcfi")
                if any(k[2] == v for k in data)]
    marks = [m.split("=") for m in a.mark.split(",") if "=" in m]

    def ref(v):
        return "ltobase" if v == "clangcfi" else "base"

    # overhead in ns per call: median, and the IQR of the variant around it
    ov = {}   # (n, w, v) -> (median_ns, lo_err, hi_err)
    rows = []
    for n in Ns:
        for w in workloads:
            for v in variants:
                # N=1 with LTO: tbl[] has a single entry, so LTO turns the
                # indirect call into a direct one -> nothing left to measure
                if n == 1 and ref(v) == "ltobase":
                    continue
                xs, bs = data.get((n, w, v)), data.get((n, w, ref(v)))
                if not xs or not bs:
                    continue
                b = statistics.median(bs)
                med = (statistics.median(xs) - b) / a.iters * 1e9
                q1, q3 = quartiles(xs)
                lo = med - (q1 - b) / a.iters * 1e9
                hi = (q3 - b) / a.iters * 1e9 - med
                ov[(n, w, v)] = (med, lo, hi)
                rows.append([n, w, v, f"{statistics.median(xs):.6f}", f"{med:.3f}"])

    with open(os.path.join(a.run, "micro_summary.csv"), "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["N", "workload", "variant", "median_s", "overhead_ns"])
        wr.writerows(rows)

    def figure(vs, tag):
        fig, axes = plt.subplots(2, 2, figsize=(10, 7), sharex=True)
        for ax, w in zip(axes.flat, workloads):
            for v in vs:
                pts = [(n, *ov[(n, w, v)]) for n in Ns if (n, w, v) in ov]
                if not pts:
                    continue
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                err = [[p[2] for p in pts], [p[3] for p in pts]]
                ax.errorbar(xs, ys, yerr=err, label=v, color=COLORS.get(v),
                            marker=MARKERS.get(v), markersize=4, capsize=2,
                            linewidth=1.3)
            for name, x in marks:
                ax.axvline(float(x), color="black", linestyle=":", linewidth=0.8)
                ax.annotate(name, (float(x), 1), xycoords=("data", "axes fraction"),
                            rotation=90, va="top", ha="right", fontsize=7)
            ax.axhline(0, color="black", linewidth=0.6)
            ax.set_xscale("log", base=2)
            ax.set_title(w)
            ax.grid(True, which="major", alpha=0.3)
        for ax in axes[1]:
            ax.set_xlabel("N (targets in the bucket)")
        for ax in axes[:, 0]:
            ax.set_ylabel("overhead per call [ns]")
        axes.flat[0].legend(fontsize=8)
        fig.suptitle("CFI check overhead per indirect call vs N "
                     "(median, bars = IQR; clangcfi vs ltobase, others vs base)",
                     fontsize=10)
        fig.tight_layout()
        out = os.path.join(a.run, f"micro_overhead{tag}.png")
        fig.savefig(out, dpi=200)
        return out

    outs = [figure(variants, "")]
    if "chain" in variants:
        outs.append(figure([v for v in variants if v != "chain"], "_nochain"))
    print("wrote", ", ".join(outs), "and micro_summary.csv")


if __name__ == "__main__":
    main()
