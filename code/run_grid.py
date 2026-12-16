#!/usr/bin/env python3
"""Full experiment grid for the MAIDSS 2027 paper (resumable).

  logs x forgeries (5) x forgery rates (1, 2, 5 %) x seeds (10) -> detectors D1-D5
  + per-log anchoring exposure (deterministic, computed once)

Outputs in ../results/: logs.csv, grid.csv (one row per run), exposure.csv, exposure_cdf.csv,
run.log. Rows already in grid.csv are skipped, so the run can be restarted after an interruption.

Usage. PYTHONHASHSEED=0 makes pm4py's inductive miner (D4) deterministic; -P -s keep the script
directory and user site-packages off sys.path (-I would also ignore PYTHONHASHSEED):
  PYTHONHASHSEED=0 ../.venv/bin/python -P -s run_grid.py --prepare     # parse the XES once
  PYTHONHASHSEED=0 ../.venv/bin/python -P -s run_grid.py --workers 4   # run (or resume) the grid
"""
import argparse
import csv
import multiprocessing as mp
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import forgelib as fl  # noqa: E402

ROOT = HERE.parent
DATA, RES = ROOT / "data", ROOT / "results"
CACHE = RES / "cache"
LOGS = {"Sepsis": DATA / "Sepsis/log.xes.gz", "BPIC2012": DATA / "BPIC2012/log.xes.gz",
        "RTFM": DATA / "RTFM/log.xes.gz"}
RATES = [0.01, 0.02, 0.05]
SEEDS = list(range(10))
COLS = ["log", "forgery", "rate", "seed", "n_pos", "n_pool"] + \
       [f"{d}_{m}" for d in fl.DETECTORS for m in ("auc", "rprec")] + ["seconds"]

_cache = {}


def _log(name):
    if name not in _cache:
        obj = fl.load_cached(name, LOGS[name], CACHE)
        obj["ctx"] = fl.context(obj["cases"], obj["step"])
        _cache[name] = obj
    return _cache[name]


def run_one(task):
    name, fid, rate, seed = task
    t0 = time.time()
    obj = _log(name)
    ss = np.random.SeedSequence([2027, seed, int(round(rate * 100)), fl.FORGERIES.index(fid)])
    rng = np.random.default_rng(ss)
    forged, pos, pool = fl.forge(obj["cases"], fid, rate, rng, obj["ctx"])
    ids, scores = fl.detect(forged, seed)
    row = [name, fid, rate, seed, len(pos), len(pool)]
    for d in fl.DETECTORS:
        row += [round(v, 6) for v in fl.metrics(ids, scores[d], pos, pool)]
    return row + [round(time.time() - t0, 1)]


def prepare():
    RES.mkdir(exist_ok=True)
    with open(RES / "logs.csv", "w", newline="") as f, open(RES / "exposure.csv", "w", newline="") as g, \
            open(RES / "exposure_cdf.csv", "w", newline="") as h:
        wl, we, wc = csv.writer(f), csv.writer(g), csv.writer(h)
        wl.writerow(["log", "cases", "events", "activities", "variants", "span_days", "grid"])
        we.writerow(["log", "design", "anchor_tx", "median_days", "p95_days", "max_days"]
                    + [f"protected_{k.replace(' ', '')}" for k in fl.DELTAS])
        wc.writerow(["log", "design", "quantile", "exposure_days"])
        for name in LOGS:
            obj = fl.load_cached(name, LOGS[name], CACHE)
            d = fl.describe(obj["cases"], obj["step"])
            wl.writerow([name] + [round(v, 1) if isinstance(v, float) else v for v in d.values()])
            for design, (ntx, e) in fl.exposure(obj["cases"], obj["step"], obj["origin"]).items():
                we.writerow([name, design, ntx] + [round(float(x) / fl.DAY, 4) for x in
                            (np.median(e), np.percentile(e, 95), e.max())]
                            + [round(float(np.mean(e <= dl)), 6) for dl in fl.DELTAS.values()])
                for q in np.linspace(0, 1, 201):
                    wc.writerow([name, design, round(q, 3), round(float(np.quantile(e, q)) / fl.DAY, 6)])
            print(name, d, flush=True)


def main():
    if sys.flags.hash_randomization:
        sys.exit("Hash randomisation is on: pm4py's inductive miner iterates over sets of strings, so D4 would\n"
                 "not be reproducible. Run with PYTHONHASHSEED=0 and -P -s (not -I, which ignores it):\n"
                 "  PYTHONHASHSEED=0 ../.venv/bin/python -P -s run_grid.py ...")
    ap = argparse.ArgumentParser()
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    if args.prepare:
        prepare()
        return
    out = RES / "grid.csv"
    done = set()
    if out.exists():
        with open(out) as f:
            for r in csv.DictReader(f):
                done.add((r["log"], r["forgery"], float(r["rate"]), int(r["seed"])))
    else:
        with open(out, "w", newline="") as f:
            csv.writer(f).writerow(COLS)
    # largest log first for load balancing
    tasks = [(n, fid, r, s) for n in ["RTFM", "BPIC2012", "Sepsis"] for r in RATES for fid in fl.FORGERIES
             for s in SEEDS if (n, fid, r, s) not in done]
    print(f"{len(done)} runs done, {len(tasks)} to go, {args.workers} workers", flush=True)
    t0 = time.time()
    with mp.get_context("spawn").Pool(args.workers) as pool, open(out, "a", newline="") as f:
        w = csv.writer(f)
        for i, row in enumerate(pool.imap_unordered(run_one, tasks), 1):
            w.writerow(row)
            f.flush()
            print(f"[{i}/{len(tasks)} {time.time() - t0:6.0f}s] {row[0]} {row[1]} rate={row[2]} seed={row[3]} "
                  f"n={row[4]} D2 auc={row[8]:.3f} ({row[-1]}s)", flush=True)
    print("GRID DONE", flush=True)


if __name__ == "__main__":
    main()
