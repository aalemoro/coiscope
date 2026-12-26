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
  <a href="https://github.com/aalemoro/coiscope/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/aalemoro/coiscope/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="License" src="https://img.shields.io/badge/license-MIT-blue">
</p>

---

**Status.** The scoring engine reproduces the human scores of the three published example disclosures it was calibrated on, and five further documents are kept as regression cases (`coiscope validate`, run in CI with the tests on Linux and Windows). That is a small set: no agreement statistics against a larger hand-coded sample are published here, so treat the scores as a first pass to be reviewed from the quoted evidence — see [Limitations](#limitations).

## What it does

When a U.S. public company is acquired, an investment bank renders a **fairness opinion (FO)** on the deal price. The company must disclose the bank's **conflicts of interest (COI)** — its fees and its past/future business with the deal parties — in SEC filings (DEFM14A merger proxies, SC 14D-9 tender-offer statements), under SEC Regulation M-A Item 1015(b)(4) and FINRA Rule 5150.

Research on disclosure quality codes these passages by hand: reading a 150-page proxy, finding the opinion section, scoring two items. **COIScope automates that workflow end to end** — and can even build the sample itself:

| Capability | What happens |
|---|---|
| 🖥️ **Desktop app** | A native window (`coiscope gui`) — no server, no browser, runs alongside anything else. A browser interface remains available (`coiscope serve`). |
| 📥 **Load a deal list** | Drop in a spreadsheet (`seclink`/`SEClink`, `target_name`, `target_FO_advisor`, …). Tolerant header matching, hyperlink cells, legacy `.xls`. |
| 🔎 **Autonomous discovery** | Sweeps the official EDGAR quarterly form indexes and finds **every DEFM14A / SC 14D-9 (optionally PREM14A, DEFM14C, SC 13E-3)** in a chosen year range — no input file needed. |
| 🗄️ **Persistent database** | Everything lands in a local SQLite database (`coiscope.db`): spreadsheet deals, discovered filings and all results. Duplicates are detected by EDGAR accession number; in the app, a run of *only pending* deals skips what's already scored. |
| ⚡ **Parallel analysis** | Multi-threaded pipeline (default 4 workers) over one shared rate limiter and a disk cache: the workers overlap download waits and parsing, while requests to EDGAR stay at the configured rate (default 5 a second, never more than the SEC's ceiling of 10, whatever is set). |
| 📍 **Page-referenced evidence** | Every score carries verbatim quotes with **section title and page number** (real page breaks in text filings and printer page numbers in HTML; estimated `~p. N` otherwise) plus a written per-deal description of what was found and where. |

### The scoring scheme

| Item | Sub-items detected (score = how many are disclosed, 1–3; 0 if absent) |
|---|---|
| **COI_Contingent_Fees** | 💵 dollar amount of the bank's compensation · 🧾 fee structure (contingency, timing, components, crediting) · ➗ determinable **advisory-to-opinion fee ratio** |
| **COI_Material_Ties** | 🤝 prior relationships described in detail · 💰 past fees paid · 🔮 future/contemplated relationships |

Composite quality score = (fees + ties) / 6, following the standard coding scheme used in accounting research on FO conflict disclosures.

### Why per-bank algorithms?

Each investment bank reuses house language across its opinions — J.P. Morgan's *"of which $X became payable upon delivery of its opinion"*, Houlihan Lokey's *"have in the past provided … and may provide such services in the future"*, Morgan Stanley's *"in the two years prior to the date hereof"*. COIScope ships **39 bank profiles** (JPMorgan, Goldman Sachs, Morgan Stanley, BofA/Merrill, Citi, Credit Suisse, UBS, Deutsche Bank, Lehman, Bear Stearns, Barclays, Houlihan Lokey, Lazard, Evercore, Moelis, Sandler O'Neill, KBW, Jefferies, Piper, Stifel, …) that recognise these templates, anchor the right paragraphs and raise scoring confidence. Unrecognised advisors fall back to a shared pattern library.

---

## 🚀 Installation

Requires **Python 3.9+** (macOS: already installed or `brew install python`; Windows: [python.org](https://www.python.org/downloads/) — tick *"Add python.exe to PATH"*).

```bash
# 1. get the code
git clone https://github.com/aalemoro/coiscope.git
cd coiscope

# 2. install (openpyxl + pywebview for the native window; xlrd for legacy .xls)
pip install -e ".[xls,app]"

# 3. verify that the scoring engine reproduces the packaged cases
coiscope validate
```

On Linux the native window also needs GTK or Qt with their Python bindings, which `pip` does not bring; without them `coiscope gui` says so and opens the same interface in your browser.

**Easiest start:** double-click **`Start COIScope.command`** (macOS) or **`Start COIScope.bat`** (Windows) — first run installs everything into a local virtual environment, then the desktop app opens.

**Standalone Mac app:** `bash packaging/build_macos_app.sh` produces a double-clickable `dist/COIScope.app` that needs no Python at all on the target machine (sign it with your Apple Developer ID for distribution).

Both were run on 26 December 2026 on macOS 15.8 (Intel) in [this CI job](https://github.com/aalemoro/coiscope/actions/runs/51906822876/job/160482725869): the launcher installed into `.venv` and left the app running, and the built app (27 MB) started from the bundle and through `open`, and was still running when the job stopped it. The job does not look at the window. Until that day the build script produced an app that ended at once with `No module named 'coiscope.config'`; rebuild if you have an older `dist/COIScope.app`.

---

## ⚡ Try it without the network

Eight filing excerpts ship with the package: the three published example disclosures with their human scores, and five regression cases whose expected scores record how the rule set reads them. `coiscope validate` scores all eight and compares:

<!-- output: coiscope validate -->
```text
$ coiscope validate
PASS  Salary.com / Stifel Nicolaus Weisel (2010)
      expected fees=3 ties=3 | got fees=3 ties=3
PASS  Illuminet / Robertson Stephens (2001)
      expected fees=1 ties=1 | got fees=1 ties=1
PASS  Bio-Logic / Dresner (2006)
      expected fees=3 ties=1 | got fees=3 ties=1
PASS  Dianon / JPMorgan (2002)
      expected fees=2 ties=1 | got fees=2 ties=1
PASS  Raytel / Houlihan Lokey (2002)
      expected fees=3 ties=0 | got fees=3 ties=0
PASS  Morgan Stanley house template (2011 style)
      expected fees=3 ties=2 | got fees=3 ties=2
PASS  Guilford Mills preliminary 14D-9 (2004)
      expected fees=0 ties=0 | got fees=0 ties=0
PASS  Market America going-private (2002)
      expected fees=0 ties=0 | got fees=0 ties=0

All benchmarks reproduced.
```

`coiscope run` on three of them, addressed as `bundled://` in [`examples/offline_demo.csv`](examples/offline_demo.csv) so that nothing is downloaded (the progress lines come in the order the workers finish):

<!-- output: coiscope run -->
```text
$ coiscope run -i examples/offline_demo.csv -o scored.xlsx --email you@university.edu
COIScope v1.1.0 (rule set 2026.12-1) — 3 deals from examples/offline_demo.csv
[1/3] row 2  Salary.com Inc                         fees 3  ties 3  [high]
[2/3] row 3  Illuminet Holdings Inc                 fees 1  ties 1  [high]
[3/3] row 4  Bio-Logic Systems Corp                 fees 3  ties 1  [high]

Done: 3/3 scored → scored.xlsx
```

`scored.xlsx` holds one row per deal: both scores, the six sub-items, confidence, flags, the written description and the evidence quotes. A real deal list has EDGAR links in the link column instead ([`examples/sample_deals.csv`](examples/sample_deals.csv)) and needs your own contact address in `--email`.

---

## 🖥️ Using the desktop app

```bash
coiscope gui
```

Everything runs **locally** — filings are fetched from SEC EDGAR, parsed, scored and stored on your machine; nothing leaves it.

![Dashboard — accumulated database, score distributions and workflow](docs/assets/dashboard.png)

**1 · Settings (once).** Enter your contact e-mail — the SEC requires automated tools to identify themselves; COIScope refuses to hit EDGAR without it. Optionally tune requests/second (default 5, ceiling 10), parallel workers (default 4) and the two documented scoring options (see [Methodology](docs/METHODOLOGY.md)). Settings are recorded in every export.

**2 · Deal list.** *Open spreadsheet…* to merge your sample into the database (duplicates detected by accession number), or *Load demo deals* to try everything offline on seven of the eight packaged documents.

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

Useful `run` flags: `--limit N`, `--offset N`, `--rps 3` (requests a second; a value above 10 is brought down to 10), `--strict-past-fees`, `--no-db`.

| Command | Goes to EDGAR | What it does |
|---|---|---|
| `coiscope gui` | when a run or a discovery is started | desktop app; `--db FILE`, `--email ADDRESS` |
| `coiscope serve` | when a run or a discovery is started | the same interface in the browser; `--port`, `--no-browser`, `--db`, `--email` |
| `coiscope run -i LIST -o OUT.xlsx` | yes, unless the links are `bundled://` | scores a deal list (`.xlsx`, `.xls`, `.csv`) and writes the workbook; results also go to `coiscope.db` unless `--no-db` |
| `coiscope discover --from Y --to Y` | yes | adds the filings of the chosen forms to the database; `--forms`, `--company`, `--limit`, `--db` |
| `coiscope score-url URL` | yes | scores one filing and prints the full audit as JSON; `--bank CODE` |
| `coiscope export-db -o OUT.xlsx` | no | writes the accumulated database to Excel; `--only-scored`, `--db` |
| `coiscope validate` | no | scores the eight packaged cases and compares; `--strict-past-fees` |

`run`, `discover` and `score-url` stop with an error when no contact address is given, and the library does the same: nothing is requested from EDGAR without one.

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
│   ├── banks.py         # 39 per-bank template profiles (aliases, house boilerplate, anchors)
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
├── tests/               # unit and end-to-end tests (python -m unittest discover tests)
├── docs/METHODOLOGY.md  # coding scheme → code mapping, judgment calls, limitations
└── examples/            # sample deal list in the expected format
```

## 🔬 Methodology & reproducibility

The rule set implements a published two-item coding scheme for FO COI disclosures; the mapping from coding instructions to patterns, every judgment call, calibration cases and known limitations are documented in [`docs/METHODOLOGY.md`](docs/METHODOLOGY.md). Scores are deterministic — no ML, no API calls — and each run records `tool version + rule-set version + scoring options`; the rule-set version is bumped whenever patterns change, so results remain comparable.

**Intended research pipeline:** validate on a manually coded subsample (gold-file report: exact agreement, within-±1, Cohen's κ) → run the full sample → hand-review flagged / medium / low-confidence rows from the page-referenced evidence → export the database as the coded dataset, citing benchmark and agreement statistics.

## 🧪 Tests

```bash
python -m unittest discover tests            # the whole suite, no network
bash .github/scripts/check-commands.sh       # the offline commands of this README, as written
```

The suite covers the text normalisation and the sentence splitter, each coding rule on a sentence of its own, the eight packaged cases, bank resolution, the spreadsheet reader and the workbook, the database, the form-index parser, the EDGAR client against a stand-in for the network (contact, pace, retries, cache), the commands, the app's backend in demo mode and the outputs printed in this README. [CI](https://github.com/aalemoro/coiscope/actions/workflows/ci.yml) runs both lines at every push on Linux (Python 3.9, 3.10, 3.12) and Windows (3.12). A third job, started by hand, does the same on macOS and then builds and starts the Mac app and the launcher. No job sends a request to the SEC.

## Limitations

- **Calibration is thin.** Three published examples with human scores and five regression cases are all the scoring is checked against in this repository. Agreement with a larger hand-coded sample (the gold-file report computes exact agreement, within-one and Cohen's κ) has to be measured on your own sample before the scores are used.
- **Rules, not understanding.** Detection is by patterns over sentences. Unusual phrasing is missed and shows up as a lower score with little evidence; a sentence without one of the expected links to the engagement ("in connection with", "for its services", "opinion" …) is not read as a fee sentence at all.
- **Live EDGAR paths are not exercised by CI**, because a request needs the contact address of whoever runs it: `run` on real links, `discover` and `score-url` are tested against a stand-in for the network only.
- **Page numbers** are real only where the filing carries page breaks or printed page numbers; otherwise they are estimates (`~p. N`, about 3,000 characters a page).
- **One advisor per deal.** Filings with several fairness opinions are scored for the advisor named in the deal list; passages of different banks in one paragraph can blur (flag `MULTIPLE_PROFILED_BANKS_IN_TEXT`).
- **Scores depend on the rule set.** They are comparable only within one rule-set version (now `2026.12-1`, recorded in every export). Earlier versions cut sentences at initials such as "J.P. Morgan", which could lower the fee score of filings that spell the bank that way.
- **Platforms.** The native window needs a toolkit pywebview can use (built in on macOS and Windows; GTK or Qt on Linux). The Mac app built by `packaging/build_macos_app.sh` is unsigned and was started on an Intel runner only, not on Apple silicon. The Windows launcher is not run in CI.

More on the judgment calls behind the rules in [`docs/METHODOLOGY.md`](docs/METHODOLOGY.md).

## ⚠️ Notes & fair use

- Respect the [SEC's automated-access guidelines](https://www.sec.gov/os/accessing-edgar-data): identify yourself (COIScope sends nothing without a contact address), stay well under 10 requests/second (default 5, shared across workers, capped at 10), cache aggressively (built in).
- COIScope is a research instrument, not legal or investment advice; low-confidence rows should be reviewed by a human.
- Research datasets (deal lists, manual codes, the local database) are deliberately excluded from the repository by `.gitignore`.

## License

[MIT](LICENSE) © 2026 Alessandro Gaudio · Built for empirical research on multi-regulator disclosure enforcement (SEC/FINRA) in M&A fairness opinions.

Built with AI assistance.
