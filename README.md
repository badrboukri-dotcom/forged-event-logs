# Can Process Mining Catch a Forged Event Log?

Code and results for the paper *"Can Process Mining Catch a Forged Event Log? Unsupervised
Detectors versus Ledger Anchoring on Public Process Logs"* (B. Boukri, H. Sbai), submitted to
MAIDSS 2027.

The study forges five kinds of change into three public event logs and asks two questions:

- Can five unsupervised detectors rank the forged cases first?
- How long does each of five ledger-anchoring designs leave events unprotected, and how many
  anchor transactions does it need?

## Layout

| Path | Content |
|---|---|
| `code/forgelib.py` | Forgeries F1–F5, detectors D1–D5, metrics, anchoring exposure |
| `code/run_grid.py` | Full grid: 3 logs × 5 forgeries × 3 rates × 10 seeds (450 runs); resumable |
| `code/analyse.py` | Tables, figures and number macros for the paper |
| `code/diagnostics.py` | Model size and gap-spread diagnostics quoted in the paper (Sect. 6.2) |
| `code/test_forgelib.py` | Sanity tests (forgeries keep their promises; metrics behave) |
| `code/requirements.txt` | Exact package versions used |
| `results/*.csv` | Raw run results and exposure data (the paper's numbers come from these) |
| `pilot/fetch_data.sh` | Downloads the three logs from 4TU.ResearchData and checks their SHA-256 hashes |
| `paper/generated/`, `paper/figures/` | Tables, number macros and figures written by `analyse.py` and `diagnostics.py` (the manuscript itself is not included) |
| `release/zenodo.py` | Script used to archive this release on Zenodo |

## Data

The three logs are public on 4TU.ResearchData, under the 4TU General Terms of Use. They are
**not** included in this repository; `pilot/fetch_data.sh` downloads them by DOI and checks their
SHA-256:

- Sepsis Cases – Event Log, doi:10.4121/uuid:915d2bfb-7e84-49ad-a286-dc35f063a460
- BPI Challenge 2012, doi:10.4121/uuid:3926db30-f712-4394-aebc-75976070e91f
- Road Traffic Fine Management Process, doi:10.4121/uuid:270fd440-1057-4fb9-89a9-b699b47990f5

## Reproduce

```sh
pilot/fetch_data.sh                                  # download and verify the logs
python3 -m venv .venv && .venv/bin/pip install -r code/requirements.txt
cd code
export PYTHONHASHSEED=0                               # required (see the D4 note below)
../.venv/bin/python -P -s run_grid.py --prepare      # parse logs, anchoring exposure (~1.5 min)
../.venv/bin/python -P -s test_forgelib.py ../results/cache
../.venv/bin/python -P -s run_grid.py --workers 4    # 450 runs (~15 min on 4 cores)
../.venv/bin/python -P -s analyse.py                 # tables, figures, numbers.tex
../.venv/bin/python -P -s diagnostics.py             # model size and gap spread for Sect. 6.2 (~1 min)
```

Seeds are fixed (`numpy.random.SeedSequence([2027, seed, rate, forgery])`). The forgeries, D1,
D2, D3, D5 and the anchoring results are reproduced exactly. D4 is reproduced up to a small,
documented variation: pm4py hashes Petri-net places, transitions and arcs by memory address, so
token-based replay can break ties differently from one process to the next. Two complete runs
of the grid differed in 5 of 450 D4 values (all on BPIC 2012; at most 0.087 AUC in one run). A
mean over ten seeds moved by at most 0.009, and no number reported in the paper changed.
`results/grid_hashrandom.csv` is the first complete run, kept for this comparison.

## Licence

The code is under the MIT licence (`LICENSE`). It uses pm4py (AGPL-3.0) as a library;
pm4py is not redistributed here. Results files are under CC BY 4.0.

## Source

https://github.com/badrboukri-dotcom/forged-event-logs

## Contact

Badr Boukri, badr.boukri@gmail.com

## Citation

See `CITATION.cff`. Please cite the paper and the archived release, doi:10.5281/zenodo.25292604 (https://doi.org/10.5281/zenodo.25292604). This DOI always points to the latest version. Each version also has its own DOI, listed on the Zenodo page.

## Versions

- **1.1** (December 2026). `code/analyse.py` adds two significance tests for the comparison of D2 and D4 on the forgeries F1–F4: an exact sign test over the 12 log–forgery settings and a paired Wilcoxon test over the ten seeds in each setting. The results are written to `paper/generated/numbers.tex` (`\DTwoDFourSignP`, `\DTwoDFourWilcoxonSig`) and `results/summary.json`. Table spacing in the generated LaTeX tables was adjusted. No earlier number changed.
- **1.0** (December 2026). First release, doi:10.5281/zenodo.25292605.
