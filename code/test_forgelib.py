#!/usr/bin/env python3
"""Sanity tests for forgelib (forgeries keep their promises; metrics behave).
Usage: ../.venv/bin/python -I test_forgelib.py <cache_dir>   (after run_grid.py --prepare)"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forgelib as fl  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    if not cond:
        fails += 1
        print("FAIL", msg)


# metrics on synthetic scores
ids = [str(i) for i in range(100)]
pos = {str(i) for i in range(10)}
pool = set(ids)
perfect = np.array([1.0 if c in pos else 0.0 for c in ids])
check(fl.metrics(ids, perfect, pos, pool) == (1.0, 1.0), "perfect detector must give AUC 1, R-prec 1")
check(fl.metrics(ids, -perfect, pos, pool)[0] == 0.0, "reversed detector must give AUC 0")
check(abs(fl.metrics(ids, np.zeros(100), pos, pool)[0] - 0.5) < 1e-12, "constant scores must give AUC 0.5")
check(abs(fl.metrics(ids, np.zeros(100), pos, pool)[1] - 0.1) < 1e-12, "constant scores: R-prec = base rate")
half = {str(i) for i in range(50)}
check(fl.metrics(ids, perfect, pos, half) == (1.0, 1.0), "metrics restricted to the pool")

cache = Path(sys.argv[1])
for pkl in sorted(cache.glob("*.pkl")):
    obj = fl.load_cached(pkl.stem, None, cache)
    cases, step = obj["cases"], obj["step"]
    ctx = fl.context(cases, step)
    for fid in fl.FORGERIES:
        rng = np.random.default_rng(1)
        forged, P, pool = fl.forge(cases, fid, 0.02, rng, ctx)
        check(P <= pool, f"{pkl.stem} {fid}: positives inside the eligible pool")
        f2, P2, _ = fl.forge(cases, fid, 0.02, np.random.default_rng(1), ctx)
        check(P == P2 and all(f2[c] == forged[c] for c in P), f"{pkl.stem} {fid}: deterministic")
        for c in P:
            a, t = cases[c]
            b, u = forged[c]
            check(all(x <= y for x, y in zip(u, u[1:])), f"{pkl.stem} {fid} {c}: timestamps ordered")
            check(all(any((x - y) % step == 0 for y in t) for x in set(u) - set(t)) if step == fl.DAY else True,
                  f"{pkl.stem} {fid} {c}: new timestamps stay on the day grid")
            if fid == "F1 delete":
                check(len(b) == len(a) - 1 and b[0] == a[0], f"{fid} {c}")
            elif fid == "F2 insert":
                check(len(b) == len(a) + 1 and b[0] == a[0] and set(u) >= set(t), f"{fid} {c}")
            elif fid == "F3 swap":
                d = [i for i in range(len(a)) if a[i] != b[i]]
                check(len(d) == 2 and d[1] == d[0] + 1 and u == t and sorted(a) == sorted(b), f"{fid} {c}")
            elif fid == "F4 relabel":
                d = [i for i in range(len(a)) if a[i] != b[i]]
                check(len(d) == 1 and d[0] >= 1 and b[d[0]] in ctx["follows"][a[d[0] - 1]] and u == t, f"{fid} {c}")
            elif fid == "F5 backdate":
                d = [i for i in range(len(t)) if t[i] != u[i]]
                i = d[0] if d else None
                check(b == a and len(d) == 1 and t[i - 1] < u[i] < t[i] and (u[i] - t[i - 1]) % step == 0,
                      f"{fid} {c}")
    ex = fl.exposure(cases, step, obj["origin"])
    for name, (ntx, e) in ex.items():
        check((e >= 0).all(), f"{pkl.stem} {name}: exposure non-negative")
        if "daily" in name:
            check(e.max() <= fl.DAY, f"{pkl.stem} {name}: daily exposure at most one day")
    print(pkl.stem, "checked", {k: v[0] for k, v in ex.items()})

print("ALL TESTS PASS" if fails == 0 else f"{fails} FAILURES")
sys.exit(1 if fails else 0)
