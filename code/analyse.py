#!/usr/bin/env python3
"""Aggregate the experiment grid into the paper's tables, figures and number macros.

Inputs  ../results/{grid,logs,exposure,exposure_cdf}.csv  (from run_grid.py)
Outputs ../results/summary.csv, ../results/summary.json
        ../paper/generated/{numbers.tex, tab_data.tex, tab_detection.tex, tab_anchoring.tex,
                            tab_coverage.tex}
        ../paper/figures/{fig_auc.pdf, fig_exposure.pdf} (+ .png previews)
Usage:  PYTHONHASHSEED=0 ../.venv/bin/python -P -s analyse.py
"""
import json
import math
import sys
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import forgelib as fl  # noqa: E402

ROOT = HERE.parent
RES, GEN, FIG = ROOT / "results", ROOT / "paper" / "generated", ROOT / "paper" / "figures"
GEN.mkdir(parents=True, exist_ok=True)
FIG.mkdir(parents=True, exist_ok=True)
LOGS = ["Sepsis", "BPIC2012", "RTFM"]
LOGNAME = {"Sepsis": "Sepsis", "BPIC2012": "BPIC 2012", "RTFM": "Road fines"}
FSHORT = {f: f.split(" ", 1)[1].capitalize() for f in fl.FORGERIES}
T975 = 2.262157  # t quantile, 9 degrees of freedom (10 seeds)
MAIN_RATE = 0.02
DELTA_COV = ["1 d", "7 d", "30 d"]

# validated (dataviz validator, light mode, adjacent pairs): blue, orange, aqua, yellow
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"
BLUES = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]

grid = pd.read_csv(RES / "grid.csv")
logs = pd.read_csv(RES / "logs.csv").set_index("log")
expo = pd.read_csv(RES / "exposure.csv")
cdf = pd.read_csv(RES / "exposure_cdf.csv")
n_expected = len(LOGS) * len(fl.FORGERIES) * 3 * 10
assert len(grid) == n_expected, f"grid has {len(grid)} rows, expected {n_expected}"
assert not grid.duplicated(["log", "forgery", "rate", "seed"]).any()

# ------------------------------------------------------------------ summary over seeds
rows = []
for (lg, fid, rate), g in grid.groupby(["log", "forgery", "rate"]):
    for d in fl.DETECTORS:
        for m in ("auc", "rprec"):
            v = g[f"{d}_{m}"].to_numpy()
            rows.append({"log": lg, "forgery": fid, "rate": rate, "detector": d, "metric": m,
                         "mean": v.mean(), "ci": T975 * v.std(ddof=1) / math.sqrt(len(v)), "n_seeds": len(v),
                         "n_pos": int(g.n_pos.iloc[0]), "n_pool": int(g.n_pool.iloc[0])})
S = pd.DataFrame(rows)
S.to_csv(RES / "summary.csv", index=False)


def val(lg, fid, d, m="auc", rate=MAIN_RATE):
    r = S[(S.log == lg) & (S.forgery == fid) & (S.detector == d) & (S.metric == m) & (np.isclose(S.rate, rate))]
    assert len(r) == 1
    return float(r["mean"].iloc[0])


def best(lg, fid, m="auc", rate=MAIN_RATE, among=fl.DETECTORS):
    vals = {d: val(lg, fid, d, m, rate) for d in among}
    d = max(vals, key=vals.get)
    return d, vals[d]


# ------------------------------------------------------------------ key numbers
N = {}
N["NRuns"] = str(len(grid))
N["NSeeds"] = "10"
main = S[np.isclose(S.rate, MAIN_RATE)]
N["MaxCIAUC"] = f"{main[main.metric == 'auc'].ci.max():.3f}"
N["MaxCIAUCAll"] = f"{S[S.metric == 'auc'].ci.max():.3f}"
# rate effect
eff = []
for (lg, fid, d), g in S[S.metric == "auc"].groupby(["log", "forgery", "detector"]):
    eff.append(abs(float(g[np.isclose(g.rate, 0.05)]["mean"].iloc[0]) - float(g[np.isclose(g.rate, 0.01)]["mean"].iloc[0])))
N["MaxRateEffect"] = f"{max(eff):.3f}"
N["MedianRateEffect"] = f"{np.median(eff):.3f}"
struct = ["F1 delete", "F2 insert", "F3 swap", "F4 relabel"]
for lg in LOGS:
    key = {"Sepsis": "Sepsis", "BPIC2012": "Bpic", "RTFM": "Rtfm"}[lg]
    cf = [best(lg, f, among=["D1", "D2"])[1] for f in struct]
    N[f"{key}StructMinAUC"], N[f"{key}StructMaxAUC"] = f"{min(cf):.2f}", f"{max(cf):.2f}"
    allv = [val(lg, f, d) for f in fl.FORGERIES for d in fl.DETECTORS]
    N[f"{key}MaxAUC"] = f"{max(allv):.2f}"
    N[f"{key}MaxRprec"] = f"{max(val(lg, f, d, 'rprec') for f in fl.FORGERIES for d in fl.DETECTORS):.2f}"
    N[f"{key}BackdateDThree"] = f"{val(lg, 'F5 backdate', 'D3'):.2f}"
    N[f"{key}BackdateDFive"] = f"{val(lg, 'F5 backdate', 'D5'):.2f}"
    N[f"{key}BackdateBestRprec"] = f"{best(lg, 'F5 backdate', 'rprec')[1]:.2f}"
cfb = [val(lg, "F5 backdate", d) for lg in LOGS for d in ["D1", "D2", "D4"]]
N["BackdateCFMin"], N["BackdateCFMax"] = f"{min(cfb):.2f}", f"{max(cfb):.2f}"
N["DFourWorseThanDTwo"] = str(sum(val(lg, f, "D4") < val(lg, f, "D2") for lg in LOGS for f in struct))
N["NStructPairs"] = str(len(LOGS) * len(struct))
# is D2 > D4 more than noise? exact sign test over the settings, paired Wilcoxon over seeds per setting
from scipy.stats import binomtest, wilcoxon
_n4 = int(N["DFourWorseThanDTwo"])
N["DTwoDFourSignP"] = f"{binomtest(_n4, len(LOGS) * len(struct), 0.5).pvalue:.3f}"
_wsig = 0
for lg in LOGS:
    for f in struct:
        g = grid[(grid.log == lg) & (grid.forgery == f) & np.isclose(grid.rate, MAIN_RATE)].sort_values("seed")
        if (g.D2_auc > g.D4_auc).mean() > 0.5 and wilcoxon(g.D2_auc, g.D4_auc).pvalue < 0.05:
            _wsig += 1
N["DTwoDFourWilcoxonSig"] = str(_wsig)
N["DFiveBestCount"] = str(sum(best(lg, f)[0] == "D5" for lg in LOGS for f in fl.FORGERIES))
N["DTwoBestCount"] = str(sum(best(lg, f)[0] == "D2" for lg in LOGS for f in fl.FORGERIES))
N["NPairs"] = str(len(LOGS) * len(fl.FORGERIES))

# exposure
E = expo.set_index(["log", "design"])
for lg in LOGS:
    key = {"Sepsis": "Sepsis", "BPIC2012": "Bpic", "RTFM": "Rtfm"}[lg]
    N[f"{key}CaseMedianDays"] = f"{E.loc[(lg, 'A2 per case at completion'), 'median_days']:.1f}"
    N[f"{key}CasePNinetyFiveDays"] = f"{E.loc[(lg, 'A2 per case at completion'), 'p95_days']:.0f}"
    N[f"{key}CaseProtSevenD"] = f"{100 * E.loc[(lg, 'A2 per case at completion'), 'protected_7d']:.0f}"
    N[f"{key}EventTx"] = f"{int(E.loc[(lg, 'A1 per event'), 'anchor_tx']):,}".replace(",", "{,}")
    N[f"{key}DailyTx"] = f"{int(E.loc[(lg, 'A4 daily Merkle root'), 'anchor_tx']):,}".replace(",", "{,}")
    N[f"{key}WeeklyTx"] = f"{int(E.loc[(lg, 'A5 weekly Merkle root'), 'anchor_tx']):,}".replace(",", "{,}")
    if (lg, 'A3 hourly Merkle root') in E.index:
        N[f"{key}HourlyTx"] = f"{int(E.loc[(lg, 'A3 hourly Merkle root'), 'anchor_tx']):,}".replace(",", "{,}")
    N[f"{key}DailyShareOfEventTx"] = f"{100 * E.loc[(lg, 'A4 daily Merkle root'), 'anchor_tx'] / E.loc[(lg, 'A1 per event'), 'anchor_tx']:.2f}"


_w1 = [100 * E.loc[(lg, 'A5 weekly Merkle root'), 'protected_1d'] for lg in E.index.get_level_values(0).unique()]
N["WeeklyProtOneDMin"], N["WeeklyProtOneDMax"] = f"{min(_w1):.0f}", f"{max(_w1):.0f}"
# coverage: anchored before the forgery, or else caught by the best detector's top-k alerts
def coverage(lg, design, delta, fid):
    p = 0.0 if design == "none" else float(E.loc[(lg, design), f"protected_{delta.replace(' ', '')}"])
    r = best(lg, fid, "rprec")[1]
    return p + (1 - p) * r


COVDES = ["none", "A2 per case at completion", "A5 weekly Merkle root", "A4 daily Merkle root"]
cov = {}
for lg in LOGS:
    for des in COVDES:
        for dl in DELTA_COV:
            v = [coverage(lg, des, dl, f) for f in fl.FORGERIES]
            cov[(lg, des, dl)] = (float(np.mean(v)), float(np.min(v)))
for lg in LOGS:
    key = {"Sepsis": "Sepsis", "BPIC2012": "Bpic", "RTFM": "Rtfm"}[lg]
    N[f"{key}CovNoneMean"] = f"{100 * cov[(lg, 'none', '7 d')][0]:.0f}"
    N[f"{key}CovCaseSevenMean"] = f"{100 * cov[(lg, 'A2 per case at completion', '7 d')][0]:.0f}"
    N[f"{key}CovDailySevenMean"] = f"{100 * cov[(lg, 'A4 daily Merkle root', '7 d')][0]:.0f}"

(RES / "summary.json").write_text(json.dumps(
    {"numbers": N, "coverage": {f"{k[0]}|{k[1]}|{k[2]}": v for k, v in cov.items()}}, indent=1))
(GEN / "numbers.tex").write_text("% generated by code/analyse.py -- do not edit\n" + "".join(
    f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in sorted(N.items())))

# ------------------------------------------------------------------ tables
def dur(days):
    """Exposure with its unit: 0, hours below one day, days above."""
    if days == 0:
        return "0"
    return f"{24 * days:.1f}\\,h" if days < 1 else f"{days:.1f}\\,d"


def fmt_int(x):
    return f"{int(x):,}".replace(",", "{,}")


with open(GEN / "tab_data.tex", "w") as f:
    f.write("% generated by code/analyse.py\n\\setlength{\\tabcolsep}{6.4pt}\n\\begin{tabular}{@{}lrrrrrl@{}}\n\\toprule\n"
            "Log & Cases & Events & Activities & Variants & Span (days) & Grid $g$ \\\\\n\\midrule\n")
    cite = {"Sepsis": "mannhardt2016sepsis", "BPIC2012": "vandongen2012bpic", "RTFM": "deleoni2015rtfm"}
    for lg in LOGS:
        r = logs.loc[lg]
        f.write(f"{LOGNAME[lg]} \\cite{{{cite[lg]}}} & {fmt_int(r.cases)} & {fmt_int(r.events)} & {int(r.activities)} & "
                f"{fmt_int(r.variants)} & {fmt_int(round(r.span_days))} & {r.grid} \\\\\n")
    f.write("\\bottomrule\n\\end{tabular}\n")

with open(GEN / "tab_detection.tex", "w") as f:
    f.write("% generated by code/analyse.py -- mean ROC-AUC over 10 seeds at 2 % forged cases; best in bold\n"
            "\\setlength{\\tabcolsep}{6.5pt}\n\\begin{tabular}{@{}l@{\\hspace{1.2em}}lrrrrr@{\\hspace{2em}}r@{}}\n\\toprule\n"
            "Log & Forgery & D1 & D2 & D3 & D4 & D5 & R-prec. \\\\\n\\midrule\n")
    for i, lg in enumerate(LOGS):
        for j, fid in enumerate(fl.FORGERIES):
            vals = [val(lg, fid, d) for d in fl.DETECTORS]
            b = max(vals)
            cells = [f"\\textbf{{{v:.2f}}}" if f"{v:.2f}" == f"{b:.2f}" else f"{v:.2f}" for v in vals]
            bd, br = best(lg, fid, "rprec")
            f.write(f"{LOGNAME[lg] if j == 0 else ''} & {FSHORT[fid]} & " + " & ".join(cells)
                    + f" & {br:.2f} ({bd}) \\\\\n")
        if i < len(LOGS) - 1:
            f.write("\\addlinespace\n")
    f.write("\\bottomrule\n\\end{tabular}\n")

with open(GEN / "tab_anchoring.tex", "w") as f:
    f.write("% generated by code/analyse.py\n\\begin{tabular}{@{}llr@{\\hspace{1.2em}}r@{\\hspace{1.1em}}r@{\\hspace{1.2em}}rr@{}}\n\\toprule\n"
            " & & & \\multicolumn{2}{c}{Exposure} & \\multicolumn{2}{c}{Anchored after} \\\\\n"
            "\\cmidrule(lr){4-5}\\cmidrule(l){6-7}\n"
            "Log & Design & Anchors & median & p95 & 1 day & 7 days \\\\\n\\midrule\n")
    for i, lg in enumerate(LOGS):
        sub = expo[expo.log == lg]
        for j, (_, r) in enumerate(sub.iterrows()):
            short = {"A1 per event": "A1 per event", "A2 per case at completion": "A2 per case",
                     "A3 hourly Merkle root": "A3 hourly root", "A4 daily Merkle root": "A4 daily root",
                     "A5 weekly Merkle root": "A5 weekly root"}[r.design]
            f.write(f"{LOGNAME[lg] if j == 0 else ''} & {short} & {fmt_int(r.anchor_tx)} & "
                    f"{dur(r.median_days)} & {dur(r.p95_days)} & {100 * r.protected_1d:.0f}\\,\\% & "
                    f"{100 * r.protected_7d:.0f}\\,\\% \\\\\n")
        if i < len(LOGS) - 1:
            f.write("\\addlinespace\n")
    f.write("\\bottomrule\n\\end{tabular}\n")

with open(GEN / "tab_coverage.tex", "w") as f:
    f.write("% generated by code/analyse.py -- mean (min) over the five forgeries, best detector per forgery\n"
            "\\begin{tabular}{@{}l@{\\hspace{1.4em}}l" + "@{\\hspace{2.2em}}r" * len(DELTA_COV) + "@{}}\n\\toprule\n"
            "Log & Anchoring & " + " & ".join(f"$\\delta$ = {d}" for d in DELTA_COV) + " \\\\\n\\midrule\n")
    label = {"none": "none (mining only)", "A2 per case at completion": "A2 per case",
             "A5 weekly Merkle root": "A5 weekly root", "A4 daily Merkle root": "A4 daily root"}
    for i, lg in enumerate(LOGS):
        for j, des in enumerate(COVDES):
            f.write(f"{LOGNAME[lg] if j == 0 else ''} & {label[des]} & " + " & ".join(
                f"{100 * cov[(lg, des, d)][0]:.0f} ({100 * cov[(lg, des, d)][1]:.0f})" for d in DELTA_COV) + " \\\\\n")
        if i < len(LOGS) - 1:
            f.write("\\addlinespace\n")
    f.write("\\bottomrule\n\\end{tabular}\n")

# ------------------------------------------------------------------ figures
plt.rcParams.update({"font.size": 7, "font.family": "serif", "axes.edgecolor": TEXT2, "axes.labelcolor": TEXT,
                     "xtick.color": TEXT2, "ytick.color": TEXT2, "axes.linewidth": 0.6,
                     "pdf.fonttype": 42})

# Fig. 1: AUC heat map, one-hue sequential (0.5 = chance at the light end)
cmap = LinearSegmentedColormap.from_list("blues", BLUES)
fig, axes = plt.subplots(1, 3, figsize=(4.8, 1.95), constrained_layout=True)
for ax, lg in zip(axes, LOGS):
    m = np.array([[val(lg, fid, d) for fid in fl.FORGERIES] for d in fl.DETECTORS])
    im = ax.imshow(m, cmap=cmap, vmin=0.5, vmax=1.0, aspect="auto")
    for r in range(m.shape[0]):
        for c in range(m.shape[1]):
            v = m[r, c]
            ax.text(c, r, f"{v:.2f}", ha="center", va="center", fontsize=5.6,
                    color="white" if v >= 0.8 else TEXT)
    ax.set_xticks(range(5), [FSHORT[f] for f in fl.FORGERIES], rotation=45, ha="right")
    ax.set_yticks(range(5), fl.DETECTORS if lg == LOGS[0] else [])
    ax.set_title(LOGNAME[lg], fontsize=7, color=TEXT)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_xticks(np.arange(-0.5, 5), minor=True)
    ax.set_yticks(np.arange(-0.5, 5), minor=True)
    ax.grid(which="minor", color="white", linewidth=1.2)
    ax.tick_params(which="minor", length=0)
cb = fig.colorbar(im, ax=axes, shrink=0.85, pad=0.02)
cb.set_label("ROC-AUC (0.5 = chance)", fontsize=6.5)
cb.ax.tick_params(labelsize=6, length=2)
cb.outline.set_visible(False)
fig.savefig(FIG / "fig_auc.pdf")
fig.savefig(FIG / "fig_auc.png", dpi=200)
plt.close(fig)

# Fig. 2: protected share of events as a function of the tampering delay (exposure ECDF)
DES = ["A2 per case at completion", "A3 hourly Merkle root", "A4 daily Merkle root", "A5 weekly Merkle root"]
DLAB = {"A2 per case at completion": "A2 per case", "A3 hourly Merkle root": "A3 hourly",
        "A4 daily Merkle root": "A4 daily", "A5 weekly Merkle root": "A5 weekly"}
STY = ["-", (0, (1, 1.2)), (0, (4, 1.5)), (0, (6, 1.5, 1, 1.5))]
fig, axes = plt.subplots(1, 3, figsize=(4.8, 1.85), sharey=True, constrained_layout=True)
xmin, xmax = 1e-2, 3e3
for ax, lg in zip(axes, LOGS):
    for k, des in enumerate(DES):
        c = cdf[(cdf.log == lg) & (cdf.design == des)]
        if c.empty:
            continue
        qv, ev = c["quantile"].to_numpy(), c.exposure_days.to_numpy()
        xs = np.logspace(np.log10(xmin), np.log10(xmax), 800)
        ys = np.array([qv[ev <= x].max() if (ev <= x).any() else 0.0 for x in xs])   # ECDF from quantiles
        ax.plot(xs, ys, color=SERIES[k], linestyle=STY[k], linewidth=1.4, label=DLAB[des])
    ax.set_xscale("log")
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(0, 1.02)
    ax.set_xticks([1 / 24, 1, 7, 365], ["1h", "1d", "7d", "1y"], fontsize=6)
    ax.minorticks_off()
    ax.grid(axis="both", color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.set_title(LOGNAME[lg], fontsize=7, color=TEXT)
    ax.set_xlabel("tampering delay $\\delta$", fontsize=6.5)
axes[0].set_ylabel("share of events anchored", fontsize=6.5)
axes[0].yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
h, lab = axes[0].get_legend_handles_labels()
fig.legend(h, lab, loc="outside lower center", ncol=4, frameon=False, fontsize=6.3, handlelength=2.6)
fig.savefig(FIG / "fig_exposure.pdf")
fig.savefig(FIG / "fig_exposure.png", dpi=200)
plt.close(fig)

print(json.dumps(N, indent=1))
for lg in LOGS:
    for des in COVDES:
        print(lg, des, {d: tuple(round(100 * x) for x in cov[(lg, des, d)]) for d in DELTA_COV})
