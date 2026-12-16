"""forgelib: forgeries, detectors, metrics and anchoring exposure for the MAIDSS 2027 paper
"Can Process Mining Catch a Forged Event Log?". Public 4TU logs only.

Conventions
- A log is a dict case_id -> (activities: list[str], timestamps: list[int seconds, UTC]),
  events in recorded order. Only 'complete' lifecycle events are kept.
- Every forgery changes one event of a case and keeps the log's timestamp grid (a date-only
  log stays date-only), so no detector can win on a formatting artefact.
- Detectors are fitted on the forged log (the auditor only sees that log). Metrics are computed
  over the cases ELIGIBLE for the forgery, so that a detector cannot score by recognising which
  cases were forgeable (selection-bias control).
"""
import collections
import contextlib
import io
import math
import pickle
import warnings

import numpy as np
import pandas as pd

with contextlib.redirect_stdout(io.StringIO()):          # pm4py prints a banner on import
    import pm4py
from pm4py.algo.conformance.tokenreplay import algorithm as token_replay
from pm4py.objects.log.obj import Event, EventLog, Trace
from scipy import sparse
from sklearn.ensemble import IsolationForest

warnings.filterwarnings("ignore")

HOUR, DAY, WEEK = 3600, 86400, 7 * 86400
FORGERIES = ["F1 delete", "F2 insert", "F3 swap", "F4 relabel", "F5 backdate"]
DETECTORS = ["D1", "D2", "D3", "D4", "D5"]
DETECTOR_NAMES = {"D1": "variant rarity", "D2": "transition likelihood", "D3": "time-gap outlier",
                  "D4": "conformance (IMf + token replay)", "D5": "isolation forest"}


# ------------------------------------------------------------------ loading
def parse_xes(path):
    df = pm4py.read_xes(str(path))
    if "lifecycle:transition" in df.columns:
        df = df[df["lifecycle:transition"].astype(str).str.lower() == "complete"]
    df = df.rename(columns={"case:concept:name": "case", "concept:name": "act", "time:timestamp": "ts"})
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df[["case", "act", "ts"]].reset_index(drop=True)
    df["ord"] = np.arange(len(df))
    df = df.sort_values(["case", "ts", "ord"], kind="stable")
    cases = {}
    for c, g in df.groupby("case", sort=False):
        secs = (g.ts - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(seconds=1)   # unit-independent
        cases[str(c)] = (list(g.act.astype(str)), [int(x) for x in secs])
    return cases


def granularity(cases):
    """(step, origin). Day grid if >= 95 % of events share at most two UTC times of day (a
    date-only log in local time, two daylight-saving offsets); origin = the commonest offset.
    Otherwise minute grid if >= 99 % are on whole minutes, else second grid."""
    t = np.array([x for _, ts in cases.values() for x in ts])
    tod = collections.Counter((t % DAY).tolist())
    top = tod.most_common(2)
    if sum(n for _, n in top) >= 0.95 * len(t):
        return DAY, int(top[0][0])
    return (60 if np.mean(t % 60 == 0) >= 0.99 else 1), 0


def load_cached(name, xes_path, cache_dir):
    """Parse once, then reuse a pickle that this code wrote itself."""
    p = cache_dir / f"{name}.pkl"
    if p.exists():
        return pickle.loads(p.read_bytes())
    cases = parse_xes(xes_path)
    step, origin = granularity(cases)
    obj = {"cases": cases, "step": step, "origin": origin}
    cache_dir.mkdir(parents=True, exist_ok=True)
    p.write_bytes(pickle.dumps(obj))
    return obj


def describe(cases, step):
    ev = [x for _, t in cases.values() for x in t]
    return {"cases": len(cases), "events": len(ev),
            "activities": len({x for a, _ in cases.values() for x in a}),
            "variants": len({tuple(a) for a, _ in cases.values()}),
            "span_days": (max(ev) - min(ev)) / DAY,
            "grid": {DAY: "day", 60: "minute", 1: "second"}[step]}


def context(cases, step):
    acts = collections.Counter(x for a, _ in cases.values() for x in a)
    follows = collections.defaultdict(set)
    for a, _ in cases.values():
        for x, y in zip(a, a[1:]):
            follows[x].add(y)
    return {"acts": list(acts), "p": np.array(list(acts.values()), dtype=float) / sum(acts.values()),
            "follows": {k: sorted(v) for k, v in follows.items()}, "step": step}


# ------------------------------------------------------------------ forgeries
def between(lo, hi, step):
    """A time after lo, at most half-way to hi, on lo's grid; None if there is no room."""
    k = ((hi - lo) // 2) // step
    return lo + k * step if k >= 1 else None


def f_delete(a, t, rng, ctx):
    """Remove one event other than the first."""
    i = int(rng.integers(1, len(a)))
    return a[:i] + a[i + 1:], t[:i] + t[i + 1:]


def f_insert(a, t, rng, ctx):
    """Add an activity drawn from the log's activity frequencies after a random event, timed on
    the grid between its neighbours (or at its predecessor's time if there is no room)."""
    i = int(rng.integers(1, len(a) + 1))
    x = ctx["acts"][int(rng.choice(len(ctx["acts"]), p=ctx["p"]))]
    ti = t[i - 1] if i == len(a) else (between(t[i - 1], t[i], ctx["step"]) or t[i - 1])
    return a[:i] + [x] + a[i:], t[:i] + [ti] + t[i:]


def f_swap(a, t, rng, ctx):
    """Exchange two adjacent, different activities; timestamps stay where they were."""
    cand = [i for i in range(len(a) - 1) if a[i] != a[i + 1]]
    i = cand[int(rng.integers(len(cand)))]
    b = a[:]
    b[i], b[i + 1] = b[i + 1], b[i]
    return b, t[:]


def f_relabel(a, t, rng, ctx):
    """Replace an activity (not the first) by another one observed after the same predecessor."""
    cand = [i for i in range(1, len(a)) if any(x != a[i] for x in ctx["follows"].get(a[i - 1], ()))]
    i = cand[int(rng.integers(len(cand)))]
    alts = [x for x in ctx["follows"][a[i - 1]] if x != a[i]]
    b = a[:]
    b[i] = alts[int(rng.integers(len(alts)))]
    return b, t[:]


def f_backdate(a, t, rng, ctx):
    """Move one event about half-way towards its predecessor (gap >= 2 days), on the grid;
    the order of events does not change."""
    step = ctx["step"]
    cand = [i for i in range(1, len(a)) if t[i] - t[i - 1] >= 2 * DAY and between(t[i - 1], t[i], step)]
    i = cand[int(rng.integers(len(cand)))]
    u = t[:]
    u[i] = between(t[i - 1], t[i], step)
    return a[:], u


FORGE = dict(zip(FORGERIES, [f_delete, f_insert, f_swap, f_relabel, f_backdate]))


def eligible(fid, a, t, ctx):
    if fid == "F1 delete":
        return len(a) >= 3
    if fid == "F2 insert":
        return len(a) >= 1
    if fid == "F3 swap":
        return any(a[i] != a[i + 1] for i in range(len(a) - 1))
    if fid == "F4 relabel":
        return any(x != a[i] for i in range(1, len(a)) for x in ctx["follows"].get(a[i - 1], ()))
    if fid == "F5 backdate":
        return any(t[i] - t[i - 1] >= 2 * DAY and between(t[i - 1], t[i], ctx["step"])
                   for i in range(1, len(a)))
    raise KeyError(fid)


def forge(cases, fid, rate, rng, ctx, min_pos=10):
    """Forge round(rate * |cases|) cases (at least min_pos), drawn from the eligible pool."""
    ids = sorted(cases)
    pool = [c for c in ids if eligible(fid, *cases[c], ctx)]
    k = min(len(pool), max(min_pos, round(rate * len(ids))))
    forged, pos = dict(cases), set()
    for j in rng.permutation(len(pool))[:k]:
        c = pool[j]
        forged[c] = FORGE[fid](*cases[c], rng, ctx)
        pos.add(c)
    return forged, pos, set(pool)


# ------------------------------------------------------------------ detectors
def _to_frame(ids, cases):
    lens = [len(cases[c][0]) for c in ids]
    return pd.DataFrame({
        "case": np.repeat(np.arange(len(ids)), lens).astype(str),
        "act": [x for c in ids for x in cases[c][0]],
        "ts": pd.to_datetime(np.fromiter((x for c in ids for x in cases[c][1]), dtype=np.int64,
                                         count=sum(lens)), unit="s", utc=True)})


def detect(cases, seed, which=DETECTORS):
    """Return (ids, {detector: scores}), higher score = more suspicious."""
    ids = list(cases)
    n = len(ids)
    out = {}
    var = [tuple(cases[c][0]) for c in ids]
    vc = collections.Counter(var)
    if "D1" in which:
        out["D1"] = np.array([-math.log(vc[v] / n) for v in var])
    if "D2" in which or "D3" in which:
        tr, fan = collections.Counter(), collections.Counter()
        gaps = collections.defaultdict(list)
        for c in ids:
            a, t = cases[c]
            s = ["^"] + a + ["$"]
            for x, y in zip(s, s[1:]):
                tr[(x, y)] += 1
                fan[x] += 1
            for k in range(1, len(a)):
                gaps[(a[k - 1], a[k])].append(math.log1p(max(0, t[k] - t[k - 1])))
        stats = {}
        for key, v in gaps.items():
            v = np.asarray(v)
            med = float(np.median(v))
            stats[key] = (med, float(np.median(np.abs(v - med))) * 1.4826 + 1e-6)
        d2, d3 = np.empty(n), np.empty(n)
        for r, c in enumerate(ids):
            a, t = cases[c]
            s = ["^"] + a + ["$"]
            d2[r] = max(-math.log(tr[(x, y)] / fan[x]) for x, y in zip(s, s[1:]))
            z = [abs(math.log1p(max(0, t[k] - t[k - 1])) - stats[(a[k - 1], a[k])][0])
                 / stats[(a[k - 1], a[k])][1] for k in range(1, len(a))]
            d3[r] = max(z) if z else 0.0
        out["D2"], out["D3"] = d2, d3
    if "D4" in which:
        df = _to_frame(ids, cases)
        net, im, fm = pm4py.discover_petri_net_inductive(df, noise_threshold=0.2, activity_key="act",
                                                         case_id_key="case", timestamp_key="ts")
        variants = list(vc)
        vlog = EventLog([Trace([Event({"concept:name": x}) for x in v]) for v in variants])
        res = token_replay.apply(vlog, net, im, fm)
        fit = {v: r["trace_fitness"] for v, r in zip(variants, res)}
        out["D4"] = np.array([1.0 - fit[v] for v in var])
    if "D5" in which:
        out["D5"] = _isolation_forest(ids, cases, seed)
    return ids, out


def _isolation_forest(ids, cases, seed):
    """Isolation forest on activity counts, directly-follows counts (with start/end markers)
    and four time features (length, log duration, log max gap, log median gap)."""
    col = {}
    rows, cols, vals, num = [], [], [], np.zeros((len(ids), 4))
    for r, c in enumerate(ids):
        a, t = cases[c]
        s = ["^"] + a + ["$"]
        feats = collections.Counter(("a", x) for x in a)
        feats.update(("p", x, y) for x, y in zip(s, s[1:]))
        for f, v in feats.items():
            rows.append(r)
            cols.append(col.setdefault(f, len(col)))
            vals.append(v)
        g = np.diff(t) if len(t) > 1 else np.zeros(1)
        num[r] = (len(a), math.log1p(t[-1] - t[0]), math.log1p(max(0, g.max())), math.log1p(max(0, np.median(g))))
    x = sparse.hstack([sparse.csr_matrix((vals, (rows, cols)), shape=(len(ids), len(col))),
                       sparse.csr_matrix(num)]).tocsr()
    clf = IsolationForest(n_estimators=200, random_state=seed, n_jobs=1).fit(x)
    return -clf.score_samples(x)


# ------------------------------------------------------------------ metrics
def metrics(ids, scores, pos, pool):
    """ROC-AUC (ties averaged) and R-precision (precision in the top k = |pos| alerts, ties at the
    cut shared pro rata), over the eligible pool only."""
    mask = np.array([c in pool for c in ids])
    y = np.array([c in pos for c in ids])[mask]
    s = np.asarray(scores, dtype=float)[mask]
    n1, n0 = int(y.sum()), int((~y).sum())
    r = pd.Series(s).rank().to_numpy()
    auc = (r[y].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)
    thr = np.sort(s)[::-1][n1 - 1]
    above, at = s > thr, s == thr
    rprec = (y[above].sum() + (n1 - above.sum()) * y[at].mean()) / n1
    return float(auc), float(rprec)


# ------------------------------------------------------------------ anchoring exposure
DESIGNS = ["A1 per event", "A2 per case at completion", "A3 hourly Merkle root",
           "A4 daily Merkle root", "A5 weekly Merkle root"]
DELTAS = {"1 h": HOUR, "1 d": DAY, "7 d": WEEK, "30 d": 30 * DAY, "365 d": 365 * DAY}


def exposure(cases, step, origin):
    """Per design: number of anchor transactions over the log span and the exposure of every
    event (time from its recording to the anchor that covers it).
    Batches are anchored every period, empty or not, and each root is chained to the previous
    one, so that removing a whole batch is also visible. For a date-only log each event is taken
    as recorded at the start of its (local) day, which gives the largest exposure; hourly batches
    are not applicable there."""
    ev = np.array([x for _, t in cases.values() for x in t], dtype=np.int64)
    end = np.array([max(t) for _, t in cases.values() for _ in t], dtype=np.int64)
    if step == DAY:
        ev = origin + np.round((ev - origin) / DAY).astype(np.int64) * DAY
        end = origin + np.round((end - origin) / DAY).astype(np.int64) * DAY
    out = {"A1 per event": (len(ev), np.zeros(len(ev))),
           "A2 per case at completion": (len(cases), (end - ev).astype(float))}
    for name, w in [("A3 hourly Merkle root", HOUR), ("A4 daily Merkle root", DAY), ("A5 weekly Merkle root", WEEK)]:
        if step == DAY and w == HOUR:
            continue
        b = (ev - origin) // w
        out[name] = (int(b.max() - b.min() + 1), ((b + 1) * w + origin - ev).astype(float))
    return out
