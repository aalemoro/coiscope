<p align="center">
  <img src="coiscope/web/logo.svg" width="88" alt="COIScope logo">
</p>

<h1 align="center">COIScope</h1>

<p align="center">
  <b>Automated analysis of conflict-of-interest disclosures in M&amp;A fairness opinions</b><br>
  Finds M&amp;A filings on SEC EDGAR, locates the fairness-opinion COI passages and scores them on the
  two-item SEC/FINRA disclosure-quality scale — with verbatim, page-referenced evidence for every score.
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white">
  <img alt="Dependencies" src="https://img.shields.io/badge/dependencies-openpyxl%20only-0d9488">
  <img alt="Tests" src="https://img.shields.io/badge/tests-39%20passing-15803d">
  <img alt="Benchmarks" src="https://img.shields.io/badge/benchmarks-7%2F7%20reproduced-15803d">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-blue">
</p>

---

## What it does

When a U.S. public company is acquired, an investment bank renders a **fairness opinion (FO)** on the deal price. The company must disclose the bank's **conflicts of interest (COI)** — its fees and its past/future business with the deal parties — in SEC filings (DEFM14A merger proxies, SC 14D-9 tender-offer statements), under SEC Regulation M-A Item 1015(b)(4) and FINRA Rule 5150.

Research on disclosure quality codes these passages by hand: reading a 150-page proxy, finding the opinion section, scoring two items. **COIScope automates that workflow end to end** — and can even build the sample itself:

| Capability | What happens |
|---|---|
| 🖥️ **Desktop app** | A native window (`coiscope gui`) — no server, no browser, runs alongside anything else. A browser interface remains available (`coiscope serve`). |
| 📥 **Load a deal list** | Drop in a spreadsheet (`seclink`/`SEClink`, `target_name`, `target_FO_advisor`, …). Tolerant header matching, hyperlink cells, legacy `.xls`. |
| 🔎 **Autonomous discovery** | Sweeps the official EDGAR quarterly form indexes and finds **every DEFM14A / SC 14D-9 (optionally PREM14A, DEFM14C, SC 13E-3)** in a chosen year range — no input file needed. |
| 🗄️ **Persistent database** | Everything lands in a local SQLite database (`coiscope.db`): spreadsheet deals, discovered filings and all results. Duplicates are detected by EDGAR accession number; re-runs skip what's already scored. |
| ⚡ **Parallel analysis** | Multi-threaded pipeline over a shared, SEC-compliant rate limiter (default 4 workers · 5 req/s · disk cache) — typically **3–5× faster** than sequential, without exceeding the SEC's ceiling. |
| 📍 **Page-referenced evidence** | Every score carries verbatim quotes with **section title and page number** (real page breaks in text filings and printer page numbers in HTML; estimated `~p. N` otherwise) plus a written per-deal description of what was found and where. |

### The scoring scheme

| Item | Sub-items detected (score = how many are disclosed, 1–3; 0 if absent) |
|---|---|
| **COI_Contingent_Fees** | 💵 dollar amount of the bank's compensation · 🧾 fee structure (contingency, timing, components, crediting) · ➗ determinable **advisory-to-opinion fee ratio** |
| **COI_Material_Ties** | 🤝 prior relationships described in detail · 💰 past fees paid · 🔮 future/contemplated relationships |

Composite quality score = (fees + ties) / 6, following the standard coding scheme used in accounting research on FO conflict disclosures.

### Why per-bank algorithms?

Each investment bank reuses house language across its opinions — J.P. Morgan's *"of which $X became payable upon delivery of its opinion"*, Houlihan Lokey's *"have in the past provided … and may provide such services in the future"*, Morgan Stanley's *"in the two years prior to the date hereof"*. COIScope ships **40+ bank profiles** (JPMorgan, Goldman Sachs, Morgan Stanley, BofA/Merrill, Citi, Credit Suisse, UBS, Deutsche Bank, Lehman, Bear Stearns, Barclays, Houlihan Lokey, Lazard, Evercore, Moelis, Sandler O'Neill, KBW, Jefferies, Piper, Stifel, …) that recognise these templates, anchor the right paragraphs and raise scoring confidence. Unrecognised advisors fall back to a shared pattern library.

---

## 🚀 Installation

Requires **Python 3.9+** (macOS: already installed or `brew install python`; Windows: [python.org](https://www.python.org/downloads/) — tick *"Add python.exe to PATH"*).

```bash
# 1. get the code
git clone https://github.com/alessandrogaudio03-wq/coiscope.git
cd coiscope

# 2. install (openpyxl + pywebview for the native window; xlrd for legacy .xls)
pip install -e ".[xls,app]"

# 3. verify the scoring engine reproduces the published benchmark scores
coiscope validate
```

**Easiest start:** double-click **`Start COIScope.command`** (macOS) or **`Start COIScope.bat`** (Windows) — first run installs everything into a local virtual environment, then the desktop app opens.

**Standalone Mac app:** `bash packaging/build_macos_app.sh` produces a double-clickable `dist/COIScope.app` that needs no Python at all on the target machine (sign it with your Apple Developer ID for distribution).

---

## 🖥️ Using the desktop app

```bash
coiscope gui
```

Everything runs **locally** — filings are fetched from SEC EDGAR, parsed, scored and stored on your machine; nothing leaves it.

![Dashboard — accumulated database, score distributions and workflow](docs/assets/dashboard.png)

**1 · Settings (once).** Enter your contact e-mail — the SEC requires automated tools to identify themselves; COIScope refuses to hit EDGAR without it. Optionally tune requests/second (default 5, ceiling 10), parallel workers (default 4) and the two documented scoring options (see [Methodology](docs/METHODOLOGY.md)). Settings are recorded in every export.

**2 · Deal list.** *Open spreadsheet…* to merge your sample into the database (duplicates detected by accession number), or *Load demo deals* to try everything offline on the seven bundled benchmark cases.

**3 · Discovery (optional but powerful).** Pick a year range (e.g. 2000–2015) and form types, and COIScope sweeps the official EDGAR indexes to find **all** matching M&A filings — thousands of deals collected autonomously, ready to analyse, deduplicated against whatever you loaded from spreadsheets. A company-name filter and a max-filings cap are available.

![Discovery — autonomous EDGAR sweep with live log](docs/assets/discovery.png)

**4 · Run.** Deals are fetched (cached forever after the first download), the opinion/COI passages located, the bank template applied, both items scored. Live progress and log; **Stop** anytime — the database remembers what's done, and *only pending* resumes exactly where you left off.

![Run analysis — parallel scoring of ~6,000 discovered deals](docs/assets/run.png)

**5 · Results.** Filterable table (search, confidence, flagged-only) with row colouring by confidence. Selecting a deal shows the **full audit**: the written description, then every evidence quote tagged with its sub-item, **section title and page** — e.g.

> `[AMOUNT · Opinion of Financial Advisor to the Company Board, p. 28]`
> *"The Company has agreed to pay SNW a fee of $375,000 upon delivery of SNW's opinion, and an aggregate fee currently estimated to be approximately $1.3 million…"*

![Results — scores, confidence and flags for every deal](docs/assets/results.png)

*Export Excel…* writes the full accumulated database (scores, sub-items, description, evidence with locations, confidence colouring, Run Info sheet); *Export audit JSON…* dumps complete provenance.

**6 · Benchmarks.** Re-runs the packaged validation set (published examples + real-filing regressions) — must be all PASS before results are used.

---

## ⌨️ Command line

```bash
# desktop app
coiscope gui

# score a spreadsheet headlessly (results also persisted to coiscope.db)
coiscope run -i Final_sample.xls -o scored.xlsx --email you@university.edu

# autonomous discovery: all merger proxies & 14D-9s, 2000-2015, into the DB
coiscope discover --from 2000 --to 2015 --email you@university.edu
coiscope discover --from 2010 --to 2012 --forms "DEFM14A" --company bank --limit 200 \
    --email you@university.edu

# export everything accumulated in the database
coiscope export-db -o all_deals.xlsx --only-scored

# other
coiscope validate                 # reproduce benchmark scores
coiscope score-url <edgar-url> --bank JPM --email you@uni.edu
coiscope serve                    # optional browser interface
```

Useful `run` flags: `--limit N`, `--offset N`, `--rps 3`, `--strict-past-fees`, `--no-db`.

### Python API

```python
from coiscope import Pipeline, DealInput
from coiscope.config import Config
from coiscope.db import CoiDatabase

cfg = Config(contact="you@university.edu", parallel_workers=6)
db = CoiDatabase("coiscope.db")
pipe = Pipeline(cfg, db=db)                    # results persist automatically

results = pipe.run(db.deal_inputs(only_pending=True))
card = results[0].card
print(card.fees_score, card.ties_score, card.coi_score)
print(card.description())                      # written audit summary
for ev in card.fees.evidence:
    print(f"[{ev.sub_item} · {ev.location}] {ev.sentence}")
```

---

## 📁 Project layout

```
coiscope/
├── coiscope/
│   ├── banks.py         # 40+ per-bank template profiles (aliases, house boilerplate, anchors)
│   ├── detectors.py     # sub-item pattern libraries for both COI items
│   ├── sections.py      # opinion/fee/ties section & paragraph location
│   ├── scoring.py       # item scores, composite, confidence, flags, descriptions
│   ├── textutils.py     # HTML/ASCII normalisation + page tracking
│   ├── edgar.py         # SEC EDGAR client: throttled, cached, URL-shape resolution
│   ├── discovery.py     # autonomous deal discovery via EDGAR form indexes
│   ├── db.py            # persistent SQLite store (deals + results, dedup)
│   ├── pipeline.py      # parallel orchestration
│   ├── excel_io.py      # tolerant reader + formatted exports (incl. database export)
│   ├── validation.py    # packaged benchmarks + gold-file agreement statistics
│   ├── gui.py           # desktop application (native WebView window)
│   ├── server.py        # backend + optional browser interface
│   └── benchmarks/      # published example disclosures & real-filing regressions
├── packaging/           # standalone COIScope.app build (PyInstaller)
├── tests/               # 39 unit + end-to-end tests (python -m unittest discover tests)
├── docs/METHODOLOGY.md  # coding scheme → code mapping, judgment calls, limitations
└── examples/            # sample deal list in the expected format
```

## 🔬 Methodology & reproducibility

The rule set implements a published two-item coding scheme for FO COI disclosures; the mapping from coding instructions to patterns, every judgment call, calibration cases and known limitations are documented in [`docs/METHODOLOGY.md`](docs/METHODOLOGY.md). Scores are deterministic — no ML, no API calls — and each run records `tool version + rule-set version + scoring options`; the rule-set version is bumped whenever patterns change, so results remain comparable.

**Intended research pipeline:** validate on a manually coded subsample (gold-file report: exact agreement, within-±1, Cohen's κ) → run the full sample → hand-review flagged / medium / low-confidence rows from the page-referenced evidence → export the database as the coded dataset, citing benchmark and agreement statistics.

## ⚠️ Notes & fair use

- Respect the [SEC's automated-access guidelines](https://www.sec.gov/os/accessing-edgar-data): identify yourself, stay well under 10 requests/second (default 5, shared across workers), cache aggressively (built in).
- COIScope is a research instrument, not legal or investment advice; low-confidence rows should be reviewed by a human.
- Research datasets (deal lists, manual codes, the local database) are deliberately excluded from the repository by `.gitignore`.

## License

[MIT](LICENSE) © 2026 Alessandro Gaudio · Built for empirical research on multi-regulator disclosure enforcement (SEC/FINRA) in M&A fairness opinions.
